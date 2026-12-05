import pandas as pd
import numpy as np
from sklearn.model_selection import train_test_split
from sklearn.impute import SimpleImputer
import logging

logger = logging.getLogger(__name__)

class DataPreprocessor:
    def __init__(self):
        self.imputer = SimpleImputer(strategy='mean')
        self.features = [
            "matches_played", "runs", "strike_rate", "average",
            "wickets", "economy_rate", "balls_faced", "balls_bowled"
        ]
        
    def validate_active_players(self, df, current_year=2025, inactivity_threshold=3):
        """
        Filters out players who haven't played in the last N years.
        Rule: Must have activity in [current_year - threshold, current_year - 1]
        """
        logger.info("Validating player activity...")
        if 'season' in df.columns:
             # Group by player and find max season
             last_active = df.groupby('player_name')['season'].max()
             active_players = last_active[last_active >= (current_year - inactivity_threshold)].index
             
             filtered_df = df[df['player_name'].isin(active_players)].copy()
             logger.info(f"Filtered {len(df['player_name'].unique()) - len(active_players)} inactive players.")
             return filtered_df
        
        return df

    def temporal_split(self, df, cutoff_year=2023):
        """
        Splits data based on time to prevent leakage.
        Train: Years <= cutoff_year
        Test: Years > cutoff_year
        """
        if 'season' not in df.columns:
            logger.warning("No 'season' column found for temporal split. Falling back to random split.")
            return train_test_split(df, test_size=0.2, random_state=42)
        
        train_df = df[df['season'] <= cutoff_year]
        test_df = df[df['season'] > cutoff_year]
        
        logger.info(f"Temporal Split: Train ({len(train_df)}), Test ({len(test_df)})")
        return train_df, test_df

    def create_lagged_features(self, df):
        """
        Aligns past performance with future auction price.
        For predicting price in Year X, we use stats from Year X-1.
        """
        logger.info("Creating lagged features...")
        df = df.sort_values(by=['player_name', 'season'])
        
        df['prev_runs'] = df.groupby('player_name')['runs'].shift(1)
        df['prev_wickets'] = df.groupby('player_name')['wickets'].shift(1)
        df['prev_matches'] = df.groupby('player_name')['matches_played'].shift(1)
        df['prev_strike_rate'] = df.groupby('player_name')['strike_rate'].shift(1)
        df['prev_economy'] = df.groupby('player_name')['economy_rate'].shift(1)
        
        # We can also add rolling averages for stability
        df['rolling_avg_runs'] = df.groupby('player_name')['runs'].transform(lambda x: x.rolling(3, min_periods=1).mean().shift(1))
        
        return df

    def prepare_training_data(self, df):
        df = self.create_lagged_features(df)
        
        feature_cols = ['prev_runs', 'prev_wickets', 'prev_matches', 'prev_strike_rate', 'prev_economy', 'rolling_avg_runs']
        target_col = 'sold_price'
        
        # Drop rows where target is missing (for training)
        train_df = df.dropna(subset=[target_col])
        
        # Drop rows where features are ALL missing (new players? needs handling)
        train_df = train_df.dropna(subset=feature_cols, how='all')
        
        # Fill remaining feature NaNs (e.g. first year of player) with 0
        train_df[feature_cols] = train_df[feature_cols].fillna(0)
        
        return train_df, feature_cols, target_col

    def prepare_prediction_data(self, df, predict_year=2025):
        # We need to construct a row for 2025 for every player active in 2024.
        # The 'df' contains up to 2024 data.
        # We take 2024 rows, and treat them as the "previous year" stats for 2025.
        
        df_2024 = df[df['season'] == (predict_year - 1)].copy()
        
        # Renaming to match the 'prev_' feature names
        rename_map = {
            'runs': 'prev_runs',
            'wickets': 'prev_wickets',
            'matches_played': 'prev_matches',
            'strike_rate': 'prev_strike_rate',
            'economy_rate': 'prev_economy'
        }
        df_pred = df_2024.rename(columns=rename_map)
        df_pred['rolling_avg_runs'] = df_pred['prev_runs'] # Simplified
        
        # Fill NaNs
        feature_cols = ['prev_runs', 'prev_wickets', 'prev_matches', 'prev_strike_rate', 'prev_economy', 'rolling_avg_runs']
        df_pred[feature_cols] = df_pred[feature_cols].fillna(0)
        
        return df_pred, feature_cols
