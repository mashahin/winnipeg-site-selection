-- run this SQL check to see how your proportional walk-shed demographics, GTFS peak transit frequency, 
-- and Huff competitor gravity scored all 16 Winnipeg properties

SELECT 
    site_id,
    site_name,
    corridor,
    walkshed_pop,
    peak_hourly_buses_400m,
    near_rapid_transit,
    nearest_competitor_m,
    score_demand,
    score_transit,
    score_low_competition,
    score_rent_value,
    ROUND((score_demand * 0.30 + score_transit * 0.30 + score_low_competition * 0.25 + score_rent_value * 0.15), 1) AS composite_score
FROM vw_site_suitability_scores
ORDER BY composite_score DESC;
