"""Quick audit: bat hand from authoritative styles (fast)."""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import player_identity_registry as pir  # noqa: E402
import player_profiles as pp  # noqa: E402
from app import engine  # noqa: E402
from sqlalchemy import text  # noqa: E402


def main() -> None:
    styles = pir.load_authoritative_styles(force=True)
    with engine.connect() as conn:
        rows = conn.execute(
            text(
                "SELECT p.player_name, p.bat_style, p.bowl_style "
                "FROM players p ORDER BY p.player_name"
            )
        ).fetchall()

    lhb = []
    mismatches = []
    for name, db_bat, db_bowl in rows:
        _, _, short, _ = pp.resolve_player_styles(name, db_bat or "", db_bowl or "")
        auth = styles.get(name, {}).get("bat", "")
        if short == "LHB":
            lhb.append(name)
        if auth and pir.normalize_cricbuzz_bat(auth).startswith("Left") and short != "LHB":
            mismatches.append((name, auth, short))
        if auth and pir.normalize_cricbuzz_bat(auth).startswith("Right") and short == "LHB":
            mismatches.append((name, auth, short))

    st = next((r for r in rows if r[0] == "Marcus Stoinis"), None)
    if st:
        _, _, bat_short, bowl_short = pp.resolve_player_styles(st[0], st[1] or "", st[2] or "")
        print(f"Marcus Stoinis: {bat_short} / {bowl_short} (DB bat: {st[1]})")

    print(f"LHB count: {len(lhb)} / {len(rows)}")
    print(f"Hand mismatches vs JSON: {len(mismatches)}")
    for row in mismatches[:20]:
        print(" ", row)


if __name__ == "__main__":
    main()
