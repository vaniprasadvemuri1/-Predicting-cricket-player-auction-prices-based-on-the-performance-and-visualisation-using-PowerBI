"""Train and save auction_price_model.pkl from DB performance stats."""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from app import engine  # noqa: E402
import ml_model  # noqa: E402

if __name__ == "__main__":
    model, status = ml_model.train_performance_model(engine)
    if model is None:
        print(f"Training failed: {status}")
        sys.exit(1)
    print(f"Saved {ml_model.MODEL_PATH} ({status})")
