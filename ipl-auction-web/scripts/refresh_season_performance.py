"""Rebuild player_performance with batting + bowling per season."""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import pandas as pd  # noqa: E402
from sqlalchemy import text  # noqa: E402

from app import engine  # noqa: E402
from scripts.import_thesis_ipl_data import (  # noqa: E402
    DEFAULT_DIR,
    import_player_performance,
    load_csvs,
)
from scripts.thesis_data_utils import build_db_to_abbrev_map  # noqa: E402


def main():
    career_bat, career_bowl, season_df, _ = load_csvs(DEFAULT_DIR)
    package = pd.read_csv(DEFAULT_DIR / "player_ml_dataset.csv")

    with engine.connect() as conn:
        db_names = [
            r[0]
            for r in conn.execute(
                text("SELECT player_name FROM web_player_stats ORDER BY player_name")
            ).fetchall()
        ]
        db_to_abbrev = build_db_to_abbrev_map(
            db_names,
            career_bat["batter"].tolist(),
            career_bowl["bowler"].tolist(),
            extra_abbrevs=package["player_name"].tolist(),
        )
        import_player_performance(
            conn, season_df, db_to_abbrev, dry_run=False, data_dir=DEFAULT_DIR
        )
    print("Season performance table refreshed with bowling + batting.")


if __name__ == "__main__":
    main()
