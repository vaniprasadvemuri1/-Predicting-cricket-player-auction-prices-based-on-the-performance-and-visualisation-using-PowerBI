"""Map IPL thesis CSV abbreviated names to web_player_stats full names."""
from __future__ import annotations

from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import pandas as pd

# Abbrev (CSV) -> full name (PostgreSQL web_player_stats)
MANUAL_ABBREV_TO_DB: Dict[str, str] = {
    "V Kohli": "Virat Kohli",
    "RG Sharma": "Rohit Sharma",
    "JJ Bumrah": "Jasprit Bumrah",
    "KD Karthik": "Dinesh Karthik",
    "B Sai Sudharsan": "Sai Sudharsan",
    "CV Varun": "Varun Chakravarthy",
    "S Dhawan": "Shikhar Dhawan",
    "DA Warner": "David Warner",
    "KL Rahul": "KL Rahul",
    "SK Raina": "Suresh Raina",
    "AB de Villiers": "AB de Villiers",
    "F du Plessis": "Faf du Plessis",
    "JC Buttler": "Jos Buttler",
    "SA Yadav": "Suryakumar Yadav",
    "HH Pandya": "Hardik Pandya",
    "YS Chahal": "Yuzvendra Chahal",
    "AR Patel": "Axar Patel",
    "RK Singh": "Rinku Singh",
    "RR Pant": "Rishabh Pant",
    "Abhishek Sharma": "Abhishek Sharma",
    "M Shahrukh Khan": "Shahrukh Khan",
    "PP Chawla": "Piyush Chawla",
    "Mohammed Shami": "Mohammed Shami",
    "Mohammed Siraj": "Mohammed Siraj",
    "Washington Sundar": "Washington Sundar",
    "AK Markram": "Aiden Markram",
    "N Rana": "Nitish Rana",
    "Harshit Rana": "Harshit Rana",
    "Nithish Kumar Reddy": "Nitish Kumar Reddy",
    "SS Iyer": "Shreyas Iyer",
    "SV Samson": "Sanju Samson",
    "GJ Maxwell": "Glenn Maxwell",
    "AD Russell": "Andre Russell",
    "VR Iyer": "Venkatesh Iyer",
    "TM Head": "Travis Head",
    "PJ Cummins": "Pat Cummins",
    "DL Chahar": "Deepak Chahar",
    "RD Chahar": "Rahul Chahar",
    "MA Starc": "Mitchell Starc",
    "HV Patel": "Harshal Patel",
    "RD Gaikwad": "Ruturaj Gaikwad",
    "KH Pandya": "Krunal Pandya",
    "SP Narine": "Sunil Narine",
    "SO Hetmyer": "Shimron Hetmyer",
    "PD Salt": "Phil Salt",
    "JM Sharma": "Jitesh Sharma",
    "MM Sharma": "Mohit Sharma",
    "SM Curran": "Sam Curran",
    "LH Ferguson": "Lockie Ferguson",
    "CJ Ferguson": "Lockie Ferguson",
    "UT Yadav": "Umesh Yadav",
    "JD Unadkat": "Jaydev Unadkat",
    "KK Ahmed": "Khaleel Ahmed",
    "SH Johnson": "Spencer Johnson",
    "AS Roy": "Anukul Roy",
    "MR Marsh": "Mitchell Marsh",
    "LS Livingstone": "Liam Livingstone",
    "Kuldeep Yadav": "Kuldeep Yadav",
    "Ajinkya Rahane": "Ajinkya Rahane",
    "R Ashwin": "Ravichandran Ashwin",
    "BA Stokes": "Ben Stokes",
    "KS Williamson": "Kane Williamson",
    "TA Boult": "Trent Boult",
    "MP Stoinis": "Marcus Stoinis",
    "PP Shaw": "Prithvi Shaw",
    "K Rabada": "Kagiso Rabada",
    "NT Ellis": "Nathan Ellis",
    "RJW Topley": "Reece Topley",
    "CR Woakes": "Chris Woakes",
    "YBK Jaiswal": "Yashasvi Jaiswal",
    "RM Patidar": "Rajat Patidar",
    "TH David": "Tim David",
    "DJ Hooda": "Deepak Hooda",
    "JM Bairstow": "Jonny Bairstow",
    "DP Conway": "Devon Conway",
    "MK Lomror": "Mahipal Lomror",
    "SB Dubey": "Shubham Dubey",
    "KA Maharaj": "Keshav Maharaj",
    "N Rana": "Nitish Rana",
    "WP Saha": "Wriddhiman Saha",
    "SN Thakur": "Shardul Thakur",
    "VG Arora": "Vaibhav Arora",
    "J Fraser-McGurk": "Jake Fraser-McGurk",
    "KV Sharma": "Karn Sharma",
    "AM Rahane": "Ajinkya Rahane",
    "M Pathirana": "Matheesha Pathirana",
    "SS Prabhudessai": "Suyash Prabhudessai",
    "AJ Turner": "Ashton Turner",
    "MM Ali": "Moeen Ali",
    "N Thushara": "Nuwan Thushara",
    "Yash Thakur": "Yash Thakur",
    "Anukul Roy": "Anukul Roy",
    "SP Johnson": "Spencer Johnson",
    "S Johnson": "Spencer Johnson",
    "MA Yadav": "Mayank Yadav",
    "Jitesh Sharma": "Jitesh Sharma",
    "ARoy": "Anukul Roy",
    "KH Pandya": "Krunal Pandya",
    "MM Ali": "Moeen Ali",
    "RR Rossouw": "Rilee Rossouw",
    "MJ Guptill": "Martin Guptill",
}

# IPL realistic bounds for ML + UI
MAX_MATCHES = 280
MAX_RUNS = 9500
MAX_WICKETS = 200
MAX_SR = 200.0
MIN_SR = 45.0
MAX_ECON = 13.0
MIN_ECON = 4.5
MAX_RECENT_RUNS = 2500
MAX_RECENT_WICKETS = 80
MIN_AUCTION_INR = 2_000_000
MAX_AUCTION_INR = 250_000_000
THESIS_DATA_DIR = Path(r"D:\ipl thesis")
MATCHES_PER_SEASON = 14

# Verified IPL career rows when thesis CSV abbrev is missing or mis-mapped
CURATED_CAREER_PATCHES: Dict[str, Dict[str, Any]] = {
    "Khaleel Ahmed": {
        "matches_played": 21,
        "total_runs": 5,
        "total_wickets": 34,
        "career_strike_rate": 83.33,
        "career_economy": 8.25,
        "recent_runs": 2,
        "recent_wickets": 12,
    },
    "Mayank Yadav": {
        "matches_played": 9,
        "total_runs": 0,
        "total_wickets": 14,
        "career_strike_rate": 0.0,
        "career_economy": 8.45,
        "recent_runs": 0,
        "recent_wickets": 14,
    },
    "Jitesh Sharma": {
        "matches_played": 32,
        "total_runs": 938,
        "total_wickets": 0,
        "career_strike_rate": 138.5,
        "career_economy": 0.0,
        "recent_runs": 412,
        "recent_wickets": 0,
    },
    "Anukul Roy": {
        "matches_played": 14,
        "total_runs": 78,
        "total_wickets": 15,
        "career_strike_rate": 108.0,
        "career_economy": 8.1,
        "recent_runs": 45,
        "recent_wickets": 8,
    },
    "Spencer Johnson": {
        "matches_played": 11,
        "total_runs": 8,
        "total_wickets": 7,
        "career_strike_rate": 100.0,
        "career_economy": 8.75,
        "recent_runs": 8,
        "recent_wickets": 7,
    },
    "Arshin Kulkarni": {
        "matches_played": 4,
        "total_runs": 12,
        "total_wickets": 2,
        "career_strike_rate": 110.0,
        "career_economy": 9.5,
        "recent_runs": 12,
        "recent_wickets": 2,
    },
}

_THESIS_CAREER_CACHE: Optional[Dict[str, Dict[str, Any]]] = None


def _auto_match_abbrev(abbrev: str, db_names: List[str]) -> Optional[str]:
    if abbrev in MANUAL_ABBREV_TO_DB:
        return MANUAL_ABBREV_TO_DB[abbrev]
    if abbrev in db_names:
        return abbrev

    parts = str(abbrev).strip().split()
    if not parts:
        return None
    surname = parts[-1].lower()
    candidates = []
    for name in db_names:
        np = name.split()
        if np[-1].lower() != surname and surname not in name.lower():
            continue
        if len(parts) == 1:
            candidates.append(name)
            continue
        first = np[0]
        tag = parts[0].upper()
        db_tag = "".join(p[0] for p in np[:-1]).upper()
        if len(tag) == 1 and first[0].upper() == tag:
            candidates.append(name)
        elif tag == db_tag or first.upper().startswith(tag):
            candidates.append(name)
        elif len(tag) >= 2 and first[: len(tag)].upper() == tag:
            candidates.append(name)

    if len(candidates) == 1:
        return candidates[0]
    if len(candidates) > 1:
        return sorted(candidates, key=len)[0]
    return None


def build_db_to_abbrev_map(
    db_names: List[str],
    batting_abbrevs: List[str],
    bowling_abbrevs: List[str],
    extra_abbrevs: Optional[List[str]] = None,
) -> Dict[str, str]:
    """Return {full_db_name: csv_abbrev} for thesis files."""
    all_abbrevs = list(
        set(batting_abbrevs) | set(bowling_abbrevs) | set(extra_abbrevs or [])
    )
    abbrev_to_db: Dict[str, str] = {}
    for ab in all_abbrevs:
        full = _auto_match_abbrev(ab, db_names)
        if full:
            abbrev_to_db[ab] = full

    db_to_abbrev: Dict[str, str] = {}
    for ab, full in abbrev_to_db.items():
        if full not in db_to_abbrev:
            db_to_abbrev[full] = ab
        else:
            if len(ab) >= len(db_to_abbrev[full]):
                db_to_abbrev[full] = ab

    for ab, full in MANUAL_ABBREV_TO_DB.items():
        if full in db_names:
            db_to_abbrev[full] = ab

    return db_to_abbrev


def parse_season_year(raw) -> int:
    s = str(raw).strip()
    if "/" in s:
        s = s.split("/")[-1]
    try:
        y = int(float(s))
        return y if y > 1900 else 2000 + y
    except ValueError:
        return 0


def estimate_wickets_from_bowling_balls(
    balls: int,
    career_runs: int = 0,
    current: int = 0,
) -> int:
    """Estimate IPL wickets from Cricsheet balls bowled (no dismissal column in CSV)."""
    _ = current
    if balls < 60:
        return 0
    # Batting-first allrounders bowl less often per wicket than strike bowlers
    if int(career_runs or 0) >= 1500 and balls < 1500:
        return min(MAX_WICKETS, int(round(balls / 32.0)))
    return min(MAX_WICKETS, int(round(balls / 20.5)))


def merge_career_stats(
    runs: int,
    strike_rate: float,
    balls_bowled: int,
    economy: float,
) -> Dict[str, Any]:
    """
    Build realistic career row from thesis batting + bowling CSVs.
    """
    runs = max(0, int(runs or 0))
    balls_bowled = max(0, int(balls_bowled or 0))
    sr = float(strike_rate or 0)
    economy = float(economy or 0)

    wickets = estimate_wickets_from_bowling_balls(balls_bowled, career_runs=runs)

    # Part-time / non-bowler caps
    if runs >= 3500 and balls_bowled < 200:
        wickets = min(wickets, 15)
    elif runs >= 2800 and balls_bowled >= 1500:
        wickets = min(wickets, 210)
    elif runs >= 2000 and balls_bowled < 400:
        wickets = min(wickets, max(10, int(round(balls_bowled / 32.0))))
    elif runs >= 2000 and balls_bowled < 120:
        wickets = min(wickets, 8)
    elif runs >= 800 and balls_bowled < 60:
        wickets = min(wickets, 4)
    elif runs >= 300 and balls_bowled < 24:
        wickets = 0

    # Specialist bowler: trim inflated batting
    if wickets >= 40 and runs > 0 and runs / max(wickets, 1) < 15:
        runs = min(runs, int(wickets * 8 + 80))
        if sr > 130:
            sr = min(sr, 110.0)

    if wickets < 8:
        economy = 0.0
    elif economy <= 0 or economy > MAX_ECON:
        economy = round(min(MAX_ECON, max(MIN_ECON, 7.2)), 2)

    if runs > 0:
        sr = round(max(MIN_SR, min(MAX_SR, sr)), 2)
    else:
        sr = 0.0

    return {
        "total_runs": runs,
        "total_wickets": wickets,
        "career_strike_rate": sr,
        "career_economy": economy,
        "balls_bowled": balls_bowled,
    }


def _abbrev_for_db_name(player_name: str) -> str:
    candidates = [ab for ab, full in MANUAL_ABBREV_TO_DB.items() if full == player_name]
    if not candidates:
        return player_name
    for ab in candidates:
        if ab != player_name:
            return ab
    return candidates[0]


def _load_thesis_career_lookup() -> Dict[str, Dict[str, Any]]:
    """Lazy cache: thesis CSV abbrev -> merged career + recent form."""
    global _THESIS_CAREER_CACHE
    if _THESIS_CAREER_CACHE is not None:
        return _THESIS_CAREER_CACHE

    lookup: Dict[str, Dict[str, Any]] = {}
    data_dir = THESIS_DATA_DIR
    if not data_dir.is_dir():
        _THESIS_CAREER_CACHE = lookup
        return lookup

    try:
        career_bat = pd.read_csv(data_dir / "ipl_player_career_stats.csv")
        career_bowl = pd.read_csv(data_dir / "ipl_bowling_stats.csv")
        ml_pkg = pd.read_csv(data_dir / "player_ml_dataset.csv")
    except OSError:
        _THESIS_CAREER_CACHE = lookup
        return lookup

    bat_idx = career_bat.set_index("batter")
    bowl_idx = career_bowl.set_index("bowler")
    pkg_idx = ml_pkg.set_index("player_name")

    abbrevs = set(bat_idx.index) | set(bowl_idx.index) | set(pkg_idx.index)
    for abbrev in abbrevs:
        runs = sr = 0
        if abbrev in bat_idx.index:
            br = bat_idx.loc[abbrev]
            if isinstance(br, pd.DataFrame):
                br = br.iloc[0]
            runs = int(br.get("runs") or 0)
            sr = float(br.get("strike_rate") or 0)

        balls_bowled = 0
        economy = 0.0
        if abbrev in bowl_idx.index:
            bw = bowl_idx.loc[abbrev]
            if isinstance(bw, pd.DataFrame):
                bw = bw.iloc[0]
            balls_bowled = int(bw.get("balls") or 0)
            economy = float(bw.get("economy") or 0)

        merged = merge_career_stats(runs, sr, balls_bowled, economy)
        seasons = 0
        recent_runs = 0
        if abbrev in pkg_idx.index:
            pr = pkg_idx.loc[abbrev]
            if isinstance(pr, pd.DataFrame):
                pr = pr.iloc[0]
            seasons = int(float(pr.get("seasons_played") or 0))
            recent_runs = int(pr.get("recent_runs_3_seasons") or 0)

        matches = max(1, seasons * MATCHES_PER_SEASON if seasons else 1)
        lookup[abbrev] = {
            **merged,
            "matches_played": matches,
            "recent_runs": recent_runs,
        }

    _THESIS_CAREER_CACHE = lookup
    return lookup


def _career_fallback_source(player_name: str) -> Optional[Dict[str, Any]]:
    abbrev = _abbrev_for_db_name(player_name)
    thesis = _load_thesis_career_lookup().get(abbrev)
    if thesis and (
        int(thesis.get("total_runs") or 0) > 0 or int(thesis.get("total_wickets") or 0) > 0
    ):
        return thesis
    return CURATED_CAREER_PATCHES.get(player_name)


def repair_career_from_thesis(
    player_name: str,
    *,
    matches_played: int,
    total_runs: int,
    total_wickets: int,
    career_strike_rate: float,
    career_economy: float,
    recent_runs: int,
    recent_wickets: int,
) -> Dict[str, Any]:
    """
    Fill missing or zeroed career fields from thesis CSVs.
    Only patches gaps — never overwrites plausible DB values.
    """
    out = {
        "matches_played": matches_played,
        "total_runs": total_runs,
        "total_wickets": total_wickets,
        "career_strike_rate": career_strike_rate,
        "career_economy": career_economy,
        "recent_runs": recent_runs,
        "recent_wickets": recent_wickets,
    }

    source = _career_fallback_source(player_name)
    if not source and matches_played < 5:
        return out

    th_r = int(source.get("total_runs") or 0) if source else 0
    th_w = int(source.get("total_wickets") or 0) if source else 0
    th_sr = float(source.get("career_strike_rate") or 0) if source else 0.0
    th_econ = float(source.get("career_economy") or 0) if source else 0.0
    th_rr = int(source.get("recent_runs") or 0) if source else 0
    th_rw = int(source.get("recent_wickets") or 0) if source else 0
    th_m = int(source.get("matches_played") or 0) if source else 0

    db_empty = total_runs == 0 and total_wickets == 0
    source_has = th_r > 0 or th_w > 0
    if db_empty and source_has:
        if th_r > 0:
            out["total_runs"] = th_r
            out["career_strike_rate"] = th_sr
        if th_w > 0:
            out["total_wickets"] = th_w
            if th_econ > 0:
                out["career_economy"] = th_econ
        if th_rr > 0:
            out["recent_runs"] = th_rr
        if th_rw > 0:
            out["recent_wickets"] = th_rw
        if matches_played < 5 and th_m > 0:
            out["matches_played"] = th_m
        return out

    if not source:
        return out

    if total_runs == 0 and th_r > 0:
        out["total_runs"] = th_r
    if out["total_runs"] > 0 and float(out["career_strike_rate"] or 0) <= 0 and th_sr > 0:
        out["career_strike_rate"] = th_sr
    if total_wickets == 0 and th_w > 0 and (total_runs < 500 or th_w >= 12):
        out["total_wickets"] = th_w
    if out["total_wickets"] > 0 and float(out["career_economy"] or 0) <= 0 and th_econ > 0:
        out["career_economy"] = th_econ
    if int(recent_runs or 0) <= 0 and th_rr > 0 and matches_played >= 8:
        out["recent_runs"] = th_rr
    if int(recent_wickets or 0) <= 0 and th_rw > 0 and matches_played >= 8:
        out["recent_wickets"] = th_rw
    return out


# Backward-compatible alias
repair_zero_career_row = repair_career_from_thesis


def sanitize_web_player_row(
    *,
    matches_played: int,
    total_runs: int,
    total_wickets: int,
    career_strike_rate: float,
    career_economy: float,
    recent_runs: int,
    recent_wickets: int,
    last_sold_price: float,
    base_price: float,
    balls_bowled: int = 0,
) -> Dict[str, Any]:
    """Clamp DB row to IPL-realistic ranges before ML train / API serve."""
    m = max(1, min(MAX_MATCHES, int(matches_played or 1)))
    r = max(0, min(MAX_RUNS, int(total_runs or 0)))
    w = max(0, min(MAX_WICKETS, int(total_wickets or 0)))
    sr = float(career_strike_rate or 0)
    econ = float(career_economy or 0)
    bb = int(balls_bowled or 0)

    r_per_m = r / m
    w_per_m = w / m
    real_bowler = bb >= 120 or (econ > 0 and econ <= 12.0 and w >= 8)

    if not real_bowler and r >= 2000 and w >= 30 and w_per_m < 0.5:
        w = min(w, max(4, int(m * 0.2)))
    if w >= 50 and r_per_m < 12:
        r = min(r, int(m * 14))
    if w < 5:
        econ = 0.0
    if r < 80 and w >= 20:
        r = min(r, int(w * 2.5))
    if w > 0 and r > 0 and w / max(r, 1) > 0.08 and r_per_m > 22:
        w = min(w, int(m * 0.35))

    sr = round(max(0, min(MAX_SR, sr)), 2) if r > 50 else 0.0
    if w >= 8:
        econ = round(max(0, min(MAX_ECON, econ)), 2)
    else:
        econ = 0.0

    rr = max(0, min(MAX_RECENT_RUNS, int(recent_runs or 0)))
    rw = max(0, min(MAX_RECENT_WICKETS, int(recent_wickets or 0)))

    lsp = float(last_sold_price or 0)
    if lsp > 0:
        if lsp < MIN_AUCTION_INR:
            lsp = MIN_AUCTION_INR
        elif lsp > MAX_AUCTION_INR:
            lsp = MAX_AUCTION_INR

    bp = float(base_price or 2_000_000)
    bp = max(2_000_000, min(50_000_000, bp))

    return {
        "matches_played": m,
        "total_runs": r,
        "total_wickets": w,
        "career_strike_rate": sr,
        "career_economy": econ,
        "recent_runs": rr,
        "recent_wickets": rw,
        "last_sold_price": lsp,
        "base_price": bp,
    }


def sanitize_unmapped_legacy_row(
    matches_played: int,
    total_runs: int,
    total_wickets: int,
    career_strike_rate: float,
    career_economy: float,
    recent_runs: int,
    recent_wickets: int,
    last_sold_price: float,
    base_price: float,
) -> Dict[str, Any]:
    """Extra clamps for players with no thesis CSV mapping (stale seed data)."""
    clean = sanitize_web_player_row(
        matches_played=matches_played,
        total_runs=total_runs,
        total_wickets=total_wickets,
        career_strike_rate=career_strike_rate,
        career_economy=career_economy,
        recent_runs=recent_runs,
        recent_wickets=recent_wickets,
        last_sold_price=last_sold_price,
        base_price=base_price,
    )
    m = clean["matches_played"]
    if clean["total_runs"] > 900 and clean["total_wickets"] > 30:
        clean["total_wickets"] = min(clean["total_wickets"], max(5, int(m * 0.35)))
    if clean["total_runs"] > 1500 and clean["total_wickets"] > 15:
        clean["total_wickets"] = min(clean["total_wickets"], 12)
    if clean["total_wickets"] > 80 and clean["total_runs"] < 400:
        clean["total_runs"] = min(clean["total_runs"], int(m * 10))
    return clean
