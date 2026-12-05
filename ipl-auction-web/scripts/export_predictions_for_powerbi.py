"""
Export all 150 auction players with ML predictions, roles, and performance stats
for Power BI — no auction simulation required.

Runs the same prediction pipeline as the price predictor, validates every row,
then writes the CSV.

Usage:
    py -3 scripts/export_predictions_for_powerbi.py
    py -3 scripts/export_predictions_for_powerbi.py --out "D:\\ipl thesis\\powerbi_player_predictions.csv"
"""
from __future__ import annotations

import argparse
import csv
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from sqlalchemy import text  # noqa: E402

import player_role_registry as prr  # noqa: E402

DEFAULT_OUT = Path(r"D:\ipl thesis\powerbi_player_predictions.csv")
DB_TABLE = "powerbi_player_predictions"

EXPORT_COLUMNS = [
    "player_name",
    "role_label",
    "archetype",
    "allrounder_subtype",
    "auction_type",
    "bat_style",
    "bowl_style",
    "matches_played",
    "ipl_matches",
    "total_runs",
    "total_wickets",
    "career_strike_rate",
    "career_economy",
    "recent_runs",
    "recent_wickets",
    "runs_per_match",
    "wickets_per_match",
    "bat_score",
    "bowl_score",
    "performance_index",
    "value_index",
    "consistency_metric",
    "estimated_age",
    "ipl_teams",
    "base_price_cr",
    "last_sold_price_cr",
    "predicted_ml_cr",
    "predicted_final_cr",
    "price_vs_last_sold_cr",
    "price_error_pct",
    "confidence_pct",
    "confidence_label",
    "prediction_ready",
]


def _validate_row(row: dict[str, Any]) -> list[str]:
    """Return list of validation errors for one export row."""
    errors: list[str] = []
    name = row.get("player_name") or "?"
    if not row.get("role_label"):
        errors.append(f"{name}: missing role_label")
    if row.get("archetype") not in ("batter", "bowler", "allrounder"):
        errors.append(f"{name}: invalid archetype {row.get('archetype')!r}")
    pred_ml = float(row.get("predicted_ml_cr") or 0)
    pred_final = float(row.get("predicted_final_cr") or 0)
    if pred_ml <= 0:
        errors.append(f"{name}: predicted_ml_cr not computed")
    if pred_final <= 0:
        errors.append(f"{name}: predicted_final_cr not computed")
    if not row.get("confidence_pct"):
        errors.append(f"{name}: missing confidence_pct")
    return errors


def build_export_rows(*, strict: bool = True) -> list[dict]:
    """
    Build verified export rows for all players in web_player_stats.
    Raises RuntimeError if ML model missing or any prediction fails (strict=True).
    """
    from app import (  # noqa: E402
        build_player_predict_view,
        calculate_performance_index,
        engine,
        inr_to_cr,
        model,
        MODEL_STATUS,
    )

    if model is None:
        raise RuntimeError("ML model is not loaded — cannot export predictions.")

    rows_out: list[dict] = []
    failures: list[str] = []

    with engine.connect() as conn:
        db_rows = conn.execute(
            text("SELECT * FROM web_player_stats ORDER BY player_name")
        ).fetchall()

    expected = len(db_rows)
    for row in db_rows:
        name = row.player_name
        view = build_player_predict_view(name, player_row=row, use_ollama=False)
        if not view:
            failures.append(f"{name}: build_player_predict_view returned empty")
            continue

        data = view.get("data") or {}
        meta = view.get("prediction_meta") or {}
        matches = max(1, int(data.get("matches", 0) or 0))
        last_cr = float(view.get("previous_market_cr") or 0)
        pred_final = float(view.get("prediction_cr") or 0)
        pred_ml = float(meta.get("raw_ml_cr") or meta.get("ml_cr") or pred_final)
        delta = round(pred_final - last_cr, 2) if last_cr > 0 else ""
        err_pct = ""
        if last_cr > 0:
            err_pct = round(((pred_final - last_cr) / last_cr) * 100.0, 1)

        export_row = {
            "player_name": name,
            "role_label": view.get("role_label") or view.get("display_role") or "",
            "archetype": view.get("archetype") or "",
            "allrounder_subtype": view.get("allrounder_subtype") or "",
            "auction_type": prr.auction_type(name),
            "bat_style": view.get("bat_style") or "",
            "bowl_style": view.get("bowl_style") or "",
            "matches_played": int(data.get("matches", 0) or 0),
            "ipl_matches": int(data.get("ipl_matches", 0) or 0),
            "total_runs": int(data.get("runs", 0) or 0),
            "total_wickets": int(data.get("wickets", 0) or 0),
            "career_strike_rate": round(float(data.get("strike_rate", 0) or 0), 2),
            "career_economy": round(float(data.get("economy", 0) or 0), 2),
            "recent_runs": int(data.get("recent_runs", 0) or 0),
            "recent_wickets": int(data.get("recent_wickets", 0) or 0),
            "runs_per_match": round(int(data.get("runs", 0) or 0) / matches, 2),
            "wickets_per_match": round(int(data.get("wickets", 0) or 0) / matches, 2),
            "bat_score": view.get("bat_score") or "",
            "bowl_score": view.get("bowl_score") or "",
            "performance_index": calculate_performance_index(
                {**data, "archetype": view.get("archetype")}
            ),
            "value_index": view.get("value_index") or "",
            "consistency_metric": round(float(data.get("consistency", 0) or 0), 4),
            "estimated_age": int(view.get("estimated_age") or 0),
            "ipl_teams": getattr(row, "ipl_teams", None) or "",
            "base_price_cr": inr_to_cr(float(data.get("base_price", 0) or 0)),
            "last_sold_price_cr": last_cr,
            "predicted_ml_cr": round(pred_ml, 2),
            "predicted_final_cr": round(pred_final, 2),
            "price_vs_last_sold_cr": delta,
            "price_error_pct": err_pct,
            "confidence_pct": meta.get("confidence_pct", ""),
            "confidence_label": meta.get("confidence_label", ""),
            "prediction_ready": "yes",
        }
        row_errors = _validate_row(export_row)
        if row_errors:
            failures.extend(row_errors)
        rows_out.append(export_row)

    if len(rows_out) != expected:
        failures.append(f"expected {expected} players, got {len(rows_out)}")

    if strict and failures:
        sample = "\n  - ".join(failures[:8])
        extra = f"\n  ... and {len(failures) - 8} more" if len(failures) > 8 else ""
        raise RuntimeError(
            f"Prediction export validation failed ({len(failures)} issues):\n  - {sample}{extra}"
        )

    if not failures:
        print(f"All {len(rows_out)} predictions verified (model: {MODEL_STATUS}).")

    return rows_out


def _empty_to_none(val):
    if val == "" or val is None:
        return None
    return val


def ensure_powerbi_table(conn) -> None:
    conn.execute(
        text(
            f"""
            CREATE TABLE IF NOT EXISTS {DB_TABLE} (
                player_name TEXT PRIMARY KEY,
                role_label TEXT NOT NULL,
                archetype TEXT NOT NULL,
                allrounder_subtype TEXT,
                auction_type TEXT,
                bat_style TEXT,
                bowl_style TEXT,
                matches_played INTEGER NOT NULL DEFAULT 0,
                ipl_matches INTEGER NOT NULL DEFAULT 0,
                total_runs INTEGER NOT NULL DEFAULT 0,
                total_wickets INTEGER NOT NULL DEFAULT 0,
                career_strike_rate NUMERIC(8,2) NOT NULL DEFAULT 0,
                career_economy NUMERIC(8,2) NOT NULL DEFAULT 0,
                recent_runs INTEGER NOT NULL DEFAULT 0,
                recent_wickets INTEGER NOT NULL DEFAULT 0,
                runs_per_match NUMERIC(8,2) NOT NULL DEFAULT 0,
                wickets_per_match NUMERIC(8,2) NOT NULL DEFAULT 0,
                bat_score NUMERIC(8,2),
                bowl_score NUMERIC(8,2),
                performance_index NUMERIC(8,2) NOT NULL DEFAULT 0,
                value_index INTEGER,
                consistency_metric NUMERIC(8,4) NOT NULL DEFAULT 0,
                estimated_age INTEGER NOT NULL DEFAULT 0,
                ipl_teams TEXT,
                base_price_cr NUMERIC(10,2) NOT NULL DEFAULT 0,
                last_sold_price_cr NUMERIC(10,2) NOT NULL DEFAULT 0,
                predicted_ml_cr NUMERIC(10,2) NOT NULL DEFAULT 0,
                predicted_final_cr NUMERIC(10,2) NOT NULL DEFAULT 0,
                price_vs_last_sold_cr NUMERIC(10,2),
                price_error_pct NUMERIC(8,2),
                confidence_pct INTEGER,
                confidence_label TEXT,
                prediction_ready TEXT NOT NULL DEFAULT 'yes',
                exported_at TIMESTAMP NOT NULL DEFAULT NOW()
            )
            """
        )
    )
    conn.commit()


def sync_to_database(rows: list[dict]) -> int:
    """Write verified export rows into PostgreSQL for Power BI Navigator."""
    from app import engine  # noqa: E402

    insert_sql = text(
        f"""
        INSERT INTO {DB_TABLE} (
            player_name, role_label, archetype, allrounder_subtype, auction_type,
            bat_style, bowl_style, matches_played, ipl_matches, total_runs,
            total_wickets, career_strike_rate, career_economy, recent_runs,
            recent_wickets, runs_per_match, wickets_per_match, bat_score,
            bowl_score, performance_index, value_index, consistency_metric,
            estimated_age, ipl_teams, base_price_cr, last_sold_price_cr,
            predicted_ml_cr, predicted_final_cr, price_vs_last_sold_cr,
            price_error_pct, confidence_pct, confidence_label, prediction_ready,
            exported_at
        ) VALUES (
            :player_name, :role_label, :archetype, :allrounder_subtype, :auction_type,
            :bat_style, :bowl_style, :matches_played, :ipl_matches, :total_runs,
            :total_wickets, :career_strike_rate, :career_economy, :recent_runs,
            :recent_wickets, :runs_per_match, :wickets_per_match, :bat_score,
            :bowl_score, :performance_index, :value_index, :consistency_metric,
            :estimated_age, :ipl_teams, :base_price_cr, :last_sold_price_cr,
            :predicted_ml_cr, :predicted_final_cr, :price_vs_last_sold_cr,
            :price_error_pct, :confidence_pct, :confidence_label, :prediction_ready,
            NOW()
        )
        ON CONFLICT (player_name) DO UPDATE SET
            role_label = EXCLUDED.role_label,
            archetype = EXCLUDED.archetype,
            allrounder_subtype = EXCLUDED.allrounder_subtype,
            auction_type = EXCLUDED.auction_type,
            bat_style = EXCLUDED.bat_style,
            bowl_style = EXCLUDED.bowl_style,
            matches_played = EXCLUDED.matches_played,
            ipl_matches = EXCLUDED.ipl_matches,
            total_runs = EXCLUDED.total_runs,
            total_wickets = EXCLUDED.total_wickets,
            career_strike_rate = EXCLUDED.career_strike_rate,
            career_economy = EXCLUDED.career_economy,
            recent_runs = EXCLUDED.recent_runs,
            recent_wickets = EXCLUDED.recent_wickets,
            runs_per_match = EXCLUDED.runs_per_match,
            wickets_per_match = EXCLUDED.wickets_per_match,
            bat_score = EXCLUDED.bat_score,
            bowl_score = EXCLUDED.bowl_score,
            performance_index = EXCLUDED.performance_index,
            value_index = EXCLUDED.value_index,
            consistency_metric = EXCLUDED.consistency_metric,
            estimated_age = EXCLUDED.estimated_age,
            ipl_teams = EXCLUDED.ipl_teams,
            base_price_cr = EXCLUDED.base_price_cr,
            last_sold_price_cr = EXCLUDED.last_sold_price_cr,
            predicted_ml_cr = EXCLUDED.predicted_ml_cr,
            predicted_final_cr = EXCLUDED.predicted_final_cr,
            price_vs_last_sold_cr = EXCLUDED.price_vs_last_sold_cr,
            price_error_pct = EXCLUDED.price_error_pct,
            confidence_pct = EXCLUDED.confidence_pct,
            confidence_label = EXCLUDED.confidence_label,
            prediction_ready = EXCLUDED.prediction_ready,
            exported_at = NOW()
        """
    )

    with engine.connect() as conn:
        ensure_powerbi_table(conn)
        for row in rows:
            payload = {k: _empty_to_none(row.get(k)) for k in EXPORT_COLUMNS}
            conn.execute(insert_sql, payload)
        conn.commit()
    return len(rows)


def write_csv(rows: list[dict], out_path: Path) -> Path:
    out_path.parent.mkdir(parents=True, exist_ok=True)
    with out_path.open("w", newline="", encoding="utf-8") as fh:
        writer = csv.DictWriter(fh, fieldnames=EXPORT_COLUMNS)
        writer.writeheader()
        writer.writerows(rows)
    return out_path


def csv_text(rows: list[dict] | None = None) -> str:
    import io

    data = rows if rows is not None else build_export_rows()
    buf = io.StringIO()
    writer = csv.DictWriter(buf, fieldnames=EXPORT_COLUMNS)
    writer.writeheader()
    writer.writerows(data)
    return buf.getvalue()


def export_verified(out_path: Path | None = None) -> tuple[Path, int, list[dict]]:
    """Validate predictions, write CSV, and sync PostgreSQL table for Power BI."""
    rows = build_export_rows(strict=True)
    path = write_csv(rows, out_path or DEFAULT_OUT)
    db_count = sync_to_database(rows)
    print(f"Synced {db_count} rows -> PostgreSQL table '{DB_TABLE}'")
    return path, len(rows), rows


def sync_from_csv(csv_path: Path | None = None) -> int:
    """Load an existing export CSV into PostgreSQL (fast — no re-prediction)."""
    path = csv_path or DEFAULT_OUT
    if not path.is_file():
        raise FileNotFoundError(f"CSV not found: {path}")

    rows: list[dict] = []
    with path.open(newline="", encoding="utf-8") as fh:
        for row in csv.DictReader(fh):
            rows.append(row)
    if not rows:
        raise RuntimeError(f"No rows in {path}")
    return sync_to_database(rows)


def main():
    parser = argparse.ArgumentParser(
        description="Export verified player predictions for Power BI (pre-auction)"
    )
    parser.add_argument("--out", type=Path, default=DEFAULT_OUT)
    parser.add_argument(
        "--sync-db-only",
        action="store_true",
        help="Load existing CSV into PostgreSQL without re-running predictions",
    )
    args = parser.parse_args()

    if args.sync_db_only:
        count = sync_from_csv(args.out)
        print(f"Synced {count} rows from {args.out} -> PostgreSQL '{DB_TABLE}'")
        return

    path, count, rows = export_verified(args.out)
    with_price = sum(1 for r in rows if r.get("last_sold_price_cr"))
    print(f"Exported {count} players with verified predictions -> {path}")
    print(f"Players with last sold price: {with_price}")


if __name__ == "__main__":
    main()
