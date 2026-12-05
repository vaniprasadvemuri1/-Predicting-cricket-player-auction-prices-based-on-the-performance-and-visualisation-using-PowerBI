"""
Import IPL 2025 auction/retention prices from ipl_2025_auction_players.csv
into web_player_stats.last_sold_price (full INR: Crores × 10,000,000).

Usage:
    py -3 scripts/import_auction_prices_2025.py
    py -3 scripts/import_auction_prices_2025.py --csv "D:\\ipl_2025_auction_players.csv"
"""
import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import pandas as pd  # noqa: E402
from sqlalchemy import text  # noqa: E402

from app import engine, refresh_similarity_engine  # noqa: E402

DEFAULT_CSV = Path(r"D:\ipl_2025_auction_players.csv")

# DB name -> CSV Players column (only when spelling differs)
NAME_ALIASES = {
    "Shahrukh Khan": "M Shahrukh Khan",
}


def parse_sold_cr(value) -> float | None:
    if value is None or (isinstance(value, float) and pd.isna(value)):
        return None
    s = str(value).strip()
    if not s or s.lower() in ("unsold", "-", "na", "n/a"):
        return None
    try:
        cr = float(s)
        return cr if cr > 0 else None
    except ValueError:
        return None


def load_auction_prices(csv_path: Path) -> dict[str, float]:
    df = pd.read_csv(csv_path)
    col_player = "Players" if "Players" in df.columns else "player_name"
    col_sold = "Sold" if "Sold" in df.columns else "last_sold_price_inr"
    prices: dict[str, float] = {}
    for _, row in df.iterrows():
        name = str(row[col_player]).strip()
        cr = parse_sold_cr(row[col_sold])
        if name and cr is not None:
            prices[name] = cr
    return prices


def resolve_csv_name(db_name: str, prices: dict[str, float]) -> str | None:
    if db_name in prices:
        return db_name
    alias = NAME_ALIASES.get(db_name)
    if alias and alias in prices:
        return alias
    return None


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--csv", type=Path, default=DEFAULT_CSV)
    args = parser.parse_args()
    if not args.csv.is_file():
        print(f"ERROR: CSV not found: {args.csv}")
        sys.exit(1)

    prices = load_auction_prices(args.csv)
    print(f"Loaded {len(prices)} sold prices from {args.csv}")

    updated, skipped, missing = 0, 0, []
    with engine.connect() as conn:
        rows = conn.execute(
            text("SELECT player_name FROM web_player_stats ORDER BY player_name")
        ).fetchall()
        for (db_name,) in rows:
            csv_name = resolve_csv_name(db_name, prices)
            if not csv_name:
                missing.append(db_name)
                continue
            inr = prices[csv_name] * 10_000_000
            conn.execute(
                text(
                    "UPDATE web_player_stats SET last_sold_price = :p "
                    "WHERE player_name = :n"
                ),
                {"p": inr, "n": db_name},
            )
            updated += 1
        conn.commit()

    refresh_similarity_engine()
    print(f"Updated last_sold_price for {updated} players.")
    if missing:
        print(f"No 2025 price in CSV for {len(missing)} DB players (kept previous value):")
        for n in missing:
            print(f"  - {n}")


if __name__ == "__main__":
    main()
