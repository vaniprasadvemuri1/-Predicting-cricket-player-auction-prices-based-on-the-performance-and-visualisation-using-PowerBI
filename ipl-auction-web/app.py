from env_loader import load_local_env

load_local_env()

from flask import Flask, render_template, request, redirect, url_for, jsonify
import pandas as pd
import numpy as np
import sys
from sqlalchemy import create_engine, text
from sklearn.neighbors import NearestNeighbors
from sklearn.preprocessing import MinMaxScaler
import os
import json
from pathlib import Path
import requests
from datetime import datetime
import re
from urllib.parse import quote_plus

SIM_UNIFORM_BASE_PRICE_RAW = float(os.environ.get("SIM_UNIFORM_BASE_PRICE_RAW", "3000000"))

try:
    import psycopg2
except Exception:
    psycopg2 = None

import player_valuation as pv
import player_profiles as pprof
import team_logos as tlogos
import ml_model
import ollama_backup as ob
import auction_2026_pool as a26
import ipl_auction_rules as ipl
from scripts.thesis_data_utils import sanitize_web_player_row
from types import SimpleNamespace

app = Flask(__name__)

# Database connection
DB_HOST = os.environ.get("DB_HOST", "localhost")
DB_PORT = os.environ.get("DB_PORT", "5432")
DB_USER = os.environ.get("DB_USER") or os.environ.get("PGUSER") or "postgres"
DB_PASSWORD = os.environ.get("DB_PASSWORD") or os.environ.get("PGPASSWORD")
DB_NAME = os.environ.get("DB_NAME", "Thesis")
DB_NAME_FALLBACK = os.environ.get("DB_NAME_FALLBACK", "ipl_auction_prediction")
REQUIRED_TABLES = [
    "web_player_stats",
    "player_performance",
    "players",
    "ball_by_ball",
    "teams"
]

def build_db_url(db_name):
    auth = DB_USER or ""
    if DB_PASSWORD:
        auth = f"{quote_plus(DB_USER)}:{quote_plus(DB_PASSWORD)}"
    if auth:
        return f"postgresql+psycopg2://{auth}@{DB_HOST}:{DB_PORT}/{db_name}"
    return f"postgresql+psycopg2://{DB_HOST}:{DB_PORT}/{db_name}"

def get_password_candidates():
    candidates = []
    for value in [
        DB_PASSWORD,
        os.environ.get("POSTGRES_PASSWORD"),
        os.environ.get("DB_PASSWORD_FALLBACK"),
        "Vaniprasad@7"
    ]:
        if value and value not in candidates:
            candidates.append(value)
    # keep no-password attempt as last option for trust auth setups
    if None not in candidates:
        candidates.append(None)
    return candidates

def bootstrap_required_tables(conn):
    with conn.cursor() as cur:
        cur.execute("""
            CREATE TABLE IF NOT EXISTS teams (
                team_id INTEGER PRIMARY KEY,
                team_name TEXT NOT NULL UNIQUE
            )
        """)
        cur.execute("""
            CREATE TABLE IF NOT EXISTS players (
                player_id INTEGER PRIMARY KEY,
                player_name TEXT NOT NULL UNIQUE,
                bat_style TEXT,
                bowl_style TEXT
            )
        """)
        cur.execute("""
            CREATE TABLE IF NOT EXISTS web_player_stats (
                player_name TEXT PRIMARY KEY,
                matches_played INTEGER NOT NULL DEFAULT 0,
                total_runs INTEGER NOT NULL DEFAULT 0,
                total_wickets INTEGER NOT NULL DEFAULT 0,
                total_catches INTEGER NOT NULL DEFAULT 0,
                career_strike_rate NUMERIC(8,2) NOT NULL DEFAULT 0,
                career_economy NUMERIC(8,2) NOT NULL DEFAULT 0,
                recent_runs INTEGER NOT NULL DEFAULT 0,
                recent_wickets INTEGER NOT NULL DEFAULT 0,
                base_price NUMERIC(14,2) NOT NULL DEFAULT 2000000,
                estimated_age INTEGER NOT NULL DEFAULT 25,
                years_inactive INTEGER NOT NULL DEFAULT 0,
                consistency_metric NUMERIC(8,4) NOT NULL DEFAULT 0.2,
                last_sold_price NUMERIC(14,2)
            )
        """)
        cur.execute("""
            CREATE TABLE IF NOT EXISTS player_performance (
                performance_id SERIAL PRIMARY KEY,
                player_id INTEGER NOT NULL REFERENCES players(player_id),
                season_id INTEGER NOT NULL,
                matches_played INTEGER NOT NULL DEFAULT 0,
                runs_scored INTEGER NOT NULL DEFAULT 0,
                wickets INTEGER NOT NULL DEFAULT 0,
                catches INTEGER NOT NULL DEFAULT 0,
                balls_faced INTEGER NOT NULL DEFAULT 0,
                balls_bowled INTEGER NOT NULL DEFAULT 0,
                runs_conceded INTEGER NOT NULL DEFAULT 0
            )
        """)
        cur.execute("""
            CREATE TABLE IF NOT EXISTS ball_by_ball (
                id SERIAL PRIMARY KEY,
                match_id INTEGER NOT NULL,
                ball_number INTEGER NOT NULL,
                team_batting INTEGER NOT NULL REFERENCES teams(team_id),
                team_bowling INTEGER NOT NULL REFERENCES teams(team_id),
                batter TEXT,
                bowler TEXT,
                batter_runs INTEGER NOT NULL DEFAULT 0,
                total_runs INTEGER NOT NULL DEFAULT 0,
                is_wicket BOOLEAN
            )
        """)

        cur.execute("SELECT COUNT(*) FROM web_player_stats")
        if cur.fetchone()[0] >= 4:
            return

        teams_seed = [
            (1, "Chennai Super Kings"), (2, "Mumbai Indians"),
            (3, "Royal Challengers Bengaluru"), (4, "Kolkata Knight Riders"),
            (5, "Gujarat Titans"), (6, "Sunrisers Hyderabad"),
            (7, "Lucknow Super Giants"), (8, "Delhi Capitals"),
            (9, "Rajasthan Royals"), (10, "Punjab Kings")
        ]
        cur.executemany("""
            INSERT INTO teams(team_id, team_name) VALUES (%s, %s)
            ON CONFLICT (team_id) DO NOTHING
        """, teams_seed)

        players_seed = [
            (1, "Virat Kohli", "Right-hand bat", "Right-arm medium"),
            (2, "Rohit Sharma", "Right-hand bat", "Right-arm offbreak"),
            (3, "Jasprit Bumrah", "Right-hand bat", "Right-arm fast"),
            (4, "Ravindra Jadeja", "Left-hand bat", "Slow left-arm orthodox"),
            (5, "Suryakumar Yadav", "Right-hand bat", "Right-arm medium"),
            (6, "Yuzvendra Chahal", "Right-hand bat", "Legbreak googly"),
            (7, "Hardik Pandya", "Right-hand bat", "Right-arm medium-fast"),
            (8, "KL Rahul", "Right-hand bat", "Right-arm medium"),
            (9, "Rinku Singh", "Left-hand bat", "Right-arm offbreak"),
            (10, "Ruturaj Gaikwad", "Right-hand bat", "Right-arm offbreak")
        ]
        cur.executemany("""
            INSERT INTO players(player_id, player_name, bat_style, bowl_style)
            VALUES (%s, %s, %s, %s)
            ON CONFLICT (player_id) DO NOTHING
        """, players_seed)

        web_stats_seed = [
            ("Virat Kohli", 252, 8004, 4, 114, 132.70, 8.90, 741, 0, 20000000, 35, 0, 0.16, 170000000),
            ("Rohit Sharma", 257, 6628, 15, 98, 131.20, 8.10, 517, 1, 20000000, 37, 0, 0.21, 165000000),
            ("Jasprit Bumrah", 133, 70, 165, 40, 89.00, 7.32, 45, 21, 20000000, 31, 0, 0.14, 125000000),
            ("Ravindra Jadeja", 240, 2959, 160, 104, 129.80, 7.62, 265, 14, 20000000, 36, 0, 0.18, 160000000),
            ("Suryakumar Yadav", 150, 3594, 0, 71, 145.20, 0.00, 601, 0, 20000000, 34, 0, 0.19, 140000000),
            ("Yuzvendra Chahal", 160, 35, 205, 28, 82.00, 7.75, 8, 22, 20000000, 34, 0, 0.17, 180000000)
        ]
        cur.executemany("""
            INSERT INTO web_player_stats(
                player_name, matches_played, total_runs, total_wickets, total_catches,
                career_strike_rate, career_economy, recent_runs, recent_wickets, base_price,
                estimated_age, years_inactive, consistency_metric, last_sold_price
            ) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
            ON CONFLICT (player_name) DO NOTHING
        """, web_stats_seed)

def bootstrap_local_database():
    global DB_PASSWORD
    if psycopg2 is None:
        return
    if DB_HOST not in ("localhost", "127.0.0.1"):
        return
    for pwd in get_password_candidates():
        try:
            admin_conn = psycopg2.connect(
                host=DB_HOST, port=DB_PORT, dbname="postgres", user=DB_USER, password=pwd
            )
            admin_conn.autocommit = True
            with admin_conn.cursor() as cur:
                cur.execute("SELECT 1 FROM pg_database WHERE datname = %s", (DB_NAME,))
                if not cur.fetchone():
                    cur.execute(f'CREATE DATABASE "{DB_NAME}"')
                    print(f"Created database: {DB_NAME}")
            admin_conn.close()

            app_conn = psycopg2.connect(
                host=DB_HOST, port=DB_PORT, dbname=DB_NAME, user=DB_USER, password=pwd
            )
            app_conn.autocommit = True
            bootstrap_required_tables(app_conn)
            app_conn.close()
            DB_PASSWORD = pwd
            print("Database bootstrap complete.")
            return
        except Exception:
            continue

def create_engine_with_fallback():
    db_candidates = [DB_NAME]
    if DB_NAME_FALLBACK and DB_NAME_FALLBACK != DB_NAME:
        db_candidates.append(DB_NAME_FALLBACK)

    last_error = None
    for candidate in db_candidates:
        try:
            candidate_url = build_db_url(candidate)
            candidate_engine = create_engine(candidate_url, pool_pre_ping=True)
            with candidate_engine.connect() as conn:
                conn.execute(text("SELECT 1"))
            print(f"Connected to PostgreSQL database: {candidate}")
            return candidate_engine, candidate
        except Exception as exc:
            last_error = exc
            print(f"Database connection failed for '{candidate}': {exc}")

    raise RuntimeError(
        "Unable to connect to PostgreSQL. Set DB_USER/DB_PASSWORD/DB_NAME "
        "environment variables for your localhost instance."
    ) from last_error

def get_db_table_status():
    placeholders = ", ".join([f":t{i}" for i in range(len(REQUIRED_TABLES))])
    params = {f"t{i}": table for i, table in enumerate(REQUIRED_TABLES)}
    status = {table: {"exists": False, "rows": 0} for table in REQUIRED_TABLES}
    with engine.connect() as conn:
        existing_query = text(f"""
            SELECT table_name
            FROM information_schema.tables
            WHERE table_schema = 'public'
              AND table_name IN ({placeholders})
        """)
        existing_tables = {row[0] for row in conn.execute(existing_query, params)}

        for table in REQUIRED_TABLES:
            if table in existing_tables:
                row_count = conn.execute(text(f"SELECT COUNT(*) FROM {table}")).scalar()
                status[table] = {"exists": True, "rows": int(row_count or 0)}

    return status

bootstrap_local_database()
engine, CONNECTED_DB = create_engine_with_fallback()


def migrate_web_player_stats_columns():
    """Lightweight schema sync for optional ESPN linkage."""
    try:
        with engine.connect() as conn:
            conn.execute(
                text(
                    "ALTER TABLE web_player_stats "
                    "ADD COLUMN IF NOT EXISTS espn_object_id INTEGER"
                )
            )
            conn.execute(
                text(
                    "ALTER TABLE web_player_stats "
                    "ADD COLUMN IF NOT EXISTS ipl_teams TEXT"
                )
            )
            conn.execute(
                text(
                    "ALTER TABLE web_player_stats "
                    "ADD COLUMN IF NOT EXISTS ipl_matches INTEGER NOT NULL DEFAULT 0"
                )
            )
            conn.commit()
    except Exception as exc:
        print(f"web_player_stats migration note: {exc}")


migrate_web_player_stats_columns()


def bootstrap_auction_2026_pool():
    try:
        n = a26.ensure_loaded(engine)
        if n:
            print(f"IPL 2026 auction pool ready ({n} players).")
    except Exception as exc:
        print(f"IPL 2026 auction pool note: {exc}")


bootstrap_auction_2026_pool()


# Load / train performance-based ML model (features -> last_sold_price)
sys.modules.setdefault("numpy._core", np.core)
model, MODEL_STATUS = ml_model.load_or_train_model(engine)
print(f"ML model ready: {MODEL_STATUS} ({ml_model.MODEL_PATH})")

# Exchange Rates
EXCHANGE_RATES = {"INR": 1, "USD": 0.012, "EUR": 0.011}

# --- PRE-COMPUTE SIMILARITY ENGINE ---
print("Initializing Similarity Engine...")
with engine.connect() as conn:
    full_data = pd.read_sql("SELECT * FROM web_player_stats", conn)

sim_features = [
    "matches_played", "total_runs", "total_wickets", 
    "career_strike_rate", "career_economy", "recent_runs", "recent_wickets"
]
full_data[sim_features] = full_data[sim_features].fillna(0)
scaler = MinMaxScaler()
full_data_scaled = scaler.fit_transform(full_data[sim_features])
knn = NearestNeighbors(n_neighbors=4, metric='euclidean')
knn.fit(full_data_scaled)


def refresh_similarity_engine():
    """Reload player stats from DB after Cricbuzz sync (updates comparables + KNN)."""
    global full_data, scaler, knn, full_data_scaled
    with engine.connect() as conn:
        full_data = pd.read_sql("SELECT * FROM web_player_stats", conn)
    full_data[sim_features] = full_data[sim_features].fillna(0)
    scaler = MinMaxScaler()
    full_data_scaled = scaler.fit_transform(full_data[sim_features])
    knn = NearestNeighbors(n_neighbors=4, metric="euclidean")
    knn.fit(full_data_scaled)
    print(f"Similarity engine refreshed ({len(full_data)} players).")

# --- HELPER FUNCTIONS ---
def get_season_stats(player_name):
    query = text("""
        SELECT 
            pp.season_id as year,
            pp.matches_played,
            pp.runs_scored,
            pp.wickets,
            pp.catches,
            pp.balls_faced,
            pp.balls_bowled,
            pp.runs_conceded,
            CASE 
                WHEN pp.balls_faced > 0 THEN ROUND((pp.runs_scored::numeric / pp.balls_faced) * 100, 2)
                ELSE 0 
            END as strike_rate,
            CASE 
                WHEN pp.balls_bowled > 0 THEN ROUND((pp.runs_conceded::numeric / pp.balls_bowled) * 6, 2)
                ELSE 0 
            END as economy
        FROM player_performance pp
        JOIN players p ON pp.player_id = p.player_id
        WHERE p.player_name = :name
        ORDER BY pp.season_id DESC;
    """)
    with engine.connect() as conn:
        result = conn.execute(query, {"name": player_name})
        db_rows = [dict(row) for row in result.mappings()]

    import pandas as pd
    from scripts.thesis_data_utils import build_db_to_abbrev_map, MANUAL_ABBREV_TO_DB
    import season_stats_utils as ssu

    career = pd.read_csv(Path(r"D:\ipl thesis") / "ipl_player_career_stats.csv")
    bowl = pd.read_csv(Path(r"D:\ipl thesis") / "ipl_bowling_stats.csv")
    m = build_db_to_abbrev_map([player_name], career["batter"].tolist(), bowl["bowler"].tolist())
    abbrev = m.get(player_name)
    variants = {player_name}
    if abbrev:
        variants.add(abbrev)
    for ab, full in MANUAL_ABBREV_TO_DB.items():
        if full == player_name:
            variants.add(ab)

    return ssu.build_player_season_stats(
        player_name, variants, abbrev, db_rows=db_rows or None
    )

def get_teams_played(player_name):
    with engine.connect() as conn:
        row = conn.execute(
            text("SELECT ipl_teams FROM web_player_stats WHERE player_name = :n"),
            {"n": player_name},
        ).fetchone()
        if row and row[0]:
            teams = pprof.parse_ipl_teams_field(row[0])
            if teams:
                return teams

    query = text("""
        SELECT DISTINCT t.team_name 
        FROM (
            SELECT b.team_batting as team_id
            FROM ball_by_ball b
            WHERE b.batter = :name
            UNION
            SELECT b.team_bowling as team_id
            FROM ball_by_ball b
            WHERE b.bowler = :name
        ) as ids
        JOIN teams t ON ids.team_id = t.team_id
    """)
    with engine.connect() as conn:
        result = conn.execute(query, {"name": player_name})
        teams = [row[0] for row in result if row[0]]
    if teams:
        return sorted(teams)

    from scripts.thesis_data_utils import build_db_to_abbrev_map
    import pandas as pd

    career = pd.read_csv(Path(r"D:\ipl thesis") / "ipl_player_career_stats.csv")
    bowl = pd.read_csv(Path(r"D:\ipl thesis") / "ipl_bowling_stats.csv")
    m = build_db_to_abbrev_map([player_name], career["batter"].tolist(), bowl["bowler"].tolist())
    abbrev = m.get(player_name)
    variants = {player_name}
    if abbrev:
        variants.add(abbrev)
    ctx = pprof.compute_ipl_from_ball_csv(variants)
    return pprof.merge_ipl_teams(player_name, ctx.get("teams", []))

def get_player_style(player_name):
    """Batting hand + bowling type (manual overrides, then players table)."""
    query = text("""
        SELECT bat_style, bowl_style 
        FROM players 
        WHERE player_name = :name
    """)
    with engine.connect() as conn:
        result = conn.execute(query, {"name": player_name}).fetchone()

    db_bat = (result[0] or "") if result else ""
    db_bowl = (result[1] or "") if result else ""
    wickets = economy = 0
    with engine.connect() as conn:
        wrow = conn.execute(
            text(
                "SELECT total_wickets, career_economy FROM web_player_stats "
                "WHERE player_name = :n"
            ),
            {"n": player_name},
        ).fetchone()
        if wrow:
            wickets = int(wrow[0] or 0)
            economy = float(wrow[1] or 0)

    balls_bowled, csv_economy = pprof.lookup_bowling_csv_stats(player_name)
    if csv_economy > 0:
        economy = csv_economy

    _, _, bat_short, bowl_short = pprof.resolve_player_styles(
        player_name,
        db_bat,
        db_bowl,
        balls_bowled=balls_bowled,
        economy=economy,
        wickets=wickets,
    )
    return bat_short, bowl_short

def generate_espn_link(player_name):
    query = f"{player_name} espncricinfo profile"
    return f"https://www.google.com/search?q={query.replace(' ', '+')}&btnI"

def get_player_wiki_data(player_name):
    age = None
    image_url = None
    try:
        url = f"https://en.wikipedia.org/api/rest_v1/page/summary/{player_name.replace(' ', '_')}"
        response = requests.get(url, timeout=2)
        if response.status_code == 200:
            data = response.json()
            
            # Get Image
            if 'thumbnail' in data:
                image_url = data['thumbnail']['source']
            elif 'originalimage' in data:
                image_url = data['originalimage']['source']
                
            # Get Age
            extract = data.get('extract', '')
            match = re.search(r'born (\d{1,2} \w+ \d{4})', extract)
            if not match:
                match = re.search(r'born (\w+ \d{1,2}, \d{4})', extract)
            if match:
                dob_str = match.group(1)
                for fmt in ('%d %B %Y', '%B %d, %Y'):
                    try:
                        dob = datetime.strptime(dob_str, fmt)
                        today = datetime.today()
                        age = today.year - dob.year - ((today.month, today.day) < (dob.month, dob.day))
                        break
                    except ValueError:
                        continue
    except:
        pass
    
    # Fallback image if none found
    if not image_url:
        image_url = f"https://ui-avatars.com/api/?name={player_name.replace(' ', '+')}&background=random&size=256"
        
    return age, image_url


def inr_to_cr(value_inr):
    """Convert raw INR (lakhs/crores stored as full rupees) to Crores."""
    v = float(value_inr or 0)
    if v <= 0:
        return 0.0
    if v < 500:
        return round(v, 2)
    return round(v / 10000000.0, 2)


# User-facing labels (no internal filenames in the UI)
PREDICT_STATS_SOURCE = "IPL statistics from Cricsheet ball-by-ball data"
PREDICT_DATA_SOURCES = [
    "Cricsheet ball-by-ball + JSON — runs, wickets, strike rate, and economy",
    "Recent form — last three IPL seasons from ball-by-ball",
    "Valuation index — derived from season-to-season consistency",
    "Auction records — previous IPL sale and retention prices",
]

# Set True only when demonstrating what-if valuation in the thesis
ENABLE_WHAT_IF_ADJUSTER = False


def build_player_predict_view(
    player_name: str,
    player_row=None,
    *,
    use_ollama: bool = False,
    base_price_raw_override: float | None = None,
    bat_style_override: str | None = None,
    bowl_style_override: str | None = None,
    teams_played_override: list | None = None,
    skip_prediction: bool = False,
) -> dict:
    """
    Shared player presentation for predictor page and live auction.
    Triple-pass stats, scout report, ML feature cards, and fair-value prediction.
    """
    if player_row is None:
        with engine.connect() as conn:
            player_row = conn.execute(
                text("SELECT * FROM web_player_stats WHERE player_name = :n"),
                {"n": player_name},
            ).fetchone()
    if not player_row:
        return {}

    bat_style, bowl_style = get_player_style(player_name)
    if bat_style_override:
        bat_style = bat_style_override
    if bowl_style_override:
        bowl_style = bowl_style_override
    teams_played = get_teams_played(player_name)
    if teams_played_override is not None:
        teams_played = teams_played_override
    real_age, _wiki_image = get_player_wiki_data(player_name)
    est_age = (
        real_age
        if real_age
        else int(player_row.estimated_age) if player_row.estimated_age else 25
    )
    if est_age > 45:
        est_age = 42
    if est_age < 18:
        est_age = 19

    ipl_m = int(getattr(player_row, "ipl_matches", 0) or 0)
    mp = int(player_row.matches_played or 0)
    seasons_est = max(1, round((ipl_m or mp) / 14)) if (ipl_m or mp) > 0 else 0
    base_price_raw = float(
        base_price_raw_override
        if base_price_raw_override is not None
        else (player_row.base_price or 2_000_000)
    )
    balls_bowled = 0
    if float(player_row.career_economy or 0) > 0 and int(player_row.total_wickets or 0) >= 8:
        balls_bowled = max(120, int(player_row.total_wickets or 0) * 21)
    clean_row = sanitize_web_player_row(
        matches_played=int(player_row.matches_played or 0),
        total_runs=int(player_row.total_runs or 0),
        total_wickets=int(player_row.total_wickets or 0),
        career_strike_rate=float(player_row.career_strike_rate or 0),
        career_economy=float(player_row.career_economy or 0),
        recent_runs=int(player_row.recent_runs or 0),
        recent_wickets=int(player_row.recent_wickets or 0),
        last_sold_price=float(getattr(player_row, "last_sold_price", 0) or 0),
        base_price=base_price_raw,
        balls_bowled=balls_bowled,
    )
    raw_stats = {
        "matches": clean_row["matches_played"],
        "ipl_matches": ipl_m,
        "seasons_est": seasons_est,
        "runs": clean_row["total_runs"],
        "wickets": clean_row["total_wickets"],
        "catches": int(player_row.total_catches or 0),
        "strike_rate": clean_row["career_strike_rate"],
        "economy": clean_row["career_economy"],
        "recent_runs": clean_row["recent_runs"],
        "recent_wickets": clean_row["recent_wickets"],
        "balls_bowled": balls_bowled,
        "base_price": base_price_raw,
        "estimated_age": est_age,
        "years_inactive": int(player_row.years_inactive or 0),
        "consistency": float(player_row.consistency_metric or 0),
        "previous_market_price_raw": clean_row["last_sold_price"],
        "bowl_style_hint": bowl_style,
        "player_name": player_name,
    }

    profile = pv.tri_pass_player_profile(raw_stats, bat_style, bowl_style)
    data = profile["stats"]
    data.update(
        {
            "catches": raw_stats["catches"],
            "base_price": base_price_raw,
            "estimated_age": est_age,
            "years_inactive": raw_stats["years_inactive"],
            "consistency": raw_stats["consistency"],
            "bowl_style_hint": bowl_style,
            "previous_market_price_raw": raw_stats["previous_market_price_raw"],
            "player_name": player_name,
        }
    )
    years_inactive = data["years_inactive"]
    status = "Active"
    if years_inactive >= 2:
        status = "Inactive"
    if years_inactive >= 5:
        status = "Legend"

    data["matches_label"] = profile["display_stats"].get("matches_label", "")
    report = generate_advanced_scout_report(
        data, player_name, teams_played, status, bat_style, bowl_style
    )
    archetype = profile.get("archetype", "batter")
    display_stats = pv.build_display_stats(
        data, archetype, profile.get("allrounder_subtype")
    )
    display_role = report["role"]
    ml_feature_cards = pv.build_ml_feature_cards(data, archetype)
    value_index = display_stats.get("value_index", 0)
    seasons_est = display_stats.get("seasons_est", seasons_est)
    previous_market_cr = inr_to_cr(data.get("previous_market_price_raw", 0))

    img_pack = pv.resolve_player_image_urls(player_name)
    prediction_cr, prediction_meta = calculate_final_prediction(
        model,
        data,
        est_age,
        player_name=player_name,
        role=display_role,
        bat_style=bat_style,
        bowl_style=bowl_style,
        use_ollama=use_ollama,
    )

    if skip_prediction:
        prediction_cr = None
        prediction_meta = {
            "skipped": True,
            "source": "no_ipl_stats",
            "reason": (
                "No verified IPL ball-by-ball record in Cricsheet — "
                "performance-based ML prediction is not shown."
            ),
        }

    return {
        "player_name": player_name,
        "data": data,
        "profile": profile,
        "report": report,
        "display_stats": display_stats,
        "display_role": display_role,
        "archetype": archetype,
        "allrounder_subtype": profile.get("allrounder_subtype"),
        "bat_style": bat_style,
        "bowl_style": bowl_style,
        "bat_score": profile.get("bat_score"),
        "bowl_score": profile.get("bowl_score"),
        "role_label": profile["role_label"],
        "teams_played": teams_played,
        "status": status,
        "estimated_age": est_age,
        "image_url": img_pack["primary"],
        "image_fallbacks": img_pack.get("fallbacks", []),
        "image_initials": "".join(p[0] for p in player_name.split()[:2]).upper() or "?",
        "stats_source": PREDICT_STATS_SOURCE,
        "data_sources": PREDICT_DATA_SOURCES,
        "ml_feature_cards": ml_feature_cards,
        "value_index": value_index,
        "seasons_est": seasons_est,
        "previous_market_cr": previous_market_cr,
        "prediction_cr": prediction_cr,
        "prediction_meta": prediction_meta,
        "espn_link": generate_espn_link(player_name),
    }


def row_archetype_quick(row) -> str:
    """Fast archetype label for comparable-player filtering."""
    m = max(1.0, float(row.get("matches_played", 0) or 0))
    runs = float(row.get("total_runs", 0) or 0)
    wickets = float(row.get("total_wickets", 0) or 0)
    rpm = runs / m
    wpm = wickets / m
    # Guard against corrupted DB rows (e.g. batters with 100+ IPL wickets)
    if runs >= 2000 and wickets <= max(25, runs / 200):
        return "batter"
    if wickets >= 50 and runs < 1200:
        return "bowler"
    if wpm >= 0.55 and rpm < 16:
        return "bowler"
    if rpm >= 18 and wpm < 0.45:
        return "batter"
    if rpm >= 14 and wpm >= 0.45:
        return "allrounder"
    if wpm >= 0.35 and rpm < 14:
        return "bowler"
    return "batter"


def format_comp_stat_line(archetype: str, row) -> str:
    m = int(row.get("matches_played", 0) or 0)
    if archetype == "bowler":
        econ = float(row.get("career_economy", 0) or 0)
        return f"{m} M · {int(row.get('total_wickets', 0) or 0)} Wkts · Econ {econ:.2f}"
    if archetype == "allrounder":
        return (
            f"{m} M · {int(row.get('total_runs', 0) or 0)} Runs · "
            f"{int(row.get('total_wickets', 0) or 0)} Wkts"
        )
    sr = float(row.get("career_strike_rate", 0) or 0)
    return f"{m} M · {int(row.get('total_runs', 0) or 0)} Runs · SR {sr:.1f}"


def get_market_comparables(player_name, data, archetype, limit=5):
    """
    Role-aware IPL auction comparables with sold prices in Crores.
    """
    results = []
    try:
        pool = full_data[
            (full_data["player_name"] != player_name)
            & (full_data["last_sold_price"].notna())
            & (full_data["last_sold_price"] > 0)
        ].copy()
        if pool.empty:
            return results

        pool["archetype"] = pool.apply(row_archetype_quick, axis=1)
        same_role = pool[pool["archetype"] == archetype]
        if len(same_role) >= 3:
            pool = same_role

        current_vector = pd.DataFrame(
            [[
                data["matches"],
                data["runs"],
                data["wickets"],
                data["strike_rate"],
                data["economy"],
                data["recent_runs"],
                data["recent_wickets"],
            ]],
            columns=sim_features,
        )
        current_vector_scaled = scaler.transform(current_vector)

        pool_vectors = pool[sim_features].fillna(0)
        pool_scaled = scaler.transform(pool_vectors)
        dists = np.linalg.norm(pool_scaled - current_vector_scaled, axis=1)
        pool = pool.copy()
        pool["_dist"] = dists
        pool = pool.sort_values("_dist").head(max(limit * 3, 12))
        max_dist = float(pool["_dist"].max()) if len(pool) else 1.0

        for _, neighbor in pool.iterrows():
            sold_cr = inr_to_cr(neighbor["last_sold_price"])
            if sold_cr <= 0:
                continue
            dist = float(neighbor["_dist"])
            match_pct = max(
                10,
                min(99, int(100 * (1 - dist / (max_dist + 1e-9)))),
            )
            n_arch = neighbor.get("archetype", archetype)
            results.append({
                "name": neighbor["player_name"],
                "sold_price_cr": sold_cr,
                "sold_price_inr": float(neighbor["last_sold_price"]),
                "match_pct": match_pct,
                "archetype": n_arch,
                "stat_line": format_comp_stat_line(n_arch, neighbor),
                "matches": int(neighbor["matches_played"]),
                "runs": int(neighbor["total_runs"]),
                "wickets": int(neighbor["total_wickets"]),
            })
            if len(results) >= limit:
                break
    except Exception as exc:
        print(f"Market comparables error: {exc}")
    return results


def get_similar_market_anchor_cr(player_name, data):
    """KNN anchor from historically sold similar players (Crores)."""
    try:
        current_vector = pd.DataFrame(
            [[
                data["matches"],
                data["runs"],
                data["wickets"],
                data["strike_rate"],
                data["economy"],
                data["recent_runs"],
                data["recent_wickets"],
            ]],
            columns=sim_features,
        )
        current_vector_scaled = scaler.transform(current_vector)
        distances, indices = knn.kneighbors(current_vector_scaled, n_neighbors=8)
        prices_cr = []
        for i in indices[0]:
            neighbor = full_data.iloc[i]
            if neighbor["player_name"] == player_name:
                continue
            lsp = neighbor.get("last_sold_price")
            if pd.notna(lsp) and float(lsp) > 0:
                prices_cr.append(float(lsp) / 10000000.0)
            if len(prices_cr) >= 4:
                break
        if prices_cr:
            return round(float(np.median(prices_cr)), 2)
    except Exception as exc:
        print(f"Similar-market anchor skipped: {exc}")
    return None


def compute_valuation_confidence(data, meta):
    """
    Heuristic confidence for the valuation card (data depth + anchor coverage).
    Returns (pct: int, label: str).
    """
    matches = int(float(data.get("matches", 0) or 0))
    years_inactive = int(float(data.get("years_inactive", 0) or 0))
    vi = int(
        data.get("value_index")
        or pv.thesis_value_index(float(data.get("consistency", 0) or 0))
    )
    score = 48.0
    if matches >= 60:
        score += 22
    elif matches >= 30:
        score += 16
    elif matches >= 15:
        score += 10
    elif matches >= 5:
        score += 4
    score += min(14, vi * 0.14)
    if meta.get("similar_anchor_cr"):
        score += 7
    if meta.get("previous_sale_cr"):
        score += 6
    if meta.get("ollama_used"):
        score += 2
    score -= min(18, years_inactive * 5)
    if meta.get("source") == "inactive_legend":
        score = min(score, 45)
    pct = int(max(32, min(94, round(score))))
    if pct >= 76:
        label = "High"
    elif pct >= 58:
        label = "Medium"
    else:
        label = "Moderate"
    return pct, label


def calculate_final_prediction(
    model,
    data,
    est_age,
    player_name="",
    role="",
    bat_style="RHB",
    bowl_style="N/A",
    use_ollama=None,
):
    """
    ML + similar-player anchor + previous sale; optional Ollama backup blend.
    Returns (price_cr, meta_dict).
    """
    if use_ollama is None:
        use_ollama = ob.backup_enabled()

    raw_ml_cr = calculate_enhanced_prediction(model, data, est_age)
    ml_cr = raw_ml_cr
    meta = {
        "raw_ml_cr": round(raw_ml_cr, 2),
        "ml_cr": ml_cr,
        "source": "ml_performance_model",
        "blend": "Machine learning model with comparable players and auction history",
        "ollama_used": False,
    }

    sim_anchor = get_similar_market_anchor_cr(player_name, data) if player_name else None
    if sim_anchor:
        meta["similar_anchor_cr"] = sim_anchor
        ml_cr = round(0.85 * ml_cr + 0.15 * sim_anchor, 2)
        meta["ml_cr"] = ml_cr

    prev_cr = float(data.get("previous_market_price_raw", 0) or 0) / 10000000.0
    if prev_cr > 0:
        ml_cr = round(0.90 * ml_cr + 0.10 * prev_cr, 2)
        meta["ml_cr"] = ml_cr
        meta["previous_sale_cr"] = round(prev_cr, 2)

    final_cr = ml_cr

    if use_ollama and ob.backup_enabled():
        status = ob.get_ollama_status()
        meta["ollama_status"] = status.get("message", "")
        if status.get("model_available"):
            perf_idx = calculate_performance_index(data)
            data_for_llm = dict(data)
            if "value_index" not in data_for_llm:
                data_for_llm["value_index"] = pv.thesis_value_index(
                    data.get("consistency", 0)
                )
            ollama_cr, reason, err = ob.estimate_auction_price_cr(
                player_name or "Player",
                data_for_llm,
                role or data.get("archetype", "player"),
                ml_cr,
                perf_idx,
                prev_cr,
                bat_style=bat_style,
                bowl_style=bowl_style,
                age=int(est_age or 25),
            )
            if ollama_cr is not None:
                blended, applied = ob.blend_with_ml(ml_cr, ollama_cr)
                meta["ollama_cr"] = ollama_cr
                if reason:
                    meta["ollama_reason"] = reason
                if applied:
                    final_cr = blended
                    meta["ollama_used"] = True
                    meta["blend"] = (
                        f"ML + market anchors + optional AI realism check "
                        f"({int(ob.OLLAMA_BLEND_WEIGHT * 100)}%)"
                    )
                else:
                    meta["ollama_skipped"] = (
                        f"Ollama ₹{ollama_cr} Cr outside ±{int(ob.OLLAMA_MAX_DELTA * 100)}% of ML; kept ML."
                    )
            elif err:
                meta["ollama_error"] = str(err)[:120]
        else:
            meta["ollama_skipped"] = status.get("message", "Ollama unavailable")

    meta["final_cr"] = final_cr
    meta["ml_cr"] = final_cr
    pct, label = compute_valuation_confidence(data, meta)
    meta["confidence_pct"] = pct
    meta["confidence_label"] = label
    return final_cr, meta


def generate_advanced_scout_report(data, player_name, teams, status, bat_style, bowl_style):
    """
    Generates a high-level Franchise Analyst Report including Role Classification and SWOT Analysis.
    Uses triple-pass stat audit for consistent roles.
    """
    profile = pv.tri_pass_player_profile(data, bat_style, bowl_style)
    data = profile["stats"]
    role = profile["role_label"]
    archetype = profile["archetype"]
    
    sr = data['strike_rate']
    runs = data['runs']
    matches = data['matches']
    wkts = data['wickets']
    econ = data['economy']
    
    r_per_m = runs / matches if matches > 0 else 0
    w_per_m = wkts / matches if matches > 0 else 0
    
    is_batter = archetype in ("batter", "allrounder")
    is_bowler = archetype in ("bowler", "allrounder")
    is_allrounder = archetype == "allrounder"
    
    if matches < 5:
        role = "Uncapped / Rookie"

    # SWOT Analysis
    strengths = []
    weaknesses = []
    opportunities = []
    threats = []
    
    # Strengths
    if bat_style == "LHB": strengths.append("Left-Handed Advantage; disrupts bowler lines.")
    if bowl_style == "Spinner" and econ < 7.0: strengths.append("Elite Spin Control; middle-over choke.")
    if bowl_style == "Pacer" and wkts > 50: strengths.append("Proven Wicket-Taking Pacer.")
    if sr > 140: strengths.append("Elite Strike Rate (140+); game-changing impact.")
    value_idx = pv.thesis_value_index(data["consistency"])
    if value_idx >= 70 and matches > 20:
        strengths.append(f"Strong career value index ({value_idx}/100); stable IPL output.")
    if value_idx < 35 and matches > 20:
        weaknesses.append(f"Lower career value index ({value_idx}/100); volatile career returns.")
    if data['catches'] > matches * 0.5: strengths.append("Elite Fielder; safe pair of hands.")

    # Weaknesses
    if matches > 20 and 0 < sr < 120 and is_batter:
        weaknesses.append("Lower strike rate (<120); may stagnate in T20 phases.")
    if matches > 20 and econ > 9.5 and is_bowler: weaknesses.append("Expensive Economy (9.5+).")
    if data['years_inactive'] >= 2: weaknesses.append(f"Inactive for {data['years_inactive']} seasons.")
    
    # Opportunities
    if data['estimated_age'] < 24: opportunities.append("Young Talent (<24); high ceiling.")
    if data['recent_runs'] > (runs / matches * 14 if matches>0 else 0) * 3:
        opportunities.append("Peak Form; recent seasons outperform career avg.")
    if "All-Rounder" in role: opportunities.append("Dual-Threat Value; balances squad composition.")
    
    # Threats
    if data['estimated_age'] > 36: threats.append("Age Factor (36+); approaching retirement.")
    if status == "Legend": threats.append("High Investment Risk due to retirement.")
    
    # Fallbacks
    if not strengths: strengths.append("Solid baseline performance.")
    if not weaknesses: weaknesses.append("No glaring statistical weaknesses.")
    if not opportunities: opportunities.append("Reliable squad depth option.")
    if not threats: threats.append("Market competition for role.")

    team_list = ", ".join(teams[:4]) if teams else "IPL franchises"
    bowl_label = pprof.bowling_bio_label(bowl_style, wkts, archetype)
    match_line = data.get("matches_label") or f"{matches} IPL appearances"

    bio = f"""
    <strong>{player_name}</strong> is a <strong>{bat_style}</strong> batter
    ({bowl_label}) classified as a <strong>{role}</strong>. 
    {match_line} across franchises including <strong>{team_list}</strong>. 
    {f"As a batter, they strike at <strong>{sr:.1f}</strong>." if is_batter and sr > 0 else ""}
    {f"As a bowler, they operate at an economy of <strong>{econ:.2f}</strong>." if is_bowler and econ > 0 else ""}
    """
    
    return {
        "role": role,
        "bio": bio,
        "archetype": archetype,
        "allrounder_subtype": profile.get("allrounder_subtype"),
        "bat_score": profile.get("bat_score"),
        "bowl_score": profile.get("bowl_score"),
        "swot": {
            "s": strengths,
            "w": weaknesses,
            "o": opportunities,
            "t": threats
        }
    }

SCOUTBOARD_HIGHLIGHTS = [
    {"name": "Virat Kohli", "caption": "Elite top-order anchors and finishers"},
    {"name": "Rohit Sharma", "caption": "Powerplay impact and captaincy value"},
    {"name": "MS Dhoni", "caption": "Experience premium and auction dynamics"},
    {"name": "Hardik Pandya", "caption": "All-rounder scarcity in T20 squads"},
]


@app.route("/")
def index():
    with engine.connect() as conn:
        result = conn.execute(text("SELECT player_name FROM web_player_stats ORDER BY player_name"))
        players_thesis = [row[0] for row in result]

    players_2026 = a26.get_player_names(engine)
    players_2026_index = a26.get_players_index(engine)

    scoutboard = []
    for item in SCOUTBOARD_HIGHLIGHTS:
        pack = pv.resolve_player_image_urls(item["name"])
        scoutboard.append(
            {
                **item,
                "image_url": pack["primary"],
                "image_fallbacks": pack.get("fallbacks", []),
            }
        )

    return render_template(
        "index.html",
        players=players_thesis,
        players_thesis=players_thesis,
        players_2026=players_2026,
    players_2026_index=players_2026_index,
    scoutboard=scoutboard,
        ipl_teams=tlogos.IPL_TEAMS,
    )

@app.route("/health/db")
def db_health():
    try:
        status = get_db_table_status()
        all_present = all(v["exists"] for v in status.values())
        return jsonify({
            "database": CONNECTED_DB,
            "all_required_tables_present": all_present,
            "tables": status
        })
    except Exception as e:
        return jsonify({"error": str(e)}), 500

@app.route("/health/ml")
def ml_health():
    return jsonify({
        "model_status": MODEL_STATUS,
        "model_available": model is not None,
        "model_path": str(ml_model.MODEL_PATH),
        "features": ml_model.FEATURE_COLUMNS,
        "prediction_mode": "performance_ml" if model is not None else "heuristics_only",
    })


@app.route("/health/ollama")
def ollama_health():
    st = ob.get_ollama_status()
    return jsonify({
        "backup_enabled": ob.backup_enabled(),
        "blend_weight": ob.OLLAMA_BLEND_WEIGHT,
        "model": ob.OLLAMA_MODEL,
        "base_url": ob.OLLAMA_BASE_URL,
        **st,
    })


@app.route("/player/<player_name>", methods=["GET", "POST"])
def player_details(player_name):
    prediction = None
    prediction_meta = None
    converted_prices = {}
    similar_players = []
    radar_data = {}
    player_pool = request.args.get("pool", "thesis").strip().lower()
    auction_2026 = None
    auction_row = None

    if player_pool == "2026":
        auction_row = a26.get_auction_row(engine, player_name)
        if not auction_row:
            return "Player not found in IPL 2026 auction pool", 404
        career = a26.cricsheet_career_for_name(player_name, clear_cache=False)
        has_ipl_stats = a26.has_cricsheet_ipl_data(career)
        bat_style_2026, bowl_style_2026, bowl_label_2026 = a26.resolve_player_styles_2026(
            player_name, auction_row, career
        )
        teams_2026 = a26.teams_for_2026_player(player_name, career, auction_row)
        player_data = a26.make_web_stats_row(player_name, auction_row, career)
        view = build_player_predict_view(
            player_name,
            player_data,
            use_ollama=False,
            bat_style_override=bat_style_2026,
            bowl_style_override=bowl_style_2026,
            teams_played_override=teams_2026,
            skip_prediction=not has_ipl_stats,
        )
        auction_2026 = a26.auction_context(
            auction_row, career, view.get("prediction_cr")
        )
        stats_name = a26.resolve_stats_name(player_name)
        season_stats = get_season_stats(stats_name) if has_ipl_stats else []
    else:
        player_pool = "thesis"
        with engine.connect() as conn:
            query = text("SELECT * FROM web_player_stats WHERE player_name = :name")
            player_data = conn.execute(query, {"name": player_name}).fetchone()
        if not player_data:
            return "Player not found", 404
        season_stats = get_season_stats(player_name)
        view = build_player_predict_view(player_name, player_data, use_ollama=False)

    profile = view["profile"]
    data = view["data"]
    report = view["report"]
    bat_style = view["bat_style"]
    bowl_style = view["bowl_style"]
    teams_played = view["teams_played"]
    status = view["status"]
    est_age = view["estimated_age"]
    image_url = view["image_url"]
    image_fallbacks = view["image_fallbacks"]
    image_initials = view["image_initials"]
    stats_source = view["stats_source"]
    data_sources = view["data_sources"]
    espn_link = view["espn_link"]
    ml_preview_cr = view["prediction_cr"]
    preview_meta = view["prediction_meta"]
    archetype = view["archetype"]
    display_stats = view["display_stats"]
    display_role = view["display_role"]
    ml_feature_cards = view["ml_feature_cards"]
    value_index = view["value_index"]
    seasons_est = view["seasons_est"]
    previous_market_cr = view["previous_market_cr"]
    ollama_status = ob.get_ollama_status()

    # Role-Based Visualization Data
    # Calculate Max Values for Normalization
    max_vals = full_data[sim_features].max()
    max_catches = full_data['total_catches'].max() if 'total_catches' in full_data.columns else 50
    
    def safe_pct(val, max_val):
        if max_val <= 0:
            return 0.0
        pct = (val / max_val) * 100
        return round(min(100.0, pct), 1)

    archetype = profile.get("archetype", "batter")
    if player_pool == "2026" and auction_2026 and auction_row:
        stats_source = auction_2026.get("stats_source") or stats_source
        display_role = a26.resolve_display_role_from_sheet(
            auction_row,
            bat_style,
            auction_2026.get("bowl_style") or "",
        )
        atype = auction_row.get("auction_type") or "BAT"
        if not auction_2026.get("has_ipl_stats"):
            archetype = {"BAT": "batter", "BOWL": "bowler", "AR": "allrounder"}.get(
                atype, "batter"
            )
        report = {**report, "bio": a26.build_player_summary_html(
            auction_row,
            display_role,
            bool(auction_2026.get("has_ipl_stats")),
            data,
        )}
        previous_market_cr = 0

    experience = safe_pct(data['matches'], max_vals['matches_played'])
    recent_denom = float(max_vals['recent_runs'] + (max_vals['recent_wickets'] * 25))
    if archetype == "bowler":
        form_score = safe_pct(data['recent_wickets'] * 40 + data['recent_runs'], recent_denom)
    else:
        form_score = safe_pct(
            data['recent_runs'] + (data['recent_wickets'] * 25),
            recent_denom,
        )
    bat_power = safe_pct(data['runs'], max_vals['total_runs'])
    bat_aggression = safe_pct(data['strike_rate'], 180)
    bat_consistency = float(pv.thesis_value_index(data["consistency"]))
    bowl_impact = safe_pct(data['wickets'], max_vals['total_wickets'])
    bowl_control = 0
    if data['economy'] > 0:
        bowl_control = round(max(0, min(100, (12 - data['economy']) / 6 * 100)), 1)
    fielding = safe_pct(data['catches'], max_catches)

    if archetype == "bowler":
        radar_data = {
            "Wicket Taking": bowl_impact,
            "Control (Econ)": bowl_control,
            "Recent Form": form_score,
            "Experience": experience,
            "Batting Ability": bat_power * 0.7,
        }
    elif archetype == "allrounder":
        radar_data = {
            "Batting": bat_power,
            "Bowling": bowl_impact,
            "Aggression": bat_aggression,
            "Control": bowl_control,
            "Form": form_score,
        }
    else:
        radar_data = {
            "Batting Power": bat_power,
            "Aggression (SR)": bat_aggression,
            "Consistency": bat_consistency,
            "Recent Form": form_score,
            "Experience": experience,
        }
    similar_players = get_market_comparables(
        player_name, data, archetype, limit=5
    )

    # Prediction Logic
    if request.method == "POST":
        try:
            data.update({
                "matches": int(request.form["matches"]),
                "runs": int(request.form["runs"]),
                "wickets": int(request.form["wickets"]),
                "catches": int(request.form["catches"]),
                "strike_rate": float(request.form["strike_rate"]),
                "economy": float(request.form["economy"]),
                "recent_runs": int(request.form["recent_runs"]),
                "recent_wickets": int(request.form["recent_wickets"]),
                "base_price": float(request.form["base_price"]),
                "estimated_age": int(request.form["estimated_age"]),
                "years_inactive": int(request.form["years_inactive"]),
                "consistency": float(request.form["consistency"])
            })

            if data["years_inactive"] >= 5:
                pred_inr = data["base_price"]
                prediction = data["base_price"] / 10000000.0
                prediction_meta = {
                    "source": "inactive_legend",
                    "raw_ml_cr": prediction,
                    "final_cr": prediction,
                    "ml_cr": prediction,
                    "blend": "Base-price estimate for long-inactive players",
                }
                pct, label = compute_valuation_confidence(data, prediction_meta)
                prediction_meta["confidence_pct"] = pct
                prediction_meta["confidence_label"] = label
            else:
                profile_post = pv.tri_pass_player_profile(
                    data, bat_style, bowl_style
                )
                data.update(profile_post["stats"])
                data["archetype"] = profile_post["archetype"]
                data["allrounder_subtype"] = profile_post.get("allrounder_subtype")
                prediction, prediction_meta = calculate_final_prediction(
                    model,
                    data,
                    data["estimated_age"],
                    player_name=player_name,
                    role=profile_post["role_label"],
                    bat_style=bat_style,
                    bowl_style=bowl_style,
                    use_ollama=True,
                )
                pred_inr = prediction * 10000000.0

            converted_prices = {
                "INR": pred_inr,
                "INR_CR": prediction,
                "USD": pred_inr * 0.012,
                "EUR": pred_inr * 0.011,
            }

        except Exception as e:
            print("Prediction Error:", e)
            prediction = "Error"

    return render_template(
        "player_details.html", 
        player_name=player_name, 
        data=data, 
        prediction=prediction,
        prediction_meta=prediction_meta,
        prices=converted_prices,
        radar_data=radar_data,
        similar_players=similar_players,
        season_stats=season_stats,
        teams_played=teams_played,
        status=status,
        report=report,
        espn_link=espn_link,
        image_url=image_url,
        player_profile=profile,
        image_fallbacks=image_fallbacks,
        image_initials=image_initials,
        display_stats=display_stats,
        display_role=display_role,
        stats_source=stats_source,
        data_sources=data_sources,
        archetype=archetype,
        previous_market_cr=previous_market_cr,
        ml_preview_cr=ml_preview_cr,
        preview_meta=preview_meta,
        ollama_status=ollama_status,
        ml_feature_cards=ml_feature_cards,
        value_index=value_index,
        seasons_est=seasons_est,
        bat_score=profile.get("bat_score"),
        bowl_score=profile.get("bowl_score"),
        ipl_teams=tlogos.IPL_TEAMS,
        enable_what_if_adjuster=ENABLE_WHAT_IF_ADJUSTER,
        player_pool=player_pool,
        auction_2026=auction_2026,
    )

import random
import time

# --- TEAM STRATEGIES ---
TEAM_STRATEGIES = {
    "CSK": {"bias_age_old": 1.2, "bias_spin": 1.3, "bias_allrounder": 1.2, "conservative": 0.9, "desc": "Experienced Core"},
    "MI": {"bias_pace": 1.3, "bias_hitter": 1.2, "aggressive": 1.1, "desc": "Star Power"},
    "RCB": {"bias_bat": 1.4, "bias_star": 1.3, "aggressive": 1.2, "desc": "Batting Heavy"},
    "KKR": {"bias_spin": 1.3, "bias_allrounder": 1.2, "mystery": 1.4, "desc": "Mystery Spin"},
    "RR": {"bias_young": 1.3, "bias_value": 1.4, "moneyball": 1.2, "desc": "Moneyball"},
    "SRH": {"bias_pace": 1.3, "bias_overseas": 1.2, "aggressive": 1.1, "desc": "Pace & Power"},
    "DC": {"bias_young": 1.3, "bias_indian": 1.2, "balanced": 1.0, "desc": "Young Talent"},
    "PBKS": {"bias_aggressive": 1.3, "bias_bat": 1.2, "unpredictable": 1.4, "desc": "High Spenders"},
    "LSG": {"bias_balanced": 1.1, "bias_allrounder": 1.2, "desc": "Balanced Squad"},
    "GT": {"bias_bowl": 1.3, "bias_finishers": 1.2, "clinical": 1.1, "desc": "Bowling Strength"}
}

import json
import os

# --- SIMULATION STATE ---
FRANCHISES = [
    "CSK", "MI", "RCB", "KKR", "GT", 
    "SRH", "LSG", "DC", "RR", "PBKS"
]

STATE_FILE = "simulation_state.json"

SIMULATION_STATE = {
    "user_team": "CSK",
    "user_budget": ipl.PURSE_CR,
    "current_player": None,
    "current_bid": 0.0,
    "current_bidder": "None",
    "auction_history": [],
    "sold_players": [],
    "available_players": [],
    "total_player_pool": 0,
    "players_processed": 0,
    "auction_season": "IPL 2026",
    "unsold_players_list": [], # Track unsold players for re-auction
    "current_status": "ongoing",
    "cpu_budgets": {}, 
    "team_squads": {} 
}

def save_state():
    """Persist simulation state to file to survive server restarts."""
    try:
        # Write to temp file first then rename to ensure atomic write
        temp_file = STATE_FILE + ".tmp"
        with open(temp_file, 'w') as f:
            json.dump(SIMULATION_STATE, f, default=str)
        os.replace(temp_file, STATE_FILE)
    except Exception as e:
        print(f"Error saving state: {e}")

def load_state():
    """Load simulation state from file if exists."""
    global SIMULATION_STATE
    if os.path.exists(STATE_FILE):
        try:
            with open(STATE_FILE, 'r') as f:
                loaded_state = json.load(f)
                # Merge loaded state carefully or replace
                # We need to ensure keys exist
                for key in SIMULATION_STATE:
                    if key in loaded_state:
                        SIMULATION_STATE[key] = loaded_state[key]
            print("State loaded successfully.")
        except Exception as e:
            print(f"Error loading state: {e}")

# Load state on startup
load_state()

@app.route("/simulation/setup")
def simulation_setup():
    return render_template("simulation_setup.html", ipl_teams=tlogos.IPL_TEAMS)

@app.route("/simulation/start", methods=["POST"])
def simulation_start():
    SIMULATION_STATE["user_team"] = request.form.get("team", "CSK")
    SIMULATION_STATE["user_budget"] = ipl.PURSE_CR
    SIMULATION_STATE["auction_history"] = [f"System: Welcome to the Mega Auction. You are managing {SIMULATION_STATE['user_team']}."]
    SIMULATION_STATE["sold_players"] = []
    SIMULATION_STATE["unsold_players_list"] = [] # Reset unsold list
    SIMULATION_STATE["players_processed"] = 0
    SIMULATION_STATE["current_status"] = "ongoing"
    
    # Initialize CPU Budgets & Squads
    SIMULATION_STATE["cpu_budgets"] = {team: ipl.PURSE_CR for team in FRANCHISES if team != SIMULATION_STATE["user_team"]}
    SIMULATION_STATE["team_squads"] = {team: ipl.empty_squad_entry() for team in FRANCHISES}
    
    # Load players for IPL 2026 live room (full active pool, not random subset)
    with engine.connect() as conn:
        try:
            # Preferred: explicit season flag if present in schema.
            # If not available, include full known player pool (no random limit) so
            # the live room can run a complete auction stack.
            players = []
            season_flag_exists = conn.execute(text("""
                SELECT 1
                FROM information_schema.columns
                WHERE table_schema = 'public'
                  AND table_name = 'web_player_stats'
                  AND column_name = 'is_ipl_2026'
            """)).fetchone() is not None

            if season_flag_exists:
                result = conn.execute(text("""
                    SELECT player_name
                    FROM web_player_stats
                    WHERE COALESCE(is_ipl_2026, false) = true
                    ORDER BY player_name
                """))
                players = [row[0] for row in result]

            # Fallback: if no season flag data is available, include all players.
            if not players:
                result = conn.execute(text("""
                    SELECT player_name
                    FROM web_player_stats
                    ORDER BY player_name
                """))
                players = [row[0] for row in result]

            if not players:
                print("Warning: No active 2026 pool found. Loading all available players.")
                result = conn.execute(text("SELECT player_name FROM web_player_stats ORDER BY player_name"))
                players = [row[0] for row in result]

            random.shuffle(players)
            SIMULATION_STATE["available_players"] = players
            SIMULATION_STATE["total_player_pool"] = len(players)
            print(f"Loaded {len(players)} players for auction.")
            
        except Exception as e:
            print(f"Error loading players: {e}")
            # Fallback to simple query if years_inactive column missing
            try:
                result = conn.execute(text("SELECT player_name FROM web_player_stats ORDER BY player_name"))
                players = [row[0] for row in result]
                random.shuffle(players)
                SIMULATION_STATE["available_players"] = players
                SIMULATION_STATE["total_player_pool"] = len(players)
            except Exception as inner_e:
                 print(f"Critical DB Error: {inner_e}")
                 SIMULATION_STATE["available_players"] = []
                 SIMULATION_STATE["total_player_pool"] = 0
                 
    save_state()
    return redirect(url_for("simulation_next_player"))

@app.route("/simulation/next")
def simulation_next_player():
    # 1. Check if players available
    if not SIMULATION_STATE["available_players"]:
        # 2. Check if there are unsold players to re-auction
        if SIMULATION_STATE["unsold_players_list"]:
            SIMULATION_STATE["available_players"] = SIMULATION_STATE["unsold_players_list"][:]
            SIMULATION_STATE["unsold_players_list"] = [] # Clear unsold list as they are now active again
            SIMULATION_STATE["auction_history"].append("System: Round Complete. Re-auctioning Unsold Players.")
            save_state()
            return simulation_next_player() # Recursively call to pop the first one
            
        # 3. If no players left at all -> Game Over
        save_state()
        return "Auction Over. All players sold or unsold."
        
    player_name = SIMULATION_STATE["available_players"].pop(0)
    SIMULATION_STATE["players_processed"] = int(SIMULATION_STATE.get("players_processed", 0)) + 1
    SIMULATION_STATE["current_status"] = "ongoing"
    
    # Get Player Data
    with engine.connect() as conn:
        query = text("SELECT * FROM web_player_stats WHERE player_name = :name")
        player_data = conn.execute(query, {"name": player_name}).fetchone()
        
    if not player_data:
        # Skip invalid player
        return simulation_next_player()

    base_price_raw = ipl.snap_base_price_inr(
        max(float(getattr(player_data, "base_price", None) or SIM_UNIFORM_BASE_PRICE_RAW), SIM_UNIFORM_BASE_PRICE_RAW)
    )
    view = build_player_predict_view(
        player_name,
        player_data,
        use_ollama=True,
        base_price_raw_override=base_price_raw,
    )
    profile = view["profile"]
    canonical = profile["stats"]
    bat_style = view["bat_style"]
    bowl_style = view["bowl_style"]
    est_age = view["estimated_age"]
    image_url = view["image_url"]
    image_fallbacks = list(view["image_fallbacks"])
    image_initials = view["image_initials"]
    report = view["report"]
    role_desc = view["display_role"]
    display_stats = view["display_stats"]
    predicted_price_cr = view["prediction_cr"]
    sim_pred_meta = view["prediction_meta"]
    years_inactive = view["data"]["years_inactive"]
    base_price_cr = ipl.base_price_cr_from_raw(base_price_raw)

    # AI Note (Short)
    ai_note = f"Solid option for {SIMULATION_STATE['user_team']}."
    if predicted_price_cr > 10: ai_note = "Star Player! Expect high competition."
    elif predicted_price_cr < 2: ai_note = "Budget Buy. Good for squad depth."

    # CPU Valuation Factor (Dynamic based on price tier)
    if base_price_cr < 0.5:
        # Low base price: High multiplier (5x - 10x)
        cpu_limit_factor = random.uniform(5.0, 10.0)
    elif base_price_cr < 2.0:
        # Medium base price: Moderate multiplier (2x - 5x)
        cpu_limit_factor = random.uniform(2.0, 5.0)
    else:
        # High base price: Conservative multiplier (1.2x - 2.0x)
        cpu_limit_factor = random.uniform(1.2, 2.0)
    
    # Randomly make some players "Hot Property"
    if random.random() > 0.85:
         cpu_limit_factor *= 1.5
         ai_note = "🔥 Hot Property! Expect a fierce bidding war."

    SIMULATION_STATE["current_player"] = {
        "name": player_name,
        "role": role_desc,
        "archetype": view["archetype"],
        "allrounder_subtype": view.get("allrounder_subtype"),
        "bat_style": bat_style,
        "bowl_style": bowl_style,
        "bat_score": view.get("bat_score"),
        "bowl_score": view.get("bowl_score"),
        "estimated_age": est_age,
        "image_url": image_url,
        "image_fallbacks": image_fallbacks,
        "image_initials": image_initials,
        "base_price": round(base_price_cr, 2),
        "predicted_price": round(predicted_price_cr, 2),
        "prediction_cr": round(predicted_price_cr, 2),
        "prediction_meta": sim_pred_meta,
        "previous_market_price": view["previous_market_cr"],
        "previous_market_cr": view["previous_market_cr"],
        "cpu_limit_factor": cpu_limit_factor,
        "ai_note": ai_note,
        "bio": getattr(player_data, "bio", ""),
        "teams": getattr(player_data, "teams", ""),
        "teams_played": view["teams_played"],
        "birth_place": getattr(player_data, "birth_place", ""),
        "is_overseas": ipl.is_overseas_player(
            {"birth_place": getattr(player_data, "birth_place", "")}
        ),
        "dob": getattr(player_data, "dob", ""),
        "display_stats": display_stats,
        "display_role": role_desc,
        "report": report,
        "ml_feature_cards": view["ml_feature_cards"],
        "stats_source": view["stats_source"],
        "data_sources": view["data_sources"],
        "value_index": view["value_index"],
        "seasons_est": view["seasons_est"],
        "status": view["status"],
        "stats": {
            **canonical,
            "consistency": float(player_data.consistency_metric or 0),
            "bowl_style_hint": bowl_style,
            "base_price": base_price_raw,
            "years_inactive": years_inactive,
            "previous_market_price_raw": float(getattr(player_data, "last_sold_price", 0) or 0),
            "archetype": view["archetype"],
            "allrounder_subtype": view.get("allrounder_subtype"),
        },
    }
    SIMULATION_STATE["current_player"]["ml_insights"] = build_ml_insights(
        SIMULATION_STATE["current_player"],
        SIMULATION_STATE["user_team"]
    )
    SIMULATION_STATE["current_bid"] = round(base_price_cr, 2)
    SIMULATION_STATE["current_bidder"] = "Auctioneer"
    o_tag = " (Overseas)" if SIMULATION_STATE["current_player"].get("is_overseas") else ""
    SIMULATION_STATE["auction_history"].append(
        f"Auctioneer: {player_name}{o_tag} — base ₹{round(base_price_cr, 2)} Cr. "
        f"Increments per IPL rules (+₹{ipl.bid_increment_cr(base_price_cr):.2f} Cr slab)."
    )
    
    save_state()
    # Auto-start bidding?
    # Let's give the user a moment to see the player, but if they pass immediately, CPUs might jump in.
    
    return redirect(url_for("simulation_arena"))

@app.route("/simulation/arena")
def simulation_arena():
    # Auto-recover if no player is selected but we are in arena
    if not SIMULATION_STATE.get("current_player"):
        if SIMULATION_STATE.get("available_players"):
             return redirect(url_for("simulation_next_player"))
        else:
             return redirect(url_for("simulation_setup"))
             
    cp = SIMULATION_STATE.get("current_player")
    if cp and cp.get("name"):
        if not cp.get("image_initials"):
            parts = cp["name"].split()
            cp["image_initials"] = (
                "".join(p[0] for p in parts[:2]).upper() if parts else "?"
            )
        view = build_player_predict_view(
            cp["name"],
            use_ollama=bool(cp.get("prediction_meta", {}).get("ollama_used")),
            base_price_raw_override=float(
                (cp.get("stats") or {}).get("base_price", SIM_UNIFORM_BASE_PRICE_RAW)
            ),
        )
        if view:
            cp.update(
                {
                    "image_url": view["image_url"],
                    "image_fallbacks": view["image_fallbacks"],
                    "image_initials": view["image_initials"],
                    "bat_style": view["bat_style"],
                    "bowl_style": view["bowl_style"],
                    "role": view["display_role"],
                    "display_role": view["display_role"],
                    "archetype": view["archetype"],
                    "allrounder_subtype": view.get("allrounder_subtype"),
                    "bat_score": view.get("bat_score"),
                    "bowl_score": view.get("bowl_score"),
                    "display_stats": view["display_stats"],
                    "report": view["report"],
                    "ml_feature_cards": view["ml_feature_cards"],
                    "stats_source": view["stats_source"],
                    "data_sources": view["data_sources"],
                    "value_index": view["value_index"],
                    "seasons_est": view["seasons_est"],
                    "teams_played": view["teams_played"],
                    "status": view["status"],
                    "predicted_price": round(view["prediction_cr"], 2),
                    "prediction_cr": round(view["prediction_cr"], 2),
                    "prediction_meta": view["prediction_meta"],
                    "previous_market_cr": view["previous_market_cr"],
                    "previous_market_price": view["previous_market_cr"],
                }
            )
        save_state()

    user_team = SIMULATION_STATE.get("user_team", "CSK")
    team_info = tlogos.TEAM_BY_CODE.get(user_team, {})
    return render_template(
        "simulation_arena.html",
        state=SIMULATION_STATE,
        user_team_logo=team_info.get("logo", ""),
        user_team_logo_fallback=team_info.get("fallback", ""),
    )

def _sim_auction_room() -> dict:
    """Unified purse/squad view for IPL rule checks in single-player mode."""
    user_team = SIMULATION_STATE["user_team"]
    budgets = dict(SIMULATION_STATE.get("cpu_budgets", {}))
    budgets[user_team] = float(SIMULATION_STATE.get("user_budget", 0) or 0)
    return {"budgets": budgets, "team_squads": SIMULATION_STATE.get("team_squads", {})}


def _sim_squad_key(winner: str) -> str:
    return SIMULATION_STATE["user_team"] if winner == "You" else winner


@app.route("/simulation/bid", methods=["POST"])
def simulation_bid():
    try:
        # Safety Check
        if not SIMULATION_STATE.get("current_player"):
            return jsonify({"status": "error", "message": "No active player. Refreshing...", "action": "reload"})

        # 0. Prevent bidding against yourself
        if SIMULATION_STATE["current_bidder"] == "You":
            return jsonify({
                "status": "error", 
                "message": "You are already the highest bidder!"
            })

        # 1. User Bid
        if SIMULATION_STATE["current_bidder"] == "Auctioneer":
            new_bid = ipl.next_bid_cr(SIMULATION_STATE["current_bid"], opening=True)
        else:
            new_bid = ipl.next_bid_cr(SIMULATION_STATE["current_bid"], opening=False)

        base = float((SIMULATION_STATE.get("current_player") or {}).get("base_price", 0) or 0)
        if not ipl.is_valid_bid_cr(base, new_bid):
            return jsonify({"status": "error", "message": "Invalid IPL bid increment."})

        user_team = SIMULATION_STATE["user_team"]
        ok, reason = ipl.can_team_bid(
            _sim_auction_room(), user_team, new_bid, SIMULATION_STATE.get("current_player")
        )
        if not ok:
            return jsonify({"status": "error", "message": reason})
        
        # 3. Apply User Bid
        SIMULATION_STATE["current_bid"] = new_bid
        SIMULATION_STATE["current_bidder"] = "You"
        user_msg = f"You: Bid ₹{new_bid} Cr."
        SIMULATION_STATE["auction_history"].append(user_msg)
        
        save_state()

        new_messages = [user_msg]
        
        # Calculate next logical bid for UI to display
        current_bid = SIMULATION_STATE["current_bid"]
        next_bid_amount = ipl.next_bid_cr(current_bid, opening=False)
        
        # 4. Return immediately so user sees they are leading.
        # The CPU will counter-bid either randomly on a delayed poll (not implemented yet)
        # OR when the user clicks 'CLAIM' (handled in /simulation/pass).
        return jsonify({
            "current_bid": SIMULATION_STATE["current_bid"],
            "current_bidder": SIMULATION_STATE["current_bidder"],
            "new_messages": new_messages,
            "next_bid_amount": next_bid_amount,
            "status": "ongoing"
        })
    except Exception as e:
        print(f"Error in simulation_bid: {e}")
        import traceback
        traceback.print_exc()
        return jsonify({"status": "error", "message": f"Server Error: {str(e)}"})

@app.route("/simulation/pass", methods=["POST"])
def simulation_pass():
    try:
        # Safety Check
        if not SIMULATION_STATE.get("current_player"):
            return jsonify({"status": "error", "message": "No active player. Refreshing...", "action": "reload"})

        # Helper for sale logic
        def finalize_sale(winner, price, status="Sold"):
            # If sold
            if status == "Sold":
                price = round(float(price), 2)
                squad_key = _sim_squad_key(winner)
                SIMULATION_STATE["auction_history"].append(
                    f"Auctioneer: SOLD! {SIMULATION_STATE['current_player']['name']} sold to {winner} for ₹{price} Cr."
                )
                
                # Deduct from CPU budget
                if winner in SIMULATION_STATE["cpu_budgets"]:
                    SIMULATION_STATE["cpu_budgets"][winner] -= price
                    SIMULATION_STATE["cpu_budgets"][winner] = round(SIMULATION_STATE["cpu_budgets"][winner], 2)
                    
                # Deduct from User budget if user won
                if winner == "You":
                    SIMULATION_STATE["user_budget"] -= price
                    SIMULATION_STATE["user_budget"] = round(SIMULATION_STATE["user_budget"], 2)
                
                # Update Squad Composition
                role = SIMULATION_STATE["current_player"].get("role", "Unknown")
                sq = SIMULATION_STATE["team_squads"].setdefault(squad_key, ipl.empty_squad_entry())
                sq["count"] = int(sq.get("count", 0)) + 1
                sq.setdefault("roles", []).append(role)
                if ipl.is_overseas_player(SIMULATION_STATE["current_player"]):
                    sq["overseas"] = int(sq.get("overseas", 0)) + 1
            else:
                # Unsold logic
                SIMULATION_STATE["auction_history"].append(f"Auctioneer: {SIMULATION_STATE['current_player']['name']} goes UNSOLD.")
                # Add to re-auction list
                SIMULATION_STATE["unsold_players_list"].append(SIMULATION_STATE['current_player']['name'])
            
            # Add to sold list (for export, even if unsold)
            current_player = SIMULATION_STATE["current_player"]
            stats = current_player.get("stats", {})
            
            sold_data = {
                "name": current_player["name"],
                "role": current_player.get("role", "Unknown"),
                "price": price if status == "Sold" else 0,
                "winner": winner if status == "Sold" else "Unsold",
                "predicted_price": current_player.get("predicted_price", 0),
                "base_price": current_player.get("base_price", 0),
                "age": current_player.get("estimated_age", 25),
                "matches": stats.get("matches", 0),
                "runs": stats.get("runs", 0),
                "wickets": stats.get("wickets", 0),
                "strike_rate": stats.get("strike_rate", 0),
                "economy": stats.get("economy", 0),
                "status": status
            }
            SIMULATION_STATE["sold_players"].append(sold_data)
                
            SIMULATION_STATE["current_status"] = "sold" if status == "Sold" else "unsold"
            save_state()
            return jsonify({"status": SIMULATION_STATE["current_status"]})

        # 1. Auctioneer case (Start)
        if SIMULATION_STATE["current_bidder"] == "Auctioneer":
            # Check if any CPU wants to bid
            cpu_bid = cpu_turn()
            if cpu_bid:
                next_bid_amount = ipl.next_bid_cr(SIMULATION_STATE["current_bid"], opening=False)
                return jsonify({
                    "status": "ongoing",
                    "new_messages": [SIMULATION_STATE["auction_history"][-1]],
                    "current_bid": SIMULATION_STATE["current_bid"],
                    "current_bidder": SIMULATION_STATE["current_bidder"],
                    "next_bid_amount": next_bid_amount,
                })
            else:
                # No opening interest — unsold (IPL hammer with no bids).
                return finalize_sale("Unsold", 0, status="unsold")

        # 2. User is Leading case (Finish)
        elif SIMULATION_STATE["current_bidder"] == "You":
            # User holds the bid and clicks Pass -> This implies "I'm done, anyone else?"
            # Check if any CPU wants to challenge at the last second
            cpu_bid = cpu_turn()
            if cpu_bid:
                next_bid_amount = ipl.next_bid_cr(SIMULATION_STATE["current_bid"], opening=False)
                return jsonify({
                    "status": "ongoing",
                    "new_messages": [SIMULATION_STATE["auction_history"][-1]],
                    "current_bid": SIMULATION_STATE["current_bid"],
                    "current_bidder": SIMULATION_STATE["current_bidder"],
                    "next_bid_amount": next_bid_amount,
                })
            else:
                # No CPU challenges -> User Wins!
                return finalize_sale("You", SIMULATION_STATE["current_bid"], status="Sold")
            
        # 3. CPU is Leading case (Pass)
        else:
            cpu_bid = cpu_turn()
            if cpu_bid:
                next_bid_amount = ipl.next_bid_cr(SIMULATION_STATE["current_bid"], opening=False)
                return jsonify({
                    "status": "ongoing",
                    "new_messages": [SIMULATION_STATE["auction_history"][-1]],
                    "current_bid": SIMULATION_STATE["current_bid"],
                    "current_bidder": SIMULATION_STATE["current_bidder"],
                    "next_bid_amount": next_bid_amount,
                })
            
            winner = SIMULATION_STATE["current_bidder"]
            price = SIMULATION_STATE["current_bid"]
            return finalize_sale(winner, price, status="Sold")
            
    except Exception as e:
        print(f"Error in simulation_pass: {e}")
        import traceback
        traceback.print_exc()
        return jsonify({"status": "error", "message": f"Server Error: {str(e)}"})

@app.route("/simulation/strategy")
def simulation_strategy():
    """Returns strategic advice for the user"""
    if not SIMULATION_STATE["current_player"]:
        return jsonify({"message": "No player selected."})
    
    player = SIMULATION_STATE["current_player"]
    budget = SIMULATION_STATE["user_budget"]
    
    advice = []
    
    # Budget Advice
    if budget < 5:
        advice.append("Low budget: conserve purse for mandatory slots.")
    elif budget > 50:
        advice.append("Strong purse: you can outbid on priority targets.")
        
    # Player Fit Advice
    pred_price = player["predicted_price"]
    current_bid = SIMULATION_STATE["current_bid"]
    
    if current_bid > pred_price * 1.5:
        advice.append("Overpriced: current bid is far above model value.")
    elif current_bid < pred_price * 0.8:
        advice.append("Value zone: current bid is below projected value.")
        
    # Role Advice (Simple Mock)
    role = player["role"]
    advice.append(f"Role fit: {role}. Check squad balance before escalation.")

    insights = build_ml_insights(player, SIMULATION_STATE["user_team"])
    advice.append(
        f"ML call: {insights['recommendation']} (win {insights['win_probability']}%, "
        f"target {insights['suggested_bid_low']}-{insights['suggested_bid_high']} Cr)."
    )

    return jsonify({"strategy": advice, "ml_insights": insights})


@app.route("/simulation/ml_insights")
def simulation_ml_insights():
    if not SIMULATION_STATE.get("current_player"):
        return jsonify({"status": "error", "message": "No player selected."}), 400
    insights = build_ml_insights(SIMULATION_STATE["current_player"], SIMULATION_STATE["user_team"])
    return jsonify({
        "status": "success",
        "current_bid": SIMULATION_STATE.get("current_bid", 0),
        "ml_insights": insights
    })

@app.route("/simulation/ask_ai")
def simulation_ask_ai():
    """ML insights with optional Ollama scout note when local LLM is running."""
    if not SIMULATION_STATE.get("current_player"):
        return jsonify({"message": "No player selected", "status": "error"})
    player = SIMULATION_STATE["current_player"]
    insights = build_ml_insights(player, SIMULATION_STATE["user_team"])
    fair = float(player.get("predicted_price", 0) or insights.get("suggested_bid_likely", 0))
    msg = (
        f"ML fair value: ₹{fair:.2f} Cr. "
        f"Suggested bid {insights['suggested_bid_low']}-{insights['suggested_bid_high']} Cr. "
        f"{insights.get('recommendation', '')}"
    )
    ollama_note = None
    if ob.backup_enabled() and ob.get_ollama_status().get("model_available"):
        stats = player.get("stats", {})
        note, err = ob.scout_note(
            player.get("name", "Player"),
            stats,
            player.get("role", ""),
            fair,
            (insights["suggested_bid_low"], insights["suggested_bid_high"]),
        )
        if note:
            ollama_note = note
            msg = f"{msg}\n\nScout (Ollama): {note}"
        elif err:
            msg = f"{msg}\n\n(Ollama backup unavailable: {err})"
    return jsonify({
        "message": msg,
        "status": "success",
        "ml_insights": insights,
        "ollama_note": ollama_note,
    })

def calculate_team_interest(team, player, current_bid):
    """
    Calculates a score (0-100) representing how much a team wants this player.
    """
    strategy = TEAM_STRATEGIES.get(team, {})
    squad = SIMULATION_STATE["team_squads"].get(team, {"count": 0, "roles": []})
    budget = SIMULATION_STATE["cpu_budgets"].get(team, 0)
    
    # Base Interest
    score = 50
    
    # 1. Budget Check (Critical)
    remaining_slots = 18 - squad["count"] # Target min 18 players
    if remaining_slots < 1: remaining_slots = 1
    
    avg_budget_per_slot = budget / remaining_slots
    
    if current_bid > budget:
        return 0 # Cannot afford
    
    if current_bid > (budget * 0.4): 
        score -= 40 # Too expensive relative to total pot
        
    if current_bid > (avg_budget_per_slot * 3):
        score -= 20 # Significantly above average slot price
        
    # 2. Role Needs and team-fit
    # Parse Role
    player_role_desc = player.get("role", "")
    
    # Check if we already have too many of this SPECIFIC type
    # e.g. "Spinner"
    is_spinner = "Spin" in player.get("bowl_style", "") or "Spinner" in player_role_desc
    is_pacer = "Fast" in player.get("bowl_style", "") or "Medium" in player.get("bowl_style", "") or "Pacer" in player_role_desc
    is_batter = "Batter" in player_role_desc or "Finisher" in player_role_desc or "Top-Order" in player_role_desc or "Middle-Order" in player_role_desc or "Anchor" in player_role_desc
    is_wk = "Keeper" in player_role_desc # Assuming we might add this later
    is_allrounder = "All-Rounder" in player_role_desc

    current_spinners = sum(1 for r in squad["roles"] if "Spin" in r or "Spinner" in r)
    current_pacers = sum(1 for r in squad["roles"] if "Pacer" in r or "Fast" in r)
    current_batters = sum(1 for r in squad["roles"] if "Batter" in r or "Finisher" in r or "Top-Order" in r or "Middle-Order" in r)
    
    # Penalize if role is saturated
    if is_spinner and current_spinners > 4: score -= 30
    if is_pacer and current_pacers > 5: score -= 30
    if is_batter and current_batters > 7: score -= 30
    
    # Bonus if role is needed
    if is_spinner and current_spinners < 2: score += 20
    if is_pacer and current_pacers < 3: score += 20
    if is_batter and current_batters < 4: score += 20

    # Team-fit intensity (how much this role solves this team's composition gap)
    fit_bonus = 0
    if is_spinner:
        fit_bonus += max(0, (3 - current_spinners)) * 8
    if is_pacer:
        fit_bonus += max(0, (4 - current_pacers)) * 8
    if is_batter:
        fit_bonus += max(0, (5 - current_batters)) * 6
    if is_allrounder:
        allrounders = sum(1 for r in squad["roles"] if "All-Rounder" in r)
        fit_bonus += max(0, (3 - allrounders)) * 10
    score += min(30, fit_bonus)

    # 3. Strategy Fit
    # Age
    age = player.get("estimated_age", 25)
    if "bias_age_old" in strategy and age > 30:
        score += 15
    if "bias_young" in strategy and age < 24:
        score += 15
        
    # Style Matches
    if "bias_spin" in strategy and is_spinner:
        score += 15
    if "bias_pace" in strategy and is_pacer:
        score += 15
    if "bias_bat" in strategy and is_batter:
        score += 15
    if "bias_allrounder" in strategy and is_allrounder:
        score += 20
    if "bias_finishers" in strategy and "Finisher" in player_role_desc:
        score += 20
    if "bias_indian" in strategy and "India" in player.get("birth_place", "India"): # Assuming mostly Indian
        score += 10
        
    # 4. Star Power / Aggression + skill and usage
    predicted_price = player.get("predicted_price", 1.0)
    stats = player.get("stats", {})
    performance_index = calculate_performance_index(stats)
    usage_score = calculate_usage_score(stats)
    score += (performance_index - 50) * 0.25
    score += (usage_score - 50) * 0.20
    
    # "Aggressive" teams like MI/RCB bid for expensive players
    if "aggressive" in strategy and predicted_price > 5.0:
        score += 15
        
    # "Moneyball" teams like RR look for value (low price, high stats)
    if "moneyball" in strategy and predicted_price < 3.0:
        score += 15
    
    # "Star" bias
    if "bias_star" in strategy and predicted_price > 8.0:
        score += 20

    # 4b. Previous market price anchoring:
    # if current bid is below historical sold benchmark, teams become more interested.
    prev_market_cr = float(player.get("previous_market_price", 0) or 0)
    if prev_market_cr > 0:
        if current_bid < prev_market_cr * 0.85:
            score += 14
        elif current_bid > prev_market_cr * 1.20:
            score -= 12

    # 5. Price Sensitivity vs Prediction
    # If current bid is way below predicted price, everyone should be interested (Value!)
    if current_bid < (predicted_price * 0.5):
        score += 25
    elif current_bid > (predicted_price * 1.1):
        # If overpriced, start reducing interest sharply
        penalty_factor = (current_bid - predicted_price) / predicted_price # e.g. (12-10)/10 = 0.2
        penalty = 30 + (penalty_factor * 100) # 30 + 20 = 50 penalty
        
        # Aggressive teams tolerate more overpay
        if "aggressive" in strategy:
            penalty *= 0.5 
        elif "unpredictable" in strategy:
             penalty *= 0.7
             
        score -= penalty

    # Random Fluctuation (Reduced for realism)
    score += random.randint(-5, 5) # Increased slightly for more varied bidding
    
    # Unpredictable teams (PBKS) vary less wildly
    if "unpredictable" in strategy:
        score += random.randint(-15, 20) # Wildcard factor
    
    return max(0, min(100, score))

def cpu_turn():
    # Logic: CPU bids if Interest Score is High enough
    player = SIMULATION_STATE["current_player"]
    current_bid = SIMULATION_STATE["current_bid"]
    
    if SIMULATION_STATE["current_bidder"] == "Auctioneer":
        next_bid = ipl.next_bid_cr(current_bid, opening=True)
    else:
        next_bid = ipl.next_bid_cr(current_bid, opening=False)
    
    # Identify interested CPUs
    interested_cpus = []
    
    sim_room = _sim_auction_room()
    for team in SIMULATION_STATE["cpu_budgets"]:
        if team == SIMULATION_STATE["current_bidder"]:
            continue

        ok, _ = ipl.can_team_bid(sim_room, team, next_bid, player)
        if not ok:
            continue
            
        interest = calculate_team_interest(team, player, next_bid)
        
        # Determine team's max limit based on predicted price and their strategy
        predicted = player.get("predicted_price", 1.0)
        strategy = TEAM_STRATEGIES.get(team, {})
        
        # Different teams have different pain thresholds
        max_multiplier = 1.15 # Default will go up to 115% of predicted price
        if "aggressive" in strategy: max_multiplier = 1.5
        if "conservative" in strategy: max_multiplier = 1.0
        if "moneyball" in strategy: max_multiplier = 0.9 # Drop out early if it gets pricey
        if "unpredictable" in strategy: max_multiplier = random.uniform(0.85, 1.45)

        # High performers attract stronger wars even beyond baseline predicted value.
        stats = player.get("stats", {})
        perf_idx = calculate_performance_index(stats)
        usage_idx = calculate_usage_score(stats)
        if perf_idx >= 80 and usage_idx >= 60:
            max_multiplier += 0.15
        elif perf_idx >= 70 and usage_idx >= 50:
            max_multiplier += 0.08
        
        # Absolute hard limit
        # Hard anti-spike cap: CPU should not go far above modeled + market anchor.
        market_anchor = float(player.get("previous_market_price", 0) or 0)
        anchor_cap = market_anchor * 1.35 if market_anchor > 0 else (predicted * 1.45)
        team_max_bid = min(
            ipl.max_affordable_bid_cr(sim_room, team),
            predicted * max_multiplier,
            anchor_cap,
        )
        
        if next_bid > team_max_bid:
             continue # Passed their internal valuation limit

        # Dynamic Threshold: Starts low, gets higher as price goes up
        # This simulates teams dropping out as price increases
        base_threshold = 40
        price_ratio = next_bid / predicted if predicted > 0 else 1
        
        # If bid is at 50% of predicted, threshold is 40.
        # If bid is at 100% of predicted, threshold is 70.
        dynamic_threshold = base_threshold + (price_ratio * 30)
        # Lower the hurdle a bit for elite/high-usage players so more teams stay in.
        if perf_idx >= 80:
            dynamic_threshold -= 6
        elif perf_idx >= 70:
            dynamic_threshold -= 3
        dynamic_threshold = max(30, dynamic_threshold)
            
        if interest > dynamic_threshold:
            interested_cpus.append((team, interest))
            
    if not interested_cpus:
        return False
        
    # Realism: Sometimes teams hesitate or try to 'snipe'
    # We introduce a slight randomness to who actually places the bid if multiple are interested
    # Sort by interest desc
    interested_cpus.sort(key=lambda x: x[1], reverse=True)
    
    # Top 3 teams might fight
    candidates = interested_cpus[:3]
    
    # Weight the choice by their interest score to add non-deterministic realism
    # A team with 90 interest has a much higher chance to snap-bid than a team with 60
    weights = [c[1] for c in candidates]
    opponent = random.choices([c[0] for c in candidates], weights=weights, k=1)[0]
    
    # Simulate human reaction time (delay)
    # High interest = fast bid. Low interest = slow bid (hesitation)
    # REMOVED TIME.SLEEP to prevent blocking the UI thread and feeling "stuck"
    # We handle the "delay" feeling conceptually or let the frontend do it if needed
          
    SIMULATION_STATE["current_bid"] = next_bid
    SIMULATION_STATE["current_bidder"] = opponent
    SIMULATION_STATE["auction_history"].append(f"{opponent}: Bid ₹{next_bid} Cr.")
    save_state()
    return True

def calculate_enhanced_prediction(model, data, est_age):
    """
    Calculates a more robust price prediction using ML model + heuristic factors.
    Used for both Simulation and Prediction Page to ensure consistency.
    """
    # Match trained pipeline feature order from auction_price_model.pkl
    row = {
        "matches_played": data["matches"],
        "total_runs": data["runs"],
        "total_wickets": data["wickets"],
        "career_strike_rate": data["strike_rate"],
        "career_economy": data["economy"],
        "recent_runs": data["recent_runs"],
        "recent_wickets": data["recent_wickets"],
        "estimated_age": est_age,
        "years_inactive": data.get("years_inactive", 0),
        "consistency_metric": data.get("consistency", 0),
        "base_price": data["base_price"],
    }
    features = pd.DataFrame([row], columns=ml_model.FEATURE_COLUMNS)
    
    # Base ML Prediction
    try:
        if model is not None:
            predicted_price_raw = model.predict(features)[0]
        else:
            predicted_price_raw = data['base_price'] * 1.5
    except Exception as e:
        print(f"Prediction Error: {e}")
        predicted_price_raw = data['base_price'] * 1.5
    
    # --- HEURISTIC ENHANCEMENTS (Factor in things ML might miss) ---
    
    # 1. Age Factor (Younger players get a premium, older get a discount)
    if est_age < 24:
        predicted_price_raw *= 1.10 # +10% for youth potential
    elif est_age > 35:
        predicted_price_raw *= 0.85 # -15% for age risk

    archetype = data.get("archetype") or classify_player_archetype(
        data, data.get("bowl_style_hint", "N/A")
    )
    ar_subtype = data.get("allrounder_subtype")

    # 2. Recent form bonus by archetype.
    avg_runs_per_season = (data['runs'] / data['matches']) * 14 if data['matches'] > 0 else 0
    avg_wkts_per_season = (data['wickets'] / data['matches']) * 14 if data['matches'] > 0 else 0
    if archetype == "bowler":
        if data['recent_wickets'] > avg_wkts_per_season * 1.35:
            predicted_price_raw *= 1.16
    elif archetype == "batter":
        if data['recent_runs'] > avg_runs_per_season * 1.5:
            predicted_price_raw *= 1.15
    else:
        if data['recent_runs'] > avg_runs_per_season * 1.35 or data['recent_wickets'] > avg_wkts_per_season * 1.30:
            predicted_price_raw *= 1.12
        
    # 3. Role scarcity premium by archetype.
    if archetype == "allrounder":
        if ar_subtype == "balanced_ar":
            predicted_price_raw *= 1.22
        elif ar_subtype == "batting_ar":
            predicted_price_raw *= 1.16
        elif ar_subtype == "bowling_ar":
            predicted_price_raw *= 1.18
        else:
            predicted_price_raw *= 1.20
    elif archetype == "bowler":
        predicted_price_raw *= 1.10
        
    # 4. Strike-rate premium for batting archetypes only.
    if archetype in ("batter", "allrounder") and data['strike_rate'] > 150:
        predicted_price_raw *= 1.15
        
    # 5. Economy sensitivity for bowling archetypes.
    if archetype in ("bowler", "allrounder") and data['economy'] > 10.0 and data['wickets'] > 0:
        predicted_price_raw *= 0.90 # -10% for being expensive

    # 6. Performance-index adjustment for simulation realism.
    performance_index = calculate_performance_index(data)
    if performance_index >= 75:
        predicted_price_raw *= 1.10
    elif performance_index >= 60:
        predicted_price_raw *= 1.05
    elif performance_index < 40:
        predicted_price_raw *= 0.90

    # 7. Usage adjustment (active/recently used players command premium).
    usage_score = calculate_usage_score(data)
    if usage_score >= 70:
        predicted_price_raw *= 1.08
    elif usage_score < 35:
        predicted_price_raw *= 0.88

    # 8. Anchor to previous market price when available.
    prev_sold_raw = float(data.get("previous_market_price_raw", 0) or 0)
    if prev_sold_raw > 0:
        # Use stronger anchor for active players, weaker for inactive players.
        anchor_weight = 0.28 if data.get("years_inactive", 0) <= 1 else 0.15
        predicted_price_raw = (predicted_price_raw * (1 - anchor_weight)) + (prev_sold_raw * anchor_weight)

    # 9. Elite performer floor: strong players should not be heavily undervalued.
    # This enforces a realistic premium band for high performance + usage profiles.
    if performance_index >= 75 and usage_score >= 60:
        floor_factor = 1.9 if performance_index >= 85 else 1.6
        predicted_price_raw = max(predicted_price_raw, data['base_price'] * floor_factor)
    elif performance_index >= 65 and usage_score >= 50:
        predicted_price_raw = max(predicted_price_raw, data['base_price'] * 1.35)

    # 10. Anti-inflation guardrail before conversion.
    # Keep realistic bounds even if stacked multipliers all trigger.
    max_raw_by_base = data['base_price'] * 6.0
    prev_sold_raw = float(data.get("previous_market_price_raw", 0) or 0)
    if prev_sold_raw > 0:
        max_raw_by_prev = prev_sold_raw * 1.4
        predicted_price_raw = min(predicted_price_raw, max(max_raw_by_base, max_raw_by_prev))
    else:
        predicted_price_raw = min(predicted_price_raw, max_raw_by_base)

    # CONVERT TO CRORES
    base_price_cr = data['base_price'] / 10000000.0
    predicted_price_cr = float(predicted_price_raw) / 10000000.0
    
    # Ensure minimums (Prediction shouldn't be below Base Price)
    if predicted_price_cr < base_price_cr:
        predicted_price_cr = base_price_cr * random.uniform(1.1, 1.3)
        
    return round(predicted_price_cr, 2)


def calculate_performance_index(data):
    """
    Weighted performance score (0-100) emphasizing recent IPL-like impact.
    """
    matches = max(1, float(data.get("matches", 0) or 0))
    runs = float(data.get("runs", 0) or 0)
    wickets = float(data.get("wickets", 0) or 0)
    strike_rate = float(data.get("strike_rate", 0) or 0)
    economy = float(data.get("economy", 0) or 0)
    recent_runs = float(data.get("recent_runs", 0) or 0)
    recent_wickets = float(data.get("recent_wickets", 0) or 0)
    consistency = float(data.get("consistency", 0) or 0)

    batting = min(100.0, (runs / matches) * 2.1 + (strike_rate * 0.22))
    bowling = min(100.0, (wickets / matches) * 48.0 + max(0.0, (10.5 - economy) * 11.0))
    recent_form = min(100.0, (recent_runs / 8.0) + (recent_wickets * 9.0))
    stability = float(pv.thesis_value_index(consistency))
    archetype = data.get("archetype") or classify_player_archetype(
        data, data.get("bowl_style_hint", "N/A")
    )

    # Role-specific scoring:
    # bowlers: runs are negligible; value driven by wickets + economy + bowling form.
    if archetype == "bowler":
        composite = (bowling * 0.62) + (min(100.0, recent_wickets * 12.5) * 0.28) + (stability * 0.10)
    elif archetype == "batter":
        composite = (batting * 0.58) + (min(100.0, recent_runs / 6.5) * 0.30) + (stability * 0.12)
    else:
        composite = (batting * 0.32) + (bowling * 0.32) + (recent_form * 0.24) + (stability * 0.12)
    return round(max(0.0, min(100.0, composite)), 1)


def classify_player_archetype(data, bowl_style_hint="N/A"):
    """Delegates to triple-pass profile audit (single source of truth)."""
    if data.get("archetype") in ("batter", "bowler", "allrounder"):
        return data["archetype"]
    profile = pv.tri_pass_player_profile(
        data,
        data.get("bat_style_short", "RHB"),
        bowl_style_hint,
    )
    return profile["archetype"]


def calculate_usage_score(data):
    """How actively and recently the player is being used (0-100)."""
    matches = float(data.get("matches", 0) or 0)
    recent_runs = float(data.get("recent_runs", 0) or 0)
    recent_wickets = float(data.get("recent_wickets", 0) or 0)
    years_inactive = float(data.get("years_inactive", 0) or 0)
    active_signal = min(100.0, (matches * 0.35) + (recent_runs / 6.0) + (recent_wickets * 8.0))
    inactivity_penalty = min(60.0, years_inactive * 15.0)
    return round(max(0.0, min(100.0, active_signal - inactivity_penalty)), 1)


def build_ml_insights(player_payload, user_team):
    """
    Build buyer-facing ML-style insights for the live auction room.
    These are lightweight, deterministic signals derived from current stats and auction context.
    """
    predicted_price = float(player_payload.get("predicted_price", 0.0) or 0.0)
    base_price = float(player_payload.get("base_price", 0.0) or 0.0)
    stats = player_payload.get("stats", {})

    runs = float(stats.get("runs", 0) or 0)
    wickets = float(stats.get("wickets", 0) or 0)
    strike_rate = float(stats.get("strike_rate", 0) or 0)
    economy = float(stats.get("economy", 0) or 0)
    recent_runs = float(stats.get("recent_runs", 0) or 0)
    recent_wickets = float(stats.get("recent_wickets", 0) or 0)
    consistency = float(stats.get("consistency", 0) or 0)
    performance_index = calculate_performance_index(stats)
    usage_score = calculate_usage_score(stats)
    previous_market_price_cr = float(player_payload.get("previous_market_price", 0) or 0)

    # Purse pressure is computed for the buyer/team owner.
    purse_left = float(SIMULATION_STATE.get("user_budget", 0) or 0)
    slots_filled = SIMULATION_STATE.get("team_squads", {}).get(user_team, {}).get("count", 0)
    slots_left = max(1, 18 - slots_filled)
    avg_budget_per_slot = purse_left / slots_left if slots_left else purse_left
    purse_pressure_score = max(0.0, min(100.0, (1 - (avg_budget_per_slot / 5.5)) * 100))

    # Role scarcity approximates IPL auction pressure for specialized roles.
    role_text = (player_payload.get("role", "") or "").lower()
    scarcity = 45.0
    if "all-rounder" in role_text:
        scarcity = 82.0
    elif "pacer" in role_text or "fast" in role_text:
        scarcity = 72.0
    elif "spinner" in role_text or "spin" in role_text:
        scarcity = 64.0
    elif "keeper" in role_text or "wicket" in role_text:
        scarcity = 69.0

    # Roster fit score rewards shortages by role in current user squad.
    user_roles = SIMULATION_STATE.get("team_squads", {}).get(user_team, {}).get("roles", [])
    role_count = sum(1 for r in user_roles if role_text and role_text.split(" ")[0].lower() in r.lower())
    roster_fit = 78.0 if role_count <= 1 else 52.0

    # Win probability combines value gap, role scarcity, form, and purse comfort.
    form_signal = min(100.0, (recent_runs / 15.0) + (recent_wickets * 6.0))
    skill_signal = min(100.0, (runs / 120.0) + (wickets * 1.2) + (strike_rate / 2.2) - (economy * 2.5))
    value_gap = max(-50.0, min(50.0, (predicted_price - base_price) * 10))
    raw_win = 42 + (scarcity * 0.15) + (form_signal * 0.14) + (skill_signal * 0.12) + (performance_index * 0.08) + value_gap - (purse_pressure_score * 0.18)
    win_probability = max(5.0, min(95.0, raw_win))

    # Bid recommendation with uncertainty band.
    lower_bid = max(base_price, round(predicted_price * 0.88, 2))
    likely_bid = max(base_price, round(predicted_price, 2))
    upper_bid = max(likely_bid, round(predicted_price * 1.18, 2))

    replacement_cost = round(max(base_price, predicted_price * random.uniform(0.82, 0.98)), 2)
    overpay_threshold = round(upper_bid * 1.08, 2)

    # Human-readable guidance for the auction room UI.
    recommendation = "Bid"
    if likely_bid > purse_left * 0.22 or purse_pressure_score > 75:
        recommendation = "Cautious"
    if roster_fit < 55 and scarcity < 60:
        recommendation = "Wait"

    reason_codes = []
    if scarcity >= 70:
        reason_codes.append("Role scarcity is high in current pool.")
    if form_signal >= 60:
        reason_codes.append("Recent form signal is strong.")
    if pv.thesis_value_index(consistency) < 35:
        reason_codes.append("Thesis value index is low — volatile IPL returns.")
    elif pv.thesis_value_index(consistency) >= 70:
        reason_codes.append("Strong thesis value index — stable career output.")
    if purse_pressure_score >= 70:
        reason_codes.append("Purse pressure suggests conservative bidding.")
    if not reason_codes:
        reason_codes.append("Balanced profile with moderate auction demand.")

    return {
        "win_probability": round(win_probability, 1),
        "suggested_bid_low": lower_bid,
        "suggested_bid_likely": likely_bid,
        "suggested_bid_high": upper_bid,
        "overpay_threshold": overpay_threshold,
        "role_scarcity_index": round(scarcity, 1),
        "purse_pressure_score": round(purse_pressure_score, 1),
        "roster_fit_score": round(roster_fit, 1),
        "replacement_cost_forecast": replacement_cost,
        "performance_index": performance_index,
        "usage_score": usage_score,
        "previous_market_price": previous_market_price_cr,
        "recommendation": recommendation,
        "reason_codes": reason_codes[:3]
    }

@app.route("/simulation/export")
def simulation_export():
    """Export auction simulation sold players to CSV for Power BI."""
    import csv
    import io
    from flask import make_response

    if not SIMULATION_STATE["sold_players"]:
        return "No data to export yet."

    # Define CSV Headers
    headers = [
        "Player Name", "Role", "Winning Team", "Sold Price (Cr)", 
        "Predicted Price (Cr)", "Base Price (Cr)", "Status",
        "Matches Played", "Total Runs", "Total Wickets", 
        "Strike Rate", "Economy", "Age"
    ]

    # Create CSV in memory
    si = io.StringIO()
    cw = csv.writer(si)
    cw.writerow(headers)

    for player in SIMULATION_STATE["sold_players"]:
        cw.writerow([
            player.get("name"),
            player.get("role"),
            player.get("winner"),
            player.get("price"),
            player.get("predicted_price"),
            player.get("base_price"),
            player.get("status", "Sold"),
            player.get("matches", 0),
            player.get("runs", 0),
            player.get("wickets", 0),
            player.get("strike_rate", 0),
            player.get("economy", 0),
            player.get("age", 25)
        ])

    output = make_response(si.getvalue())
    output.headers["Content-Disposition"] = "attachment; filename=auction_analysis_powerbi.csv"
    output.headers["Content-type"] = "text/csv"
    return output


@app.route("/export/powerbi-players")
def export_powerbi_players():
    """
    Pre-auction export: all 150 players with verified ML predictions + roles.
    Does not require running the auction simulation.
    """
    from flask import make_response
    from scripts.export_predictions_for_powerbi import build_export_rows, csv_text

    if model is None:
        return (
            "ML model not loaded. Start the app and ensure auction_price_model.pkl trains.",
            503,
        )
    try:
        from scripts.export_predictions_for_powerbi import build_export_rows, csv_text, sync_to_database

        rows = build_export_rows(strict=True)
        sync_to_database(rows)
    except RuntimeError as exc:
        return (str(exc), 500)

    resp = make_response(csv_text(rows))
    resp.headers["Content-Disposition"] = (
        "attachment; filename=powerbi_player_predictions.csv"
    )
    resp.headers["Content-type"] = "text/csv; charset=utf-8"
    return resp

import multiplayer_auction as mp

mp.register(
    app,
    {
        "engine": engine,
        "build_player_predict_view": build_player_predict_view,
        "build_ml_insights": build_ml_insights,
        "franchises": FRANCHISES,
        "sim_base_price": SIM_UNIFORM_BASE_PRICE_RAW,
        "team_strategies": TEAM_STRATEGIES,
        "calc_performance_index": calculate_performance_index,
        "calc_usage_score": calculate_usage_score,
    },
)

if __name__ == "__main__":
    load_local_env()
    print(f"Thesis ML auction app — model: {MODEL_STATUS}")
    ost = ob.get_ollama_status()
    backup = "on" if ob.backup_enabled() else "off"
    print(f"Ollama backup {backup}: {ost.get('message', 'unknown')}")
    print("Multiplayer: friends join at http://<your-LAN-IP>:5004/multi/")
    app.run(debug=True, host="0.0.0.0", port=5004)
