"""
Batting hand + bowling style for the 150-player auction pool.
Used by sync_player_realism and player_profiles.resolve_player_styles.

Authoritative bat/bowl strings are loaded from D:\\ipl thesis\\ipl_player_styles.json
(fetched via scripts/sync_cricbuzz_player_styles.py).
"""
from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Dict, Optional, Set, Tuple

import player_role_registry as _prr

AUTHORITATIVE_STYLES_PATH = Path(r"D:\ipl thesis\ipl_player_styles.json")
_authoritative_cache: Optional[Dict[str, Dict[str, str]]] = None

# Legacy fallback when Cricbuzz JSON is missing (prefer authoritative file)
LHB_PLAYERS_FALLBACK = frozenset(
    {
        "Abhishek Sharma",
        "Abishek Porel",
        "Axar Patel",
        "David Warner",
        "Devdutt Padikkal",
        "Devon Conway",
        "Harpreet Brar",
        "Krunal Pandya",
        "Lalit Yadav",
        "Mahipal Lomror",
        "Moeen Ali",
        "Nitish Rana",
        "Quinton de Kock",
        "Rachin Ravindra",
        "Ravindra Jadeja",
        "Rinku Singh",
        "Sam Curran",
        "Sai Sudharsan",
        "Shikhar Dhawan",
        "Shimron Hetmyer",
        "Shivam Dube",
        "Sunil Narine",
        "T Natarajan",
        "Tilak Varma",
        "Travis Head",
        "Venkatesh Iyer",
        "Washington Sundar",
        "Yashasvi Jaiswal",
        "Rilee Rossouw",
        "Prabhsimran Singh",
        "Ishan Kishan",
        "Nicholas Pooran",
        "Mustafizur Rahman",
        "Anuj Rawat",
        "David Miller",
    }
)

# Backward-compatible alias
LHB_PLAYERS = LHB_PLAYERS_FALLBACK

# Full style overrides where DB seed / inference is often wrong
STYLE_OVERRIDES: Dict[str, Tuple[str, str]] = {
    "Abhishek Sharma": ("Left-hand bat", "Slow left-arm orthodox"),
    "Rinku Singh": ("Left-hand bat", "Right-arm offbreak"),
    "Ravindra Jadeja": ("Left-hand bat", "Slow left-arm orthodox"),
    "Yashasvi Jaiswal": ("Left-hand bat", "Legbreak googly"),
    "Devon Conway": ("Left-hand bat", "Right-arm medium"),
    "Jonny Bairstow": ("Right-hand bat", ""),
    "Ben Stokes": ("Left-hand bat", "Right-arm fast-medium"),
    "Kagiso Rabada": ("Right-hand bat", "Right-arm fast"),
    "Sunil Narine": ("Left-hand bat", "Right-arm offbreak"),
    "Shimron Hetmyer": ("Left-hand bat", "Legbreak googly"),
    "Jasprit Bumrah": ("Right-hand bat", "Right-arm fast"),
    "Yuzvendra Chahal": ("Right-hand bat", "Legbreak googly"),
    "Ravichandran Ashwin": ("Right-hand bat", "Right-arm offbreak"),
    "Kuldeep Yadav": ("Right-hand bat", "Left-arm wrist-spin"),
    "Rashid Khan": ("Right-hand bat", "Legbreak googly"),
    "Mohammed Shami": ("Right-hand bat", "Right-arm fast"),
    "Mohammed Siraj": ("Right-hand bat", "Right-arm fast"),
    "Pat Cummins": ("Right-hand bat", "Right-arm fast"),
    "Trent Boult": ("Right-hand bat", "Left-arm fast-medium"),
    "Mitchell Starc": ("Left-hand bat", "Left-arm fast"),
    "Matheesha Pathirana": ("Right-hand bat", "Right-arm fast"),
    "Maheesh Theekshana": ("Right-hand bat", "Right-arm offbreak"),
    "Varun Chakravarthy": ("Right-hand bat", "Legbreak googly"),
    "Ravi Bishnoi": ("Right-hand bat", "Legbreak googly"),
    "Noor Ahmad": ("Right-hand bat", "Left-arm wrist-spin"),
    "Washington Sundar": ("Left-hand bat", "Right-arm offbreak"),
    "Axar Patel": ("Left-hand bat", "Slow left-arm orthodox"),
    "Hardik Pandya": ("Right-hand bat", "Right-arm medium-fast"),
    "Andre Russell": ("Right-hand bat", "Right-arm fast"),
    "Glenn Maxwell": ("Right-hand bat", "Right-arm offbreak"),
    "Moeen Ali": ("Left-hand bat", "Right-arm offbreak"),
    "Rishabh Pant": ("Left-hand bat", ""),
    "David Warner": ("Left-hand bat", ""),
    "Quinton de Kock": ("Left-hand bat", ""),
    "Wriddhiman Saha": ("Right-hand bat", ""),
    "MS Dhoni": ("Right-hand bat", ""),
    "Virat Kohli": ("Right-hand bat", "Right-arm medium"),
    "Rohit Sharma": ("Right-hand bat", "Right-arm offbreak"),
    "Rasikh Salam": ("Right-hand bat", "Right-arm medium-fast"),
    "Arshdeep Singh": ("Left-hand bat", "Left-arm medium-fast"),
    "Mohsin Khan": ("Left-hand bat", "Left-arm medium-fast"),
    "T Natarajan": ("Left-hand bat", "Left-arm medium-fast"),
    "Khaleel Ahmed": ("Right-hand bat", "Left-arm medium-fast"),
    "Mohammed Shami": ("Right-hand bat", "Right-arm fast"),
    "Mohammed Siraj": ("Right-hand bat", "Right-arm fast"),
    "Jasprit Bumrah": ("Right-hand bat", "Right-arm fast"),
    "Harshal Patel": ("Right-hand bat", "Right-arm medium-fast"),
    "Lockie Ferguson": ("Right-hand bat", "Right-arm fast"),
    "Nathan Ellis": ("Right-hand bat", "Right-arm medium-fast"),
    "Umran Malik": ("Right-hand bat", "Right-arm fast"),
    "Mayank Yadav": ("Right-hand bat", "Right-arm fast"),
    # Wrong DB seed "Slow left-arm orthodox" — realistic styles
    "Arjun Tendulkar": ("Right-hand bat", "Right-arm medium-fast"),
    "Jaydev Unadkat": ("Right-hand bat", "Left-arm medium-fast"),
    "Reece Topley": ("Right-hand bat", "Left-arm fast-medium"),
    "Anukul Roy": ("Left-hand bat", "Right-arm medium-fast"),
    "Marcus Stoinis": ("Right-hand bat", "Right-arm medium-fast"),
    "Ajinkya Rahane": ("Right-hand bat", ""),
    "Sai Sudharsan": ("Left-hand bat", ""),
    "Sameer Rizvi": ("Right-hand bat", ""),
    "Yashasvi Jaiswal": ("Left-hand bat", ""),
    "Tim David": ("Right-hand bat", ""),
    "Rachin Ravindra": ("Left-hand bat", ""),
    "Abishek Porel": ("Left-hand bat", ""),
    "Atharva Taide": ("Left-hand bat", ""),
    "Dhruv Jurel": ("Right-hand bat", ""),
    "Phil Salt": ("Right-hand bat", ""),
    "Prabhsimran Singh": ("Left-hand bat", ""),
    "Faf du Plessis": ("Right-hand bat", ""),
    "Devdutt Padikkal": ("Left-hand bat", ""),
    "Arshin Kulkarni": ("Right-hand bat", "Right-arm medium"),
    "Jitesh Sharma": ("Right-hand bat", ""),
    "Abhinav Manohar": ("Right-hand bat", "Legbreak googly"),
    "Karn Sharma": ("Right-hand bat", "Legbreak googly"),
    "Rahul Tewatia": ("Left-hand bat", "Legbreak googly"),
}
STYLE_OVERRIDES.update(_prr.CURATED_BOWL_STYLES)

# Bad PostgreSQL seed applied to many non-spinners
SUSPECT_DB_SPIN_STYLE = "slow left-arm orthodox"

# Career IPL spin specialists (do not strip spin label from DB)
KNOWN_SPECIALIST_SPINNERS = frozenset(
    {
        "Yuzvendra Chahal",
        "Kuldeep Yadav",
        "Rashid Khan",
        "Ravi Bishnoi",
        "Varun Chakravarthy",
        "Axar Patel",
        "Ravindra Jadeja",
        "Ravichandran Ashwin",
        "Sunil Narine",
        "Noor Ahmad",
        "Washington Sundar",
        "Harpreet Brar",
        "Krunal Pandya",
        "Moeen Ali",
        "Maheesh Theekshana",
        "Karn Sharma",
        "Piyush Chawla",
        "Rahul Tewatia",
        "Abhishek Sharma",
    }
)

# Pace-focused IPL bowlers (avoid mis-label as spin from economy heuristics)
PACE_BOWLERS = frozenset(
    {
        "Rasikh Salam",
        "Arshdeep Singh",
        "Mohsin Khan",
        "T Natarajan",
        "Khaleel Ahmed",
        "Mohammed Shami",
        "Mohammed Siraj",
        "Jasprit Bumrah",
        "Harshal Patel",
        "Lockie Ferguson",
        "Nathan Ellis",
        "Umran Malik",
        "Mayank Yadav",
        "Pat Cummins",
        "Mitchell Starc",
        "Kagiso Rabada",
        "Trent Boult",
        "Matheesha Pathirana",
        "Gerald Coetzee",
        "Nandre Burger",
        "Spencer Johnson",
        "Yash Dayal",
        "Yash Thakur",
        "Vaibhav Arora",
        "Akash Madhwal",
        "Avesh Khan",
        "Deepak Chahar",
        "Shardul Thakur",
        "Jaydev Unadkat",
        "Umesh Yadav",
        "Sandeep Sharma",
        "Bhuvneshwar Kumar",
        "Reece Topley",
        "Anukul Roy",
        "Arjun Tendulkar",
        "Gerald Coetzee",
        "Luke Wood",
        "Olly Stone",
        "Tim David",
    }
)

# 2025 auction / retention team when ball-by-ball has no rows (short codes)
AUCTION_TEAM_FALLBACK: Dict[str, str] = {
    "Mayank Yadav": "LSG",
    "Jitesh Sharma": "RCB",
    "Anukul Roy": "KKR",
    "Spencer Johnson": "KKR",
    "Arshin Kulkarni": "LSG",
}


def clear_authoritative_styles_cache() -> None:
    global _authoritative_cache
    _authoritative_cache = None


def load_authoritative_styles(force: bool = False) -> Dict[str, Dict[str, str]]:
    global _authoritative_cache
    if _authoritative_cache is not None and not force:
        return _authoritative_cache
    if not AUTHORITATIVE_STYLES_PATH.is_file():
        _authoritative_cache = {}
        return _authoritative_cache
    try:
        raw = json.loads(AUTHORITATIVE_STYLES_PATH.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        _authoritative_cache = {}
        return _authoritative_cache
    styles = {str(k): dict(v) for k, v in raw.items() if isinstance(v, dict)}
    corrections = {
        "Kagiso Rabada": "Right Handed Bat",
        "Kuldeep Yadav": "Right Handed Bat",
        "Mitchell Starc": "Right Handed Bat",
        "Arjun Tendulkar": "Right Handed Bat",
        "Karn Sharma": "Right Handed Bat",
        "Piyush Chawla": "Right Handed Bat",
        "Keshav Maharaj": "Right Handed Bat",
        "Shivam Dube": "Left Handed Bat",
        "Rilee Rossouw": "Left Handed Bat",
        "Prabhsimran Singh": "Left Handed Bat",
        "Sameer Rizvi": "Right Handed Bat",
    }
    for name, bat in corrections.items():
        if name in styles:
            styles[name]["bat"] = bat
    _authoritative_cache = styles
    return _authoritative_cache


def has_verified_bowling(wickets: int = 0, balls_bowled: int = 0) -> bool:
    """True only when Cricsheet shows real IPL bowling workload."""
    return int(wickets or 0) >= 3 or int(balls_bowled or 0) >= 24


def normalize_cricbuzz_bat(raw: str) -> str:
    text = str(raw or "").strip().lower()
    if "left" in text:
        return "Left-hand bat"
    if "right" in text:
        return "Right-hand bat"
    return "Right-hand bat"


def normalize_cricbuzz_bowl(raw: str) -> str:
    """Map Cricbuzz bowl label to full style string used in DB."""
    text = str(raw or "").strip()
    if not text or text.lower() in ("n/a", "-", "none"):
        return ""
    low = text.lower()
    mapping = {
        "right-arm fast": "Right-arm fast",
        "right-arm fast-medium": "Right-arm fast-medium",
        "right-arm medium-fast": "Right-arm medium-fast",
        "right-arm medium": "Right-arm medium-fast",
        "right-arm offbreak": "Right-arm offbreak",
        "right-arm off break": "Right-arm offbreak",
        "legbreak googly": "Legbreak googly",
        "legbreak": "Legbreak googly",
        "left-arm fast-medium": "Left-arm fast-medium",
        "left-arm fast": "Left-arm fast",
        "left-arm medium-fast": "Left-arm medium-fast",
        "left-arm medium": "Left-arm medium-fast",
        "slow left-arm orthodox": "Slow left-arm orthodox",
        "left-arm wrist-spin": "Left-arm wrist-spin",
        "left-arm chinaman": "Left-arm wrist-spin",
    }
    for key, val in mapping.items():
        if key in low:
            return val
    if "googly" in low:
        return "Legbreak googly"
    if "orthodox" in low:
        return "Slow left-arm orthodox"
    if "offbreak" in low or "off break" in low:
        return "Right-arm offbreak"
    if "fast" in low and "left" in low:
        return "Left-arm fast-medium"
    if "fast" in low:
        return "Right-arm fast"
    if "medium" in low and "left" in low:
        return "Left-arm medium-fast"
    if "medium" in low:
        return "Right-arm medium-fast"
    return text


def lhb_players_from_authoritative() -> Set[str]:
    out: Set[str] = set()
    for name, row in load_authoritative_styles().items():
        bat = normalize_cricbuzz_bat(row.get("bat", ""))
        if bat == "Left-hand bat":
            out.add(name)
    if out:
        return out
    return set(LHB_PLAYERS_FALLBACK)


def is_left_handed_batter(player_name: str) -> bool:
    """Only from verified Cricbuzz JSON or explicit STYLE_OVERRIDES — never guessed."""
    if player_name in STYLE_OVERRIDES:
        return STYLE_OVERRIDES[player_name][0] == "Left-hand bat"
    auth = load_authoritative_styles().get(player_name)
    if auth and auth.get("bat"):
        return normalize_cricbuzz_bat(auth["bat"]) == "Left-hand bat"
    return False


def infer_bowl_style(
    player_name: str,
    balls_bowled: int,
    economy: float,
    wickets: int,
) -> str:
    if player_name in STYLE_OVERRIDES:
        return STYLE_OVERRIDES[player_name][1]

    balls = int(balls_bowled or 0)
    if balls < 24:
        return ""

    econ = float(economy or 0)
    name = player_name.lower()

    if player_name in PACE_BOWLERS:
        if "left" in name or name in ("arshdeep singh", "mohsin khan", "t natarajan", "khaleel ahmed"):
            return "Left-arm medium-fast"
        return "Right-arm medium-fast"

    if "bumrah" in name or "starc" in name or "rabada" in name or "siraj" in name:
        return "Right-arm fast"
    if "boult" in name:
        return "Left-arm fast-medium"
    if "pathirana" in name or "ferguson" in name or "ellis" in name:
        return "Right-arm fast"
    if "chahal" in name or "bishnoi" in name or "varun" in name:
        return "Legbreak googly"
    if "kuldeep" in name or "rashid" in name or "noor ahmad" in name:
        return "Left-arm wrist-spin"
    if "ashwin" in name or "axar" in name or "jadeja" in name:
        return "Slow left-arm orthodox" if "jadeja" in name or "axar" in name else "Right-arm offbreak"
    if "narine" in name:
        return "Right-arm offbreak"
    if "sundar" in name or "chahar" in name:
        return "Right-arm offbreak"

    # High economy in IPL T20 → pace/seam, not spin
    if econ >= 8.0 and balls >= 48:
        return "Right-arm medium-fast"
    if balls >= 120:
        if 0 < econ < 7.5:
            return "Right-arm offbreak"
        return "Right-arm medium-fast"
    if balls >= 60:
        return "Right-arm medium-fast"

    return ""


def resolve_full_styles(
    player_name: str,
    db_bat: str,
    db_bowl: str,
    *,
    balls_bowled: int = 0,
    economy: float = 0.0,
    wickets: int = 0,
) -> Tuple[str, str]:
    """Return (bat_style_full, bowl_style_full)."""
    auth = load_authoritative_styles().get(player_name)
    if auth and auth.get("bat"):
        bat = normalize_cricbuzz_bat(auth["bat"])
        auth_bowl = normalize_cricbuzz_bowl(auth.get("bowl") or "")
    elif player_name in STYLE_OVERRIDES:
        bat, _ = STYLE_OVERRIDES[player_name]
    elif is_left_handed_batter(player_name):
        bat = "Left-hand bat"
    elif db_bat and "left" in db_bat.lower():
        bat = db_bat
    elif db_bat and "right" in db_bat.lower():
        bat = db_bat
    else:
        bat = "Right-hand bat"

    if player_name in STYLE_OVERRIDES:
        _, bowl = STYLE_OVERRIDES[player_name]
    elif auth and auth.get("bowl") and has_verified_bowling(wickets, balls_bowled):
        bowl = normalize_cricbuzz_bowl(auth["bowl"])
    elif has_verified_bowling(wickets, balls_bowled):
        bowl = db_bowl or ""
    else:
        bowl = ""

    spin_markers = ("spin", "offbreak", "googly", "orthodox", "legbreak", "wrist")
    inferred = infer_bowl_style(player_name, balls_bowled, economy, wickets)

    if not bowl or bowl.lower() in ("unknown", "n/a"):
        bowl = inferred
    else:
        is_spin_db = any(m in bowl.lower() for m in spin_markers)
        suspect_seed = bowl.lower().strip() == SUSPECT_DB_SPIN_STYLE
        mislabeled_spin = (
            is_spin_db
            and player_name not in KNOWN_SPECIALIST_SPINNERS
            and player_name not in STYLE_OVERRIDES
        )
        if suspect_seed or mislabeled_spin:
            if inferred:
                bowl = inferred
            elif balls_bowled >= 48 and economy >= 8.0:
                bowl = "Right-arm medium-fast"
            elif suspect_seed:
                bowl = ""
        elif economy >= 8.0 and (wickets >= 8 or balls_bowled >= 60):
            if is_spin_db and inferred and any(
                p in inferred.lower() for p in ("fast", "medium", "seam")
            ):
                bowl = inferred

    if not has_verified_bowling(wickets, balls_bowled):
        bowl = ""

    return bat, bowl or ""
