from ipl_system.data_pipeline.loader import DataLoader
from ipl_system.data_pipeline.preprocessing import DataPreprocessor
from ipl_system.models.trainer import ModelTrainer
import pandas as pd
import logging
import os

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

def run_prediction_pipeline(predict_year=2025):
    logger.info(f"Starting Prediction Pipeline for {predict_year}...")
    
    # 1. Load Data
    loader = DataLoader()
    raw_df = loader.load_features("yearly_player_stats_table")
    
    # 2. Preprocess
    preprocessor = DataPreprocessor()
    
    # Validate Active Players
    active_df = preprocessor.validate_active_players(raw_df, current_year=predict_year)
    
    # Prepare Prediction Data
    # We want to predict for 2025 using 2024 stats.
    predict_df, feature_cols = preprocessor.prepare_prediction_data(active_df, predict_year=predict_year)
    
    if predict_df.empty:
        logger.error(f"No data available for prediction year {predict_year} (using stats from {predict_year-1}).")
        return
    
    logger.info(f"Generating predictions for {len(predict_df)} players...")
    
    # 3. Load Model & Predict
    trainer = ModelTrainer()
    trainer.load_model()
    
    X_pred = predict_df[feature_cols]
    mean_price, lower_bound, upper_bound, std_dev = trainer.predict_with_uncertainty(X_pred)
    
    # 4. Format Output
    results = predict_df[['player_name', 'player_full_name']].copy()
    results['predicted_price'] = mean_price
    results['lower_bound'] = lower_bound
    results['upper_bound'] = upper_bound
    results['confidence_score'] = (1 - (std_dev / (mean_price + 1e-9))) * 100 # Simple heuristic
    results['confidence_score'] = results['confidence_score'].clip(0, 100)
    
    # Apply constraints
    # Price cannot be negative.
    # Price cannot be lower than base price (if we had it).
    results['predicted_price'] = results['predicted_price'].clip(lower=2000000) # Min 20 Lakhs
    results['lower_bound'] = results['lower_bound'].clip(lower=2000000)
    results['upper_bound'] = results['upper_bound'].clip(lower=2000000)
    
    # Save to DB
    # We can save to a new table 'auction_predictions_2025'
    logger.info("Saving predictions to database...")
    results.to_sql(f"auction_predictions_{predict_year}", loader.engine, if_exists="replace", index=False)
    
    logger.info("Prediction Pipeline Completed.")
    return results

if __name__ == "__main__":
    run_prediction_pipeline()
