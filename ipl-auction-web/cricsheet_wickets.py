"""
Real IPL bowling wicket counts from Cricsheet JSON deliveries.

Run-outs and retired dismissals are excluded so totals match official bowling
figures (e.g. Marcus Stoinis = 46 IPL wickets, not 48 including run-outs).
"""
from __future__ import annotations

import json
import urllib.request
import zipfile
from collections import defaultdict
from pathlib import Path
from typing import Dict, Optional, Set, Tuple

import pandas as pd

DEFAULT_ZIP_URL = "https://cricsheet.org/downloads/ipl_json.zip"
DEFAULT_ZIP_PATH = Path(r"D:\ipl thesis\cricsheet_ipl_json.zip")
DEFAULT_WICKETS_CSV = Path(r"D:\ipl thesis\ipl_bowler_wickets.csv")
DEFAULT_BALL_CSV = Path(r"D:\ipl thesis\ipl_ball_by_ball.csv")

DISMISSAL_SKIP = frozenset(
    {
        "retired hurt",
        "retired out",
        "obstructing the field",
        "handled the ball",
        "timed out",
        "run out",
    }
)

_season_index_cache: Optional[Dict[str, Dict[int, int]]] = None


def clear_wicket_caches() -> None:
    global _season_index_cache
    _season_index_cache = None


def _delivery_wickets(delivery: dict) -> list:
    wlist = delivery.get("wickets") or []
    if not wlist and delivery.get("wicket"):
        wlist = [delivery["wicket"]]
    return wlist


def download_ipl_json_zip(
    dest: Path = DEFAULT_ZIP_PATH,
    url: str = DEFAULT_ZIP_URL,
    timeout: int = 180,
) -> Path:
    dest.parent.mkdir(parents=True, exist_ok=True)
    print(f"Downloading Cricsheet IPL JSON to {dest} ...")
    data = urllib.request.urlopen(url, timeout=timeout).read()
    dest.write_bytes(data)
    print(f"Saved {len(data):,} bytes")
    return dest


def _match_id_from_filename(filename: str) -> int:
    stem = Path(filename).stem
    try:
        return int(stem)
    except ValueError:
        return 0


def build_match_season_map(
    ball_csv: Path = DEFAULT_BALL_CSV,
    chunk_size: int = 120_000,
) -> Dict[int, int]:
    """Map Cricsheet match_id -> IPL season year (same parsing as ball CSV)."""
    from scripts.thesis_data_utils import parse_season_year

    mapping: Dict[int, int] = {}
    if not ball_csv.is_file():
        return mapping
    for chunk in pd.read_csv(ball_csv, chunksize=chunk_size, low_memory=False):
        for match_id, season in chunk.groupby("match_id")["season"].first().items():
            year = parse_season_year(season)
            if year > 0:
                mapping[int(match_id)] = year
    return mapping


def aggregate_wickets_from_zip(
    zip_path: Path,
    match_season_map: Optional[Dict[int, int]] = None,
) -> Dict[str, Dict[int, int]]:
    """bowler name -> season year -> wickets (bowler-credited dismissals only)."""
    index: Dict[str, Dict[int, int]] = defaultdict(lambda: defaultdict(int))
    with zipfile.ZipFile(zip_path) as zf:
        for fn in zf.namelist():
            if not fn.endswith(".json"):
                continue
            with zf.open(fn) as handle:
                match = json.load(handle)
            info = match.get("info", {})
            season = 0
            match_id = _match_id_from_filename(fn)
            if match_season_map and match_id in match_season_map:
                season = int(match_season_map[match_id])
            if season <= 0:
                dates = info.get("dates") or []
                if dates:
                    season = int(str(dates[0])[:4])
            for inn in match.get("innings", []):
                for over in inn.get("overs", []):
                    for delivery in over.get("deliveries", []):
                        bowler = str(delivery.get("bowler") or "").strip()
                        if not bowler:
                            continue
                        for wicket in _delivery_wickets(delivery):
                            kind = str(wicket.get("kind") or "").strip()
                            if kind in DISMISSAL_SKIP:
                                continue
                            index[bowler][season] += 1
    return {bowler: dict(years) for bowler, years in index.items()}


def write_wickets_csv(
    season_index: Dict[str, Dict[int, int]],
    csv_path: Path = DEFAULT_WICKETS_CSV,
) -> None:
    rows = []
    for bowler, years in season_index.items():
        for season, wickets in years.items():
            if season > 0 and wickets > 0:
                rows.append(
                    {"bowler": bowler, "season": int(season), "wickets": int(wickets)}
                )
    csv_path.parent.mkdir(parents=True, exist_ok=True)
    pd.DataFrame(rows).sort_values(["bowler", "season"]).to_csv(csv_path, index=False)


def load_wickets_csv(csv_path: Path = DEFAULT_WICKETS_CSV) -> Dict[str, Dict[int, int]]:
    if not csv_path.is_file():
        return {}
    df = pd.read_csv(csv_path)
    index: Dict[str, Dict[int, int]] = defaultdict(dict)
    for _, row in df.iterrows():
        bowler = str(row["bowler"]).strip()
        season = int(row["season"])
        wickets = int(row["wickets"])
        if bowler and season > 0 and wickets > 0:
            index[bowler][season] = wickets
    return dict(index)


def ensure_wicket_cache(
    zip_path: Path = DEFAULT_ZIP_PATH,
    csv_path: Path = DEFAULT_WICKETS_CSV,
    ball_csv: Path = DEFAULT_BALL_CSV,
    zip_url: str = DEFAULT_ZIP_URL,
    force_rebuild: bool = False,
) -> Dict[str, Dict[int, int]]:
    """Build or load cached bowler season wicket index."""
    global _season_index_cache
    if _season_index_cache is not None and not force_rebuild:
        return _season_index_cache

    needs_build = force_rebuild or not csv_path.is_file()
    if not needs_build and zip_path.is_file() and csv_path.is_file():
        needs_build = zip_path.stat().st_mtime > csv_path.stat().st_mtime

    if needs_build:
        if not zip_path.is_file():
            download_ipl_json_zip(zip_path, zip_url)
        match_season_map = build_match_season_map(ball_csv)
        season_index = aggregate_wickets_from_zip(zip_path, match_season_map)
        write_wickets_csv(season_index, csv_path)
        print(f"Built wicket cache: {len(season_index)} bowlers -> {csv_path}")
    else:
        season_index = load_wickets_csv(csv_path)

    _season_index_cache = season_index
    return season_index


def merge_variant_season_wickets(
    variants: Set[str],
    index: Optional[Dict[str, Dict[int, int]]] = None,
) -> Tuple[Dict[int, int], int]:
    """Return (season -> wickets, career total) for any matching Cricsheet name."""
    if index is None:
        index = ensure_wicket_cache()
    merged: Dict[int, int] = {}
    for variant in variants:
        key = str(variant).strip()
        if not key or key not in index:
            continue
        for year, wickets in index[key].items():
            merged[year] = max(int(merged.get(year, 0)), int(wickets))
    return merged, sum(merged.values())


def lookup_career_wickets(variants: Set[str]) -> int:
    _, total = merge_variant_season_wickets(variants)
    return total


def lookup_season_wickets(variants: Set[str], year: int) -> int:
    season_map, _ = merge_variant_season_wickets(variants)
    return int(season_map.get(int(year), 0))
