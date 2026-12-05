"""
Import verified IPL thesis CSVs into PostgreSQL for realistic simulator stats.

Data folder (default): D:\\ipl thesis\\
  - ipl_player_career_stats.csv   (batting career)
  - ipl_bowling_stats.csv         (bowling career)
  - ipl_season_stats.csv          (batting by season)
  - ipl_ball_by_ball.csv          (optional, large)
  - venue_stats.csv               (venue aggregates)
  - player_ml_dataset.csv         (optional; applied via import_thesis_player_packages)
  - player_master_dataset.csv     (value_score, bowling balls_y)

Usage:
    py -3 scripts/import_thesis_ipl_data.py
    py -3 scripts/import_thesis_ipl_data.py --with-ball-data
    py -3 scripts/import_thesis_ipl_data.py --dry-run
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import pandas as pd  # noqa: E402
from sqlalchemy import text  # noqa: E402

from app import engine, refresh_similarity_engine  # noqa: E402
from scripts.thesis_data_utils import (  # noqa: E402
    build_db_to_abbrev_map,
    merge_career_stats,
    parse_season_year,
    sanitize_web_player_row,
)

DEFAULT_DIR = Path(r"D:\ipl thesis")


def ensure_venue_table(conn):
    conn.execute(
        text("""
            CREATE TABLE IF NOT EXISTS thesis_venue_stats (
                venue TEXT PRIMARY KEY,
                total_runs INTEGER NOT NULL DEFAULT 0,
                balls INTEGER NOT NULL DEFAULT 0,
                run_rate NUMERIC(8,2) NOT NULL DEFAULT 0
            )
        """)
    )
    conn.commit()


def load_csvs(data_dir: Path):
    career_bat = pd.read_csv(data_dir / "ipl_player_career_stats.csv")
    career_bowl = pd.read_csv(data_dir / "ipl_bowling_stats.csv")
    season = pd.read_csv(data_dir / "ipl_season_stats.csv")
    venues = pd.read_csv(data_dir / "venue_stats.csv")
    return career_bat, career_bowl, season, venues


def count_matches_from_ball(
    data_dir: Path, abbrevs: set[str], chunk_size: int = 120_000
) -> dict[str, int]:
    path = data_dir / "ipl_ball_by_ball.csv"
    match_sets: dict[str, set] = {a: set() for a in abbrevs}
    for chunk in pd.read_csv(path, chunksize=chunk_size):
        bat = chunk[chunk["batter"].isin(abbrevs)]
        for ab, grp in bat.groupby("batter"):
            match_sets[ab].update(grp["match_id"].unique())
        bowl = chunk[chunk["bowler"].isin(abbrevs)]
        for ab, grp in bowl.groupby("bowler"):
            match_sets[ab].update(grp["match_id"].unique())
    return {a: len(s) for a, s in match_sets.items()}


def recent_season_totals(season_df: pd.DataFrame, abbrev: str, years=(2023, 2024, 2025)):
    sub = season_df[season_df["batter"] == abbrev].copy()
    sub["year"] = sub["season"].map(parse_season_year)
    sub = sub[sub["year"].isin(years)]
    return int(sub["runs"].sum()), 0


def import_venues(conn, venues_df: pd.DataFrame, dry_run: bool):
    ensure_venue_table(conn)
    if dry_run:
        print(f"[dry-run] Would import {len(venues_df)} venue rows")
        return
    conn.execute(text("DELETE FROM thesis_venue_stats"))
    for _, row in venues_df.iterrows():
        conn.execute(
            text("""
                INSERT INTO thesis_venue_stats (venue, total_runs, balls, run_rate)
                VALUES (:v, :r, :b, :rr)
                ON CONFLICT (venue) DO UPDATE SET
                    total_runs = EXCLUDED.total_runs,
                    balls = EXCLUDED.balls,
                    run_rate = EXCLUDED.run_rate
            """),
            {
                "v": str(row["venue"]).strip(),
                "r": int(row["total_runs"]),
                "b": int(row["balls"]),
                "rr": float(row["run_rate"]),
            },
        )
    conn.commit()
    print(f"Imported {len(venues_df)} venues into thesis_venue_stats")


def import_player_performance(
    conn,
    season_df: pd.DataFrame,
    db_to_abbrev: dict[str, str],
    dry_run: bool,
    data_dir: Path | None = None,
):
    if dry_run:
        print(f"[dry-run] Would rebuild player_performance for {len(db_to_abbrev)} players")
        return

    conn.execute(text("DELETE FROM player_performance"))
    conn.commit()

    import season_stats_utils as ssu

    ssu._bowl_season_cache = None
    data_dir = data_dir or DEFAULT_DIR
    bowl_index = ssu.build_bowling_season_index(data_dir / "ipl_ball_by_ball.csv")

    inserted = 0
    for db_name, abbrev in db_to_abbrev.items():
        pid = conn.execute(
            text("SELECT player_id FROM players WHERE player_name = :n"),
            {"n": db_name},
        ).scalar()
        if pid is None:
            next_id = conn.execute(
                text("SELECT COALESCE(MAX(player_id), 0) + 1 FROM players")
            ).scalar()
            conn.execute(
                text(
                    "INSERT INTO players (player_id, player_name, bat_style, bowl_style) "
                    "VALUES (:id, :n, 'Unknown', 'Unknown')"
                ),
                {"id": int(next_id), "n": db_name},
            )
            pid = int(next_id)

        from scripts.thesis_data_utils import MANUAL_ABBREV_TO_DB

        variants = {abbrev, db_name}
        for ab, full in MANUAL_ABBREV_TO_DB.items():
            if full == db_name:
                variants.add(ab)
        bowl_by_year = ssu.lookup_bowling_seasons(variants, bowl_index)
        bat_by_year = ssu.batting_seasons_from_csv(abbrev, season_df)
        merged = ssu.merge_season_timeline(bat_by_year, bowl_by_year)

        for season in merged:
            year = int(season["year"])
            conn.execute(
                text("""
                    INSERT INTO player_performance (
                        player_id, season_id, matches_played, runs_scored,
                        wickets, catches, balls_faced, balls_bowled, runs_conceded
                    ) VALUES (
                        :pid, :yr, :mp, :runs, :w, 0, :bf, :bb, :rc
                    )
                """),
                {
                    "pid": pid,
                    "yr": year,
                    "mp": int(season["matches_played"] or 0),
                    "runs": int(season["runs_scored"] or 0),
                    "w": int(season["wickets"] or 0),
                    "bf": int(season["balls_faced"] or 0),
                    "bb": int(season["balls_bowled"] or 0),
                    "rc": int(season["runs_conceded"] or 0),
                },
            )
            inserted += 1
    conn.commit()
    print(f"Imported {inserted} season batting rows into player_performance")


def import_web_player_stats(
    conn,
    career_bat: pd.DataFrame,
    career_bowl: pd.DataFrame,
    season_df: pd.DataFrame,
    db_to_abbrev: dict[str, str],
    match_counts: dict[str, int],
    dry_run: bool,
):
    bat_idx = career_bat.set_index("batter")
    bowl_idx = career_bowl.set_index("bowler")
    updated = 0
    report = []

    for db_name, abbrev in sorted(db_to_abbrev.items()):
        row = conn.execute(
            text(
                "SELECT total_wickets, matches_played FROM web_player_stats "
                "WHERE player_name = :n"
            ),
            {"n": db_name},
        ).fetchone()
        cur_matches = int(row[1] or 0) if row else 0

        runs = sr = 0
        if abbrev in bat_idx.index:
            br = bat_idx.loc[abbrev]
            runs = int(br["runs"])
            sr = float(br["strike_rate"])

        balls_bowled = 0
        economy = 0.0
        if abbrev in bowl_idx.index:
            bw = bowl_idx.loc[abbrev]
            balls_bowled = int(bw["balls"])
            economy = round(float(bw["economy"]), 2)

        merged = merge_career_stats(runs, sr, balls_bowled, economy)
        matches = match_counts.get(abbrev) or cur_matches
        if matches <= 0 and abbrev in bat_idx.index:
            matches = max(1, int(bat_idx.loc[abbrev]["balls"]) // 18)

        recent_runs, recent_wkts = recent_season_totals(season_df, abbrev)

        extra = conn.execute(
            text(
                "SELECT last_sold_price, base_price FROM web_player_stats WHERE player_name = :n"
            ),
            {"n": db_name},
        ).fetchone()
        clean = sanitize_web_player_row(
            matches_played=matches,
            total_runs=merged["total_runs"],
            total_wickets=merged["total_wickets"],
            career_strike_rate=merged["career_strike_rate"],
            career_economy=merged["career_economy"],
            recent_runs=recent_runs,
            recent_wickets=recent_wkts,
            last_sold_price=float(extra[0] or 0) if extra else 0,
            base_price=float(extra[1] or 2_000_000) if extra else 2_000_000,
        )

        if dry_run:
            report.append(
                (
                    db_name,
                    clean["matches_played"],
                    clean["total_runs"],
                    clean["total_wickets"],
                    clean["career_strike_rate"],
                    clean["career_economy"],
                )
            )
            continue

        conn.execute(
            text("""
                UPDATE web_player_stats SET
                    matches_played = :m,
                    total_runs = :r,
                    total_wickets = :w,
                    career_strike_rate = :sr,
                    career_economy = :econ,
                    recent_runs = :rr,
                    recent_wickets = :rw,
                    base_price = :bp
                WHERE player_name = :n
            """),
            {
                "n": db_name,
                "m": clean["matches_played"],
                "r": clean["total_runs"],
                "w": clean["total_wickets"],
                "sr": clean["career_strike_rate"],
                "econ": clean["career_economy"],
                "rr": clean["recent_runs"],
                "rw": clean["recent_wickets"],
                "bp": clean["base_price"],
            },
        )
        updated += 1

    if dry_run:
        print("Sample dry-run updates (first 8):")
        for line in report[:8]:
            print(f"  {line[0]}: {line[1]}M {line[2]}R {line[3]}W SR{line[4]} Econ{line[5]}")
        return

    conn.commit()
    print(f"Updated web_player_stats for {updated} players from thesis CSVs")


def validate_samples(conn):
    checks = [
        ("Virat Kohli", 250, 8000, 0, 20),
        ("Jasprit Bumrah", 100, 0, 100, 0),
        ("MS Dhoni", 200, 5000, 0, 0),
    ]
    print("\nValidation (sanity ranges):")
    for name, min_m, min_r, min_w, max_w in checks:
        r = conn.execute(
            text(
                "SELECT matches_played, total_runs, total_wickets, career_strike_rate "
                "FROM web_player_stats WHERE player_name = :n"
            ),
            {"n": name},
        ).fetchone()
        if not r:
            print(f"  {name}: MISSING")
            continue
        ok = r[0] >= min_m and r[1] >= min_r and r[2] >= min_w and r[2] <= max_w or min_w == 0
        flag = "OK" if ok else "CHECK"
        print(f"  [{flag}] {name}: {r[0]}M {r[1]}R {r[2]}W SR{r[3]}")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--data-dir", type=Path, default=DEFAULT_DIR)
    parser.add_argument("--with-ball-data", action="store_true")
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args()

    if not args.data_dir.is_dir():
        print(f"ERROR: data dir not found: {args.data_dir}")
        sys.exit(1)

    career_bat, career_bowl, season_df, venues_df = load_csvs(args.data_dir)

    with engine.connect() as conn:
        db_names = [
            r[0]
            for r in conn.execute(
                text("SELECT player_name FROM web_player_stats ORDER BY player_name")
            ).fetchall()
        ]

    db_to_abbrev = build_db_to_abbrev_map(
        db_names,
        career_bat["batter"].tolist(),
        career_bowl["bowler"].tolist(),
    )
    unmapped = [n for n in db_names if n not in db_to_abbrev]
    print(f"Mapped {len(db_to_abbrev)}/{len(db_names)} simulator players to thesis names")
    if unmapped:
        print("Unmapped (kept previous DB stats):", ", ".join(unmapped))

    match_counts: dict[str, int] = {}
    if args.with_ball_data:
        print("Counting IPL matches from ball-by-ball (may take 1–2 min)...")
        match_counts = count_matches_from_ball(args.data_dir, set(db_to_abbrev.values()))

    with engine.connect() as conn:
        import_venues(conn, venues_df, args.dry_run)
        import_web_player_stats(
            conn,
            career_bat,
            career_bowl,
            season_df,
            db_to_abbrev,
            match_counts,
            args.dry_run,
        )
        import_player_performance(conn, season_df, db_to_abbrev, args.dry_run)
        if not args.dry_run:
            validate_samples(conn)

    if not args.dry_run:
        refresh_similarity_engine()
        print(
            "\nFor full sanitization + ML retrain, run: "
            "py -3 scripts/rebuild_clean_player_stats.py"
        )
        print("Then restart Flask (py -3 app.py).")
    else:
        print("\nDry-run complete. Re-run without --dry-run to apply.")


if __name__ == "__main__":
    main()
