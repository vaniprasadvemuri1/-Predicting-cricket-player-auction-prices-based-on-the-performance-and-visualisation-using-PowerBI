import pandas as pd
from sqlalchemy import create_engine, text
import os

# Database connection details
DB_NAME = "ipl_auction_prediction"
DB_USER = os.environ.get("USER")  # Assuming the current user has access
DB_HOST = "localhost"
DB_PORT = "5432"

# Create connection string
# Using default user and no password for local dev if configured so, otherwise might need adjustment
# Try connecting without password first (common in local setups with 'trust' or peer auth)
DATABASE_URL = f"postgresql://{DB_USER}@localhost:5432/{DB_NAME}"

engine = create_engine(DATABASE_URL)

def clean_column_name(col_name):
    if not isinstance(col_name, str):
        return str(col_name)
    return col_name.strip().lower().replace(" ", "_").replace(".", "").replace("/", "_").replace("-", "_")

def load_csv_to_db(csv_path, table_name, **kwargs):
    print(f"Loading {table_name} from {csv_path}...")
    try:
        df = pd.read_csv(csv_path, **kwargs)
        
        # Clean column names
        df.columns = [clean_column_name(col) for col in df.columns]
        
        # Special handling for specific tables if needed
        if table_name == 'auction_list_2025':
            # Drop the first two rows which are garbage based on inspection
            df = df.iloc[2:].reset_index(drop=True)
            # Filter out columns that are unnamed
            df = df.loc[:, ~df.columns.str.contains('^unnamed')]
        
        # Write to SQL
        df.to_sql(table_name, engine, if_exists='replace', index=False)
        print(f"Successfully loaded {len(df)} rows into {table_name}.")
        return df
    except Exception as e:
        print(f"Error loading {table_name}: {e}")
        return None

def main():
    # File Paths
    base_path = "/Users/vishnu/.cache/kagglehub/datasets"
    
    # 1. IPL 2025 Auction Players
    path1 = f"{base_path}/souviksamanta1053/ipl-2025-mega-auction-dataset/versions/1/ipl_2025_auction_players.csv"
    load_csv_to_db(path1, "auction_2025_players")
    
    # 2. IPL 2025 Auction List (Messy one)
    path2 = f"{base_path}/bhadramohit/tata-ipl-auction-list2025-dataset/versions/1/1731674068078_TATA IPL 2025- Auction List -15.11.24.csv"
    # Using header=3 (0-indexed, so 4th line) to get the correct headers
    load_csv_to_db(path2, "auction_list_2025", header=3)
    
    # 3. Historical Auction Data
    path3 = f"{base_path}/kalilurrahman/ipl-player-auction-dataset-from-start-to-now/versions/48/IPLPlayerAuctionData.csv"
    load_csv_to_db(path3, "historical_auction")
    
    # 4. Detailed Match Data
    path4_base = f"{base_path}/maratheabhishek/ipl-dataset-2008-to-2025/versions/9"
    load_csv_to_db(f"{path4_base}/ball_by_ball_data.csv", "ball_by_ball")
    load_csv_to_db(f"{path4_base}/ipl_matches_data.csv", "matches")
    load_csv_to_db(f"{path4_base}/players-data-updated.csv", "players")
    load_csv_to_db(f"{path4_base}/teams_data.csv", "teams")
    load_csv_to_db(f"{path4_base}/team_aliases.csv", "team_aliases")

    # Create ML Ready Table
    print("Creating ML Ready Table...")
    with engine.begin() as conn:
        # A simple example of an ML ready table aggregating stats
        # We can refine this later with more complex SQL
        
        # First, ensure indices for performance
        conn.execute(text("CREATE INDEX IF NOT EXISTS idx_bbb_match_id ON ball_by_ball(match_id)"))
        conn.execute(text("CREATE INDEX IF NOT EXISTS idx_bbb_batter ON ball_by_ball(batter)"))
        conn.execute(text("CREATE INDEX IF NOT EXISTS idx_bbb_bowler ON ball_by_ball(bowler)"))

        query = text("""
        CREATE OR REPLACE VIEW player_batting_stats AS
        SELECT 
            batter as player_name,
            COUNT(DISTINCT match_id) as matches_played,
            SUM(batter_runs) as total_runs,
            COUNT(CASE WHEN batter_runs >= 4 THEN 1 END) as total_fours,
            COUNT(CASE WHEN batter_runs >= 6 THEN 1 END) as total_sixes,
            ROUND(CAST(SUM(batter_runs) AS NUMERIC) / NULLIF(COUNT(CASE WHEN is_wicket IS TRUE THEN 1 END), 0), 2) as batting_average,
            ROUND(CAST(SUM(batter_runs) * 100 AS NUMERIC) / NULLIF(COUNT(ball_number), 0), 2) as strike_rate
        FROM ball_by_ball
        GROUP BY batter;
        """)
        conn.execute(query)
        
        query_bowling = text("""
        CREATE OR REPLACE VIEW player_bowling_stats AS
        SELECT 
            bowler as player_name,
            COUNT(DISTINCT match_id) as matches_bowled,
            COUNT(CASE WHEN is_wicket IS TRUE THEN 1 END) as total_wickets,
            SUM(total_runs) as runs_conceded,
            COUNT(ball_number) as balls_bowled,
            ROUND(CAST(SUM(total_runs) * 6 AS NUMERIC) / NULLIF(COUNT(ball_number), 0), 2) as economy_rate
        FROM ball_by_ball
        GROUP BY bowler;
        """)
        conn.execute(query_bowling)
        
        # Combine into a master ML table
        # We will try to join with auction data if names match
        ml_query = text("""
        DROP TABLE IF EXISTS ml_player_stats;
        CREATE TABLE ml_player_stats AS
        SELECT 
            COALESCE(b.player_name, bo.player_name) as player_name,
            b.matches_played,
            b.total_runs,
            b.batting_average,
            b.strike_rate,
            bo.total_wickets,
            bo.economy_rate,
            h.amount as last_sold_price,
            h.year as last_auction_year
        FROM player_batting_stats b
        FULL OUTER JOIN player_bowling_stats bo ON b.player_name = bo.player_name
        LEFT JOIN (
            SELECT player, amount, year,
                   ROW_NUMBER() OVER (PARTITION BY player ORDER BY year DESC) as rn
            FROM historical_auction
        ) h ON h.player = COALESCE(b.player_name, bo.player_name) AND h.rn = 1;
        """)
        conn.execute(ml_query)
        print("ML Ready Table 'ml_player_stats' created successfully.")

if __name__ == "__main__":
    main()
