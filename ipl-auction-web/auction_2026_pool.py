"""
IPL 2026 mega-auction player pool (additional development layer).

- Cleans D:\\IPL_2026_Auction_Cleaned.xlsx
- Stores rows in PostgreSQL auction_2026_players
- Stats for ML + UI come from Cricsheet (same pipeline as thesis pool)
- Auction facts (team, sold price, base) come from the 2026 sheet
"""
from __future__ import annotations

import re
from pathlib import Path
from types import SimpleNamespace
from typing import Any, Dict, List, Optional

import pandas as pd
from sqlalchemy import text

import cricsheet_stats as cs
import player_role_registry as prr

DEFAULT_EXCEL = Path(r"D:\IPL_2026_Auction_Cleaned.xlsx")
DEFAULT_CLEAN_CSV = Path(r"D:\ipl thesis\ipl_2026_auction_clean.csv")
DB_TABLE = "auction_2026_players"

# Excel name -> Cricsheet / thesis DB spelling
NAME_ALIASES: Dict[str, str] = {
    "Quinton De Kock": "Quinton de Kock",
    "Rachin Ravindra": "Rachin Ravindra",
    "Jonny Bairstow": "Jonny Bairstow",
    "Liam Livingstone": "Liam Livingstone",
    "Wanindu Hasaranga": "Wanindu Hasaranga",
    "Fazalhaq Farooqi": "Fazalhaq Farooqi",
    "Rahmanullah Gurbaz": "Rahmanullah Gurbaz",
    "Gerald Coetzee": "Gerald Coetzee",
    "Jake Fraser-McGurk": "Jake Fraser-McGurk",
    "Devon Conway": "Devon Conway",
    "Cameron Green": "Cameron Green",
    "David Miller": "David Miller",
    "Deepak Hooda": "Deepak Hooda",
    "Venkatesh Iyer": "Venkatesh Iyer",
    "Shahrukh Khan": "Shahrukh Khan",
    "M Shahrukh Khan": "Shahrukh Khan",
}

ROLE_TO_AUCTION_TYPE = {
    "BATTER": "BAT",
    "BOWL": "BOWL",
    "BOWLER": "BOWL",
    "ALL-ROUNDER": "AR",
    "ALLROUNDER": "AR",
    "WICKETKEEPER": "BAT",
    "WICKET-KEEPER": "BAT",
    "WK": "BAT",
}

AUCTION_ROLE_LABELS = {
    "BATTER": "Batter",
    "BOWLER": "Bowler",
    "BOWL": "Bowler",
    "ALL-ROUNDER": "All-rounder",
    "ALLROUNDER": "All-rounder",
    "WICKETKEEPER": "Wicketkeeper-batter",
    "WICKET-KEEPER": "Wicketkeeper-batter",
    "WK": "Wicketkeeper-batter",
}


def normalize_auction_bat_hand(raw: str) -> str:
    u = _clean_str(raw).upper()
    if "LEFT" in u or u == "LHB":
        return "LHB"
    if "RIGHT" in u or u == "RHB":
        return "RHB"
    return "RHB"


def normalize_auction_bowl_short(raw: str, auction_role: str = "") -> str:
    s = _clean_str(raw)
    if not s:
        role = _clean_str(auction_role).upper()
        if role in ("BOWLER", "BOWL"):
            return "N/A"
        return "N/A"
    u = s.upper()
    if any(x in u for x in ("FAST", "MEDIUM", "SEAM", "PACE")):
        return "Pacer"
    if any(
        x in u
        for x in ("SPIN", "ORTHODOX", "OFF", "LEG", "WRIST", "GOOGLY", "CHINAMAN", "SLOW")
    ):
        return "Spinner"
    return "Part-time"


def bowl_style_display(raw: str) -> str:
    s = _clean_str(raw)
    if not s:
        return ""
    return re.sub(r"\s+", " ", s).title()


def has_cricsheet_ipl_data(career: Dict[str, Any]) -> bool:
    return int(career.get("matches_played") or 0) > 0


def resolve_player_styles_2026(
    player_name: str,
    auction_row: Dict[str, Any],
    career: Dict[str, Any],
) -> tuple[str, str, str]:
    """Return (bat_short, bowl_short, bowl_display) for 2026 pool UI."""
    import player_profiles as pprof

    stats_name = resolve_stats_name(player_name)
    bat_sheet = normalize_auction_bat_hand(auction_row.get("bat_hand"))
    bowl_raw = _clean_str(auction_row.get("bowl_style"))
    bowl_display = bowl_style_display(bowl_raw)
    bowl_sheet = normalize_auction_bowl_short(bowl_raw, auction_row.get("auction_role"))

    wickets = int(career.get("total_wickets") or 0)
    matches = int(career.get("matches_played") or 0)
    economy = float(career.get("career_economy") or 0)
    balls_bowled = 0
    if wickets >= 8 and economy > 0:
        balls_bowled = max(120, wickets * 21)

    bat = bat_sheet
    bowl = bowl_sheet if bowl_raw else "N/A"

    if matches > 0:
        balls_csv, econ_csv = pprof.lookup_bowling_csv_stats(stats_name)
        if balls_csv > 0:
            balls_bowled = balls_csv
        if econ_csv > 0:
            economy = econ_csv
        _, _, _bat_cr, bowl_cr = pprof.resolve_player_styles(
            stats_name,
            "",
            "",
            balls_bowled=balls_bowled,
            economy=economy,
            wickets=wickets,
        )
        if bowl_raw:
            bowl = bowl_sheet
        elif bowl_cr and bowl_cr != "N/A":
            bowl = bowl_cr
        else:
            bowl = "N/A"

    return bat, bowl, bowl_display


def resolve_display_role_from_sheet(
    auction_row: Dict[str, Any],
    bat_style: str,
    bowl_display: str,
) -> str:
    role_key = _clean_str(auction_row.get("auction_role")).upper()
    base = AUCTION_ROLE_LABELS.get(role_key, "Player")
    hand = bat_style or "RHB"
    if bowl_display:
        short = normalize_auction_bowl_short(bowl_display, role_key)
        if short == "Spinner":
            return f"{base} ({hand}) — {bowl_display}"
        if short == "Pacer":
            return f"{base} ({hand}) — {bowl_display}"
    return f"{base} ({hand})"


def teams_for_2026_player(
    player_name: str,
    career: Dict[str, Any],
    auction_row: Dict[str, Any],
) -> List[str]:
    import player_profiles as pprof

    stats_name = resolve_stats_name(player_name)
    if has_cricsheet_ipl_data(career):
        abbrev_map = cs.build_db_abbrev_map([stats_name], cs.ball_csv_path())
        abbrev = abbrev_map.get(stats_name)
        variants = cs.name_variants(stats_name, abbrev)
        ctx = pprof.compute_ipl_from_ball_csv(variants)
        teams = pprof.merge_ipl_teams(stats_name, ctx.get("teams", []))
        if teams:
            return teams
    team = _clean_str(auction_row.get("team_code"))
    return [team] if team else []


def _ball_csv_player_names() -> frozenset:
    """All batter/bowler identifiers ever appearing in the ball-by-ball file."""
    ball = cs.ball_csv_path()
    if not ball.is_file():
        return frozenset()
    names: set = set()
    for chunk in pd.read_csv(ball, usecols=["batter", "bowler"], chunksize=200_000, low_memory=False):
        names.update(chunk["batter"].dropna().astype(str).str.strip())
        names.update(chunk["bowler"].dropna().astype(str).str.strip())
    return frozenset(n for n in names if n)


def attach_cricsheet_flags(df: pd.DataFrame) -> pd.DataFrame:
    """Mark whether each player has IPL ball-by-ball stats (for UI tags)."""
    df = df.copy()
    if df.empty:
        df["has_cricsheet_stats"] = []
        return df

    ball_names = _ball_csv_player_names()
    names = df["player_name"].tolist()
    stats_names = [resolve_stats_name(n) for n in names]
    abbrev_map = cs.build_db_abbrev_map(stats_names, cs.ball_csv_path())
    flags: List[bool] = []
    for name, stats_name in zip(names, stats_names):
        abbrev = abbrev_map.get(stats_name) or abbrev_map.get(name)
        variants = cs.name_variants(stats_name, abbrev)
        flags.append(any(v in ball_names for v in variants))
    df["has_cricsheet_stats"] = flags
    return df


def build_player_summary_html(
    auction_row: Dict[str, Any],
    display_role: str,
    has_stats: bool,
    stats: Optional[Dict[str, Any]] = None,
) -> str:
    """Short analyst blurb for 2026 mega-auction player pages."""
    set_code = _clean_str(auction_row.get("set_code"))
    country = _clean_str(auction_row.get("country"))
    cap = _clean_str(auction_row.get("cap_status"))
    base_lakh = _parse_float(auction_row.get("base_lakh"))
    base_cr = round((base_lakh or 0) / 100.0, 2) if base_lakh else 0.0
    parts = [
        f"<strong>{display_role}</strong>",
        f"listed in IPL 2026 mega-auction set <strong>{set_code}</strong>",
    ]
    if country:
        parts.append(f"from <strong>{country}</strong>")
    if cap:
        parts.append(f"({cap.lower()} player)")
    if base_cr:
        parts.append(f"base price <strong>₹{base_cr:.2f} Cr</strong>")
    intro = " — ".join(parts[:2]) + (". " + ", ".join(parts[2:]) + "." if len(parts) > 2 else ".")

    if has_stats and stats:
        m = int(stats.get("matches") or 0)
        runs = int(stats.get("runs") or 0)
        wkts = int(stats.get("wickets") or 0)
        intro += (
            f" Cricsheet IPL career: <strong>{m}</strong> matches"
            f", <strong>{runs}</strong> runs, <strong>{wkts}</strong> wickets"
            " — used for ML fair-value prediction."
        )
    else:
        intro += " No verified IPL ball-by-ball record in Cricsheet — ML prediction is not shown."
    return intro


def get_players_index(engine) -> List[Dict[str, Any]]:
    """Lightweight list for home-page search (set + ML data availability)."""
    rows = load_all_from_db(engine)
    out: List[Dict[str, Any]] = []
    for row in rows:
        has_stats = bool(row.get("has_cricsheet_stats"))
        out.append(
            {
                "name": row["player_name"],
                "set_code": row.get("set_code") or "",
                "auction_role": row.get("auction_role") or "",
                "bat_hand": normalize_auction_bat_hand(row.get("bat_hand")),
                "has_ipl_stats": has_stats,
                "ml_label": "ML ready" if has_stats else "No data",
            }
        )
    return out


def _clean_str(val) -> str:
    if val is None or (isinstance(val, float) and pd.isna(val)):
        return ""
    return str(val).strip()


def _parse_float(val) -> Optional[float]:
    if val is None or (isinstance(val, float) and pd.isna(val)):
        return None
    try:
        return float(val)
    except (TypeError, ValueError):
        return None


def build_player_name(row: pd.Series) -> str:
    first = _clean_str(row.get("first_name"))
    surname = _clean_str(row.get("middle"))
    if surname and surname.lower() not in ("nan", "none") and surname != first:
        return f"{first} {surname}".strip()
    return first


FRANCHISE_CODES = frozenset(
    {"CSK", "MI", "RCB", "KKR", "GT", "SRH", "LSG", "DC", "RR", "PBKS"}
)

FULL_NAME_TO_CODE = {
    "CHENNAI SUPER KINGS": "CSK",
    "MUMBAI INDIANS": "MI",
    "ROYAL CHALLENGERS BENGALURU": "RCB",
    "ROYAL CHALLENGERS BANGALORE": "RCB",
    "KOLKATA KNIGHT RIDERS": "KKR",
    "GUJARAT TITANS": "GT",
    "SUNRISERS HYDERABAD": "SRH",
    "LUCKNOW SUPER GIANTS": "LSG",
    "DELHI CAPITALS": "DC",
    "RAJASTHAN ROYALS": "RR",
    "PUNJAB KINGS": "PBKS",
}


def _normalize_team_code(raw) -> str:
    u = _clean_str(raw).upper()
    if u in FRANCHISE_CODES:
        return u
    return FULL_NAME_TO_CODE.get(u, "")


def _parse_auction_tail(cells: list, cap_idx: int) -> tuple[str, Optional[float], str, Optional[float]]:
    """Parse team, sold (Cr), cap status, base (lakh) from the row tail."""
    cap_status = _clean_str(cells[cap_idx]).title()
    base_lakh = _parse_float(cells[cap_idx + 1]) if cap_idx + 1 < len(cells) else None
    team_code = ""
    sold_cr = None

    # Scan backwards from cap for franchise code (handles variable stat column counts).
    for j in range(min(cap_idx - 1, len(cells) - 1), 11, -1):
        maybe_team = _normalize_team_code(cells[j])
        if maybe_team:
            team_code = maybe_team
            if j + 1 < cap_idx:
                sold_cr = _parse_float(cells[j + 1])
            break

    return team_code, sold_cr, cap_status, base_lakh


def _infer_ipl_matches_excel(cells: list, team_col_idx: Optional[int]) -> int:
    if team_col_idx is None or team_col_idx < 13:
        return 0
    return int(_parse_float(cells[team_col_idx - 1]) or 0)


def _team_col_index(cells: list, cap_idx: int) -> Optional[int]:
    for j in range(min(cap_idx - 1, len(cells) - 1), 11, -1):
        if _normalize_team_code(cells[j]):
            return j
    return None


def build_2026_squad_team_map(player_names: List[str]) -> Dict[str, str]:
    """Map auction player names -> 2026 IPL franchise code from Cricsheet."""
    import player_profiles as pprof

    ball = cs.ball_csv_path()
    if not ball.is_file():
        return {}

    abbrev_map = cs.build_db_abbrev_map(
        [resolve_stats_name(n) for n in player_names], ball
    )
    c26 = pd.read_csv(
        ball,
        usecols=["season", "batter", "bowler", "batting_team", "match_id"],
        low_memory=False,
    )
    c26 = c26[c26["season"].astype(str).str.contains("2026", na=False)]
    if c26.empty:
        return {}

    match_teams: Dict[int, set] = {}
    for mid, grp in c26.groupby("match_id"):
        match_teams[int(mid)] = {
            pprof.shorten_franchise(str(t)) for t in grp["batting_team"].dropna().unique()
        }

    batter_teams: Dict[str, set] = {}
    for _, row in c26.dropna(subset=["batter", "batting_team"]).iterrows():
        p = str(row["batter"]).strip()
        batter_teams.setdefault(p, set()).add(
            pprof.shorten_franchise(str(row["batting_team"]))
        )

    bowler_teams: Dict[str, set] = {}
    for _, row in c26.dropna(subset=["bowler", "batting_team", "match_id"]).iterrows():
        p = str(row["bowler"]).strip()
        mid = int(row["match_id"])
        batting = pprof.shorten_franchise(str(row["batting_team"]))
        all_t = match_teams.get(mid, set())
        fielding = [t for t in all_t if t != batting]
        franchise = fielding[0] if fielding else batting
        bowler_teams.setdefault(p, set()).add(franchise)

    out: Dict[str, str] = {}
    for name in player_names:
        stats_name = resolve_stats_name(name)
        abbrev = abbrev_map.get(stats_name) or abbrev_map.get(name)
        variants = cs.name_variants(stats_name, abbrev)
        teams: set = set()
        for variant in variants:
            teams |= batter_teams.get(variant, set())
            teams |= bowler_teams.get(variant, set())
        teams = {t for t in teams if t in FRANCHISE_CODES}
        if teams:
            out[name] = sorted(teams)[0]
    return out


def enrich_auction_outcomes(df: pd.DataFrame) -> pd.DataFrame:
    """
  Fill missing team/outcome from Cricsheet 2026 squads when the Excel row
  has no franchise code (common gap in the cleaned export).
    """
    if df.empty:
        return df

    df = df.copy()
    if "outcome_source" not in df.columns:
        df["outcome_source"] = "excel"

    squad_map = build_2026_squad_team_map(df["player_name"].tolist())
    for idx, row in df.iterrows():
        if _clean_str(row.get("team_code")):
            df.at[idx, "outcome_source"] = "excel"
            continue
        team = squad_map.get(row["player_name"])
        if not team:
            continue
        df.at[idx, "team_code"] = team
        df.at[idx, "auction_status"] = "squad_2026"
        df.at[idx, "outcome_source"] = "cricsheet_2026"
    return df


def auction_status_summary(df: pd.DataFrame) -> Dict[str, int]:
    if df.empty:
        return {}
    return {
        "sold": int((df["auction_status"] == "sold").sum()),
        "retained": int((df["auction_status"] == "retained").sum()),
        "squad_2026": int((df["auction_status"] == "squad_2026").sum()),
        "unsold": int((df["auction_status"] == "unsold").sum()),
        "with_team": int(df["team_code"].astype(str).str.strip().ne("").sum()),
        "with_sold_price": int(df["sold_cr"].fillna(0).astype(float).gt(0).sum()),
    }


def _parse_auction_row_cells(cells: list) -> Optional[Dict[str, Any]]:
    """Parse one Excel row (21 cells) into a clean auction record."""
    if len(cells) < 20:
        return None
    if str(cells[0]).strip() in ("Column_1", "seq", ""):
        return None

    row = {
        "first_name": _clean_str(cells[3]),
        "middle": _clean_str(cells[4]),
        "country": _clean_str(cells[5]),
        "dob": _clean_str(cells[7]),
        "age": int(_parse_float(cells[8]) or 0),
        "auction_role": _clean_str(cells[9]).upper(),
        "bat_hand": _clean_str(cells[10]),
        "bowl_style": _clean_str(cells[11]),
        "set_code": _clean_str(cells[2]),
    }
    name = build_player_name(pd.Series(row))
    if not name:
        return None

    cap_idx = None
    for idx in range(12, len(cells)):
        text = _clean_str(cells[idx]).upper()
        if text in ("CAPPED", "UNCAPPED"):
            cap_idx = idx
            break

    team_code = ""
    sold_cr = None
    cap_status = ""
    base_lakh = None

    if cap_idx is not None:
        team_code, sold_cr, cap_status, base_lakh = _parse_auction_tail(cells, cap_idx)
        team_col_idx = _team_col_index(cells, cap_idx)
    else:
        team_code, sold_cr, cap_status, base_lakh = "", None, "", None
        team_col_idx = None

    if sold_cr and sold_cr > 0 and team_code:
        status = "sold"
    elif team_code:
        status = "retained"
    else:
        status = "unsold"

    auction_type = ROLE_TO_AUCTION_TYPE.get(row["auction_role"], "BAT")
    ipl_m = _infer_ipl_matches_excel(cells, team_col_idx)

    return {
        "player_name": name,
        "set_code": row["set_code"],
        "country": row["country"],
        "dob": row["dob"],
        "age": row["age"],
        "auction_role": row["auction_role"],
        "auction_type": auction_type,
        "bat_hand": row["bat_hand"],
        "bowl_style": row["bowl_style"],
        "stat_a": _parse_float(cells[12]) if len(cells) > 12 else None,
        "stat_b": _parse_float(cells[13]) if len(cells) > 13 else None,
        "stat_c": _parse_float(cells[14]) if len(cells) > 14 else None,
        "stat_d": _parse_float(cells[15]) if len(cells) > 15 else None,
        "ipl_matches_excel": ipl_m,
        "team_code": team_code,
        "sold_cr": sold_cr,
        "base_lakh": base_lakh,
        "cap_status": cap_status,
        "auction_status": status,
        "outcome_source": "excel",
        "has_cricsheet_stats": False,
    }


def parse_excel(excel_path: Path = DEFAULT_EXCEL) -> pd.DataFrame:
    """Read and clean the 2026 auction workbook."""
    if not excel_path.is_file():
        raise FileNotFoundError(f"2026 auction file not found: {excel_path}")

    raw = pd.read_excel(excel_path, sheet_name=0, header=None)
    rows: List[Dict[str, Any]] = []
    for _, r in raw.iterrows():
        cells = [r.iloc[i] if i < len(r) else None for i in range(21)]
        parsed = _parse_auction_row_cells(cells)
        if parsed:
            rows.append(parsed)

    df = pd.DataFrame(rows)
    df = df.drop_duplicates(subset=["player_name"], keep="first")
    df = enrich_auction_outcomes(df)
    df = attach_cricsheet_flags(df)
    return df.sort_values("player_name").reset_index(drop=True)


def ensure_table(conn) -> None:
    conn.execute(
        text(
            f"""
            CREATE TABLE IF NOT EXISTS {DB_TABLE} (
                player_name TEXT PRIMARY KEY,
                set_code TEXT,
                country TEXT,
                dob TEXT,
                age INTEGER NOT NULL DEFAULT 0,
                auction_role TEXT,
                auction_type TEXT,
                bat_hand TEXT,
                bowl_style TEXT,
                stat_a NUMERIC(10,2),
                stat_b NUMERIC(10,2),
                stat_c NUMERIC(10,2),
                stat_d NUMERIC(10,2),
                ipl_matches_excel INTEGER NOT NULL DEFAULT 0,
                team_code TEXT,
                sold_cr NUMERIC(10,2),
                base_lakh NUMERIC(10,2),
                cap_status TEXT,
                auction_status TEXT NOT NULL DEFAULT 'unsold',
                outcome_source TEXT NOT NULL DEFAULT 'excel',
                has_cricsheet_stats BOOLEAN NOT NULL DEFAULT FALSE,
                imported_at TIMESTAMP NOT NULL DEFAULT NOW()
            )
            """
        )
    )
    conn.execute(
        text(
            f"ALTER TABLE {DB_TABLE} ADD COLUMN IF NOT EXISTS outcome_source TEXT NOT NULL DEFAULT 'excel'"
        )
    )
    conn.execute(
        text(
            f"ALTER TABLE {DB_TABLE} ADD COLUMN IF NOT EXISTS has_cricsheet_stats BOOLEAN NOT NULL DEFAULT FALSE"
        )
    )
    conn.commit()


def sync_dataframe_to_db(df: pd.DataFrame, engine) -> int:
    insert_sql = text(
        f"""
        INSERT INTO {DB_TABLE} (
            player_name, set_code, country, dob, age, auction_role, auction_type,
            bat_hand, bowl_style, stat_a, stat_b, stat_c, stat_d,
            ipl_matches_excel, team_code, sold_cr, base_lakh, cap_status,
            auction_status, outcome_source, has_cricsheet_stats, imported_at
        ) VALUES (
            :player_name, :set_code, :country, :dob, :age, :auction_role, :auction_type,
            :bat_hand, :bowl_style, :stat_a, :stat_b, :stat_c, :stat_d,
            :ipl_matches_excel, :team_code, :sold_cr, :base_lakh, :cap_status,
            :auction_status, :outcome_source, :has_cricsheet_stats, NOW()
        )
        ON CONFLICT (player_name) DO UPDATE SET
            set_code = EXCLUDED.set_code,
            country = EXCLUDED.country,
            dob = EXCLUDED.dob,
            age = EXCLUDED.age,
            auction_role = EXCLUDED.auction_role,
            auction_type = EXCLUDED.auction_type,
            bat_hand = EXCLUDED.bat_hand,
            bowl_style = EXCLUDED.bowl_style,
            stat_a = EXCLUDED.stat_a,
            stat_b = EXCLUDED.stat_b,
            stat_c = EXCLUDED.stat_c,
            stat_d = EXCLUDED.stat_d,
            ipl_matches_excel = EXCLUDED.ipl_matches_excel,
            team_code = EXCLUDED.team_code,
            sold_cr = EXCLUDED.sold_cr,
            base_lakh = EXCLUDED.base_lakh,
            cap_status = EXCLUDED.cap_status,
            auction_status = EXCLUDED.auction_status,
            outcome_source = EXCLUDED.outcome_source,
            has_cricsheet_stats = EXCLUDED.has_cricsheet_stats,
            imported_at = NOW()
        """
    )
    with engine.connect() as conn:
        ensure_table(conn)
        for row in df.to_dict(orient="records"):
            conn.execute(insert_sql, row)
        conn.commit()
    return len(df)


def import_from_excel(
    engine,
    excel_path: Path = DEFAULT_EXCEL,
    csv_path: Path = DEFAULT_CLEAN_CSV,
) -> int:
    df = parse_excel(excel_path)
    csv_path.parent.mkdir(parents=True, exist_ok=True)
    df.to_csv(csv_path, index=False)
    return sync_dataframe_to_db(df, engine)


def load_all_from_db(engine) -> List[Dict[str, Any]]:
    with engine.connect() as conn:
        ensure_table(conn)
        rows = conn.execute(
            text(f"SELECT * FROM {DB_TABLE} ORDER BY player_name")
        ).fetchall()
    return [dict(r._mapping) for r in rows]


def get_player_names(engine) -> List[str]:
    rows = load_all_from_db(engine)
    return [r["player_name"] for r in rows]


def get_auction_row(engine, player_name: str) -> Optional[Dict[str, Any]]:
    with engine.connect() as conn:
        row = conn.execute(
            text(f"SELECT * FROM {DB_TABLE} WHERE player_name = :n"),
            {"n": player_name},
        ).fetchone()
    return dict(row._mapping) if row else None


def resolve_stats_name(player_name: str) -> str:
    return NAME_ALIASES.get(player_name, player_name)


def cricsheet_career_for_name(player_name: str, *, clear_cache: bool = True) -> Dict[str, Any]:
    stats_name = resolve_stats_name(player_name)
    if clear_cache:
        cs.clear_caches()
    abbrev_map = cs.build_db_abbrev_map([stats_name], cs.ball_csv_path())
    abbrev = abbrev_map.get(stats_name)
    variants = cs.name_variants(stats_name, abbrev)
    return cs.aggregate_career_for_variants(variants, cs.ball_csv_path())


def lakh_to_inr(lakh: Optional[float]) -> float:
    v = float(lakh or 0)
    if v <= 0:
        return 2_000_000.0
    return v * 100_000.0


def cr_to_inr(cr: Optional[float]) -> float:
    v = float(cr or 0)
    if v <= 0:
        return 0.0
    return v * 10_000_000.0


def make_web_stats_row(player_name: str, auction_row: Dict[str, Any], career: Dict[str, Any]):
    """Build a web_player_stats-shaped row for the existing predict pipeline."""
    age = int(auction_row.get("age") or 25)
    if age < 18 or age > 45:
        age = 25
    sold_inr = cr_to_inr(auction_row.get("sold_cr"))
    base_inr = lakh_to_inr(auction_row.get("base_lakh"))

    # ML uses Cricsheet only — not Excel match counts
    matches = int(career.get("matches_played") or 0)

    return SimpleNamespace(
        player_name=player_name,
        matches_played=matches,
        total_runs=int(career.get("total_runs") or 0),
        total_wickets=int(career.get("total_wickets") or 0),
        total_catches=0,
        career_strike_rate=float(career.get("career_strike_rate") or 0),
        career_economy=float(career.get("career_economy") or 0),
        recent_runs=int(career.get("recent_runs") or 0),
        recent_wickets=int(career.get("recent_wickets") or 0),
        base_price=base_inr,
        estimated_age=age,
        years_inactive=0,
        consistency_metric=float(career.get("consistency_metric") or 0.2),
        last_sold_price=sold_inr,
        ipl_matches=matches,
        ipl_teams=auction_row.get("team_code") or "",
    )


def auction_context(
    auction_row: Dict[str, Any],
    career: Optional[Dict[str, Any]] = None,
    predicted_cr: Optional[float] = None,
) -> Dict[str, Any]:
    sold = _parse_float(auction_row.get("sold_cr"))
    base_lakh = _parse_float(auction_row.get("base_lakh"))
    career = career or {}
    cricsheet_matches = int(career.get("matches_played") or 0)
    excel_matches = int(auction_row.get("ipl_matches_excel") or 0)
    bat_hand = normalize_auction_bat_hand(auction_row.get("bat_hand"))
    bowl_display = bowl_style_display(auction_row.get("bowl_style"))
    bowl_short = normalize_auction_bowl_short(
        auction_row.get("bowl_style"), auction_row.get("auction_role")
    )
    has_stats = has_cricsheet_ipl_data(career)
    prediction_eligible = has_stats

    price_vs_model = None
    if sold and sold > 0 and predicted_cr is not None:
        price_vs_model = round(float(predicted_cr) - sold, 2)

    return {
        "pool": "2026",
        "pool_label": "IPL 2026 mega auction",
        "set_code": auction_row.get("set_code") or "",
        "country": auction_row.get("country") or "",
        "auction_role": auction_row.get("auction_role") or "",
        "auction_type": auction_row.get("auction_type") or "BAT",
        "bat_hand": bat_hand,
        "bowl_style": bowl_display or bowl_short,
        "bowl_style_short": bowl_short,
        "team_code": auction_row.get("team_code") or "",
        "sold_cr": sold if sold and sold > 0 else None,
        "base_lakh": base_lakh,
        "base_cr": round((base_lakh or 0) / 100.0, 2) if base_lakh else 0.0,
        "cap_status": auction_row.get("cap_status") or "",
        "has_ipl_stats": has_stats,
        "prediction_eligible": prediction_eligible,
        "cricsheet_matches": cricsheet_matches,
        "excel_matches": excel_matches,
        "predicted_cr": predicted_cr,
        "price_vs_model_cr": price_vs_model,
        "stats_source": (
            "Cricsheet ball-by-ball (career)"
            if has_stats
            else "2026 auction sheet only — no Cricsheet IPL record"
        ),
    }


def ensure_loaded(engine, excel_path: Path = DEFAULT_EXCEL) -> int:
    with engine.connect() as conn:
        ensure_table(conn)
        n = conn.execute(text(f"SELECT COUNT(*) FROM {DB_TABLE}")).scalar() or 0
    if n > 0:
        return int(n)
    if excel_path.is_file():
        return import_from_excel(engine, excel_path)
    return 0
