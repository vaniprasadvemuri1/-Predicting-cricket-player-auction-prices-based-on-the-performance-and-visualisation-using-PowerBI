"""Fill missing ipl_player_styles.json entries from identity registry (no API)."""
from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import player_identity_registry as pir  # noqa: E402
from sqlalchemy import text  # noqa: E402

from app import engine  # noqa: E402

OUTPUT = Path(r"D:\ipl thesis\ipl_player_styles.json")


def bat_to_cricbuzz_label(bat: str) -> str:
    low = str(bat or "").lower()
    if "left" in low:
        return "Left Handed Bat"
    return "Right Handed Bat"


def main() -> None:
    data = {}
    if OUTPUT.is_file():
        data = json.loads(OUTPUT.read_text(encoding="utf-8"))

    with engine.connect() as conn:
        names = [
            r[0]
            for r in conn.execute(
                text("SELECT player_name FROM web_player_stats ORDER BY player_name")
            ).fetchall()
        ]

    filled = 0
    for name in names:
        if name in data and data[name].get("bat"):
            continue
        bat = bowl = source = ""
        if name in pir.STYLE_OVERRIDES:
            bat, bowl = pir.STYLE_OVERRIDES[name]
            source = "style_override"
        elif pir.is_left_handed_batter(name):
            bat = "Left-hand bat"
            source = "lhb_fallback"
        else:
            bat = "Right-hand bat"
            source = "default_rhb"

        data[name] = {
            "bat": bat_to_cricbuzz_label(bat),
            "bowl": bowl or "",
            "source": source,
        }
        filled += 1
        print(f"  {name}: {data[name]['bat']}")

    OUTPUT.write_text(json.dumps(data, indent=2, sort_keys=True), encoding="utf-8")
    print(f"Filled {filled} missing entries -> {OUTPUT} ({len(data)} total)")


if __name__ == "__main__":
    main()
