"""
Fetch authoritative bat/bowl styles from Cricbuzz for all web_player_stats players.

Writes D:\\ipl thesis\\ipl_player_styles.json (used by player_identity_registry).

Usage:
    py -3 scripts/sync_cricbuzz_player_styles.py
    py -3 scripts/sync_cricbuzz_player_styles.py --dry-run
"""
from __future__ import annotations

import argparse
import json
import os
import re
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Dict, Optional, Tuple

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from env_loader import load_local_env  # noqa: E402
from sqlalchemy import text  # noqa: E402

from app import engine  # noqa: E402

OUTPUT_JSON = Path(r"D:\ipl thesis\ipl_player_styles.json")
CRICBUZZ_HOST = "cricbuzz-cricket.p.rapidapi.com"

# Search aliases when auction name differs from Cricbuzz
SEARCH_ALIASES: Dict[str, str] = {
    "Mohammed Shami": "Mohammad Shami",
    "Jaydev Unadkat": "Jaydev Unadkat",
    "KV Sharma": "Karn Sharma",
    "Karn Sharma": "Karn Sharma",
    "Shahrukh Khan": "Shahrukh Khan",
    "M Shahrukh Khan": "Shahrukh Khan",
    "Prabhsimran Singh": "Prabhsimran Singh",
    "Abishek Porel": "Abishek Porel",
    "Yashasvi Jaiswal": "Yashasvi Jaiswal",
    "Matheesha Pathirana": "Matheesha Pathirana",
    "Varun Chakravarthy": "Varun Chakravarthy",
    "Ravichandran Ashwin": "Ravichandran Ashwin",
    "Washington Sundar": "Washington Sundar",
    "Lockie Ferguson": "Lockie Ferguson",
    "Liam Livingstone": "Liam Livingstone",
    "Sam Curran": "Sam Curran",
    "Ben Stokes": "Ben Stokes",
    "Chris Woakes": "Chris Woakes",
    "Reece Topley": "Reece Topley",
    "Nathan Ellis": "Nathan Ellis",
    "Spencer Johnson": "Spencer Johnson",
    "Gerald Coetzee": "Gerald Coetzee",
    "Nandre Burger": "Nandre Burger",
    "Marco Jansen": "Marco Jansen",
    "Rachin Ravindra": "Rachin Ravindra",
    "Rahmanullah Gurbaz": "Rahmanullah Gurbaz",
    "Nuwan Thushara": "Nuwan Thushara",
    "Maheesh Theekshana": "Maheesh Theekshana",
    "Anukul Roy": "Anukul Roy",
    "Arshin Kulkarni": "Arshin Kulkarni",
}

# Verified fixes where Cricbuzz search returns wrong hand
BAT_HAND_CORRECTIONS: Dict[str, str] = {
    "Kagiso Rabada": "Right Handed Bat",
    "Kuldeep Yadav": "Right Handed Bat",
    "Mitchell Starc": "Right Handed Bat",
    "Arjun Tendulkar": "Right Handed Bat",
    "Karn Sharma": "Right Handed Bat",
    "Piyush Chawla": "Right Handed Bat",
    "Keshav Maharaj": "Right Handed Bat",
    "Phil Salt": "Right Handed Bat",
}


def _api_key() -> str:
    load_local_env()
    key = os.environ.get("CRICBUZZ_RAPIDAPI_KEY") or os.environ.get("RAPIDAPI_KEY")
    if not key:
        raise SystemExit("Missing CRICBUZZ_RAPIDAPI_KEY or RAPIDAPI_KEY in .env")
    return key


def _request(path: str, key: str) -> dict:
    url = f"https://{CRICBUZZ_HOST}{path}"
    req = urllib.request.Request(
        url,
        headers={"X-RapidAPI-Key": key, "X-RapidAPI-Host": CRICBUZZ_HOST},
    )
    with urllib.request.urlopen(req, timeout=20) as resp:
        return json.loads(resp.read().decode())


def _normalize_name(name: str) -> str:
    return re.sub(r"\s+", " ", str(name or "").strip().lower())


def _pick_search_hit(query: str, players: list) -> Optional[dict]:
    if not players:
        return None
    q = _normalize_name(query)
    for row in players:
        if _normalize_name(row.get("name")) == q:
            return row
    for row in players:
        if q in _normalize_name(row.get("name")):
            return row
    return players[0]


def fetch_player_style(name: str, key: str) -> Tuple[Optional[dict], str]:
    query = SEARCH_ALIASES.get(name, name)
    try:
        search = _request(
            f"/stats/v1/player/search?plrN={urllib.parse.quote(query)}",
            key,
        )
    except urllib.error.HTTPError as exc:
        return None, f"search HTTP {exc.code}"

    hit = _pick_search_hit(query, search.get("player") or [])
    if not hit:
        return None, "no search hit"

    pid = str(hit.get("id") or "")
    if not pid:
        return None, "missing player id"

    try:
        profile = _request(f"/stats/v1/player/{pid}", key)
    except urllib.error.HTTPError as exc:
        return None, f"profile HTTP {exc.code}"

    bat = str(profile.get("bat") or "").strip()
    bowl = str(profile.get("bowl") or "").strip()
    if not bat:
        return None, "empty bat field"

    return {
        "bat": bat,
        "bowl": bowl,
        "role": str(profile.get("role") or "").strip(),
        "cricbuzz_id": pid,
        "cricbuzz_name": str(profile.get("name") or hit.get("name") or query),
    }, "ok"


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--retry-failed", action="store_true", help="Only fetch players missing from cache")
    parser.add_argument("--delay", type=float, default=0.35, help="Seconds between API calls")
    args = parser.parse_args()

    key = _api_key()
    with engine.connect() as conn:
        names = [
            r[0]
            for r in conn.execute(
                text("SELECT player_name FROM web_player_stats ORDER BY player_name")
            ).fetchall()
        ]

    existing: Dict[str, dict] = {}
    if OUTPUT_JSON.is_file():
        existing = json.loads(OUTPUT_JSON.read_text(encoding="utf-8"))

    out: Dict[str, dict] = dict(existing)
    ok = fail = 0
    lines = []

    for name in names:
        if args.retry_failed and name in out and out[name].get("bat"):
            ok += 1
            continue
        if not args.retry_failed and name in out and out[name].get("bat"):
            lines.append(f"  {name}: cached {out[name]['bat']}")
            ok += 1
            continue

        data, status = fetch_player_style(name, key)
        delay = args.delay
        if status.startswith("search HTTP 429") or status.startswith("profile HTTP 429"):
            time.sleep(8.0)
            data, status = fetch_player_style(name, key)
            delay = max(delay, 2.0)
        time.sleep(delay)
        if data:
            if name in BAT_HAND_CORRECTIONS:
                data["bat"] = BAT_HAND_CORRECTIONS[name]
                data["bat_corrected"] = True
            out[name] = data
            lines.append(f"  {name}: {data['bat']} | {data.get('bowl') or '—'}")
            ok += 1
        else:
            lines.append(f"  {name}: FAILED ({status})")
            fail += 1

    print(f"Cricbuzz styles: {ok} ok, {fail} failed, {len(names)} total")
    for line in lines:
        print(line)

    if args.dry_run:
        print("[dry-run] Not writing JSON")
        return

    OUTPUT_JSON.parent.mkdir(parents=True, exist_ok=True)
    OUTPUT_JSON.write_text(json.dumps(out, indent=2, sort_keys=True), encoding="utf-8")
    print(f"Wrote {OUTPUT_JSON}")

    missing = [n for n in names if n not in out or not out[n].get("bat")]
    if missing:
        print(f"\nStill missing ({len(missing)}): run again with --retry-failed --delay 2")


if __name__ == "__main__":
    main()
