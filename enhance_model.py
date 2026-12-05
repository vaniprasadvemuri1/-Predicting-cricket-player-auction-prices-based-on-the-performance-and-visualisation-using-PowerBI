import pandas as pd
from sqlalchemy import create_engine
from sklearn.model_selection import train_test_split
from sklearn.ensemble import RandomForestRegressor
from sklearn.metrics import r2_score, mean_absolute_error, mean_squared_error
from sklearn.impute import SimpleImputer
import numpy as np
import joblib
import os

# Database connection
DB_NAME = "ipl_auction_prediction"
DB_USER = os.environ.get("USER")
DATABASE_URL = f"postgresql://{DB_USER}@localhost:5432/{DB_NAME}"
engine = create_engine(DATABASE_URL)

def enhance_data_and_train():
    print("Connecting to database...")
    
    # 1. Create a Comprehensive View for Web App (All 772 Players)
    # We want to ensure NO duplicates and FULL coverage.
    print("Creating 'web_player_stats' table...")
    with engine.begin() as conn:
        conn.execute(text("""
            DROP TABLE IF EXISTS web_player_stats CASCADE;
            CREATE TABLE web_player_stats AS
            SELECT 
                mf.player_name,
                mf.total_matches as matches_played,
                mf.total_runs,
                mf.total_wickets,
                mf.total_catches,
                mf.career_strike_rate,
                mf.career_economy,
                mf.recent_runs,
                mf.recent_wickets,
                
                -- Auction Info (Prioritize 2025, then Historical)
                CASE 
                    WHEN a25.player_id IS NOT NULL THEN a25.base_price_lakhs * 100000 
                    ELSE 2000000 -- Default 20L
                END as base_price,
                
                CASE 
                    WHEN a25.player_id IS NOT NULL THEN '2025 Auction'
                    WHEN ah.amount IS NOT NULL THEN 'Historical'
                    ELSE 'Retained/Other'
                END as status,
                
                ah.amount as last_sold_price
                
            FROM ml_features mf
            LEFT JOIN auction_2025 a25 ON mf.player_id = a25.player_id
            LEFT JOIN (
                SELECT player_id, amount, year,
                       ROW_NUMBER() OVER (PARTITION BY player_id ORDER BY year DESC) as rn
                FROM auction_history
            ) ah ON mf.player_id = ah.player_id AND ah.rn = 1;
        """))
    
    # 2. Prepare Training Data (Enhanced Features)
    print("Loading training data...")
    # We train on historical data where we have a sold price
    train_query = """
        SELECT 
            mf.total_matches,
            mf.total_runs,
            mf.total_wickets,
            mf.total_catches,
            mf.career_strike_rate,
            mf.career_economy,
            mf.recent_runs,
            mf.recent_wickets,
            ah.amount as sold_price,
            COALESCE(ah.amount * 0.1, 2000000) as base_price -- Proxy base price if missing
        FROM ml_features mf
        JOIN auction_history ah ON mf.player_id = ah.player_id
        WHERE ah.amount IS NOT NULL
    """
    df = pd.read_sql(train_query, engine)
    print(f"Training dataset size: {len(df)}")
    
    # Define Features
    features = [
        "total_matches", "total_runs", "total_wickets", "total_catches",
        "career_strike_rate", "career_economy", 
        "recent_runs", "recent_wickets",
        "base_price"
    ]
    
    X = df[features]
    y = df["sold_price"]
    
    # Clean Data
    imputer = SimpleImputer(strategy='mean')
    X = pd.DataFrame(imputer.fit_transform(X), columns=features)
    
    # Train-Test Split
    X_train, X_test, y_train, y_test = train_test_split(X, y, test_size=0.2, random_state=42)
    
    # Model Training
    print("Training Enhanced Random Forest...")
    rf = RandomForestRegressor(n_estimators=300, max_depth=15, random_state=42)
    rf.fit(X_train, y_train)
    
    # Evaluation
    preds = rf.predict(X_test)
    r2 = r2_score(y_test, preds)
    mae = mean_absolute_error(y_test, preds)
    
    print(f"Model R2 Score: {r2:.4f}")
    print(f"Model MAE: ₹ {mae:,.2f}")
    
    # Feature Importance
    print("\nFeature Importance:")
    print(pd.DataFrame({
        "feature": features,
        "importance": rf.feature_importances_
    }).sort_values(by="importance", ascending=False))
    
    # Save Model
    joblib.dump(rf, "ipl-auction-web/auction_price_model.pkl")
    print("\nModel saved.")

if __name__ == "__main__":
    from sqlalchemy import text # fix import
    enhance_data_and_train()
