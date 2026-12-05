import pandas as pd
from sqlalchemy import create_engine
from sklearn.model_selection import train_test_split
from sklearn.ensemble import RandomForestRegressor
from sklearn.metrics import r2_score, mean_absolute_error
from sklearn.impute import SimpleImputer
import numpy as np
import joblib
import os

# Database connection
DB_NAME = "ipl_auction_prediction"
DB_USER = os.environ.get("USER")
DATABASE_URL = f"postgresql://{DB_USER}@localhost:5432/{DB_NAME}"
engine = create_engine(DATABASE_URL)

def enhance_model_with_recency_penalty():
    print("Connecting to database...")
    
    # 1. Update the 'web_player_stats' view to include 'last_active_year'
    print("Updating 'web_player_stats' view...")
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
                
                -- Calculate Recency (Years since last match)
                -- We assume 2025 as 'current' auction year
                COALESCE(2025 - last_active_year, 5) as years_inactive,
                
                CASE 
                    WHEN a25.player_id IS NOT NULL THEN a25.base_price_lakhs * 100000 
                    ELSE 2000000 
                END as base_price,
                
                ah.amount as last_sold_price
                
            FROM ml_features mf
            LEFT JOIN (
                SELECT player_id, MAX(season_id) as last_active_year
                FROM player_performance
                GROUP BY player_id
            ) pp ON mf.player_id = pp.player_id
            LEFT JOIN auction_2025 a25 ON mf.player_id = a25.player_id
            LEFT JOIN (
                SELECT player_id, amount, year,
                       ROW_NUMBER() OVER (PARTITION BY player_id ORDER BY year DESC) as rn
                FROM auction_history
            ) ah ON mf.player_id = ah.player_id AND ah.rn = 1;
        """))
    
    # 2. Prepare Training Data with 'years_inactive' Feature
    print("Loading training data...")
    # We reconstruct the training set to include the new feature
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
            COALESCE(ah.year - pp.last_active_year, 0) as years_inactive, -- Inactivity at time of sale
            ah.amount as sold_price,
            COALESCE(ah.amount * 0.1, 2000000) as base_price
        FROM ml_features mf
        JOIN auction_history ah ON mf.player_id = ah.player_id
        LEFT JOIN (
            SELECT player_id, MAX(season_id) as last_active_year
            FROM player_performance
            GROUP BY player_id
        ) pp ON mf.player_id = pp.player_id
        WHERE ah.amount IS NOT NULL
    """
    df = pd.read_sql(train_query, engine)
    
    # Clip inactivity to >= 0 (sanity check)
    df['years_inactive'] = df['years_inactive'].clip(lower=0)
    
    print(f"Training dataset size: {len(df)}")
    
    # Define Features (Added 'years_inactive')
    features = [
        "total_matches", "total_runs", "total_wickets", "total_catches",
        "career_strike_rate", "career_economy", 
        "recent_runs", "recent_wickets",
        "base_price", "years_inactive"
    ]
    
    X = df[features]
    y = df["sold_price"]
    
    # Clean Data
    imputer = SimpleImputer(strategy='mean')
    X = pd.DataFrame(imputer.fit_transform(X), columns=features)
    
    # Train-Test Split
    X_train, X_test, y_train, y_test = train_test_split(X, y, test_size=0.2, random_state=42)
    
    # Model Training
    print("Training Random Forest with Recency Penalty...")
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
    from sqlalchemy import text
    enhance_model_with_recency_penalty()
