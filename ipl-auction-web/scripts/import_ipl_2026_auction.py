"""
Clean IPL 2026 auction Excel and load into PostgreSQL + CSV.

Usage:
    py -3 scripts/import_ipl_2026_auction.py
    py -3 scripts/import_ipl_2026_auction.py --excel "D:\\IPL_2026_Auction_Cleaned.xlsx"
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import auction_2026_pool as a26  # noqa: E402
from app import engine  # noqa: E402


def main():
    parser = argparse.ArgumentParser(description="Import IPL 2026 auction players")
    parser.add_argument("--excel", type=Path, default=a26.DEFAULT_EXCEL)
    parser.add_argument("--csv", type=Path, default=a26.DEFAULT_CLEAN_CSV)
    args = parser.parse_args()

    df = a26.parse_excel(args.excel)
    summary = a26.auction_status_summary(df)
    print(f"Parsed {len(df)} players from {args.excel}")
    print(f"  Sold (price in sheet): {summary.get('sold', 0)}")
    print(f"  Retained: {summary.get('retained', 0)}")
    print(f"  In 2026 squad (Cricsheet, no price in sheet): {summary.get('squad_2026', 0)}")
    print(f"  Unsold: {summary.get('unsold', 0)}")
    print(f"  Total with team: {summary.get('with_team', 0)}")

    args.csv.parent.mkdir(parents=True, exist_ok=True)
    df.to_csv(args.csv, index=False)
    print(f"Clean CSV -> {args.csv}")

    n = a26.sync_dataframe_to_db(df, engine)
    print(f"PostgreSQL table '{a26.DB_TABLE}' -> {n} rows")


if __name__ == "__main__":
    main()
