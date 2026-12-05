"""
Performance-based IPL auction price model (trained on web_player_stats).
"""
from __future__ import annotations

import os
import sys
from pathlib import Path

import joblib
import numpy as np
import pandas as pd
from sklearn.ensemble import GradientBoostingRegressor
from sklearn.metrics import mean_absolute_error, mean_squared_error
from sklearn.model_selection import KFold
from sklearn.pipeline import Pipeline
from sklearn.preprocessing import StandardScaler

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))

from scripts.thesis_data_utils import sanitize_web_player_row  # noqa: E402

MODEL_PATH = ROOT / "auction_price_model.pkl"

FEATURE_COLUMNS = [
    "matches_played",
    "total_runs",
    "total_wickets",
    "career_strike_rate",
    "career_economy",
    "recent_runs",
    "recent_wickets",
    "estimated_age",
    "years_inactive",
    "consistency_metric",
    "base_price",
]

TRAIN_SQL = """
    SELECT
        matches_played,
        total_runs,
        total_wickets,
        career_strike_rate,
        career_economy,
        recent_runs,
        recent_wickets,
        estimated_age,
        years_inactive,
        consistency_metric,
        base_price,
        last_sold_price,
        player_name
    FROM web_player_stats
    WHERE last_sold_price IS NOT NULL AND last_sold_price > 0
"""


def _clean_training_frame(df: pd.DataFrame) -> pd.DataFrame:
    """Sanitize each row so ML never trains on corrupted career stats."""
    rows = []
    for _, r in df.iterrows():
        clean = sanitize_web_player_row(
            matches_played=int(r["matches_played"] or 0),
            total_runs=int(r["total_runs"] or 0),
            total_wickets=int(r["total_wickets"] or 0),
            career_strike_rate=float(r["career_strike_rate"] or 0),
            career_economy=float(r["career_economy"] or 0),
            recent_runs=int(r["recent_runs"] or 0),
            recent_wickets=int(r["recent_wickets"] or 0),
            last_sold_price=float(r["last_sold_price"] or 0),
            base_price=float(r["base_price"] or 2_000_000),
        )
        rows.append(
            {
                **clean,
                "estimated_age": int(r.get("estimated_age") or 25),
                "years_inactive": int(r.get("years_inactive") or 0),
                "consistency_metric": float(r.get("consistency_metric") or 0.2),
                "last_sold_price": clean["last_sold_price"],
            }
        )
    cleaned = pd.DataFrame(rows)
    for col in FEATURE_COLUMNS:
        cleaned[col] = cleaned[col].fillna(0)
    return cleaned


INR_PER_CRORE = 10_000_000.0


def _inr_to_cr(values) -> np.ndarray:
    return np.asarray(values, dtype=float) / INR_PER_CRORE


def _mae_rmse_cr(y_true_inr, y_pred_inr) -> tuple[float, float]:
    y_true = _inr_to_cr(y_true_inr)
    y_pred = _inr_to_cr(y_pred_inr)
    mae = float(mean_absolute_error(y_true, y_pred))
    rmse = float(np.sqrt(mean_squared_error(y_true, y_pred)))
    return mae, rmse


def _make_pipeline() -> Pipeline:
    return Pipeline(
        [
            ("scaler", StandardScaler()),
            (
                "regressor",
                GradientBoostingRegressor(
                    n_estimators=200,
                    max_depth=5,
                    learning_rate=0.08,
                    random_state=42,
                ),
            ),
        ]
    )


def evaluate_performance_model(X: pd.DataFrame, y: pd.Series, n_splits: int = 5) -> dict:
    """
    5-fold CV MAE/RMSE in ₹ Crores for GBR vs a mean-price baseline.
    Does not write the pickle; the production model is still fit on all rows.
    """
    n = len(y)
    splits = min(n_splits, n) if n >= 5 else max(2, n)
    kf = KFold(n_splits=splits, shuffle=True, random_state=42)

    model_mae, model_rmse = [], []
    base_mae, base_rmse = [], []

    for train_idx, test_idx in kf.split(X):
        X_train, X_test = X.iloc[train_idx], X.iloc[test_idx]
        y_train, y_test = y.iloc[train_idx], y.iloc[test_idx]

        fold_model = _make_pipeline()
        fold_model.fit(X_train, y_train)
        y_hat = fold_model.predict(X_test)
        mae, rmse = _mae_rmse_cr(y_test, y_hat)
        model_mae.append(mae)
        model_rmse.append(rmse)

        y_base = np.full(len(y_test), float(y_train.mean()))
        b_mae, b_rmse = _mae_rmse_cr(y_test, y_base)
        base_mae.append(b_mae)
        base_rmse.append(b_rmse)

    metrics = {
        "n_players": n,
        "n_folds": splits,
        "gbr_mae_cr": float(np.mean(model_mae)),
        "gbr_rmse_cr": float(np.mean(model_rmse)),
        "baseline_mae_cr": float(np.mean(base_mae)),
        "baseline_rmse_cr": float(np.mean(base_rmse)),
    }
    print(
        f"ML evaluation ({splits}-fold CV, prices in Rs Cr, n={n}):\n"
        f"  Gradient Boosting  MAE {metrics['gbr_mae_cr']:.3f}  RMSE {metrics['gbr_rmse_cr']:.3f}\n"
        f"  Mean-price baseline MAE {metrics['baseline_mae_cr']:.3f}  RMSE {metrics['baseline_rmse_cr']:.3f}"
    )
    return metrics


def train_performance_model(engine) -> tuple[Pipeline | None, str]:
    """Train ML regressor: sanitized performance features -> last_sold_price (INR)."""
    raw = pd.read_sql(TRAIN_SQL, engine)
    if len(raw) < 10:
        return None, f"insufficient_rows_{len(raw)}"

    df = _clean_training_frame(raw)
    X = df[FEATURE_COLUMNS]
    y = df["last_sold_price"].astype(float)

    evaluate_performance_model(X, y, n_splits=5)

    pipeline = _make_pipeline()
    pipeline.fit(X, y)
    joblib.dump(pipeline, MODEL_PATH)
    return pipeline, f"trained_{len(df)}_players_clean"


def load_or_train_model(engine, force_retrain: bool = False):
    """Load pickle or train from DB performance + auction labels."""
    force = force_retrain or os.environ.get("RETRAIN_ML", "1") == "1"
    if not force and MODEL_PATH.is_file():
        try:
            model = joblib.load(MODEL_PATH)
            return model, "pickle_loaded"
        except Exception as exc:
            print(f"Model load failed ({exc}); retraining.")

    model, status = train_performance_model(engine)
    return model, status
