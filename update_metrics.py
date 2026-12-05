import psycopg2
import os

DB_NAME = "ipl_auction_prediction"
DB_USER = os.environ.get("USER")
DATABASE_URL = f"postgresql://{DB_USER}@localhost:5432/{DB_NAME}"

def update_metrics():
    try:
        conn = psycopg2.connect(DATABASE_URL)
        cur = conn.cursor()
        print("Connected to database.")

        # 1. Update Catches in player_performance
        print("Updating catches in player_performance...")
        update_catches_query = """
        WITH catch_stats AS (
            SELECT 
                p.player_id,
                m.season_id,
                COUNT(*) as catch_count
            FROM ball_by_ball b
            JOIN matches m ON b.match_id = m.match_id
            -- Clean the fielders_involved column: ["Name"] -> Name
            JOIN players p ON p.player_name = TRIM(BOTH '"' FROM TRIM(BOTH ']' FROM TRIM(BOTH '[' FROM b.fielders_involved)))
            WHERE b.wicket_kind = 'caught'
            GROUP BY p.player_id, m.season_id
        )
        UPDATE player_performance pp
        SET catches = cs.catch_count
        FROM catch_stats cs
        WHERE pp.player_id = cs.player_id AND pp.season_id = cs.season_id;
        """
        cur.execute(update_catches_query)
        print(f"Updated {cur.rowcount} rows in player_performance.")

        # 2. Update ml_features with total_catches
        print("Updating ml_features with total_catches...")
        
        # Check if column exists
        cur.execute("SELECT column_name FROM information_schema.columns WHERE table_name='ml_features' AND column_name='total_catches';")
        if not cur.fetchone():
            cur.execute("ALTER TABLE ml_features ADD COLUMN total_catches INT DEFAULT 0;")
            print("Added total_catches column to ml_features.")
        
        update_ml_query = """
        UPDATE ml_features mf
        SET total_catches = (
            SELECT COALESCE(SUM(catches), 0)
            FROM player_performance pp
            WHERE pp.player_id = mf.player_id
        );
        """
        cur.execute(update_ml_query)
        print(f"Updated {cur.rowcount} rows in ml_features.")

        conn.commit()
        cur.close()
        conn.close()
        print("✅ Successfully updated catches metrics.")

    except Exception as e:
        print(f"❌ Error: {e}")

if __name__ == "__main__":
    update_metrics()
