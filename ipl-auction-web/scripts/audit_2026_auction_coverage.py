"""
Audit IPL 2026 auction Excel coverage vs Cricsheet 2026 squads.

Usage:
    py -3 scripts/audit_2026_auction_coverage.py
"""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import auction_2026_pool as a26  # noqa: E402

DEFAULT_OUT = Path(r"D:\ipl thesis\ipl_2026_auction_gaps.csv")


def main():
    df = a26.parse_excel()
    summary = a26.auction_status_summary(df)
    print("IPL 2026 auction source audit")
    print(f"  Excel file: {a26.DEFAULT_EXCEL}")
    print(f"  Players: {len(df)}")
    for key in ("sold", "retained", "squad_2026", "unsold", "with_team", "with_sold_price"):
        print(f"  {key}: {summary.get(key, 0)}")

    gaps = df[df["auction_status"].isin(["unsold"])].copy()
    gaps.to_csv(DEFAULT_OUT, index=False)
    print(f"\nUnsold-only rows written -> {DEFAULT_OUT}")
    print(
        "\nNote: The Excel sheet only has franchise + sold price on rows where "
        "columns Q/R (team/sold) are filled. Re-export with all sold players "
        "if counts look low."
    )


if __name__ == "__main__":
    main()
