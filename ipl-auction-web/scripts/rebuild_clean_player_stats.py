"""
Rebuild web_player_stats from thesis CSVs with strict sanitization.

Sources (D:\\ipl thesis\\):
  - ipl_player_career_stats.csv / ipl_bowling_stats.csv  (authoritative career)
  - ipl_season_stats.csv                                 (player_performance)
  - player_ml_dataset.csv + player_master_dataset.csv    (recent 3Y, value index)
Auction labels: D:\\ipl_2025_auction_players.csv

Usage:
    py -3 scripts/rebuild_clean_player_stats.py
    py -3 scripts/rebuild_clean_player_stats.py --dry-run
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
from scripts.import_thesis_ipl_data import (  # noqa: E402
    DEFAULT_DIR,
    import_player_performance,
    import_venues,
    load_csvs,
    recent_season_totals,
)
from scripts.import_thesis_player_packages import (  # noqa: E402
    load_package_tables,
    ML_FILE,
    MASTER_FILE,
)
from scripts.thesis_data_utils import (  # noqa: E402
    build_db_to_abbrev_map,
    merge_career_stats,
    sanitize_unmapped_legacy_row,
    sanitize_web_player_row,
)

AUCTION_CSV = Path(r"D:\ipl_2025_auction_players.csv")
MATCHES_PER_SEASON = 14


def load_auction_inr(csv_path: Path) -> dict[str, float]:
    from scripts.import_auction_prices_2025 import (  # noqa: E402
        NAME_ALIASES,
        load_auction_prices,
        resolve_csv_name,
    )

    prices_cr = load_auction_prices(csv_path)
    out: dict[str, float] = {}
    for name, cr in prices_cr.items():
        out[name] = cr * 10_000_000.0
    out.update({db: out.get(csv, 0) for db, csv in NAME_ALIASES.items() if csv in prices_cr})
    return out


def rebuild_web_stats(
    conn,
    career_bat,
    career_bowl,
    season_df,
    package_df,
    db_to_abbrev: dict[str, str],
    auction_inr: dict[str, float],
    dry_run: bool,
) -> list[str]:
    bat_idx = career_bat.set_index("batter")
    bowl_idx = career_bowl.set_index("bowler")
    pkg_idx = package_df.set_index("player_name")

    value_scores = package_df["value_score"].dropna()
    lo, hi = float(value_scores.min()), float(value_scores.max())
    span = hi - lo if hi > lo else 1.0

    fixed = []
    for db_name, abbrev in sorted(db_to_abbrev.items()):
        runs = sr = 0
        bat_balls = 0
        if abbrev in bat_idx.index:
            br = bat_idx.loc[abbrev]
            if isinstance(br, pd.DataFrame):
                br = br.iloc[0]
            runs = int(br["runs"])
            sr = float(br["strike_rate"])
            bat_balls = int(br.get("balls") or 0)

        balls_bowled = 0
        economy = 0.0
        if abbrev in bowl_idx.index:
            bw = bowl_idx.loc[abbrev]
            if isinstance(bw, pd.DataFrame):
                bw = bw.iloc[0]
            balls_bowled = int(bw["balls"])
            economy = float(bw["economy"])

        merged = merge_career_stats(runs, sr, balls_bowled, economy)

        seasons = 0
        recent_runs = 0
        consistency = 0.23
        if abbrev in pkg_idx.index:
            pr = pkg_idx.loc[abbrev]
            if isinstance(pr, pd.DataFrame):
                pr = pr.iloc[0]
            seasons = int(float(pr.get("seasons_played") or 0))
            recent_runs = int(pr.get("recent_runs_3_seasons") or 0)
            vs = pr.get("value_score")
            if pd.notna(vs):
                consistency = 0.12 + ((float(vs) - lo) / span) * 0.23

        recent_runs_csv, recent_wkts = recent_season_totals(season_df, abbrev)
        if recent_runs_csv > 0:
            recent_runs = recent_runs_csv

        matches = max(1, seasons * MATCHES_PER_SEASON if seasons else bat_balls // 18)

        row = conn.execute(
            text(
                "SELECT base_price, last_sold_price, estimated_age, years_inactive "
                "FROM web_player_stats WHERE player_name = :n"
            ),
            {"n": db_name},
        ).fetchone()

        base_price = float(row[0] or 2_000_000) if row else 2_000_000
        lsp = float(row[1] or 0) if row else 0
        if db_name in auction_inr and auction_inr[db_name] > 0:
            lsp = auction_inr[db_name]
        elif db_name == "Shahrukh Khan" and auction_inr.get("M Shahrukh Khan"):
            lsp = auction_inr["M Shahrukh Khan"]

        clean = sanitize_web_player_row(
            matches_played=matches,
            total_runs=merged["total_runs"],
            total_wickets=merged["total_wickets"],
            career_strike_rate=merged["career_strike_rate"],
            career_economy=merged["career_economy"],
            recent_runs=recent_runs,
            recent_wickets=recent_wkts,
            last_sold_price=lsp,
            base_price=base_price,
        )

        if dry_run:
            fixed.append(
                f"{db_name}: {clean['matches_played']}M {clean['total_runs']}R "
                f"{clean['total_wickets']}W SR{clean['career_strike_rate']} "
                f"E{clean['career_economy']} recent{clean['recent_runs']}"
            )
            continue

        conn.execute(
            text("""
                UPDATE web_player_stats SET
                    matches_played = :m,
                    total_runs = :r,
                    total_wickets = :w,
                    career_strike_rate = :sr,
                    career_economy = :econ,
                    recent_runs = :rr,
                    recent_wickets = :rw,
                    consistency_metric = :cm,
                    last_sold_price = :lsp,
                    base_price = :bp
                WHERE player_name = :n
            """),
            {
                "n": db_name,
                "m": clean["matches_played"],
                "r": clean["total_runs"],
                "w": clean["total_wickets"],
                "sr": clean["career_strike_rate"],
                "econ": clean["career_economy"],
                "rr": clean["recent_runs"],
                "rw": clean["recent_wickets"],
                "cm": round(consistency, 4),
                "lsp": clean["last_sold_price"] if clean["last_sold_price"] > 0 else None,
                "bp": clean["base_price"],
            },
        )

    if not dry_run:
        conn.commit()
    return fixed


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--data-dir", type=Path, default=DEFAULT_DIR)
    parser.add_argument("--auction-csv", type=Path, default=AUCTION_CSV)
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args()

    career_bat, career_bowl, season_df, venues_df = load_csvs(args.data_dir)
    package_df, _ = load_package_tables(args.data_dir)
    auction_inr = load_auction_inr(args.auction_csv) if args.auction_csv.is_file() else {}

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
    )
    unmapped = [n for n in db_names if n not in db_to_abbrev]
    print(f"Mapped {len(db_to_abbrev)}/{len(db_names)} players")

    with engine.connect() as conn:
        if not args.dry_run:
            import_venues(conn, venues_df, dry_run=False)
        samples = rebuild_web_stats(
            conn,
            career_bat,
            career_bowl,
            season_df,
            package_df,
            db_to_abbrev,
            auction_inr,
            args.dry_run,
        )
        if not args.dry_run:
            import_player_performance(conn, season_df, db_to_abbrev, dry_run=False)

    print(f"\nSanitized {len(samples)} mapped players")
    for line in samples[:12]:
        print(" ", line)
    if len(samples) > 12:
        print(f"  ... and {len(samples) - 12} more")

    if unmapped:
        print("\nUnmapped (sanitized in-place only):", ", ".join(unmapped))
        if not args.dry_run:
            with engine.connect() as conn:
                for db_name in unmapped:
                    row = conn.execute(
                        text("SELECT * FROM web_player_stats WHERE player_name = :n"),
                        {"n": db_name},
                    ).fetchone()
                    if not row:
                        continue
                    m = row._mapping
                    clean = sanitize_unmapped_legacy_row(
                        matches_played=int(m["matches_played"] or 0),
                        total_runs=int(m["total_runs"] or 0),
                        total_wickets=int(m["total_wickets"] or 0),
                        career_strike_rate=float(m["career_strike_rate"] or 0),
                        career_economy=float(m["career_economy"] or 0),
                        recent_runs=int(m["recent_runs"] or 0),
                        recent_wickets=int(m["recent_wickets"] or 0),
                        last_sold_price=float(m["last_sold_price"] or 0),
                        base_price=float(m["base_price"] or 2_000_000),
                    )
                    conn.execute(
                        text("""
                            UPDATE web_player_stats SET
                                matches_played = :m, total_runs = :r, total_wickets = :w,
                                career_strike_rate = :sr, career_economy = :econ,
                                recent_runs = :rr, recent_wickets = :rw,
                                last_sold_price = :lsp, base_price = :bp
                            WHERE player_name = :n
                        """),
                        {
                            "n": db_name,
                            "m": clean["matches_played"],
                            "r": clean["total_runs"],
                            "w": clean["total_wickets"],
                            "sr": clean["career_strike_rate"],
                            "econ": clean["career_economy"],
                            "rr": clean["recent_runs"],
                            "rw": clean["recent_wickets"],
                            "lsp": clean["last_sold_price"] or None,
                            "bp": clean["base_price"],
                        },
                    )
                conn.commit()

    if not args.dry_run:
        print("\nSyncing IPL teams, match counts, and player styles...")
        from scripts.sync_player_realism import main as sync_realism  # noqa: E402

        sync_realism()
        refresh_similarity_engine()
        print("\nRetraining ML on clean data...")
        import ml_model  # noqa: E402

        ml_model.train_performance_model(engine)
        print("Done. Restart Flask: py -3 app.py")


if __name__ == "__main__":
    main()
