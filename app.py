import os
import streamlit as st
import pandas as pd
import geopandas as gpd
import folium
from streamlit_folium import st_folium
from sqlalchemy import create_engine, URL

st.set_page_config(page_title="Winnipeg Transit-Oriented Site Selector", layout="wide")

st.markdown("""
    <style>
        .block-container {
            padding-top: 1.5rem;
            padding-bottom: 1rem;
            max-width: 96%;
        }
    </style>
""", unsafe_allow_html=True)

@st.cache_resource
def get_engine():
    with open(".env") as f:
        for line in f:
            if line.strip() and not line.startswith("#") and "=" in line:
                k, v = line.strip().split("=", 1)
                os.environ[k.strip()] = v.strip().strip('"').strip("'")
    return create_engine(URL.create(
        "postgresql+psycopg",
        username=os.getenv("DB_USER"),
        password=os.getenv("DB_PASS"),
        host=os.getenv("DB_HOST"),
        port=int(os.getenv("DB_PORT")),
        database=os.getenv("DB_NAME"),
    ))

engine = get_engine()

@st.cache_data
def load_spatial_data():
    sql_sites = """
    SELECT 
        v.*, s.geom, ST_Transform(s.walkshed_800m_utm, 4326) AS walkshed_geom
    FROM vw_site_suitability_scores v
    JOIN dim_candidate_sites s ON v.site_id = s.site_id;
    """
    gdf_sites = gpd.read_postgis(sql_sites, engine, geom_col="geom")
    gdf_transit = gpd.read_postgis(
        "SELECT stop_id, stop_name, peak_buses_per_hour, is_rapid_transit, geom FROM dim_transit_stops WHERE is_rapid_transit = TRUE OR peak_buses_per_hour >= 8.0",
        engine, geom_col="geom"
    )
    gdf_comp = gpd.read_postgis("SELECT comp_name, category, geom FROM dim_competitors", engine, geom_col="geom")
    return gdf_sites, gdf_transit.to_json(), gdf_comp.to_json()

gdf_sites, transit_json, comp_json = load_spatial_data()

# Sidebar: Instant Live Controls (No Submit Button)
st.sidebar.header("MCDA Site Scoring Weights")
st.sidebar.caption("Drag sliders to dynamically re-rank Winnipeg properties:")

w_demand = st.sidebar.slider("Walk-Shed Population Demand (%)", 0, 100, 30, step=5)
w_transit = st.sidebar.slider("Winnipeg Transit Peak Frequency (%)", 0, 100, 30, step=5)
w_comp = st.sidebar.slider("Low Competitor Cannibalization (%)", 0, 100, 25, step=5)
w_rent = st.sidebar.slider("Lease Affordability / Rent Yield (%)", 0, 100, 15, step=5)

corridor_filter = st.sidebar.multiselect(
    "Filter by Winnipeg Corridor",
    options=sorted(gdf_sites["corridor"].unique()),
    default=sorted(gdf_sites["corridor"].unique())
)

st.sidebar.markdown("---")
st.sidebar.subheader("Map Layers")
show_sites = st.sidebar.checkbox("Candidate Retail/Clinic Sites (16)", value=True)
show_walksheds = st.sidebar.checkbox("800m Pedestrian Walk-Sheds", value=True)
show_transit = st.sidebar.checkbox("Rapid & Frequent Transit Stops", value=False)
show_comp = st.sidebar.checkbox("Existing Clinics & Pharmacies (136)", value=False)

# Filter & Compute Dynamic Composite Score
df = gdf_sites[gdf_sites["corridor"].isin(corridor_filter)].copy()

st.title("Winnipeg Transit-Oriented Retail & Clinic Site Selection Engine")
st.markdown("**PostGIS Spatial Catchment Analysis • Live Winnipeg Transit GTFS Frequency • Huff Competitor Gravity**")

if len(df) == 0:
    st.warning("No corridors selected. Choose at least one Winnipeg corridor in the sidebar to evaluate properties.")
    st.stop()

total_w = max(w_demand + w_transit + w_comp + w_rent, 1)
df["composite_score"] = (
    (df["score_demand"].fillna(50) * w_demand +
     df["score_transit"].fillna(50) * w_transit +
     df["score_low_competition"].fillna(50) * w_comp +
     df["score_rent_value"].fillna(50) * w_rent) / total_w
).round(1)

df = df.sort_values("composite_score", ascending=False).reset_index(drop=True)
df["Rank"] = df.index + 1

# Top KPI Banner
top_site = df.iloc[0]
k1, k2, k3, k4 = st.columns(4)
k1.metric("#1 Recommended Site", top_site["site_name"], f"Score: {top_site['composite_score']} / 100")
k2.metric("800m Walk-Shed Population", f"{int(top_site['walkshed_pop']):,}", top_site["corridor"])
k3.metric("Peak Transit (Within 400m)", f"{top_site['peak_hourly_buses_400m']} buses/hr", "BLUE Rapid Transit" if top_site["near_rapid_transit"] else "Feeder Corridor")
k4.metric("Annual Base Lease", f"${top_site['annual_base_rent_cad']:,.0f} CAD", f"${top_site['annual_rent_per_sqft_cad']:.2f} / sq ft")

# Two-Column Layout: Multi-Layer Web Map + Ranked Bar Chart
col_map, col_chart = st.columns([1.3, 1])

with col_map:
    st.subheader("Interactive Catchment, Transit & Competitor Map")
    host = ".".join(["server", "arcgisonline", "com"])
    path = "/".join(["ArcGIS", "rest", "services", "World_Street_Map", "MapServer", "tile", "{z}", "{y}", "{x}"])
    m = folium.Map(location=[49.865, -97.145], zoom_start=11, scrollWheelZoom=False, tiles=f"https://{host}/{path}", attr="Tiles &copy; Esri")

    if show_walksheds:
        ws_geom = gpd.GeoSeries.from_wkb(df["walkshed_geom"], crs="EPSG:4326")
        gdf_ws = gpd.GeoDataFrame(df[["site_id", "site_name", "walkshed_pop", "composite_score"]].copy(), geometry=ws_geom, crs="EPSG:4326")
        gdf_ws["walkshed_pop"] = gdf_ws["walkshed_pop"].fillna(0).astype(int)

        folium.GeoJson(
            gdf_ws.to_json(),
            style_function=lambda f: {
                "fillColor": "#2E7D32" if f["properties"]["composite_score"] >= 65 else ("#F57C00" if f["properties"]["composite_score"] >= 50 else "#C62828"),
                "color": "#2E7D32" if f["properties"]["composite_score"] >= 65 else ("#F57C00" if f["properties"]["composite_score"] >= 50 else "#C62828"),
                "weight": 2, "fillOpacity": 0.25
            },
            tooltip=folium.GeoJsonTooltip(fields=["site_id", "site_name", "walkshed_pop", "composite_score"], aliases=["ID:", "Property:", "800m Pop:", "Score:"])
        ).add_to(m)

    if show_sites:
        for _, row in df.iterrows():
            color = "green" if row["composite_score"] >= 65 else ("orange" if row["composite_score"] >= 50 else "red")
            folium.Marker(
                [row["lat"], row["lon"]],
                tooltip=f"#{row['Rank']} {row['site_name']} (Score: {row['composite_score']})",
                icon=folium.Icon(color=color, icon="building", prefix="fa")
            ).add_to(m)

        if show_transit:
            folium.GeoJson(
                transit_json,
                marker=folium.CircleMarker(fill=True, fill_opacity=0.85),
                style_function=lambda f: {
                    "radius": 5 if f["properties"]["is_rapid_transit"] else 3,
                    "color": "#E53935" if f["properties"]["is_rapid_transit"] else "#1E88E5",
                    "fillColor": "#E53935" if f["properties"]["is_rapid_transit"] else "#1E88E5",
                },
                tooltip=folium.GeoJsonTooltip(
                    fields=["stop_name", "peak_buses_per_hour", "is_rapid_transit"],
                    aliases=["Stop:", "Peak Buses/Hr:", "BLUE Rapid Transit:"]
                )
            ).add_to(m)

    if show_comp:
        folium.GeoJson(
            comp_json,
            marker=folium.CircleMarker(radius=3.5, color="#7B1FA2", fill=True, fill_opacity=0.75),
            tooltip=folium.GeoJsonTooltip(fields=["comp_name", "category"], aliases=["Competitor:", "Type:"])
        ).add_to(m)

    st_folium(m, width=680, height=450, returned_objects=[])

with col_chart:
    st.subheader("Candidate Property Ranking (0–100 Score)")
    chart_df = df[["site_name", "composite_score"]].set_index("site_name").sort_values("composite_score", ascending=True)
    st.bar_chart(chart_df, horizontal=True, height=450)

# Executive Scorecard Table
st.subheader("Executive Site Due-Diligence Scorecard")
display_cols = ["Rank", "site_id", "site_name", "corridor", "zoning_code", "walkshed_pop", "peak_hourly_buses_400m", "nearest_competitor_m", "annual_base_rent_cad", "composite_score"]
st.dataframe(df[display_cols], width="stretch", hide_index=True)
