"""Audit IPL realism coverage for all web_player_stats."""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from sqlalchemy import text
from app import engine

with engine.connect() as c:
    total = c.execute(text("SELECT COUNT(*) FROM web_player_stats")).scalar()
    no_teams = c.execute(
        text(
            "SELECT COUNT(*) FROM web_player_stats "
            "WHERE ipl_teams IS NULL OR TRIM(ipl_teams) = ''"
        )
    ).scalar()
    no_ipl_m = c.execute(
        text("SELECT COUNT(*) FROM web_player_stats WHERE ipl_matches = 0")
    ).scalar()
    missing = c.execute(
        text(
            "SELECT player_name, ipl_teams, ipl_matches "
            "FROM web_player_stats WHERE ipl_matches = 0 ORDER BY player_name"
        )
    ).fetchall()
    lhb = c.execute(
        text("SELECT COUNT(*) FROM players WHERE bat_style ILIKE '%left-hand%'")
    ).scalar()
    print(
        f"total={total} no_teams={no_teams} no_ipl_matches={no_ipl_m} lhb_in_db={lhb}"
    )
    print("Players with 0 IPL matches (auction/season fallback):")
    for r in missing:
        print(f"  {r[0]} | teams={r[1]!r} | ipl_m={r[2]}")
