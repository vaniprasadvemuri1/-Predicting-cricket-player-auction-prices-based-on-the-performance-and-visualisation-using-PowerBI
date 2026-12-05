import pandas as pd
from sqlalchemy import create_engine, text
import os

# Database connection details
DB_NAME = "ipl_auction_prediction"
DB_USER = os.environ.get("USER")
DATABASE_URL = f"postgresql://{DB_USER}@localhost:5432/{DB_NAME}"
engine = create_engine(DATABASE_URL)

def normalize_schema():
    print("Starting normalization...")
    
    with engine.begin() as conn:
        # 1. Ensure Players Table Constraints
        print("Setting up Players table...")
        conn.execute(text("ALTER TABLE players ADD PRIMARY KEY (player_id);"))
        
        # 2. Create Player Performance Table (Season-wise)
        # We first need to map batter/bowler names in ball_by_ball to player_ids
        # matches table has season_id linked to match_id
        
        print("Creating player_performance table...")
        # We'll do this in two steps:
        # A. Batting Stats per Season
        # B. Bowling Stats per Season
        # C. Merge
        
        conn.execute(text("""
            DROP TABLE IF EXISTS player_performance CASCADE;
            CREATE TABLE player_performance (
                performance_id SERIAL PRIMARY KEY,
                player_id BIGINT REFERENCES players(player_id),
                season_id BIGINT,
                matches_played INT DEFAULT 0,
                runs_scored INT DEFAULT 0,
                balls_faced INT DEFAULT 0,
                fours INT DEFAULT 0,
                sixes INT DEFAULT 0,
                wickets INT DEFAULT 0,
                runs_conceded INT DEFAULT 0,
                balls_bowled INT DEFAULT 0,
                catches INT DEFAULT 0,
                stumpings INT DEFAULT 0,
                CONSTRAINT uq_player_season UNIQUE(player_id, season_id)
            );
        """))
        
        # Populate Batting Stats
        # Mapping: ball_by_ball.batter -> players.player_name
        # Note: This relies on exact name match. In a real prod env, we'd need fuzzy matching.
        # The provided dataset seems to be from the same source, so names should align well.
        
        print("Populating Batting Stats...")
        conn.execute(text("""
            INSERT INTO player_performance (player_id, season_id, matches_played, runs_scored, balls_faced, fours, sixes)
            SELECT 
                p.player_id,
                m.season_id,
                COUNT(DISTINCT b.match_id) as matches_played,
                SUM(b.batter_runs) as runs_scored,
                COUNT(b.ball_number) as balls_faced,
                COUNT(CASE WHEN b.batter_runs = 4 THEN 1 END) as fours,
                COUNT(CASE WHEN b.batter_runs = 6 THEN 1 END) as sixes
            FROM ball_by_ball b
            JOIN matches m ON b.match_id = m.match_id
            JOIN players p ON p.player_name = b.batter
            GROUP BY p.player_id, m.season_id
            ON CONFLICT (player_id, season_id) DO UPDATE SET
                matches_played = EXCLUDED.matches_played,
                runs_scored = EXCLUDED.runs_scored,
                balls_faced = EXCLUDED.balls_faced,
                fours = EXCLUDED.fours,
                sixes = EXCLUDED.sixes;
        """))
        
        # Populate Bowling Stats
        print("Populating Bowling Stats...")
        conn.execute(text("""
            INSERT INTO player_performance (player_id, season_id, matches_played, wickets, runs_conceded, balls_bowled)
            SELECT 
                p.player_id,
                m.season_id,
                COUNT(DISTINCT b.match_id) as matches_played,
                COUNT(CASE WHEN b.is_wicket IS TRUE AND b.wicket_kind NOT IN ('run out', 'retired hurt') THEN 1 END) as wickets,
                SUM(b.total_runs) as runs_conceded,
                COUNT(b.ball_number) as balls_bowled
            FROM ball_by_ball b
            JOIN matches m ON b.match_id = m.match_id
            JOIN players p ON p.player_name = b.bowler
            GROUP BY p.player_id, m.season_id
            ON CONFLICT (player_id, season_id) DO UPDATE SET
                wickets = EXCLUDED.wickets,
                runs_conceded = EXCLUDED.runs_conceded,
                balls_bowled = EXCLUDED.balls_bowled,
                matches_played = GREATEST(player_performance.matches_played, EXCLUDED.matches_played);
        """))

        # 3. Normalize Auction History
        print("Normalizing Auction History...")
        conn.execute(text("""
            DROP TABLE IF EXISTS auction_history CASCADE;
            CREATE TABLE auction_history (
                auction_id SERIAL PRIMARY KEY,
                player_id BIGINT REFERENCES players(player_id),
                year INT,
                team VARCHAR(100),
                amount NUMERIC,
                player_origin VARCHAR(50)
            );
        """))
        
        # Try to match historical auction names to player_ids
        # Using a CTE to try matching on player_name or player_full_name
        conn.execute(text("""
            INSERT INTO auction_history (player_id, year, team, amount, player_origin)
            SELECT 
                DISTINCT p.player_id,
                h.year,
                h.team,
                h.amount,
                h.player_origin
            FROM historical_auction h
            JOIN players p ON LOWER(p.player_name) = LOWER(h.player) OR LOWER(p.player_full_name) = LOWER(h.player);
        """))

        # 4. Normalize Auction 2025
        print("Normalizing Auction 2025...")
        conn.execute(text("""
            DROP TABLE IF EXISTS auction_2025 CASCADE;
            CREATE TABLE auction_2025 (
                auction_id SERIAL PRIMARY KEY,
                player_id BIGINT REFERENCES players(player_id),
                set_no VARCHAR(50),
                specialism VARCHAR(50),
                base_price_lakhs NUMERIC,
                country VARCHAR(100)
            );
        """))
        
        # Match Auction 2025 names
        # The column names in auction_list_2025 need to be checked. 
        # Based on previous output: 'first_name', 'surname'
        conn.execute(text("""
            INSERT INTO auction_2025 (player_id, set_no, specialism, base_price_lakhs, country)
            SELECT 
                DISTINCT p.player_id,
                a.set_no,
                a.specialism,
                CAST(a.price_rs AS NUMERIC),
                a.country
            FROM auction_list_2025 a
            JOIN players p ON 
                LOWER(p.player_name) = LOWER(a.first_name || ' ' || a.surname) OR 
                LOWER(p.player_full_name) = LOWER(a.first_name || ' ' || a.surname) OR
                LOWER(p.player_name) LIKE LOWER(a.first_name || '%' || a.surname);
        """))

        # 5. Create ML Features Table
        print("Creating ml_features table...")
        conn.execute(text("""
            DROP TABLE IF EXISTS ml_features CASCADE;
            CREATE TABLE ml_features AS
            SELECT 
                p.player_id,
                p.player_name,
                
                -- Aggregated Career Stats
                COALESCE(SUM(pp.matches_played), 0) as total_matches,
                COALESCE(SUM(pp.runs_scored), 0) as total_runs,
                CASE WHEN SUM(pp.balls_faced) > 0 THEN ROUND(SUM(pp.runs_scored) * 100.0 / SUM(pp.balls_faced), 2) ELSE 0 END as career_strike_rate,
                COALESCE(SUM(pp.wickets), 0) as total_wickets,
                CASE WHEN SUM(pp.balls_bowled) > 0 THEN ROUND(SUM(pp.runs_conceded) * 6.0 / SUM(pp.balls_bowled), 2) ELSE 0 END as career_economy,
                
                -- Recent Form (Last 3 Seasons: 2022, 2023, 2024)
                COALESCE(SUM(CASE WHEN pp.season_id >= 2022 THEN pp.runs_scored ELSE 0 END), 0) as recent_runs,
                COALESCE(SUM(CASE WHEN pp.season_id >= 2022 THEN pp.wickets ELSE 0 END), 0) as recent_wickets,
                
                -- Auction Info
                ah.last_price,
                ah.last_year
                
            FROM players p
            LEFT JOIN player_performance pp ON p.player_id = pp.player_id
            LEFT JOIN (
                SELECT player_id, amount as last_price, year as last_year,
                       ROW_NUMBER() OVER (PARTITION BY player_id ORDER BY year DESC) as rn
                FROM auction_history
            ) ah ON p.player_id = ah.player_id AND ah.rn = 1
            GROUP BY p.player_id, p.player_name, ah.last_price, ah.last_year;
        """))
        
        conn.execute(text("ALTER TABLE ml_features ADD PRIMARY KEY (player_id);"))
        
    print("Normalization complete.")

if __name__ == "__main__":
    normalize_schema()
