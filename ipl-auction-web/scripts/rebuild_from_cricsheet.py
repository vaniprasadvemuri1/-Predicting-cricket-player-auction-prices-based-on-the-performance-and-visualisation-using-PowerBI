"""
Rebuild all player statistics from Cricsheet ball-by-ball data only.

Removes reliance on thesis career/season CSV aggregates for web_player_stats
and player_performance. Auction prices and player identity registries are kept.

Usage:
    py -3 scripts/rebuild_from_cricsheet.py
    py -3 scripts/rebuild_from_cricsheet.py --dry-run
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import cricsheet_stats as cs  # noqa: E402
import player_profiles as pp  # noqa: E402
import season_stats_utils as ssu  # noqa: E402
from cricsheet_wickets import ensure_wicket_cache  # noqa: E402
from scripts.thesis_data_utils import repair_career_from_thesis  # noqa: E402
from app import engine, refresh_similarity_engine  # noqa: E402
from sqlalchemy import text  # noqa: E402


def rebuild_web_player_stats(conn, db_names, db_to_abbrev, dry_run: bool) -> list[str]:
    lines = []
    for db_name in db_names:
        abbrev = db_to_abbrev.get(db_name)
        variants = cs.name_variants(db_name, abbrev)
        raw = cs.aggregate_career_for_variants(variants)
        repaired = repair_career_from_thesis(
            db_name,
            matches_played=int(raw.get("matches_played") or 0),
            total_runs=int(raw.get("total_runs") or 0),
            total_wickets=int(raw.get("total_wickets") or 0),
            career_strike_rate=float(raw.get("career_strike_rate") or 0),
            career_economy=float(raw.get("career_economy") or 0),
            recent_runs=int(raw.get("recent_runs") or 0),
            recent_wickets=int(raw.get("recent_wickets") or 0),
        )
        raw.update(repaired)

        extra = conn.execute(
            text(
                "SELECT last_sold_price, base_price, estimated_age, years_inactive "
                "FROM web_player_stats WHERE player_name = :n"
            ),
            {"n": db_name},
        ).fetchone()

        clean = cs.sanitize_career_row(
            raw,
            last_sold_price=float(extra[0] or 0) if extra else 0,
            base_price=float(extra[1] or 2_000_000) if extra else 2_000_000,
        )
        consistency = float(raw.get("consistency_metric") or 0.2)

        lines.append(
            f"{db_name}: {clean['matches_played']}M {clean['total_runs']}R "
            f"{clean['total_wickets']}W SR{clean['career_strike_rate']}"
        )

        if dry_run:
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
                    consistency_metric = :cm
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
                "cm": consistency,
            },
        )
    if not dry_run:
        conn.commit()
    return lines


def rebuild_player_performance(conn, db_names, db_to_abbrev, csv_path: Path, dry_run: bool):
    if dry_run:
        print(f"[dry-run] Would rebuild player_performance for {len(db_names)} players")
        return

    conn.execute(text("DELETE FROM player_performance"))
    conn.commit()

    ssu._bowl_season_cache = None
    bat_index = cs.build_batting_season_index(csv_path)
    bowl_index = ssu.build_bowling_season_index(csv_path)
    inserted = 0

    for db_name in db_names:
        abbrev = db_to_abbrev.get(db_name)
        variants = cs.name_variants(db_name, abbrev)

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

        bat_by_year = cs.lookup_batting_seasons(variants, bat_index)
        bowl_by_year = ssu.lookup_bowling_seasons(variants, bowl_index)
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
    print(f"Rebuilt player_performance: {inserted} season rows (Cricsheet only)")


def purge_non_cricsheet_db_data(conn, dry_run: bool):
    """Remove seed / legacy rows that are not sourced from Cricsheet deliveries."""
    if dry_run:
        print("[dry-run] Would truncate ball_by_ball seed rows and thesis_venue_stats")
        return
    conn.execute(text("TRUNCATE ball_by_ball RESTART IDENTITY"))
    conn.execute(text("DELETE FROM thesis_venue_stats"))
    conn.commit()
    print("Cleared ball_by_ball seed data and thesis_venue_stats")


def sync_teams_and_styles():
    from scripts.sync_player_realism import main as sync_main

    sync_main()


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--csv", type=Path, default=cs.DEFAULT_BALL_CSV)
    args = parser.parse_args()

    cs.clear_caches()
    pp._ball_index_cache = None
    pp._bowl_csv_index = None
    print("Building Cricsheet wicket cache from IPL JSON...")
    ensure_wicket_cache()

    csv_path = args.csv
    if not csv_path.is_file():
        print(f"Missing Cricsheet file: {csv_path}")
        sys.exit(1)

    with engine.connect() as conn:
        db_names = [
            r[0]
            for r in conn.execute(
                text("SELECT player_name FROM web_player_stats ORDER BY player_name")
            ).fetchall()
        ]

    db_to_abbrev = cs.build_db_abbrev_map(db_names, csv_path)
    unmapped = [n for n in db_names if n not in db_to_abbrev]
    print(f"Cricsheet name map: {len(db_to_abbrev)}/{len(db_names)} players")

    with engine.connect() as conn:
        purge_non_cricsheet_db_data(conn, args.dry_run)
        samples = rebuild_web_player_stats(conn, db_names, db_to_abbrev, args.dry_run)
        rebuild_player_performance(conn, db_names, db_to_abbrev, csv_path, args.dry_run)

    print(f"\nUpdated {len(samples)} players from Cricsheet")
    for line in samples[:10]:
        print(" ", line)
    if len(samples) > 10:
        print(f"  ... and {len(samples) - 10} more")

    if unmapped:
        print("\nNo Cricsheet abbrev match (stats may stay zero):", ", ".join(unmapped))

    if not args.dry_run:
        print("\nSyncing IPL teams and player styles from Cricsheet...")
        sync_teams_and_styles()
        print("Retraining ML on Cricsheet-backed stats...")
        import ml_model  # noqa: E402

        ml_model.train_performance_model(engine)
        refresh_similarity_engine()
        print("Done. Restart Flask: py -3 app.py")


if __name__ == "__main__":
    main()
