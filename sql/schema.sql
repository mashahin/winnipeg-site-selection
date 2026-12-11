-- 0. enable the PostGIS extension inside site_selection_db 
enable the PostGIS extension 

-- 1. Winnipeg Neighborhood Demographics (Population, Median Household Income, Growth)
CREATE TABLE IF NOT EXISTS dim_neighborhoods (
    nbhd_id SERIAL PRIMARY KEY,
    nbhd_name VARCHAR(100) UNIQUE NOT NULL,
    population INT,
    median_income_cad NUMERIC(10, 2),
    pop_density_sqkm NUMERIC(10, 2),
    geom GEOMETRY(MultiPolygon, 4326),
    geom_utm GEOMETRY(MultiPolygon, 32614)
);

CREATE INDEX IF NOT EXISTS idx_nbhd_geom_utm ON dim_neighborhoods USING GIST (geom_utm);

-- 2. Winnipeg Transit Stops & Peak-Hour Service Frequency (Parsed from GTFS)
CREATE TABLE IF NOT EXISTS dim_transit_stops (
    stop_id VARCHAR(20) PRIMARY KEY,
    stop_name VARCHAR(150),
    peak_buses_per_hour NUMERIC(6, 2),
    is_rapid_transit BOOLEAN DEFAULT FALSE,
    geom GEOMETRY(Point, 4326),
    geom_utm GEOMETRY(Point, 32614)
);

CREATE INDEX IF NOT EXISTS idx_transit_geom_utm ON dim_transit_stops USING GIST (geom_utm);

-- 3. Existing Competitors (Walk-In Clinics / Pharmacies / Grocery Anchors)
CREATE TABLE IF NOT EXISTS dim_competitors (
    comp_id SERIAL PRIMARY KEY,
    comp_name VARCHAR(150),
    category VARCHAR(50),
    geom GEOMETRY(Point, 4326),
    geom_utm GEOMETRY(Point, 32614)
);

CREATE INDEX IF NOT EXISTS idx_comp_geom_utm ON dim_competitors USING GIST (geom_utm);

-- 4. Candidate Commercial Retail/Clinic Properties (Winnipeg Corridors)
CREATE TABLE IF NOT EXISTS dim_candidate_sites (
    site_id VARCHAR(15) PRIMARY KEY,
    site_name VARCHAR(150) NOT NULL,
    corridor VARCHAR(100),
    zoning_code VARCHAR(20),
    sqft INT,
    annual_rent_per_sqft_cad NUMERIC(6, 2),
    parking_stalls INT,
    lat DOUBLE PRECISION,
    lon DOUBLE PRECISION,
    geom GEOMETRY(Point, 4326),
    geom_utm GEOMETRY(Point, 32614),
    walkshed_800m_utm GEOMETRY(Polygon, 32614) -- True 10-min pedestrian network walk-shed
);

CREATE INDEX IF NOT EXISTS idx_sites_geom_utm ON dim_candidate_sites USING GIST (geom_utm);
CREATE INDEX IF NOT EXISTS idx_sites_walkshed_utm ON dim_candidate_sites USING GIST (walkshed_800m_utm);

-- 5. Analytical Spatial Scoring View (Area-Weighted Demographics + GTFS Frequency + Huff Competitor Gravity)
CREATE OR REPLACE VIEW vw_site_suitability_scores AS
WITH walkshed_demographics AS (
    -- Area-weighted proportional population & income inside each site's true 800m pedestrian walk-shed
    SELECT 
        s.site_id,
        COALESCE(ROUND(SUM(
            n.population * (ST_Area(ST_Intersection(s.walkshed_800m_utm, n.geom_utm)) / NULLIF(ST_Area(n.geom_utm), 0))
        )), 0) AS walkshed_pop,
        COALESCE(ROUND(AVG(n.median_income_cad), 0), 75000) AS avg_catchment_income_cad
    FROM dim_candidate_sites s
    LEFT JOIN dim_neighborhoods n ON ST_Intersects(s.walkshed_800m_utm, n.geom_utm)
    GROUP BY s.site_id
),
transit_access AS (
    -- Total peak-hour bus arrivals within 400m (5-min walk) of the storefront
    SELECT 
        s.site_id,
        COUNT(t.stop_id) AS stops_within_400m,
        COALESCE(SUM(t.peak_buses_per_hour), 0) AS peak_hourly_buses_400m,
        BOOL_OR(t.is_rapid_transit) AS near_rapid_transit
    FROM dim_candidate_sites s
    LEFT JOIN dim_transit_stops t ON ST_DWithin(s.geom_utm, t.geom_utm, 400)
    GROUP BY s.site_id
),
competitor_gravity AS (
    -- Nearest competitor distance & inverse-distance cannibalization index within 2.5 km
    SELECT 
        s.site_id,
        COALESCE(ROUND(MIN(ST_Distance(s.geom_utm, c.geom_utm))::numeric, 0), 3000) AS nearest_competitor_m,
        COUNT(c.comp_id) FILTER (WHERE ST_DWithin(s.geom_utm, c.geom_utm, 1500)) AS competitors_within_1_5km,
        COALESCE(ROUND(SUM(
            1.0 / POWER(GREATEST(ST_Distance(s.geom_utm, c.geom_utm) / 1000.0, 0.25), 2)
        ) FILTER (WHERE ST_DWithin(s.geom_utm, c.geom_utm, 2500))::numeric, 2), 0) AS cannibalization_index
    FROM dim_candidate_sites s
    LEFT JOIN dim_competitors c ON ST_DWithin(s.geom_utm, c.geom_utm, 2500)
    GROUP BY s.site_id
),
raw_metrics AS (
    SELECT 
        s.site_id,
        s.site_name,
        s.corridor,
        s.zoning_code,
        s.sqft,
        s.annual_rent_per_sqft_cad,
        ROUND((s.sqft * s.annual_rent_per_sqft_cad), 2) AS annual_base_rent_cad,
        s.parking_stalls,
        s.lat,
        s.lon,
        wd.walkshed_pop,
        wd.avg_catchment_income_cad,
        ta.stops_within_400m,
        ta.peak_hourly_buses_400m,
        ta.near_rapid_transit,
        cg.nearest_competitor_m,
        cg.competitors_within_1_5km,
        cg.cannibalization_index
    FROM dim_candidate_sites s
    JOIN walkshed_demographics wd ON s.site_id = wd.site_id
    JOIN transit_access ta ON s.site_id = ta.site_id
    JOIN competitor_gravity cg ON s.site_id = cg.site_id
)
SELECT 
    *,
    -- Min-Max Normalized Sub-Scores (0 to 100 scale) for Multi-Criteria Decision Analysis (MCDA)
    ROUND(((walkshed_pop - MIN(walkshed_pop) OVER()) / NULLIF(MAX(walkshed_pop) OVER() - MIN(walkshed_pop) OVER(), 0) * 100)::numeric, 1) AS score_demand,
    ROUND(((peak_hourly_buses_400m - MIN(peak_hourly_buses_400m) OVER()) / NULLIF(MAX(peak_hourly_buses_400m) OVER() - MIN(peak_hourly_buses_400m) OVER(), 0) * 100)::numeric, 1) AS score_transit,
    ROUND(((MAX(cannibalization_index) OVER() - cannibalization_index) / NULLIF(MAX(cannibalization_index) OVER() - MIN(cannibalization_index) OVER(), 0) * 100)::numeric, 1) AS score_low_competition,
    ROUND(((MAX(annual_rent_per_sqft_cad) OVER() - annual_rent_per_sqft_cad) / NULLIF(MAX(annual_rent_per_sqft_cad) OVER() - MIN(annual_rent_per_sqft_cad) OVER(), 0) * 100)::numeric, 1) AS score_rent_value
FROM raw_metrics;
