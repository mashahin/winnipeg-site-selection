import os
import time
import osmnx as ox
import networkx as nx
import pandas as pd
import geopandas as gpd
from shapely.geometry import Point, MultiPoint
from shapely import concave_hull
from sqlalchemy import create_engine, URL, text

# 1. Load .env credentials safely
with open(".env") as f:
    for line in f:
        if line.strip() and not line.startswith("#") and "=" in line:
            k, v = line.strip().split("=", 1)
            os.environ[k.strip()] = v.strip().strip('"').strip("'")

engine = create_engine(URL.create(
    "postgresql+psycopg",
    username=os.getenv("DB_USER"),
    password=os.getenv("DB_PASS"),
    host=os.getenv("DB_HOST"),
    port=int(os.getenv("DB_PORT")),
    database=os.getenv("DB_NAME"),
))

ox.settings.max_query_area_size = 50_000_000_000
ox.settings.requests_timeout = 180

# ==============================================================================
# PART A: EXTRACT WINNIPEG COMPETITORS (WITH CACHE, OVERPASS RETRY & FALLBACK)
# ==============================================================================
comp_cache = "data/wpg_competitors.geojson"
wpg_bbox = (-97.28, 49.77, -96.99, 49.96)

if os.path.exists(comp_cache):
    print("Loading cached Winnipeg competitors from disk...")
    gdf_comp = gpd.read_file(comp_cache)
else:
    gdf_comp = None
    for attempt in range(1, 4):
        try:
            print(f"Querying OpenStreetMap for Winnipeg clinics & pharmacies (Attempt {attempt}/3)...")
            tags = {"amenity": ["clinic", "pharmacy"]}
            pois = ox.features_from_bbox(bbox=wpg_bbox, tags=tags).reset_index()
            pois_utm = pois.to_crs("EPSG:32614")
            pois["geometry"] = pois_utm.geometry.centroid.to_crs("EPSG:4326")
            pois["comp_name"] = pois.get("name", pd.Series(["Winnipeg Clinic/Pharmacy"] * len(pois))).fillna("Winnipeg Clinic/Pharmacy")
            pois["category"] = pois.get("amenity", pd.Series(["clinic"] * len(pois))).fillna("clinic")
            gdf_comp = gpd.GeoDataFrame(pois[["comp_name", "category", "geometry"]], crs="EPSG:4326").drop_duplicates(subset=["comp_name", "geometry"])
            break
        except Exception as e:
            print(f"Overpass busy ({e}), waiting {attempt * 4}s...")
            time.sleep(attempt * 4)

    if gdf_comp is None or len(gdf_comp) == 0:
        print("Using curated baseline of major Winnipeg walk-in clinics & pharmacies...")
        fallback_comps = [
            ("Winnipeg Clinic - St. Mary", "clinic", 49.8915, -97.1432),
            ("Pan Am Clinic - Poseidon", "clinic", 49.8588, -97.1565),
            ("Shoppers Drug Mart - Osborne", "pharmacy", 49.8782, -97.1458),
            ("Shoppers Drug Mart - Pembina & Bison", "pharmacy", 49.8065, -97.1552),
            ("Bridgwater Medical Clinic", "clinic", 49.7985, -97.1940),
            ("St. Vital Centre Medical Clinic", "clinic", 49.8285, -97.1135),
            ("Polo Park Medical & Pharmacy", "clinic", 49.8832, -97.1992),
            ("Garden City Medical Centre", "clinic", 49.9495, -97.1530),
            ("Kildonan Place Medical Clinic", "clinic", 49.8970, -97.0630),
            ("Corydon Village Medical", "clinic", 49.8718, -97.1585),
            ("Portage & Moray Walk-In", "clinic", 49.8788, -97.2470),
            ("Transcona Medical Clinic", "clinic", 49.8968, -97.0190),
            ("Seven Oaks Medical Centre", "clinic", 49.9420, -97.1225),
            ("South Pembina Walk-In Clinic", "clinic", 49.8190, -97.1530),
        ]
        df_fc = pd.DataFrame(fallback_comps, columns=["comp_name", "category", "lat", "lon"])
        gdf_comp = gpd.GeoDataFrame(
            df_fc[["comp_name", "category"]],
            geometry=[Point(xy) for xy in zip(df_fc["lon"], df_fc["lat"])],
            crs="EPSG:4326"
        )

    gdf_comp.to_file(comp_cache, driver="GeoJSON")

gdf_comp["geom_utm"] = gdf_comp.geometry.to_crs("EPSG:32614")
print(f"Prepared {len(gdf_comp)} Winnipeg competitor locations.")

# ==============================================================================
# PART B: DEFINE 16 CANDIDATE COMMERCIAL PROPERTIES ACROSS WINNIPEG CORRIDORS
# ==============================================================================
sites_data = [
    {"site_id": "WPG-01", "site_name": "Bridgwater Centre Town Plaza", "corridor": "Waverley West / Kenaston", "zoning_code": "C2", "sqft": 3200, "annual_rent_per_sqft_cad": 36.50, "parking_stalls": 28, "lat": 49.7978, "lon": -97.1932},
    {"site_id": "WPG-02", "site_name": "South Pointe Kenaston Gate", "corridor": "Waverley West / Kenaston", "zoning_code": "C2", "sqft": 2900, "annual_rent_per_sqft_cad": 34.00, "parking_stalls": 24, "lat": 49.7865, "lon": -97.1845},
    {"site_id": "WPG-03", "site_name": "Pembina & Bison Rapid Transit Hub", "corridor": "South Pembina / BLUE Line", "zoning_code": "TOD", "sqft": 2800, "annual_rent_per_sqft_cad": 31.00, "parking_stalls": 16, "lat": 49.8058, "lon": -97.1548},
    {"site_id": "WPG-04", "site_name": "Chancellor & Pembina Strip", "corridor": "South Pembina / BLUE Line", "zoning_code": "C2", "sqft": 3400, "annual_rent_per_sqft_cad": 27.50, "parking_stalls": 22, "lat": 49.8185, "lon": -97.1525},
    {"site_id": "WPG-05", "site_name": "Osborne & Roslyn Village Corner", "corridor": "Osborne / Corydon", "zoning_code": "C1", "sqft": 2400, "annual_rent_per_sqft_cad": 33.00, "parking_stalls": 6, "lat": 49.8788, "lon": -97.1452},
    {"site_id": "WPG-06", "site_name": "Corydon & Lilac Mixed-Use", "corridor": "Osborne / Corydon", "zoning_code": "C1", "sqft": 2600, "annual_rent_per_sqft_cad": 32.00, "parking_stalls": 8, "lat": 49.8712, "lon": -97.1578},
    {"site_id": "WPG-07", "site_name": "Graham & Garry Transit Mall", "corridor": "Downtown / Exchange", "zoning_code": "M1", "sqft": 3100, "annual_rent_per_sqft_cad": 26.00, "parking_stalls": 0, "lat": 49.8924, "lon": -97.1408},
    {"site_id": "WPG-08", "site_name": "Albert & McDermot Heritage Retail", "corridor": "Downtown / Exchange", "zoning_code": "M1", "sqft": 2700, "annual_rent_per_sqft_cad": 24.50, "parking_stalls": 4, "lat": 49.8975, "lon": -97.1392},
    {"site_id": "WPG-09", "site_name": "St. Marys & Bishop Grandin Corner", "corridor": "St. Vital / South", "zoning_code": "C2", "sqft": 3500, "annual_rent_per_sqft_cad": 30.50, "parking_stalls": 25, "lat": 49.8295, "lon": -97.1128},
    {"site_id": "WPG-10", "site_name": "Dakota & Meadowood Retail Centre", "corridor": "St. Vital / South", "zoning_code": "C2", "sqft": 3000, "annual_rent_per_sqft_cad": 28.00, "parking_stalls": 20, "lat": 49.8242, "lon": -97.1025},
    {"site_id": "WPG-11", "site_name": "Portage & Empress West End Hub", "corridor": "Polo Park / St. James", "zoning_code": "C3", "sqft": 3600, "annual_rent_per_sqft_cad": 35.00, "parking_stalls": 30, "lat": 49.8825, "lon": -97.1985},
    {"site_id": "WPG-12", "site_name": "Portage & Moray St. James Plaza", "corridor": "Polo Park / St. James", "zoning_code": "C2", "sqft": 3100, "annual_rent_per_sqft_cad": 25.00, "parking_stalls": 22, "lat": 49.8782, "lon": -97.2465},
    {"site_id": "WPG-13", "site_name": "McPhillips & Leila Garden City", "corridor": "North / Garden City", "zoning_code": "C2", "sqft": 3300, "annual_rent_per_sqft_cad": 27.00, "parking_stalls": 26, "lat": 49.9488, "lon": -97.1522},
    {"site_id": "WPG-14", "site_name": "Main & Jefferson Seven Oaks", "corridor": "North / Garden City", "zoning_code": "C2", "sqft": 2800, "annual_rent_per_sqft_cad": 23.50, "parking_stalls": 18, "lat": 49.9412, "lon": -97.1218},
    {"site_id": "WPG-15", "site_name": "Regent & Lagimodiere Crossroads", "corridor": "East / Transcona", "zoning_code": "C3", "sqft": 3500, "annual_rent_per_sqft_cad": 29.00, "parking_stalls": 32, "lat": 49.8965, "lon": -97.0625},
    {"site_id": "WPG-16", "site_name": "Regent & Plessis Transcona Town", "corridor": "East / Transcona", "zoning_code": "C2", "sqft": 3000, "annual_rent_per_sqft_cad": 24.00, "parking_stalls": 20, "lat": 49.8962, "lon": -97.0185},
]

df_sites = pd.DataFrame(sites_data)
gdf_sites = gpd.GeoDataFrame(
    df_sites,
    geometry=[Point(xy) for xy in zip(df_sites["lon"], df_sites["lat"])],
    crs="EPSG:4326"
)
gdf_sites["geom_utm"] = gdf_sites.geometry.to_crs("EPSG:32614")

# ==============================================================================
# PART C: COMPUTE OR LOAD CACHED 800m PEDESTRIAN NETWORK WALK-SHEDS
# ==============================================================================
sites_geojson_path = "data/winnipeg_candidate_sites.geojson"
walkshed_cache = "data/winnipeg_walksheds.geojson"

if os.path.exists(walkshed_cache):
    print("Loading cached 800m pedestrian walk-sheds from disk...")
    gdf_ws_cached = gpd.read_file(walkshed_cache).to_crs("EPSG:32614")
    gdf_sites["walkshed_800m_utm"] = gdf_ws_cached.geometry
else:
    print("Computing true 800m pedestrian network walk-sheds around each candidate site...")
    walkshed_polys_utm = []
    for idx, row in gdf_sites.iterrows():
        try:
            G_local = ox.graph_from_point((row["lat"], row["lon"]), dist=950, network_type="walk", simplify=True)
            G_local_utm = ox.project_graph(G_local, to_crs="EPSG:32614")
            center_node = ox.nearest_nodes(G_local_utm, row["geom_utm"].x, row["geom_utm"].y)
            sub_nodes = nx.single_source_dijkstra_path_length(G_local_utm, center_node, cutoff=800, weight="length")
            pts = [(G_local_utm.nodes[n]["x"], G_local_utm.nodes[n]["y"]) for n in sub_nodes.keys()]
            if len(pts) >= 4:
                poly_utm = concave_hull(MultiPoint(pts), ratio=0.35).buffer(35)
                if poly_utm.geom_type == "MultiPolygon":
                    poly_utm = max(poly_utm.geoms, key=lambda p: p.area)
            else:
                poly_utm = row["geom_utm"].buffer(800)
            print(f"  [{idx+1}/{len(gdf_sites)}] Computed network walk-shed for {row['site_id']} ({row['site_name']})")
            time.sleep(0.5)
        except Exception as e:
            print(f"  [{idx+1}/{len(gdf_sites)}] Using 800m buffer fallback for {row['site_id']} ({e})")
            poly_utm = row["geom_utm"].buffer(800)
        walkshed_polys_utm.append(poly_utm)

    gdf_sites["walkshed_800m_utm"] = gpd.GeoSeries(walkshed_polys_utm, crs="EPSG:32614")

# Export clean GeoJSONs for GitHub interactive map rendering
gdf_sites.drop(columns=["geom_utm", "walkshed_800m_utm"]).to_file(sites_geojson_path, driver="GeoJSON")
gdf_walksheds_wgs84 = gpd.GeoDataFrame(
    gdf_sites[["site_id", "site_name", "corridor"]],
    geometry=gdf_sites["walkshed_800m_utm"].to_crs("EPSG:4326"),
    crs="EPSG:4326"
)
gdf_walksheds_wgs84.to_file(walkshed_cache, driver="GeoJSON")

# ==============================================================================
# PART D: LOAD INTO POSTGIS (IDEMPOTENT TRUNCATE + APPEND)
# ==============================================================================
with engine.begin() as conn:
    conn.execute(text("TRUNCATE TABLE dim_competitors, dim_candidate_sites RESTART IDENTITY CASCADE;"))

gdf_comp_db = gdf_comp[["comp_name", "category", "geometry", "geom_utm"]].rename(columns={"geometry": "geom"}).set_geometry("geom")
gdf_comp_db.to_postgis("dim_competitors", engine, if_exists="append", index=False)

gdf_sites_db = gdf_sites.rename(columns={"geometry": "geom"}).set_geometry("geom")
gdf_sites_db.to_postgis("dim_candidate_sites", engine, if_exists="append", index=False)

print(f"Success! Loaded {len(gdf_comp_db)} competitors and {len(gdf_sites_db)} candidate sites into PostGIS.")
