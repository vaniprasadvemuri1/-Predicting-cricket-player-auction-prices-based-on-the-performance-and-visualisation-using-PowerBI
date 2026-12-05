"""Generate player_role_registry.py from auction CSV + manual fixes."""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import pandas as pd
from sqlalchemy import text

from app import engine

AUC = Path(r"D:\ipl_2025_auction_players.csv")

# Manual auction type when not in 2025 CSV
MANUAL_TYPE = {
    "Cameron Green": "AR",
    "Dinesh Karthik": "BAT",
    "Shahrukh Khan": "BAT",
    "Shikhar Dhawan": "BAT",
    "Wriddhiman Saha": "BAT",
}

# Curated role labels (cricket-realistic); others use auto rules in registry
CURATED_ROLES: dict[str, str] = {
    "Virat Kohli": "Top-order anchor (RHB)",
    "Rohit Sharma": "Opening batter (RHB)",
    "Shubman Gill": "Top-order batter (RHB)",
    "KL Rahul": "Top-order batter (RHB)",
    "David Warner": "Opening batter (LHB)",
    "Yashasvi Jaiswal": "Opening batter (LHB)",
    "Travis Head": "Opening batter (LHB)",
    "Jonny Bairstow": "Top-order batter (RHB)",
    "Jos Buttler": "Top-order batter (LHB)",
    "Quinton de Kock": "Opening keeper-batter (LHB)",
    "Rishabh Pant": "Wicketkeeper-batter (LHB)",
    "MS Dhoni": "Finisher / keeper-batter (RHB)",
    "Dinesh Karthik": "Finisher / keeper-batter (RHB)",
    "Sanju Samson": "Wicketkeeper-batter (RHB)",
    "Ishan Kishan": "Wicketkeeper-batter (RHB)",
    "Dhruv Jurel": "Wicketkeeper-batter (RHB)",
    "Jitesh Sharma": "Wicketkeeper-batter (RHB)",
    "Abishek Porel": "Wicketkeeper-batter (LHB)",
    "Jasprit Bumrah": "Strike pace bowler (RHB)",
    "Mohammed Shami": "Strike pace bowler (RHB)",
    "Mohammed Siraj": "Franchise pace bowler (RHB)",
    "Rasikh Salam": "Strike pace bowler (RHB)",
    "Arshdeep Singh": "Strike pace bowler (LHB)",
    "Harshal Patel": "Death-overs pace bowler (RHB)",
    "Yuzvendra Chahal": "Strike leg-spinner (RHB)",
    "Kuldeep Yadav": "Strike wrist-spinner (RHB)",
    "Rashid Khan": "Strike leg-spinner (RHB)",
    "Ravi Bishnoi": "Franchise leg-spinner (RHB)",
    "Varun Chakravarthy": "Mystery spinner (RHB)",
    "Axar Patel": "Bowling all-rounder — spin (LHB)",
    "Ravindra Jadeja": "Genuine all-rounder — spin (LHB)",
    "Ravichandran Ashwin": "Off-spin all-rounder (RHB)",
    "Sunil Narine": "Batting all-rounder — spin (LHB)",
    "Hardik Pandya": "Batting all-rounder — pace (RHB)",
    "Andre Russell": "Power-hitting all-rounder (RHB)",
    "Cameron Green": "Batting all-rounder (LHB)",
    "Glenn Maxwell": "Batting all-rounder — off-spin (RHB)",
    "Krunal Pandya": "Bowling all-rounder — spin (LHB)",
    "Washington Sundar": "Bowling all-rounder — off-spin (LHB)",
    "Rahul Tewatia": "Batting all-rounder — leg-spin (LHB)",
    "Abhishek Sharma": "Top-order batter — part-time spin (LHB)",
    "Rinku Singh": "Finisher (LHB)",
    "Suryakumar Yadav": "Middle-order hitter (RHB)",
    "Tilak Varma": "Middle-order batter (LHB)",
    "Arjun Tendulkar": "Medium-pace bowling option (RHB)",
    "Jaydev Unadkat": "Franchise left-arm pace (RHB)",
    "Reece Topley": "Left-arm pace bowler (RHB)",
    "Gerald Coetzee": "Franchise pace bowler (RHB)",
    "Kumar Kartikeya": "Left-arm wrist-spinner (RHB)",
    "Nuwan Thushara": "Franchise left-arm pace (LHB)",
    "Anrich Nortje": "Strike pace bowler (RHB)",
    "Pat Cummins": "Strike pace bowler (RHB)",
    "Trent Boult": "Strike pace bowler (RHB)",
    "Mitchell Starc": "Strike pace bowler (LHB)",
    "Kagiso Rabada": "Strike pace bowler (LHB)",
    "Bhuvneshwar Kumar": "Swing pace bowler (RHB)",
    "Mohit Sharma": "Franchise pace bowler (RHB)",
    "Shardul Thakur": "Bowling all-rounder — pace (RHB)",
    "Deepak Chahar": "Franchise pace bowler (RHB)",
    "Aiden Markram": "Batting all-rounder (RHB)",
    "Rajat Patidar": "Top-order batter (RHB)",
    "Ruturaj Gaikwad": "Top-order batter (RHB)",
    "Shreyas Iyer": "Middle-order batter (RHB)",
    "Heinrich Klaasen": "Finisher / hitter (RHB)",
    "Nicholas Pooran": "Finisher / hitter (RHB)",
    "Tim David": "Finisher / hitter (RHB)",
    "Shahrukh Khan": "Middle-order hitter (RHB)",
    "Rahul Chahar": "Leg-spin bowler (RHB)",
    "Harpreet Brar": "Left-arm spin bowler (LHB)",
    "Keshav Maharaj": "Left-arm spin bowler (LHB)",
    "Lockie Ferguson": "Strike pace bowler (RHB)",
    "Akash Madhwal": "Franchise pace bowler (RHB)",
    "Nathan Ellis": "Death-overs pace bowler (RHB)",
    "Anukul Roy": "Bowling all-rounder — medium pace (LHB)",
    "Venkatesh Iyer": "Batting all-rounder — medium pace (LHB)",
    "Vijay Shankar": "Batting all-rounder (RHB)",
    "Sam Curran": "Bowling all-rounder — pace (LHB)",
    "Marcus Stoinis": "Batting all-rounder — pace (LHB)",
    "Mitchell Marsh": "Batting all-rounder — pace (RHB)",
    "Liam Livingstone": "Batting all-rounder — leg-spin (RHB)",
    "Ajinkya Rahane": "Top-order batter (LHB)",
    "Kane Williamson": "Top-order anchor (LHB)",
    "Faf du Plessis": "Top-order batter (RHB)",
    "Devon Conway": "Top-order batter (LHB)",
    "Rachin Ravindra": "Top-order batter — part-time spin (LHB)",
    "Phil Salt": "Aggressive opener (RHB)",
    "Prabhsimran Singh": "Top-order batter (LHB)",
    "Shikhar Dhawan": "Opening batter (LHB)",
    "Wriddhiman Saha": "Opening batter (RHB)",
}

CURATED_STYLES: dict[str, tuple[str, str]] = {
    "Rahul Chahar": ("Right-hand bat", "Legbreak googly"),
    "Harpreet Brar": ("Left-hand bat", "Slow left-arm orthodox"),
    "Keshav Maharaj": ("Left-hand bat", "Slow left-arm orthodox"),
    "Kumar Kartikeya": ("Right-hand bat", "Left-arm wrist-spin"),
    "Jaydev Unadkat": ("Right-hand bat", "Left-arm medium-fast"),
    "Deepak Chahar": ("Right-hand bat", "Right-arm medium-fast"),
    "Lockie Ferguson": ("Right-hand bat", "Right-arm fast"),
    "Reece Topley": ("Right-hand bat", "Left-arm fast-medium"),
    "T Natarajan": ("Left-hand bat", "Left-arm medium-fast"),
    "Khaleel Ahmed": ("Right-hand bat", "Left-arm medium-fast"),
}


def main():
    auc = pd.read_csv(AUC)
    auc["name"] = auc["Players"].str.strip()
    type_by_name = {r["name"]: str(r["Type"]).upper().strip() for _, r in auc.iterrows()}
    type_by_name.update(MANUAL_TYPE)

    with engine.connect() as conn:
        names = [
            r[0]
            for r in conn.execute(
                text("SELECT player_name FROM web_player_stats ORDER BY player_name")
            ).fetchall()
        ]

    lines_types = ["AUCTION_PLAYER_TYPE: Dict[str, str] = {"]
    lines_roles = ["CURATED_PLAYER_ROLES: Dict[str, str] = {"]
    lines_styles = ["# Merged into STYLE_OVERRIDES via registry export\nCURATED_BOWL_STYLES: Dict[str, Tuple[str, str]] = {"]

    for n in names:
        t = type_by_name.get(n, "BAT")
        lines_types.append(f'    "{n}": "{t}",')
        if n in CURATED_ROLES:
            lines_roles.append(f'    "{n}": "{CURATED_ROLES[n]}",')
        if n in CURATED_STYLES:
            b, bw = CURATED_STYLES[n]
            lines_styles.append(f'    "{n}": ("{b}", "{bw}"),')

    lines_types.append("}")
    lines_roles.append("}")
    lines_styles.append("}")

    helpers = (ROOT / "scripts" / "_role_registry_helpers.py").read_text(encoding="utf-8")

    out = ROOT / "player_role_registry.py"
    header = '''"""
Auction-type + curated realistic roles for the 150-player IPL pool.
Used by player_identity_registry and player_valuation pass3.
"""
from __future__ import annotations

from typing import Dict, Optional, Tuple

'''
    body = "\n".join(
        [
            header,
            "\n".join(lines_types),
            "",
            "\n".join(lines_roles),
            "",
            "\n".join(lines_styles),
            "",
            helpers,
        ]
    )
    out.write_text(body, encoding="utf-8")
    print(f"Wrote {out} — types={len(names)} curated_roles={len(CURATED_ROLES)}")


if __name__ == "__main__":
    main()
