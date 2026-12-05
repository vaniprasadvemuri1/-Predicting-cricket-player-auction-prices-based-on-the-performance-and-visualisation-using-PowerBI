-- Drop existing views/tables if they interfere
DROP VIEW IF EXISTS yearly_player_stats CASCADE;
DROP TABLE IF EXISTS yearly_player_stats_table CASCADE;
DROP VIEW IF EXISTS batting_yearly CASCADE;
DROP VIEW IF EXISTS bowling_yearly CASCADE;
DROP VIEW IF EXISTS bbb_with_season CASCADE;

-- 1. Enrich Ball-by-Ball with Season info
CREATE OR REPLACE VIEW bbb_with_season AS
SELECT 
    b.match_id,
    b.batter,
    b.bowler,
    b.batter_runs,
    b.total_runs,
    b.is_wicket,
    b.ball_number,
    -- Handle season casting carefully. If it fails, we might need regex.
    -- Assuming season is numeric-ish.
    CAST(SUBSTRING(m.season::text FROM '^[0-9]{4}') AS INTEGER) as season,
    m.match_date as date
FROM ball_by_ball b
JOIN matches m ON b.match_id = m.match_id;

-- 2. Aggregated Batting Stats per Season
CREATE OR REPLACE VIEW batting_yearly AS
SELECT 
    b.batter as player_name,
    p.player_full_name,
    b.season,
    COUNT(DISTINCT b.match_id) as matches_played,
    SUM(b.batter_runs) as runs,
    SUM(CASE WHEN b.batter_runs >= 4 THEN 1 ELSE 0 END) as fours,
    SUM(CASE WHEN b.batter_runs >= 6 THEN 1 ELSE 0 END) as sixes,
    COUNT(b.ball_number) as balls_faced
FROM bbb_with_season b
LEFT JOIN players p ON b.batter = p.player_name
GROUP BY b.batter, p.player_full_name, b.season;

-- 3. Aggregated Bowling Stats per Season
CREATE OR REPLACE VIEW bowling_yearly AS
SELECT 
    b.bowler as player_name,
    p.player_full_name,
    b.season,
    COUNT(DISTINCT b.match_id) as matches_bowled,
    SUM(CASE WHEN b.is_wicket IS TRUE THEN 1 ELSE 0 END) as wickets,
    SUM(b.total_runs) as runs_conceded,
    COUNT(b.ball_number) as balls_bowled
FROM bbb_with_season b
LEFT JOIN players p ON b.bowler = p.player_name
GROUP BY b.bowler, p.player_full_name, b.season;

-- 4. Combine and Join with Auction Prices
-- We create a TABLE, not a VIEW, for performance
CREATE TABLE yearly_player_stats_table AS
SELECT 
    COALESCE(b.player_name, bo.player_name) as player_name,
    COALESCE(b.player_full_name, bo.player_full_name) as player_full_name,
    COALESCE(b.season, bo.season) as season,
    COALESCE(b.matches_played, 0) as matches_played,
    COALESCE(b.runs, 0) as runs,
    COALESCE(b.balls_faced, 0) as balls_faced,
    CASE 
        WHEN COALESCE(b.balls_faced, 0) > 0 THEN (COALESCE(b.runs, 0)::float / b.balls_faced) * 100 
        ELSE 0 
    END as strike_rate,
    COALESCE(bo.wickets, 0) as wickets,
    COALESCE(bo.runs_conceded, 0) as runs_conceded,
    COALESCE(bo.balls_bowled, 0) as balls_bowled,
    CASE 
        WHEN COALESCE(bo.balls_bowled, 0) > 0 THEN (COALESCE(bo.runs_conceded, 0)::float / bo.balls_bowled) * 6 
        ELSE 0 
    END as economy_rate,
    h.amount as sold_price,
    h.team as sold_team
FROM batting_yearly b
FULL OUTER JOIN bowling_yearly bo 
    ON b.player_name = bo.player_name 
    AND b.season = bo.season
LEFT JOIN historical_auction h 
    ON (h.player = COALESCE(b.player_name, bo.player_name) OR h.player = COALESCE(b.player_full_name, bo.player_full_name))
    AND CAST(h.year AS INTEGER) = COALESCE(b.season, bo.season);

-- Index for speed
CREATE INDEX idx_yps_player ON yearly_player_stats_table(player_name);
CREATE INDEX idx_yps_season ON yearly_player_stats_table(season);
