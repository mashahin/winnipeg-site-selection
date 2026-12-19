import os
import folium
import geopandas as gpd
from sqlalchemy import create_engine, URL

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

# 2. Query PostGIS with COALESCE guards so no NaN values break Leaflet rendering
score_expr = """
ROUND((
    COALESCE(v.score_demand, 50) * 0.30 +
    COALESCE(v.score_transit, 50) * 0.30 +
    COALESCE(v.score_low_competition, 50) * 0.25 +
    COALESCE(v.score_rent_value, 50) * 0.15
), 1)::float AS composite_score
"""

sql_sites = f"""
SELECT 
    v.site_id, v.site_name, v.corridor, v.zoning_code,
    COALESCE(v.walkshed_pop, 0) AS walkshed_pop,
    COALESCE(v.peak_hourly_buses_400m, 0) AS peak_hourly_buses_400m,
    COALESCE(v.nearest_competitor_m, 1500) AS nearest_competitor_m,
    COALESCE(v.annual_base_rent_cad, 0) AS annual_base_rent_cad,
    v.lat, v.lon, s.geom, {score_expr}
FROM vw_site_suitability_scores v
JOIN dim_candidate_sites s ON v.site_id = s.site_id
ORDER BY composite_score DESC;
"""
gdf_sites = gpd.read_postgis(sql_sites, engine, geom_col="geom")

sql_walksheds = f"""
SELECT 
    v.site_id, v.site_name, v.corridor,
    COALESCE(v.walkshed_pop, 0)::int AS walkshed_pop,
    {score_expr},
    ST_Transform(s.walkshed_800m_utm, 4326) AS geom
FROM vw_site_suitability_scores v
JOIN dim_candidate_sites s ON v.site_id = s.site_id
WHERE s.walkshed_800m_utm IS NOT NULL;
"""
gdf_walksheds = gpd.read_postgis(sql_walksheds, engine, geom_col="geom")

gdf_transit = gpd.read_postgis(
    "SELECT stop_id, stop_name, peak_buses_per_hour, is_rapid_transit, geom FROM dim_transit_stops WHERE is_rapid_transit = TRUE OR peak_buses_per_hour >= 8.0",
    engine,
    geom_col="geom"
)

gdf_comp = gpd.read_postgis("SELECT comp_name, category, geom FROM dim_competitors", engine, geom_col="geom")

print(f"Sites: {len(gdf_sites)}, Walksheds: {len(gdf_walksheds)}, Transit: {len(gdf_transit)}, Competitors: {len(gdf_comp)}")

# 3. Initialize interactive Leaflet map with Esri World Street Map tiles
host = ".".join(["server", "arcgisonline", "com"])
path = "/".join(["ArcGIS", "rest", "services", "World_Street_Map", "MapServer", "tile", "{z}", "{y}", "{x}"])
tile_url = f"https://{host}/{path}"

m = folium.Map(
    location=[49.865, -97.145],
    zoom_start=11,
    scrollWheelZoom=False,
    tiles=tile_url,
    attr="Tiles &copy; Esri"
)

# 4. Layer 1: 800m Pedestrian Network Walk-Sheds
fg_walksheds = folium.FeatureGroup(name="800m Pedestrian Walk-Sheds", show=True)

def style_walkshed(feature):
    score = feature["properties"]["composite_score"]
    fill = "#2E7D32" if score >= 65 else ("#F57C00" if score >= 50 else "#C62828")
    return {"fillColor": fill, "color": fill, "weight": 2, "fillOpacity": 0.25}

if len(gdf_walksheds) > 0:
    folium.GeoJson(
        gdf_walksheds.to_json(),
        style_function=style_walkshed,
        tooltip=folium.GeoJsonTooltip(
            fields=["site_id", "site_name", "walkshed_pop", "composite_score"],
            aliases=["Site ID:", "Property:", "800m Walk-Shed Pop:", "Suitability Score:"]
        )
    ).add_to(fg_walksheds)
fg_walksheds.add_to(m)

# 5. Layer 2: Candidate Commercial Sites (Ranked Markers)
fg_sites = folium.FeatureGroup(name="Candidate Retail/Clinic Sites (16)", show=True)

for rank, (_, row) in enumerate(gdf_sites.iterrows(), start=1):
    score = row["composite_score"]
    color = "green" if score >= 65 else ("orange" if score >= 50 else "red")
    popup_html = f"""
    <div style="font-family: Arial, sans-serif; width: 240px;">
        <h4 style="margin:0 0 6px 0;">#{rank}: {row['site_name']}</h4>
        <b>Corridor:</b> {row['corridor']} ({row['zoning_code']})<br>
        <b>Suitability Score:</b> <span style="font-weight:bold;">{score} / 100</span><br>
        <hr style="margin:6px 0;">
        <b>800m Walk-Shed Pop:</b> {int(row['walkshed_pop']):,}<br>
        <b>Peak Buses/Hr (400m):</b> {row['peak_hourly_buses_400m']}<br>
        <b>Nearest Competitor:</b> {int(row['nearest_competitor_m']):,} m<br>
        <b>Annual Base Rent:</b> ${row['annual_base_rent_cad']:,.0f} CAD
    </div>
    """
    folium.Marker(
        location=[row["lat"], row["lon"]],
        popup=folium.Popup(popup_html, max_width=260),
        tooltip=f"#{rank} {row['site_name']} (Score: {score})",
        icon=folium.Icon(color=color, icon="building", prefix="fa")
    ).add_to(fg_sites)
fg_sites.add_to(m)

# 6. Layer 3: Winnipeg Transit BLUE Rapid Transit & Frequent Stops
fg_transit = folium.FeatureGroup(name="Winnipeg Transit Rapid & Frequent Stops (>=8/hr)", show=True)
for _, row in gdf_transit.iterrows():
    is_rt = row["is_rapid_transit"]
    folium.CircleMarker(
        location=[row.geom.y, row.geom.x],
        radius=5 if is_rt else 3,
        color="#0052CC" if is_rt else "#5C9CE6",
        fill=True,
        fill_opacity=0.8,
        tooltip=f"{row['stop_name']} ({row['peak_buses_per_hour']} buses/hr)"
    ).add_to(fg_transit)
fg_transit.add_to(m)

# 7. Layer 4: Existing Clinics & Pharmacies (Competitors)
fg_comp = folium.FeatureGroup(name="Existing Clinics & Pharmacies (Competitors)", show=True)
for _, row in gdf_comp.iterrows():
    folium.CircleMarker(
        location=[row.geom.y, row.geom.x],
        radius=4,
        color="#7B1FA2",
        fill=True,
        fill_opacity=0.7,
        tooltip=f"{row['comp_name']} ({row['category']})"
    ).add_to(fg_comp)
fg_comp.add_to(m)

# 8. Add interactive Scroll Zoom toggle button & Layer Control
map_name = m.get_name()
scroll_toggle_html = f"""
<div style="position: fixed; bottom: 25px; left: 15px; z-index: 9999;">
    <button id="scroll-lock-btn" onclick="toggleScrollLock()" 
            style="background: #ffffff; border: 2px solid rgba(0,0,0,0.2); border-radius: 4px; 
                   padding: 6px 12px; font-family: Arial, sans-serif; font-size: 13px; 
                   font-weight: bold; cursor: pointer; box-shadow: 0 1px 4px rgba(0,0,0,0.3);">
        Scroll Zoom: OFF
    </button>
</div>
<script>
    var scrollEnabled = false;
    window.addEventListener('load', function() {{
        {map_name}.scrollWheelZoom.disable();
    }});
    function toggleScrollLock() {{
        var btn = document.getElementById('scroll-lock-btn');
        if (scrollEnabled) {{
            {map_name}.scrollWheelZoom.disable();
            btn.innerHTML = 'Scroll Zoom: OFF';
            btn.style.background = '#ffffff';
        }} else {{
            {map_name}.scrollWheelZoom.enable();
            btn.innerHTML = 'Scroll Zoom: ON';
            btn.style.background = '#e3f2fd';
        }}
        scrollEnabled = !scrollEnabled;
    }}
</script>
"""
m.get_root().html.add_child(folium.Element(scroll_toggle_html))
folium.LayerControl(collapsed=False).add_to(m)

output_html = "dashboard/winnipeg_site_map.html"
m.save(output_html)
print(f"Success! Interactive multi-layer web GIS map saved to {output_html}")
