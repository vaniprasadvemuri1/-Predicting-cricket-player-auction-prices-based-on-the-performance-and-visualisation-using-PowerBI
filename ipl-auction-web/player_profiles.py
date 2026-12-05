"""
Realistic IPL identity: batting hand, franchises, role hints.
Synced from ball-by-ball CSV + identity registry for the 150-player pool.
"""
from __future__ import annotations

from pathlib import Path
from typing import Dict, List, Optional, Set, Tuple

import pandas as pd

import player_identity_registry as pir

DEFAULT_BALL_CSV = Path(r"D:\ipl thesis\ipl_ball_by_ball.csv")
AUCTION_CSV = Path(r"D:\ipl_2025_auction_players.csv")

FRANCHISE_SHORT: Dict[str, str] = {
    "Chennai Super Kings": "CSK",
    "Mumbai Indians": "MI",
    "Royal Challengers Bangalore": "RCB",
    "Royal Challengers Bengaluru": "RCB",
    "Kolkata Knight Riders": "KKR",
    "Gujarat Titans": "GT",
    "Gujarat Lions": "GL",
    "Sunrisers Hyderabad": "SRH",
    "Deccan Chargers": "DCG",
    "Lucknow Super Giants": "LSG",
    "Delhi Capitals": "DC",
    "Delhi Daredevils": "DC",
    "Rajasthan Royals": "RR",
    "Punjab Kings": "PBKS",
    "Kings XI Punjab": "PBKS",
    "Rising Pune Supergiant": "RPS",
    "Rising Pune Supergiants": "RPS",
    "Pune Warriors": "PW",
    "Kochi Tuskers Kerala": "KTK",
}

# Legacy manual map — merged into registry; kept for rare CSV-only fixes
MANUAL_PLAYER_STYLES: Dict[str, Dict[str, str]] = {}

_ball_index_cache: Optional[Dict[str, Dict[str, object]]] = None
_auction_teams_cache: Optional[Dict[str, List[str]]] = None
_bowl_csv_index: Optional[Dict[str, Tuple[int, float]]] = None
_bowl_abbrev_map: Optional[Dict[str, str]] = None


def shorten_franchise(name: str) -> str:
    n = str(name).strip()
    return FRANCHISE_SHORT.get(n, n)


def style_to_bat_short(bat_style: str) -> str:
    b = (bat_style or "").lower()
    if "left" in b:
        return "LHB"
    if "right" in b:
        return "RHB"
    return "RHB"


def style_to_bowl_short(bowl_style: str) -> str:
    b = (bowl_style or "").lower()
    if any(m in b for m in ("fast", "medium", "seam")):
        return "Pacer"
    if any(m in b for m in ("spin", "offbreak", "legbreak", "googly", "orthodox", "wrist")):
        return "Spinner"
    if b.strip():
        return "Part-time"
    return "N/A"


def bowling_bio_label(bowl_short: str, wickets: int, archetype: str) -> str:
    if archetype == "batter" and wickets < 12:
        if bowl_short == "Spinner":
            return "part-time spin"
        if bowl_short == "Pacer":
            return "occasional pace"
        if bowl_short == "Part-time":
            return "occasional bowling"
        return "rarely bowls"
    return bowl_short


def build_ball_ipl_index(
    csv_path: Path = DEFAULT_BALL_CSV,
    chunk_size: int = 120_000,
) -> Dict[str, Dict[str, object]]:
    """
    One pass over ball-by-ball: per player abbrev/name → franchises + IPL match count.
    Uses batter rows (batting_team) and bowler rows (fielding = other team in match).
    """
    global _ball_index_cache
    if _ball_index_cache is not None:
        return _ball_index_cache

    index: Dict[str, Dict[str, object]] = {}
    if not csv_path.is_file():
        _ball_index_cache = index
        return index

    match_teams: Dict[int, Set[str]] = {}

    def touch(player: str, franchise: str, match_id: int) -> None:
        p = str(player).strip()
        if not p:
            return
        if p not in index:
            index[p] = {"teams": set(), "match_ids": set()}
        index[p]["teams"].add(shorten_franchise(franchise))
        index[p]["match_ids"].add(int(match_id))

    for chunk in pd.read_csv(csv_path, chunksize=chunk_size, low_memory=False):
        for mid, grp in chunk.groupby("match_id"):
            teams = {shorten_franchise(str(t)) for t in grp["batting_team"].dropna().unique()}
            match_teams[int(mid)] = teams

        bat = chunk.dropna(subset=["batter", "batting_team", "match_id"])
        for _, row in bat.iterrows():
            touch(row["batter"], row["batting_team"], row["match_id"])

        bowl = chunk.dropna(subset=["bowler", "batting_team", "match_id"])
        for _, row in bowl.iterrows():
            mid = int(row["match_id"])
            batting = shorten_franchise(str(row["batting_team"]))
            all_t = match_teams.get(mid, set())
            fielding = [t for t in all_t if t != batting]
            if not fielding and len(all_t) == 2:
                fielding = [t for t in all_t if t != batting]
            franchise = fielding[0] if fielding else batting
            touch(row["bowler"], franchise, mid)

    for key, ctx in index.items():
        ctx["teams"] = sorted(ctx["teams"], key=lambda x: (len(x) > 6, x))
        ctx["ipl_matches"] = len(ctx["match_ids"])

    _ball_index_cache = index
    return index


def lookup_ipl_from_index(name_variants: Set[str], index: Dict) -> Dict[str, object]:
    teams: Set[str] = set()
    match_ids: Set[int] = set()
    for v in name_variants:
        key = str(v).strip()
        if not key or key not in index:
            continue
        ctx = index[key]
        teams.update(ctx["teams"])
        match_ids.update(ctx["match_ids"])
    return {
        "teams": sorted(teams, key=lambda x: (len(x) > 6, x)),
        "ipl_matches": len(match_ids),
    }


def compute_ipl_from_ball_csv(
    name_variants: Set[str],
    csv_path: Path = DEFAULT_BALL_CSV,
    chunk_size: int = 120_000,
    index: Optional[Dict] = None,
) -> Dict[str, object]:
    """IPL franchises and match count for any name variant (uses shared index when provided)."""
    if index is None:
        index = build_ball_ipl_index(csv_path, chunk_size)
    return lookup_ipl_from_index(name_variants, index)


def load_auction_teams(csv_path: Path = AUCTION_CSV) -> Dict[str, List[str]]:
    global _auction_teams_cache
    if _auction_teams_cache is not None:
        return _auction_teams_cache

    from scripts.import_auction_prices_2025 import NAME_ALIASES

    out: Dict[str, List[str]] = {}
    if not csv_path.is_file():
        _auction_teams_cache = out
        return out

    df = pd.read_csv(csv_path)
    col_p = "Players" if "Players" in df.columns else "player_name"
    col_t = "Team" if "Team" in df.columns else "team"
    csv_to_db = {csv: db for db, csv in NAME_ALIASES.items()}

    for _, row in df.iterrows():
        csv_name = str(row[col_p]).strip()
        team = str(row[col_t]).strip()
        if not csv_name or not team or team == "-":
            continue
        short = team if len(team) <= 5 else shorten_franchise(team)
        db_name = csv_to_db.get(csv_name, csv_name)
        out.setdefault(db_name, [])
        if short not in out[db_name]:
            out[db_name].append(short)

    for db_name, short in pir.AUCTION_TEAM_FALLBACK.items():
        out.setdefault(db_name, [])
        if short not in out[db_name]:
            out[db_name].append(short)

    _auction_teams_cache = out
    return out


def merge_ipl_teams(
    db_name: str,
    from_ball: List[str],
    auction_map: Optional[Dict[str, List[str]]] = None,
) -> List[str]:
    auction_map = auction_map or load_auction_teams()
    manual = pir.AUCTION_TEAM_FALLBACK.get(db_name, "")
    merged: List[str] = []
    for t in [*from_ball, *auction_map.get(db_name, []), manual]:
        if t and t not in merged:
            merged.append(t)
    return sorted(merged, key=lambda x: (len(x) > 6, x))


def resolve_player_styles(
    player_name: str,
    db_bat: str,
    db_bowl: str,
    *,
    balls_bowled: int = 0,
    economy: float = 0.0,
    wickets: int = 0,
) -> tuple[str, str, str, str]:
    """Return full bat, full bowl, bat_short, bowl_short."""
    bat, bowl = pir.resolve_full_styles(
        player_name,
        db_bat or "",
        db_bowl or "",
        balls_bowled=balls_bowled,
        economy=economy,
        wickets=wickets,
    )
    manual = MANUAL_PLAYER_STYLES.get(player_name, {})
    if manual.get("bat_style"):
        bat = manual["bat_style"]
    if "bowl_style" in manual:
        bowl = manual["bowl_style"]
    return bat, bowl, style_to_bat_short(bat), style_to_bowl_short(bowl)


def _ensure_bowl_csv_index() -> Tuple[Dict[str, Tuple[int, float]], Dict[str, str]]:
    """Load bowling CSV index + DB name → abbrev map (cached)."""
    global _bowl_csv_index, _bowl_abbrev_map
    if _bowl_csv_index is not None and _bowl_abbrev_map is not None:
        return _bowl_csv_index, _bowl_abbrev_map

    from scripts.thesis_data_utils import MANUAL_ABBREV_TO_DB, build_db_to_abbrev_map

    thesis = Path(r"D:\ipl thesis")
    bowl = pd.read_csv(thesis / "ipl_bowling_stats.csv")
    career = pd.read_csv(thesis / "ipl_player_career_stats.csv")
    package = pd.read_csv(thesis / "player_ml_dataset.csv")
    idx: Dict[str, Tuple[int, float]] = {}
    for _, row in bowl.iterrows():
        name = str(row.get("bowler") or "").strip()
        if not name:
            continue
        idx[name] = (int(row.get("balls") or 0), float(row.get("economy") or 0))

    db_names = package["player_name"].dropna().astype(str).unique().tolist()
    _bowl_abbrev_map = build_db_to_abbrev_map(
        db_names,
        career["batter"].tolist(),
        bowl["bowler"].tolist(),
        extra_abbrevs=db_names,
    )
    for ab, full in MANUAL_ABBREV_TO_DB.items():
        _bowl_abbrev_map.setdefault(full, ab)
    for name in db_names:
        if name not in _bowl_abbrev_map and name in idx:
            _bowl_abbrev_map[name] = name

    _bowl_csv_index = idx
    return _bowl_csv_index, _bowl_abbrev_map


def lookup_bowling_csv_stats(player_name: str) -> Tuple[int, float]:
    """Return (balls_bowled, economy) from Cricsheet ball-by-ball."""
    import cricsheet_stats as cs

    abbrev_map = cs.build_db_abbrev_map([player_name])
    abbrev = abbrev_map.get(player_name)
    raw = cs.aggregate_career_for_player(player_name, abbrev)
    return int(raw.get("balls_bowled") or 0), float(raw.get("career_economy") or 0.0)


def parse_ipl_teams_field(raw: Optional[str]) -> List[str]:
    if not raw:
        return []
    return [t.strip() for t in str(raw).split(",") if t.strip()]
