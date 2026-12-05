"""
Import thesis package CSVs (pre-merged career + season features) into web_player_stats.

Files (default: D:\\ipl thesis\\):
  - player_ml_dataset.csv     — ML-ready batting/season features (805 players)
  - player_master_dataset.csv — same stats + value_score + bowling balls (balls_y)

Use after or instead of partial fields from ipl_player_career_stats / ipl_bowling_stats.
Wicket counts in these CSVs are always 0; wickets are estimated from balls_y (master).

Usage:
    py -3 scripts/import_thesis_player_packages.py
    py -3 scripts/import_thesis_player_packages.py --dry-run
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import pandas as pd  # noqa: E402
from sqlalchemy import text  # noqa: E402

from app import engine, refresh_similarity_engine  # noqa: E402
from scripts.thesis_data_utils import (  # noqa: E402
    build_db_to_abbrev_map,
    sanitize_web_player_row,
)

DEFAULT_DIR = Path(r"D:\ipl thesis")
ML_FILE = "player_ml_dataset.csv"
MASTER_FILE = "player_master_dataset.csv"
MATCHES_PER_SEASON = 14


def load_package_tables(data_dir: Path) -> tuple[pd.DataFrame, pd.DataFrame]:
    ml_path = data_dir / ML_FILE
    master_path = data_dir / MASTER_FILE
    if not ml_path.is_file():
        raise FileNotFoundError(ml_path)
    if not master_path.is_file():
        raise FileNotFoundError(master_path)

    ml = pd.read_csv(ml_path)
    master = pd.read_csv(master_path)

    required_ml = {
        "player_name",
        "runs",
        "strike_rate",
        "economy",
        "seasons_played",
        "recent_runs_3_seasons",
    }
    missing = required_ml - set(ml.columns)
    if missing:
        raise ValueError(f"{ML_FILE} missing columns: {sorted(missing)}")

    if "value_score" not in master.columns or "balls_y" not in master.columns:
        raise ValueError(f"{MASTER_FILE} needs value_score and balls_y")

    master_slim = master[["player_name", "value_score", "balls_y"]].copy()
    merged = ml.merge(master_slim, on="player_name", how="left")
    return merged, ml


def import_web_stats_from_packages(
    conn,
    package_df: pd.DataFrame,
    db_to_abbrev: dict[str, str],
    dry_run: bool,
) -> None:
    idx = package_df.set_index("player_name")
    value_scores = package_df["value_score"].dropna()
    consistency_by_abbrev = {}
    if len(value_scores) > 0:
        lo, hi = float(value_scores.min()), float(value_scores.max())
        span = hi - lo if hi > lo else 1.0
        for _, prow in package_df.iterrows():
            vs = prow.get("value_score")
            if pd.isna(vs):
                continue
            ab = str(prow["player_name"])
            consistency_by_abbrev[ab] = 0.12 + ((float(vs) - lo) / span) * 0.23

    updated = 0
    report = []

    for db_name, abbrev in sorted(db_to_abbrev.items()):
        if abbrev not in idx.index:
            continue
        row = idx.loc[abbrev]
        if isinstance(row, pd.DataFrame):
            row = row.iloc[0]

        cur = conn.execute(
            text(
                "SELECT matches_played, total_runs, total_wickets, career_strike_rate, "
                "career_economy, recent_wickets, last_sold_price, base_price, "
                "consistency_metric FROM web_player_stats WHERE player_name = :n"
            ),
            {"n": db_name},
        ).fetchone()
        if not cur:
            continue

        recent_runs = int(row["recent_runs_3_seasons"] or 0)
        consistency = consistency_by_abbrev.get(abbrev, float(cur[8] or 0.23))

        clean = sanitize_web_player_row(
            matches_played=int(cur[0] or 0),
            total_runs=int(cur[1] or 0),
            total_wickets=int(cur[2] or 0),
            career_strike_rate=float(cur[3] or 0),
            career_economy=float(cur[4] or 0),
            recent_runs=recent_runs,
            recent_wickets=int(cur[5] or 0),
            last_sold_price=float(cur[6] or 0),
            base_price=float(cur[7] or 2_000_000),
        )

        if dry_run:
            report.append(
                (
                    db_name,
                    clean["matches_played"],
                    clean["total_runs"],
                    clean["total_wickets"],
                    clean["career_strike_rate"],
                    clean["career_economy"],
                    recent_runs,
                    consistency,
                )
            )
            continue

        conn.execute(
            text("""
                UPDATE web_player_stats SET
                    recent_runs = :rr,
                    recent_wickets = :rw,
                    consistency_metric = :cm,
                    matches_played = :m,
                    total_runs = :r,
                    total_wickets = :w,
                    career_strike_rate = :sr,
                    career_economy = :econ,
                    last_sold_price = :lsp,
                    base_price = :bp
                WHERE player_name = :n
            """),
            {
                "n": db_name,
                "rr": clean["recent_runs"],
                "rw": clean["recent_wickets"],
                "cm": round(consistency, 4),
                "m": clean["matches_played"],
                "r": clean["total_runs"],
                "w": clean["total_wickets"],
                "sr": clean["career_strike_rate"],
                "econ": clean["career_economy"],
                "lsp": clean["last_sold_price"] if clean["last_sold_price"] > 0 else None,
                "bp": clean["base_price"],
            },
        )
        updated += 1

    if dry_run:
        print("Sample package import (first 8):")
        for line in report[:8]:
            print(
                f"  {line[0]}: {line[1]}M {line[2]}R {line[3]}W "
                f"SR{line[4]} Econ{line[5]} recent{line[6]} cons{line[7]:.3f}"
            )
        print(f"[dry-run] Would update {len(report)} players from thesis package CSVs")
        return

    conn.commit()
    print(
        f"Updated web_player_stats for {updated} players from "
        f"{ML_FILE} + {MASTER_FILE}"
    )


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--data-dir", type=Path, default=DEFAULT_DIR)
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args()

    if not args.data_dir.is_dir():
        print(f"ERROR: data dir not found: {args.data_dir}")
        sys.exit(1)

    package_df, ml_df = load_package_tables(args.data_dir)
    print(
        f"Loaded {len(ml_df)} rows from {ML_FILE}, "
        f"merged value_score/balls_y from {MASTER_FILE}"
    )

    with engine.connect() as conn:
        db_names = [
            r[0]
            for r in conn.execute(
                text("SELECT player_name FROM web_player_stats ORDER BY player_name")
            ).fetchall()
        ]

    db_to_abbrev = build_db_to_abbrev_map(
        db_names,
        package_df["player_name"].tolist(),
        package_df["player_name"].tolist(),
    )
    unmapped = [n for n in db_names if n not in db_to_abbrev]
    print(f"Mapped {len(db_to_abbrev)}/{len(db_names)} players to package CSV names")
    if unmapped:
        print("Unmapped (unchanged):", ", ".join(unmapped))

    with engine.connect() as conn:
        import_web_stats_from_packages(conn, package_df, db_to_abbrev, args.dry_run)

    if not args.dry_run:
        refresh_similarity_engine()
        print("\nDone. Run: py -3 scripts/train_ml_model.py  then restart Flask.")


if __name__ == "__main__":
    main()
