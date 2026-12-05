"""
Merge batting season rows (thesis CSV / player_performance) with bowling aggregates from ball-by-ball.
"""
from __future__ import annotations

from pathlib import Path
from typing import Dict, List, Optional, Set

import pandas as pd

from cricsheet_wickets import ensure_wicket_cache
from scripts.thesis_data_utils import parse_season_year

DEFAULT_BALL_CSV = Path(r"D:\ipl thesis\ipl_ball_by_ball.csv")
DEFAULT_SEASON_CSV = Path(r"D:\ipl thesis\ipl_season_stats.csv")

_bowl_season_cache: Optional[Dict[str, Dict[int, Dict[str, float]]]] = None


def build_bowling_season_index(
    csv_path: Path = DEFAULT_BALL_CSV,
    chunk_size: int = 120_000,
) -> Dict[str, Dict[int, Dict[str, float]]]:
    """bowler name/abbrev -> year -> {balls_bowled, runs_conceded, wickets_est, economy}."""
    global _bowl_season_cache
    if _bowl_season_cache is not None:
        return _bowl_season_cache

    index: Dict[str, Dict[int, Dict[str, float]]] = {}
    if not csv_path.is_file():
        _bowl_season_cache = index
        return index

    wicket_index = ensure_wicket_cache()

    for chunk in pd.read_csv(csv_path, chunksize=chunk_size, low_memory=False):
        sub = chunk.dropna(subset=["bowler", "season"])
        if sub.empty:
            continue
        sub = sub.copy()
        sub["year"] = sub["season"].map(parse_season_year)
        sub = sub[sub["year"] > 0]
        for (bowler, year), grp in sub.groupby(["bowler", "year"]):
            key = str(bowler).strip()
            yr = int(year)
            balls = int(len(grp))
            runs_conceded = int(grp["runs_total"].fillna(0).sum())
            if key not in index:
                index[key] = {}
            prev = index[key].get(yr, {"balls_bowled": 0, "runs_conceded": 0})
            balls += int(prev["balls_bowled"])
            runs_conceded += int(prev["runs_conceded"])
            wkts = int(wicket_index.get(key, {}).get(yr, 0))
            econ = round((runs_conceded / balls) * 6, 2) if balls > 0 else 0.0
            index[key][yr] = {
                "balls_bowled": balls,
                "runs_conceded": runs_conceded,
                "wickets": wkts,
                "economy": econ,
            }

    for bowler, years in wicket_index.items():
        if bowler not in index:
            index[bowler] = {}
        for yr, wkts in years.items():
            yr = int(yr)
            if yr <= 0:
                continue
            row = index[bowler].get(yr)
            if row is None:
                index[bowler][yr] = {
                    "balls_bowled": 0,
                    "runs_conceded": 0,
                    "wickets": int(wkts),
                    "economy": 0.0,
                }
            else:
                row["wickets"] = max(int(row.get("wickets") or 0), int(wkts))

    _bowl_season_cache = index
    return index


def batting_seasons_from_csv(
    abbrev: str, season_df: pd.DataFrame
) -> Dict[int, Dict[str, float]]:
    out: Dict[int, Dict[str, float]] = {}
    sub = season_df[season_df["batter"].astype(str).str.strip() == abbrev]
    for _, row in sub.iterrows():
        year = parse_season_year(row["season"])
        if year <= 0:
            continue
        balls = int(row.get("balls") or 0)
        runs = int(row.get("runs") or 0)
        sr = float(row.get("strike_rate") or 0)
        mp = max(1, round(balls / 18)) if balls > 0 else 0
        out[year] = {
            "matches_played": mp,
            "runs_scored": runs,
            "balls_faced": balls,
            "strike_rate": round(sr, 2),
            "wickets": 0,
            "balls_bowled": 0,
            "runs_conceded": 0,
            "economy": 0.0,
        }
    return out


def lookup_bowling_seasons(
    variants: Set[str], index: Dict[str, Dict[int, Dict[str, float]]]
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
                balls = int(m["balls_bowled"]) + int(row["balls_bowled"])
                runs = int(m["runs_conceded"]) + int(row["runs_conceded"])
                m["balls_bowled"] = balls
                m["runs_conceded"] = runs
                m["wickets"] = max(int(m.get("wickets") or 0), int(row.get("wickets") or 0))
                m["economy"] = round((runs / balls) * 6, 2) if balls > 0 else 0.0
    return merged


def merge_season_timeline(
    bat_by_year: Dict[int, Dict[str, float]],
    bowl_by_year: Dict[int, Dict[str, float]],
    db_rows: Optional[List[dict]] = None,
) -> List[dict]:
    """Unified season rows newest-first."""
    years: Set[int] = set()
    years.update(bat_by_year.keys())
    years.update(bowl_by_year.keys())
    if db_rows:
        years.update(int(r["year"]) for r in db_rows if r.get("year"))

    timeline: List[dict] = []
    for year in sorted(years, reverse=True):
        bat = bat_by_year.get(year, {})
        bowl = bowl_by_year.get(year, {})
        db = {}
        if db_rows:
            for r in db_rows:
                if int(r.get("year", 0)) == year:
                    db = r
                    break

        runs = int(db.get("runs_scored") or bat.get("runs_scored") or 0)
        balls_faced = int(db.get("balls_faced") or bat.get("balls_faced") or 0)
        sr = float(db.get("strike_rate") or bat.get("strike_rate") or 0)
        if sr <= 0 and balls_faced > 0:
            sr = round((runs / balls_faced) * 100, 2)

        balls_bowled = int(db.get("balls_bowled") or bowl.get("balls_bowled") or 0)
        runs_conceded = int(db.get("runs_conceded") or bowl.get("runs_conceded") or 0)
        wkts = int(db.get("wickets") or bowl.get("wickets") or 0)
        econ = float(db.get("economy") or bowl.get("economy") or 0)
        if econ <= 0 and balls_bowled > 0:
            econ = round((runs_conceded / balls_bowled) * 6, 2)

        mp = int(db.get("matches_played") or bat.get("matches_played") or 0)
        if mp <= 0:
            mp = max(1, round(max(balls_faced, balls_bowled) / 18)) if (balls_faced or balls_bowled) else 0

        timeline.append(
            {
                "year": year,
                "matches_played": mp,
                "runs_scored": runs,
                "balls_faced": balls_faced,
                "strike_rate": sr,
                "wickets": wkts,
                "balls_bowled": balls_bowled,
                "runs_conceded": runs_conceded,
                "economy": econ,
                "catches": int(db.get("catches") or 0),
            }
        )
    return timeline


def build_player_season_stats(
    player_name: str,
    name_variants: Set[str],
    abbrev: Optional[str],
    db_rows: Optional[List[dict]] = None,
    season_csv: Path = DEFAULT_SEASON_CSV,
    ball_csv: Path = DEFAULT_BALL_CSV,
) -> List[dict]:
    variants = {str(v).strip() for v in name_variants if v}
    if abbrev:
        variants.add(str(abbrev).strip())

    import cricsheet_stats as cs

    bat_index = cs.build_batting_season_index(ball_csv)
    bat_by_year = cs.lookup_batting_seasons(variants, bat_index)

    bowl_index = build_bowling_season_index(ball_csv)
    bowl_by_year = lookup_bowling_seasons(variants, bowl_index)

    return merge_season_timeline(bat_by_year, bowl_by_year, db_rows)
