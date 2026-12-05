WITH catch_stats AS (
    SELECT 
        p.player_id,
        m.season_id,
        COUNT(*) as catch_count
    FROM ball_by_ball b
    JOIN matches m ON b.match_id = m.match_id
    JOIN players p ON p.player_name = TRIM(BOTH '"' FROM TRIM(BOTH ']' FROM TRIM(BOTH '[' FROM b.fielders_involved)))
    WHERE b.wicket_kind = 'caught'
    GROUP BY p.player_id, m.season_id
)
UPDATE player_performance pp
SET catches = cs.catch_count
FROM catch_stats cs
WHERE pp.player_id = cs.player_id AND pp.season_id = cs.season_id;
