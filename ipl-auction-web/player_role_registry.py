"""
Auction-type + curated realistic roles for the 150-player IPL pool.
Used by player_identity_registry and player_valuation pass3.
"""
from __future__ import annotations

import re
from typing import Dict, Optional, Tuple


AUCTION_PLAYER_TYPE: Dict[str, str] = {
    "Abdul Samad": "AR",
    "Abhinav Manohar": "BAT",
    "Abhishek Sharma": "AR",
    "Abishek Porel": "BAT",
    "Aiden Markram": "BAT",
    "Ajinkya Rahane": "BAT",
    "Akash Madhwal": "BOWL",
    "Andre Russell": "AR",
    "Angkrish Raghuvanshi": "BAT",
    "Anrich Nortje": "BOWL",
    "Anuj Rawat": "BAT",
    "Anukul Roy": "AR",
    "Arjun Tendulkar": "BOWL",
    "Arshdeep Singh": "BOWL",
    "Arshin Kulkarni": "AR",
    "Ashton Turner": "BAT",
    "Atharva Taide": "BAT",
    "Avesh Khan": "BOWL",
    "Axar Patel": "AR",
    "Ayush Badoni": "AR",
    "Azmatullah Omarzai": "AR",
    "Bhuvneshwar Kumar": "BOWL",
    "Cameron Green": "AR",
    "David Miller": "BAT",
    "David Warner": "BAT",
    "Deepak Chahar": "BOWL",
    "Deepak Hooda": "AR",
    "Devdutt Padikkal": "BAT",
    "Devon Conway": "BAT",
    "Dhruv Jurel": "BAT",
    "Dinesh Karthik": "BAT",
    "Faf du Plessis": "BAT",
    "Gerald Coetzee": "BOWL",
    "Glenn Maxwell": "AR",
    "Hardik Pandya": "AR",
    "Harpreet Brar": "AR",
    "Harshal Patel": "AR",
    "Harshit Rana": "BOWL",
    "Heinrich Klaasen": "BAT",
    "Ishan Kishan": "BAT",
    "Ishant Sharma": "BOWL",
    "Jake Fraser-McGurk": "BAT",
    "Jasprit Bumrah": "BOWL",
    "Jaydev Unadkat": "BOWL",
    "Jitesh Sharma": "BAT",
    "Jonny Bairstow": "BAT",
    "Jos Buttler": "BAT",
    "Kagiso Rabada": "BOWL",
    "Kane Williamson": "BAT",
    "Karn Sharma": "BOWL",
    "Keshav Maharaj": "BOWL",
    "Khaleel Ahmed": "BOWL",
    "KL Rahul": "BAT",
    "Krunal Pandya": "AR",
    "Kuldeep Yadav": "BOWL",
    "Kumar Kartikeya": "BOWL",
    "Lalit Yadav": "AR",
    "Liam Livingstone": "AR",
    "Lockie Ferguson": "BOWL",
    "Maheesh Theekshana": "BOWL",
    "Mahipal Lomror": "AR",
    "Marco Jansen": "AR",
    "Marcus Stoinis": "AR",
    "Matheesha Pathirana": "BOWL",
    "Mayank Dagar": "AR",
    "Mayank Markande": "BOWL",
    "Mayank Yadav": "BOWL",
    "Mitchell Marsh": "AR",
    "Mitchell Starc": "BOWL",
    "Moeen Ali": "AR",
    "Mohammed Siraj": "BOWL",
    "Mohit Sharma": "BOWL",
    "Mohsin Khan": "BOWL",
    "MS Dhoni": "BAT",
    "Mukesh Kumar": "BOWL",
    "Mustafizur Rahman": "BOWL",
    "Nandre Burger": "BOWL",
    "Nathan Ellis": "BOWL",
    "Naveen-ul-Haq": "BOWL",
    "Nehal Wadhera": "BAT",
    "Nicholas Pooran": "BAT",
    "Nitish Kumar Reddy": "AR",
    "Nitish Rana": "AR",
    "Noor Ahmad": "BOWL",
    "Nuwan Thushara": "BOWL",
    "Pat Cummins": "AR",
    "Phil Salt": "BAT",
    "Piyush Chawla": "BOWL",
    "Prabhsimran Singh": "BAT",
    "Prithvi Shaw": "BAT",
    "Quinton de Kock": "BAT",
    "Rachin Ravindra": "AR",
    "Rahmanullah Gurbaz": "BAT",
    "Rahul Chahar": "BOWL",
    "Rahul Tewatia": "AR",
    "Rahul Tripathi": "BAT",
    "Rajat Patidar": "BAT",
    "Ramandeep Singh": "AR",
    "Rashid Khan": "BOWL",
    "Rasikh Salam": "BOWL",
    "Ravi Bishnoi": "BOWL",
    "Ravichandran Ashwin": "AR",
    "Ravindra Jadeja": "AR",
    "Reece Topley": "BOWL",
    "Rilee Rossouw": "BAT",
    "Rinku Singh": "BAT",
    "Rishabh Pant": "BAT",
    "Riyan Parag": "AR",
    "Rohit Sharma": "BAT",
    "Romario Shepherd": "AR",
    "Ruturaj Gaikwad": "BAT",
    "Sai Sudharsan": "BAT",
    "Sam Curran": "AR",
    "Sameer Rizvi": "BAT",
    "Sandeep Sharma": "BOWL",
    "Sanju Samson": "BAT",
    "Shahrukh Khan": "BAT",
    "Shardul Thakur": "AR",
    "Shashank Singh": "AR",
    "Shikhar Dhawan": "BAT",
    "Shimron Hetmyer": "BAT",
    "Shivam Dube": "AR",
    "Shreyas Iyer": "BAT",
    "Shubham Dubey": "BAT",
    "Shubman Gill": "BAT",
    "Spencer Johnson": "BOWL",
    "Sunil Narine": "BOWL",
    "Suryakumar Yadav": "BAT",
    "Suyash Prabhudessai": "AR",
    "T Natarajan": "BOWL",
    "Tilak Varma": "AR",
    "Tim David": "AR",
    "Tom Kohler-Cadmore": "BAT",
    "Travis Head": "BAT",
    "Trent Boult": "BOWL",
    "Tristan Stubbs": "BAT",
    "Tushar Deshpande": "BOWL",
    "Umesh Yadav": "BOWL",
    "Umran Malik": "BOWL",
    "Vaibhav Arora": "BOWL",
    "Varun Chakravarthy": "AR",
    "Venkatesh Iyer": "AR",
    "Vijay Shankar": "AR",
    "Virat Kohli": "BAT",
    "Washington Sundar": "AR",
    "Wriddhiman Saha": "BAT",
    "Yash Dayal": "BOWL",
    "Yash Thakur": "BOWL",
    "Yashasvi Jaiswal": "AR",
    "Yuzvendra Chahal": "BOWL",
}

CURATED_PLAYER_ROLES: Dict[str, str] = {
    "Abhishek Sharma": "Top-order batter — part-time spin (LHB)",
    "Abishek Porel": "Wicketkeeper-batter (LHB)",
    "Aiden Markram": "Top-order batter (RHB)",
    "Ajinkya Rahane": "Top-order anchor (RHB)",
    "Akash Madhwal": "Franchise pace bowler (RHB)",
    "Andre Russell": "Power-hitting all-rounder (RHB)",
    "Anrich Nortje": "Strike pace bowler (RHB)",
    "Anukul Roy": "Bowling all-rounder — medium pace (LHB)",
    "Arjun Tendulkar": "Medium-pace bowling option (RHB)",
    "Arshdeep Singh": "Strike pace bowler (LHB)",
    "Axar Patel": "Bowling all-rounder — spin (LHB)",
    "Bhuvneshwar Kumar": "Swing pace bowler (RHB)",
    "Cameron Green": "Batting all-rounder (RHB)",
    "David Warner": "Opening batter (LHB)",
    "Deepak Chahar": "Franchise pace bowler (RHB)",
    "Devon Conway": "Top-order batter (LHB)",
    "Dhruv Jurel": "Wicketkeeper-batter (RHB)",
    "Dinesh Karthik": "Finisher / keeper-batter (RHB)",
    "Faf du Plessis": "Top-order batter (RHB)",
    "Gerald Coetzee": "Franchise pace bowler (RHB)",
    "Glenn Maxwell": "Batting all-rounder — off-spin (RHB)",
    "Hardik Pandya": "Batting all-rounder — pace (RHB)",
    "Harpreet Brar": "Left-arm spin bowler (LHB)",
    "Harshal Patel": "Death-overs pace bowler (RHB)",
    "Heinrich Klaasen": "Finisher / hitter (RHB)",
    "Ishan Kishan": "Wicketkeeper-batter (RHB)",
    "Jasprit Bumrah": "Strike pace bowler (RHB)",
    "Jaydev Unadkat": "Franchise left-arm pace (RHB)",
    "Jitesh Sharma": "Wicketkeeper-batter (RHB)",
    "Jonny Bairstow": "Top-order batter (RHB)",
    "Jos Buttler": "Top-order batter (RHB)",
    "Kagiso Rabada": "Strike pace bowler (RHB)",
    "Kane Williamson": "Top-order anchor (RHB)",
    "Keshav Maharaj": "Left-arm spin bowler (LHB)",
    "KL Rahul": "Top-order batter (RHB)",
    "Krunal Pandya": "Bowling all-rounder — spin (LHB)",
    "Kuldeep Yadav": "Strike wrist-spinner (RHB)",
    "Kumar Kartikeya": "Left-arm wrist-spinner (RHB)",
    "Liam Livingstone": "Batting all-rounder — leg-spin (RHB)",
    "Lockie Ferguson": "Strike pace bowler (RHB)",
    "Marcus Stoinis": "Batting all-rounder — pace (RHB)",
    "Mitchell Marsh": "Batting all-rounder — pace (RHB)",
    "Mitchell Starc": "Strike pace bowler (RHB)",
    "Mohammed Siraj": "Franchise pace bowler (RHB)",
    "Mohit Sharma": "Franchise pace bowler (RHB)",
    "MS Dhoni": "Finisher / keeper-batter (RHB)",
    "Nathan Ellis": "Death-overs pace bowler (RHB)",
    "Nicholas Pooran": "Finisher / hitter (RHB)",
    "Nitish Kumar Reddy": "Batting all-rounder — pace (RHB)",
    "Nuwan Thushara": "Franchise left-arm pace (RHB)",
    "Pat Cummins": "Strike pace bowler (RHB)",
    "Phil Salt": "Aggressive opener (RHB)",
    "Prabhsimran Singh": "Top-order batter (LHB)",
    "Quinton de Kock": "Opening keeper-batter (LHB)",
    "Rachin Ravindra": "Top-order batter (LHB)",
    "Rahul Chahar": "Leg-spin bowler (RHB)",
    "Rahul Tewatia": "Batting all-rounder — leg-spin (LHB)",
    "Rajat Patidar": "Top-order batter (RHB)",
    "Rashid Khan": "Strike leg-spinner (RHB)",
    "Rasikh Salam": "Strike pace bowler (RHB)",
    "Ravi Bishnoi": "Franchise leg-spinner (RHB)",
    "Ravichandran Ashwin": "Off-spin all-rounder (RHB)",
    "Ravindra Jadeja": "Genuine all-rounder — spin (LHB)",
    "Reece Topley": "Left-arm pace bowler (RHB)",
    "Rinku Singh": "Finisher (LHB)",
    "Sai Sudharsan": "Top-order batter (LHB)",
    "Sameer Rizvi": "Middle-order hitter (RHB)",
    "Rishabh Pant": "Wicketkeeper-batter (LHB)",
    "Rohit Sharma": "Opening batter (RHB)",
    "Ruturaj Gaikwad": "Top-order batter (RHB)",
    "Sam Curran": "Bowling all-rounder — pace (LHB)",
    "Sanju Samson": "Wicketkeeper-batter (RHB)",
    "Shahrukh Khan": "Middle-order hitter (RHB)",
    "Shardul Thakur": "Bowling all-rounder — pace (RHB)",
    "Shikhar Dhawan": "Opening batter (LHB)",
    "Shreyas Iyer": "Middle-order batter (RHB)",
    "Shubman Gill": "Top-order batter (RHB)",
    "Sunil Narine": "Batting all-rounder — spin (LHB)",
    "Suryakumar Yadav": "Middle-order hitter (RHB)",
    "Tilak Varma": "Middle-order batter (LHB)",
    "Tim David": "Finisher / hitter (RHB)",
    "Travis Head": "Opening batter (LHB)",
    "Trent Boult": "Strike pace bowler (RHB)",
    "Varun Chakravarthy": "Mystery spinner (RHB)",
    "Venkatesh Iyer": "Batting all-rounder — medium pace (LHB)",
    "Vijay Shankar": "Batting all-rounder (RHB)",
    "Virat Kohli": "Top-order anchor (RHB)",
    "Washington Sundar": "Bowling all-rounder — off-spin (LHB)",
    "Wriddhiman Saha": "Opening batter (RHB)",
    "Yashasvi Jaiswal": "Opening batter (LHB)",
    "Yuzvendra Chahal": "Strike leg-spinner (RHB)",
}

# Merged into STYLE_OVERRIDES via registry export
CURATED_BOWL_STYLES: Dict[str, Tuple[str, str]] = {
    "Deepak Chahar": ("Right-hand bat", "Right-arm medium-fast"),
    "Harpreet Brar": ("Left-hand bat", "Slow left-arm orthodox"),
    "Jaydev Unadkat": ("Right-hand bat", "Left-arm medium-fast"),
    "Keshav Maharaj": ("Left-hand bat", "Slow left-arm orthodox"),
    "Khaleel Ahmed": ("Right-hand bat", "Left-arm medium-fast"),
    "Kumar Kartikeya": ("Right-hand bat", "Left-arm wrist-spin"),
    "Lockie Ferguson": ("Right-hand bat", "Right-arm fast"),
    "Rahul Chahar": ("Right-hand bat", "Legbreak googly"),
    "Reece Topley": ("Right-hand bat", "Left-arm fast-medium"),
    "T Natarajan": ("Left-hand bat", "Left-arm medium-fast"),
}

# Players listed as BOWL in auction but primarily batters in IPL usage
BOWLING_PROFILE_BATTERS = frozenset({"Arjun Tendulkar"})


def patch_role_bat_hand(role: str, bat_style: str) -> str:
    """Replace stale (LHB) / (RHB) suffix in curated roles with verified bat hand."""
    hand = str(bat_style or "RHB").strip().upper()
    if hand not in ("LHB", "RHB"):
        hand = "RHB"
    return re.sub(r"\((LHB|RHB)([^)]*)\)", lambda m: f"({hand}{m.group(2)})", role)


def auction_type(player_name: str) -> str:
    return AUCTION_PLAYER_TYPE.get(player_name, "BAT")


def auction_archetype_hint(player_name: str) -> Optional[str]:
    t = auction_type(player_name)
    if t == "BOWL":
        return "bowler"
    if t == "BAT":
        return "batter"
    if t == "AR":
        return "allrounder"
    return None


def strip_unverified_bowling_role(
    role: str,
    wickets: float,
    bowl_short: str,
    bat_style: str,
) -> str:
    """Remove inferred spin/pace/all-rounder labels when IPL stats show no bowling."""
    w = int(wickets or 0)
    bowl = (bowl_short or "N/A").strip()
    out = str(role or "").strip()
    if w >= 5 and bowl not in ("N/A", ""):
        return out
    out = re.sub(r"\s*[—–-]\s*part-time\s+(spin|pace)(\s+\([^)]+\))?", "", out, flags=re.I)
    out = re.sub(
        r"Genuine all-rounder\s*\([^)]+\)",
        f"Middle-order batter ({bat_style})",
        out,
        flags=re.I,
    )
    out = re.sub(
        r"(Batting|Bowling) all-rounder\s*\([^)]+\)",
        f"Middle-order batter ({bat_style})",
        out,
        flags=re.I,
    )
    out = re.sub(r"\((LHB|RHB)/(Spinner|Pacer|Part-time)\)", r"(\1)", out)
    return out.strip()


def apply_auction_archetype(
    player_name: str,
    archetype: str,
    *,
    runs: float,
    wickets: float,
    bowl_short: str,
) -> str:
    """Align archetype with 2025 auction role + IPL usage."""
    if player_name in BOWLING_PROFILE_BATTERS:
        return "batter"
    t = auction_type(player_name)
    w, r = float(wickets or 0), float(runs or 0)
    if t == "BOWL":
        if w >= 10 or (bowl_short == "Pacer" and w >= 6):
            return "bowler"
        if r < 120:
            return "batter"
    if t == "BAT":
        if r >= 120 or w < 10:
            return "batter"
    if t == "AR":
        if w >= 12:
            return "allrounder"
        if w >= 5 and r >= 150:
            return "allrounder"
        if r >= 120:
            return "batter"
    return archetype


def suggest_realistic_role(
    player_name: str,
    *,
    archetype: str,
    subtype: Optional[str],
    bat_style: str,
    bowl_short: str,
    runs: float,
    wickets: float,
    sr: float,
    econ: float,
    r_per_m: float,
    w_per_m: float,
) -> str:
    """Role label for all 150 players — curated first, else auction-type rules."""
    if player_name in CURATED_PLAYER_ROLES:
        role = patch_role_bat_hand(CURATED_PLAYER_ROLES[player_name], bat_style)
        return strip_unverified_bowling_role(role, wickets, bowl_short, bat_style)

    t = auction_type(player_name)
    bowl = bowl_short or "N/A"

    if archetype == "bowler":
        if bowl == "Spinner":
            if econ > 0 and econ < 7.5:
                return f"Economical spinner ({bat_style})"
            if w_per_m >= 0.85:
                return f"Strike spinner ({bat_style})"
            if econ > 9.2:
                return f"High-risk spinner ({bat_style})"
            return f"Franchise spinner ({bat_style})"
        if bowl == "Pacer":
            if w_per_m >= 0.85:
                return f"Strike pace bowler ({bat_style})"
            if econ > 9.2:
                return f"High-risk pace bowler ({bat_style})"
            return f"Franchise pace bowler ({bat_style})"
        return f"Franchise bowler ({bat_style})"

    if archetype == "allrounder":
        if subtype == "batting_ar":
            return f"Batting all-rounder ({bat_style}/{bowl})"
        if subtype == "bowling_ar":
            return f"Bowling all-rounder ({bat_style}/{bowl})"
        return f"Genuine all-rounder ({bat_style}/{bowl})"

    if sr >= 145 and r_per_m >= 18:
        return f"Finisher / hitter ({bat_style})"
    if sr >= 138 and runs >= 800:
        return f"Middle-order hitter ({bat_style})"
    if r_per_m >= 22 or runs >= 3500:
        return f"Top-order anchor ({bat_style})"
    if r_per_m >= 16:
        return f"Top-order batter ({bat_style})"
    if wickets >= 3 and bowl in ("Pacer", "Spinner", "Part-time"):
        kind = "pace" if bowl == "Pacer" else "spin"
        return f"Middle-order batter — part-time {kind} ({bat_style})"
    if t == "AR":
        return f"Middle-order batter ({bat_style})"
    return f"Middle-order batter ({bat_style})"
