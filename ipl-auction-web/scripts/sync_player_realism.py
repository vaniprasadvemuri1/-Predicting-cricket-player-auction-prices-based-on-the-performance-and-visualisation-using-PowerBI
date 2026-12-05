"""
Sync realistic IPL identity for all web_player_stats rows:
  - bat/bowl styles (identity registry + Cricsheet bowling workload)
  - IPL franchises + match counts (Cricsheet ball-by-ball + 2025 auction teams)

Usage:
    py -3 scripts/sync_player_realism.py
"""
from __future__ import annotations

import sys
from pathlib import Path
from typing import Optional

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import player_profiles as pp  # noqa: E402
from sqlalchemy import text  # noqa: E402

from app import engine, refresh_similarity_engine  # noqa: E402
from scripts.thesis_data_utils import MANUAL_ABBREV_TO_DB  # noqa: E402

BALL_CSV = Path(r"D:\ipl thesis\ipl_ball_by_ball.csv")


def ensure_columns(conn):
    conn.execute(
        text("ALTER TABLE web_player_stats ADD COLUMN IF NOT EXISTS ipl_teams TEXT")
    )
    conn.execute(
        text(
            "ALTER TABLE web_player_stats "
            "ADD COLUMN IF NOT EXISTS ipl_matches INTEGER NOT NULL DEFAULT 0"
        )
    )
    conn.commit()


def main():
    import cricsheet_stats as cs

    # Reset cached ball index so a fresh CSV scan runs
    pp._ball_index_cache = None
    pp._auction_teams_cache = None
    cs.clear_caches()

    with engine.connect() as conn:
        db_names = [
            r[0]
            for r in conn.execute(
                text("SELECT player_name FROM web_player_stats ORDER BY player_name")
            ).fetchall()
        ]
        ensure_columns(conn)

    db_to_abbrev = cs.build_db_abbrev_map(db_names, BALL_CSV)
    ball_index = pp.build_ball_ipl_index(BALL_CSV)
    auction_teams = pp.load_auction_teams()

    def name_variants(db_name: str, abbrev: Optional[str]) -> set:
        variants = {db_name}
        if abbrev:
            variants.add(abbrev)
        for ab, full in MANUAL_ABBREV_TO_DB.items():
            if full == db_name:
                variants.add(ab)
        return variants

    updated = 0
    no_ball = []
    with engine.connect() as conn:
        for db_name in db_names:
            abbrev = db_to_abbrev.get(db_name)
            variants = name_variants(db_name, abbrev)

            row = conn.execute(
                text(
                    "SELECT bat_style, bowl_style FROM players WHERE player_name = :n"
                ),
                {"n": db_name},
            ).fetchone()
            db_bat = row[0] if row else ""
            db_bowl = row[1] if row else ""

            balls_bowled = 0
            economy = 0.0
            wickets = 0
            cricsheet = cs.aggregate_career_for_variants(variants)
            balls_bowled = int(cricsheet.get("balls_bowled") or 0)
            economy = float(cricsheet.get("career_economy") or 0)
            wickets = int(cricsheet.get("total_wickets") or 0)

            wps = conn.execute(
                text(
                    "SELECT matches_played, total_wickets FROM web_player_stats "
                    "WHERE player_name = :n"
                ),
                {"n": db_name},
            ).fetchone()
            if wps and wickets == 0:
                wickets = int(wps[1] or 0)

            bat_full, bowl_full, _, _ = pp.resolve_player_styles(
                db_name,
                db_bat or "",
                db_bowl or "",
                balls_bowled=balls_bowled,
                economy=economy,
                wickets=wickets,
            )

            if row:
                conn.execute(
                    text("""
                        UPDATE players SET bat_style = :bat, bowl_style = :bowl
                        WHERE player_name = :n
                    """),
                    {"n": db_name, "bat": bat_full, "bowl": bowl_full or None},
                )

            ipl_ctx = pp.compute_ipl_from_ball_csv(variants, BALL_CSV, index=ball_index)
            teams = pp.merge_ipl_teams(db_name, ipl_ctx["teams"], auction_teams)
            teams_str = ", ".join(teams)
            ipl_m = int(ipl_ctx["ipl_matches"] or 0)

            seasons_est = int(wps[0] or 0) if wps else 0
            if ipl_m > 0:
                display_matches = ipl_m
            elif seasons_est > 0:
                display_matches = seasons_est
            else:
                display_matches = int(cricsheet.get("matches_played") or 0)

            if ipl_m == 0 and not teams:
                no_ball.append(db_name)

            conn.execute(
                text("""
                    UPDATE web_player_stats SET
                        ipl_teams = :teams,
                        ipl_matches = :im,
                        matches_played = :mp
                    WHERE player_name = :n
                """),
                {
                    "n": db_name,
                    "teams": teams_str or None,
                    "im": ipl_m,
                    "mp": display_matches if display_matches > 0 else seasons_est,
                },
            )
            updated += 1

        conn.commit()

    print(f"Mapped abbreviations: {len(db_to_abbrev)}/{len(db_names)}")
    print(f"Updated styles + IPL teams/matches for {updated} players")
    if no_ball:
        print(f"No ball-by-ball rows ({len(no_ball)}); using auction/season fallback:")
        for n in no_ball:
            print(f"  - {n}")
    refresh_similarity_engine()
    print("Done.")


if __name__ == "__main__":
    main()
