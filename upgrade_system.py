import pandas as pd
from sqlalchemy import create_engine, text
from sklearn.model_selection import train_test_split
from sklearn.ensemble import GradientBoostingRegressor
from sklearn.metrics import r2_score
from sklearn.preprocessing import StandardScaler
from sklearn.pipeline import Pipeline
import joblib
import os
import numpy as np

# Database connection
DB_NAME = "ipl_auction_prediction"
DB_USER = os.environ.get("USER")
DATABASE_URL = f"postgresql://{DB_USER}@localhost:5432/{DB_NAME}"
engine = create_engine(DATABASE_URL)

def build_franchise_grade_system():
    print("🚀 Initializing Franchise-Grade Valuation System...")
    
    with engine.begin() as conn:
        # 1. Advanced Feature Engineering View
        print("   - Building Analytical Data Layer...")
        conn.execute(text("""
            DROP TABLE IF EXISTS web_player_stats CASCADE;
            CREATE TABLE web_player_stats AS
            WITH SeasonStats AS (
                SELECT 
                    player_id,
                    COUNT(season_id) as seasons_played,
                    MIN(season_id) as debut_year,
                    MAX(season_id) as last_active_year,
                    SUM(matches_played) as total_matches,
                    SUM(runs_scored) as total_runs,
                    SUM(wickets) as total_wickets,
                    -- Consistency: Standard Deviation of runs (if >1 season)
                    COALESCE(STDDEV(runs_scored), 0) as run_consistency,
                    -- Impact: Boundary %
                    SUM(fours + sixes) as total_boundaries,
                    SUM(balls_faced) as total_balls
                FROM player_performance
                GROUP BY player_id
            ),
            AuctionData AS (
                SELECT player_id, amount, year,
                       ROW_NUMBER() OVER (PARTITION BY player_id ORDER BY year DESC) as rn
                FROM auction_history
            )
            SELECT 
                p.player_name,
                ss.total_matches as matches_played,
                ss.total_runs,
                ss.total_wickets,
                mf.total_catches,
                mf.career_strike_rate,
                mf.career_economy,
                mf.recent_runs,
                mf.recent_wickets,
                
                -- AGE PROXY: 2025 - (Debut Year - 20) -> Assuming debut at 20
                -- If debut was 2008, Est Birth 1988. Age in 2025 = 37.
                (2025 - (ss.debut_year - 20)) as estimated_age,
                
                -- INACTIVITY
                (2025 - ss.last_active_year) as years_inactive,
                
                -- CONSISTENCY SCORE (Lower std dev is better, but here we normalize later)
                ROUND(ss.run_consistency, 2) as consistency_metric,
                
                -- EXPERIENCE LEVEL
                ss.seasons_played,
                
                -- AUCTION INFO
                CASE 
                    WHEN a25.player_id IS NOT NULL THEN a25.base_price_lakhs * 100000 
                    ELSE 2000000 
                END as base_price,
                
                ah.amount as last_sold_price
                
            FROM ml_features mf
            JOIN players p ON mf.player_id = p.player_id
            JOIN SeasonStats ss ON mf.player_id = ss.player_id
            LEFT JOIN auction_2025 a25 ON mf.player_id = a25.player_id
            LEFT JOIN AuctionData ah ON mf.player_id = ah.player_id AND ah.rn = 1;
        """))

    # 2. Train Gradient Boosting Model (Better for non-linear age/recency effects)
    print("   - Training Gradient Boosting Regressor (GBR)...")
    
    df = pd.read_sql("SELECT * FROM web_player_stats WHERE last_sold_price IS NOT NULL", engine)
    
    # Logic: If inactive > 5 years, exclude from training or handle separately?
    # Actually, we want the model to LEARN that inactivity = low price.
    
    features = [
        "matches_played", "total_runs", "total_wickets", 
        "career_strike_rate", "career_economy", 
        "recent_runs", "recent_wickets",
        "estimated_age", "years_inactive", "consistency_metric",
        "base_price"
    ]
    
    X = df[features].fillna(0)
    y = df["last_sold_price"]
    
    # Pipeline: Scaling -> GBR
    model_pipeline = Pipeline([
        ('scaler', StandardScaler()),
        ('gbr', GradientBoostingRegressor(n_estimators=500, learning_rate=0.05, max_depth=5, random_state=42))
    ])
    
    X_train, X_test, y_train, y_test = train_test_split(X, y, test_size=0.2, random_state=42)
    model_pipeline.fit(X_train, y_train)
    
    # Metrics
    preds = model_pipeline.predict(X_test)
    print(f"   - Model R² Score: {r2_score(y_test, preds):.4f}")
    
    # Save
    joblib.dump(model_pipeline, "ipl-auction-web/auction_price_model.pkl")
    print("✅ System Upgrade Complete.")

if __name__ == "__main__":
    build_franchise_grade_system()
