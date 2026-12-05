"""
IPL career and season statistics derived only from Cricsheet ball-by-ball deliveries.
Source file: D:\\ipl thesis\\ipl_ball_by_ball.csv
"""
from __future__ import annotations

from pathlib import Path
from typing import Dict, List, Optional, Set, Tuple

import pandas as pd

from cricsheet_wickets import ensure_wicket_cache, merge_variant_season_wickets
from scripts.thesis_data_utils import (
    MANUAL_ABBREV_TO_DB,
    build_db_to_abbrev_map,
    parse_season_year,
    sanitize_web_player_row,
)

DEFAULT_BALL_CSV = Path(r"D:\ipl thesis\ipl_ball_by_ball.csv")
RECENT_SEASON_COUNT = 3

_ball_name_cache: Optional[Tuple[List[str], List[str]]] = None
_db_abbrev_cache: Optional[Dict[str, str]] = None


def ball_csv_path() -> Path:
    return DEFAULT_BALL_CSV


def name_variants(db_name: str, abbrev: Optional[str] = None) -> Set[str]:
    variants = {str(db_name).strip()}
    if abbrev:
        variants.add(str(abbrev).strip())
    for ab, full in MANUAL_ABBREV_TO_DB.items():
        if full == db_name:
            variants.add(ab)
    return {v for v in variants if v}


def load_ball_csv_player_names(
    csv_path: Path = DEFAULT_BALL_CSV,
    chunk_size: int = 120_000,
) -> Tuple[List[str], List[str]]:
    global _ball_name_cache
    if _ball_name_cache is not None:
        return _ball_name_cache

    batters: Set[str] = set()
    bowlers: Set[str] = set()
    if not csv_path.is_file():
        _ball_name_cache = ([], [])
        return _ball_name_cache

    for chunk in pd.read_csv(csv_path, chunksize=chunk_size, low_memory=False):
        batters.update(chunk["batter"].dropna().astype(str).str.strip())
        bowlers.update(chunk["bowler"].dropna().astype(str).str.strip())

    _ball_name_cache = (sorted(batters), sorted(bowlers))
    return _ball_name_cache


def build_db_abbrev_map(
    db_names: List[str],
    csv_path: Path = DEFAULT_BALL_CSV,
) -> Dict[str, str]:
    global _db_abbrev_cache
    if _db_abbrev_cache is not None:
        return _db_abbrev_cache

    batters, bowlers = load_ball_csv_player_names(csv_path)
    mapping = build_db_to_abbrev_map(db_names, batters, bowlers)
    for name in db_names:
        if name not in mapping and name in batters:
            mapping[name] = name
        if name not in mapping and name in bowlers:
            mapping[name] = name
    _db_abbrev_cache = mapping
    return mapping


def clear_caches() -> None:
    global _ball_name_cache, _db_abbrev_cache
    _ball_name_cache = None
    _db_abbrev_cache = None
    from cricsheet_wickets import clear_wicket_caches

    clear_wicket_caches()


def _empty_career() -> Dict[str, object]:
    return {
        "matches_played": 0,
        "total_runs": 0,
        "total_wickets": 0,
        "career_strike_rate": 0.0,
        "career_economy": 0.0,
        "balls_faced": 0,
        "balls_bowled": 0,
        "recent_runs": 0,
        "recent_wickets": 0,
        "consistency_metric": 0.2,
        "season_runs": {},
    }


def aggregate_career_for_variants(
    variants: Set[str],
    csv_path: Path = DEFAULT_BALL_CSV,
    chunk_size: int = 120_000,
) -> Dict[str, object]:
    """Full IPL career row from ball-by-ball only."""
    if not variants or not csv_path.is_file():
        return _empty_career()

    names = {str(v).strip() for v in variants if v}
    runs = balls_faced = 0
    bowl_balls = bowl_runs = 0
    bat_matches: Set[int] = set()
    bowl_matches: Set[int] = set()
    season_runs: Dict[int, int] = {}

    for chunk in pd.read_csv(csv_path, chunksize=chunk_size, low_memory=False):
        bat = chunk[chunk["batter"].astype(str).str.strip().isin(names)]
        if not bat.empty:
            runs += int(bat["runs_batter"].fillna(0).sum())
            balls_faced += len(bat)
            bat_matches.update(bat["match_id"].astype(int).unique())
            years = bat["season"].map(parse_season_year)
            for year, grp in bat.groupby(years):
                yr = int(year)
                if yr <= 0:
                    continue
                season_runs[yr] = season_runs.get(yr, 0) + int(grp["runs_batter"].fillna(0).sum())

        bowl = chunk[chunk["bowler"].astype(str).str.strip().isin(names)]
        if not bowl.empty:
            bowl_balls += len(bowl)
            bowl_runs += int(bowl["runs_total"].fillna(0).sum())
            bowl_matches.update(bowl["match_id"].astype(int).unique())

    wicket_index = ensure_wicket_cache()
    season_wkts, wickets = merge_variant_season_wickets(names, wicket_index)

    matches = len(bat_matches | bowl_matches)
    sr = round((runs / balls_faced) * 100, 2) if balls_faced > 0 else 0.0
    econ = round((bowl_runs / bowl_balls) * 6, 2) if bowl_balls > 0 else 0.0

    recent_runs, recent_wkts = _recent_totals(season_runs, season_wkts)
    consistency = _consistency_metric(season_runs)

    return {
        "matches_played": matches,
        "total_runs": runs,
        "total_wickets": wickets,
        "career_strike_rate": sr,
        "career_economy": econ,
        "balls_faced": balls_faced,
        "balls_bowled": bowl_balls,
        "recent_runs": recent_runs,
        "recent_wickets": recent_wkts,
        "consistency_metric": consistency,
        "season_runs": season_runs,
    }


def aggregate_career_for_player(
    db_name: str,
    abbrev: Optional[str] = None,
    csv_path: Path = DEFAULT_BALL_CSV,
) -> Dict[str, object]:
    return aggregate_career_for_variants(name_variants(db_name, abbrev), csv_path)


def _recent_totals(
    season_runs: Dict[int, int],
    season_wkts: Dict[int, int],
    n: int = RECENT_SEASON_COUNT,
) -> Tuple[int, int]:
    years = sorted(set(season_runs) | set(season_wkts), reverse=True)
    recent_years = years[:n]
    rr = sum(int(season_runs.get(y, 0)) for y in recent_years)
    rw = sum(int(season_wkts.get(y, 0)) for y in recent_years)
    return rr, rw


def _consistency_metric(season_runs: Dict[int, int]) -> float:
    values = [int(v) for v in season_runs.values() if int(v) > 0]
    if len(values) < 2:
        return 0.2
    mean = sum(values) / len(values)
    if mean <= 0:
        return 0.12
    variance = sum((v - mean) ** 2 for v in values) / len(values)
    std = variance ** 0.5
    cv = std / mean
    return round(max(0.12, min(0.35, 0.35 - cv * 0.55)), 4)


def build_batting_season_index(
    csv_path: Path = DEFAULT_BALL_CSV,
    chunk_size: int = 120_000,
) -> Dict[str, Dict[int, Dict[str, float]]]:
    """Player name/abbrev -> year -> batting season row."""
    index: Dict[str, Dict[int, Dict[str, float]]] = {}
    if not csv_path.is_file():
        return index

    for chunk in pd.read_csv(csv_path, chunksize=chunk_size, low_memory=False):
        sub = chunk.dropna(subset=["batter", "season"])
        if sub.empty:
            continue
        sub = sub.copy()
        sub["player"] = sub["batter"].astype(str).str.strip()
        sub["year"] = sub["season"].map(parse_season_year)
        sub = sub[sub["year"] > 0]
        for (player, year), grp in sub.groupby(["player", "year"]):
            key = str(player)
            yr = int(year)
            runs = int(grp["runs_batter"].fillna(0).sum())
            balls = len(grp)
            mp = len(grp["match_id"].unique())
            sr = round((runs / balls) * 100, 2) if balls > 0 else 0.0
            if key not in index:
                index[key] = {}
            prev = index[key].get(yr)
            if prev:
                runs += int(prev["runs_scored"])
                balls += int(prev["balls_faced"])
                mp = max(int(prev["matches_played"]), mp)
                sr = round((runs / balls) * 100, 2) if balls > 0 else 0.0
            index[key][yr] = {
                "matches_played": mp,
                "runs_scored": runs,
                "balls_faced": balls,
                "strike_rate": sr,
                "wickets": 0,
                "balls_bowled": 0,
                "runs_conceded": 0,
                "economy": 0.0,
            }
    return index


def lookup_batting_seasons(
    variants: Set[str],
    index: Dict[str, Dict[int, Dict[str, float]]],
) -> Dict[int, Dict[str, float]]:
    merged: Dict[int, Dict[str, float]] = {}
    for v in variants:
        key = str(v).strip()
        if not key or key not in index:
            continue
        for year, row in index[key].items():
            if year not in merged:
                merged[year] = dict(row)
            else:
                m = merged[year]
                runs = int(m["runs_scored"]) + int(row["runs_scored"])
                balls = int(m["balls_faced"]) + int(row["balls_faced"])
                m["runs_scored"] = runs
                m["balls_faced"] = balls
                m["matches_played"] = max(int(m["matches_played"]), int(row["matches_played"]))
                m["strike_rate"] = round((runs / balls) * 100, 2) if balls > 0 else 0.0
    return merged


def sanitize_career_row(
    raw: Dict[str, object],
    *,
    last_sold_price: float,
    base_price: float,
) -> Dict[str, object]:
    return sanitize_web_player_row(
        matches_played=int(raw.get("matches_played") or 0),
        total_runs=int(raw.get("total_runs") or 0),
        total_wickets=int(raw.get("total_wickets") or 0),
        career_strike_rate=float(raw.get("career_strike_rate") or 0),
        career_economy=float(raw.get("career_economy") or 0),
        recent_runs=int(raw.get("recent_runs") or 0),
        recent_wickets=int(raw.get("recent_wickets") or 0),
        last_sold_price=last_sold_price,
        base_price=base_price,
        balls_bowled=int(raw.get("balls_bowled") or 0),
    )
