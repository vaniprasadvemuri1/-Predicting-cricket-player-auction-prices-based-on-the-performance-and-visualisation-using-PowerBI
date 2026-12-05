from ipl_system.data_pipeline.loader import DataLoader
from ipl_system.data_pipeline.preprocessing import DataPreprocessor
from ipl_system.models.trainer import ModelTrainer
import logging

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

def run_training_pipeline():
    logger.info("Starting Training Pipeline...")
    
    # 1. Load Data
    loader = DataLoader()
    raw_df = loader.load_features("yearly_player_stats_table")
    
    # 2. Preprocess
    preprocessor = DataPreprocessor()
    
    # Filter Active Players (Optional for training, but crucial for prediction scope)
    # For training, we want history, so we keep all.
    
    # Prepare Training Data (Lagged features)
    train_df, feature_cols, target_col = preprocessor.prepare_training_data(raw_df)
    
    # Temporal Split
    # We use 2021 as cutoff because our auction data seems to end or match well only up to 2022.
    # Train on <= 2021, Test on 2022.
    train_split, test_split = preprocessor.temporal_split(train_df, cutoff_year=2021)
    
    if len(test_split) < 10:
        logger.warning("Test set too small after temporal split. Falling back to random split.")
        from sklearn.model_selection import train_test_split
        train_split, test_split = train_test_split(train_df, test_size=0.2, random_state=42)
    
    X_train = train_split[feature_cols]
    y_train = train_split[target_col]
    X_test = test_split[feature_cols]
    y_test = test_split[target_col]
    
    logger.info(f"Training Samples: {len(X_train)}, Test Samples: {len(X_test)}")
    
    # 3. Train Model
    trainer = ModelTrainer()
    trainer.train(X_train, y_train, X_test, y_test, feature_cols)
    
    # 4. Save Artifacts
    trainer.save_model()
    
    logger.info("Training Pipeline Completed Successfully.")

if __name__ == "__main__":
    run_training_pipeline()
