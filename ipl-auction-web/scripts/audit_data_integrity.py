"""
Find name-mapping and stat mismatches vs Cricsheet for all auction players.

Usage:
    py -3 scripts/audit_data_integrity.py
"""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import cricsheet_stats as cs  # noqa: E402
import pandas as pd  # noqa: E402
from sqlalchemy import text  # noqa: E402

from app import engine  # noqa: E402
from scripts.thesis_data_utils import MANUAL_ABBREV_TO_DB, build_db_to_abbrev_map  # noqa: E402

BALL_CSV = Path(r"D:\ipl thesis\ipl_ball_by_ball.csv")


def load_cricsheet_names() -> tuple[set[str], set[str]]:
    batters, bowlers = cs.load_ball_csv_player_names(BALL_CSV)
    return set(batters), set(bowlers)


def best_name_candidates(db_name: str, all_names: set[str]) -> list[str]:
    parts = db_name.lower().split()
    hits = []
    for n in all_names:
        nl = n.lower()
        if db_name.lower() in nl or nl in db_name.lower():
            hits.append(n)
            continue
        if parts and parts[-1] in nl.split():
            if parts[0][0] == nl.split()[0][0] if nl.split() else False:
                hits.append(n)
    return sorted(set(hits), key=len)


def main() -> None:
    cs.clear_caches()
    batters, bowlers = load_cricsheet_names()
    all_names = batters | bowlers

    with engine.connect() as conn:
        rows = conn.execute(
            text(
                "SELECT player_name, matches_played, total_runs, total_wickets "
                "FROM web_player_stats ORDER BY player_name"
            )
        ).fetchall()

    db_names = [r[0] for r in rows]
    current_map = cs.build_db_abbrev_map(db_names, BALL_CSV)

    issues = []
    zero_stat = []
    mapping_upgrade = []

    for name, db_m, db_r, db_w in rows:
        abbrev = current_map.get(name)
        variants = cs.name_variants(name, abbrev)
        raw = cs.aggregate_career_for_variants(variants)

        # Try manual-only variant
        manual_abbrevs = [ab for ab, full in MANUAL_ABBREV_TO_DB.items() if full == name]
        manual_variants = cs.name_variants(name, manual_abbrevs[0] if manual_abbrevs else None)
        manual_raw = cs.aggregate_career_for_variants(manual_variants)

        # Try best fuzzy cricsheet name containing surname
        surname = name.split()[-1].lower()
        fuzzy = [
            n
            for n in all_names
            if surname in n.lower()
            and (
                name.split()[0][0].lower() == n.split()[0][0].lower()
                if n.split() and name.split()
                else False
            )
        ]
        best_fuzzy = None
        best_fuzzy_runs = 0
        for fn in fuzzy:
            fr = cs.aggregate_career_for_variants({fn, name})
            if int(fr.get("total_runs") or 0) > best_fuzzy_runs:
                best_fuzzy_runs = int(fr.get("total_runs") or 0)
                best_fuzzy = fn

        cr = int(raw.get("total_runs") or 0)
        cm = int(raw.get("matches_played") or 0)

        if cr == 0 and cm == 0 and int(db_r or 0) == 0:
            zero_stat.append(name)
        elif best_fuzzy and best_fuzzy_runs > cr * 1.5 + 80 and best_fuzzy_runs >= 200:
            mapping_upgrade.append(
                (name, abbrev, best_fuzzy, cr, best_fuzzy_runs, int(db_r or 0))
            )
        elif abs(cr - int(db_r or 0)) > max(50, int(db_r or 0) * 0.15) and cr > 0:
            issues.append(
                (name, abbrev, cr, int(db_r or 0), cm, int(db_m or 0), "db-vs-cricsheet")
            )

    print(f"Players: {len(rows)}")
    print(f"Zero stats (no Cricsheet + DB): {len(zero_stat)}")
    for n in zero_stat:
        print(f"  ZERO: {n}")

    print(f"\nSuggested mapping upgrades ({len(mapping_upgrade)}):")
    for row in mapping_upgrade:
        print(
            f"  {row[0]}: map {row[1]!r} -> {row[2]!r} "
            f"(cricsheet {row[3]}R -> {row[4]}R, db {row[5]}R)"
        )

    print(f"\nDB out of sync with Cricsheet ({len(issues)}):")
    for row in issues[:40]:
        print(
            f"  {row[0]} abbrev={row[1]!r} cricsheet={row[2]}R db={row[3]}R "
            f"matches cs={row[4]} db={row[5]} [{row[6]}]"
        )
    if len(issues) > 40:
        print(f"  ... and {len(issues) - 40} more")


if __name__ == "__main__":
    main()
