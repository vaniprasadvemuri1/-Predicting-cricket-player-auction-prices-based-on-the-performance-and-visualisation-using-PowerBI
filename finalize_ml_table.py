import psycopg2
import os

DB_NAME = "ipl_auction_prediction"
DB_USER = os.environ.get("USER")
DATABASE_URL = f"postgresql://{DB_USER}@localhost:5432/{DB_NAME}"

def create_final_ml_view():
    try:
        conn = psycopg2.connect(DATABASE_URL)
        cur = conn.cursor()
        print("Connected to database.")

        print("Refining ml_features table to match requirements...")
        
        # We need to recreate ml_features to include base_price and sold_price logic
        # For historical training data: 
        # - base_price comes from historical auction (if available, often not in public datasets, we might use sold price or infer)
        # - sold_price comes from historical auction
        
        # For 2025 prediction:
        # - base_price comes from auction_2025
        # - sold_price is NULL (Target variable)
        
        # Let's create a view 'final_ml_dataset' that combines:
        # 1. Historical Data Points (for training)
        # 2. 2025 Data Points (for prediction)
        
        cur.execute("""
            DROP TABLE IF EXISTS ml_features_final CASCADE;
            CREATE TABLE ml_features_final AS
            
            -- 1. Historical Data (Training Set)
            SELECT 
                p.player_name,
                mf.total_matches as matches_played,
                mf.total_runs,
                mf.total_wickets,
                mf.total_catches,
                ah.amount as sold_price,  -- Target
                NULL::numeric as base_price, -- Often missing in historical, or we can use previous value
                ah.year as auction_year,
                'train' as dataset_type
            FROM auction_history ah
            JOIN players p ON ah.player_id = p.player_id
            JOIN ml_features mf ON p.player_id = mf.player_id
            
            UNION ALL
            
            -- 2. 2025 Data (Prediction Set)
            SELECT 
                p.player_name,
                mf.total_matches as matches_played,
                mf.total_runs,
                mf.total_wickets,
                mf.total_catches,
                NULL::numeric as sold_price, -- Unknown
                a25.base_price_lakhs * 100000 as base_price, -- Convert lakhs to absolute
                2025 as auction_year,
                'predict' as dataset_type
            FROM auction_2025 a25
            JOIN players p ON a25.player_id = p.player_id
            JOIN ml_features mf ON p.player_id = mf.player_id;
        """)
        
        print(f"✅ Created 'ml_features_final' with {cur.rowcount} rows.")
        
        # Verification
        cur.execute("SELECT dataset_type, COUNT(*) FROM ml_features_final GROUP BY dataset_type;")
        counts = cur.fetchall()
        print("Dataset Breakdown:", counts)

        conn.commit()
        cur.close()
        conn.close()

    except Exception as e:
        print(f"❌ Error: {e}")

if __name__ == "__main__":
    create_final_ml_view()
