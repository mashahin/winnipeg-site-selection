# Urban Real Estate & Transit-Oriented Site Selection Engine (Winnipeg, MB)

A full-stack geospatial site-selection and Multi-Criteria Decision Analysis (MCDA) web application built with **Python, PostgreSQL/PostGIS, OpenStreetMap, Winnipeg Transit GTFS, and Streamlit** to rank commercial retail and walk-in medical clinic locations across Winnipeg.

---

## Business Problem & Commercial ROI

Retail franchises, specialty grocers, and healthcare networks expanding across Winnipeg face multi-year commercial lease commitments on every new storefront. Traditional site-selection models fail when analysts rely on naive straight-line distance rings that ignore **Winnipeg’s physical river barriers** (the Red and Assiniboine Rivers), **zoning restrictions**, and **peak-hour transit service frequency**.

* **The Challenge:** Evaluating candidate properties using raw administrative neighborhood averages or simple circular buffers overestimates walkable demand across rivers/rail yards and fails to distinguish high-frequency Rapid Transit stations (`BLUE` line) from low-frequency suburban stops.
* **The Solution:** An end-to-end **GTFS + OSMnx + PostGIS + Streamlit** spatial analytics engine that computes true 800-meter pedestrian network walk-sheds, performs area-weighted proportional demographic interpolation, models Huff competitor gravity across 136 existing clinics/pharmacies, and provides a live interactive Web GIS scorecard.
* **Commercial Impact:**
  * **True Pedestrian Catchment Modeling:** Replaces circular buffers with 800-meter (10-minute) street/sidewalk network walk-sheds projected in **NAD83 / UTM Zone 14N (`EPSG:32614`)**.
  * **Schedule-Aware Transit Scoring:** Parses Winnipeg Transit's live GTFS schedule feed (`stops.txt`, `trips.txt`, `stop_times.txt`) to measure actual weekday rush-hour bus arrivals per hour within a 400m walk.
  * **Interactive Executive What-If Modeling:** Empowers real estate directors to dynamically re-weight Population Demand, Transit Frequency, Competitor Isolation, and Lease Affordability in real time via a Streamlit Web GIS dashboard.

---

### Multi-Vertical Extensibility
While currently benchmarked on **Walk-In Medical Clinics & Pharmacies** (`136` real Winnipeg locations), the underlying PostGIS spatial scoring architecture is industry-agnostic. Adapting the engine for **Specialty Grocery, Quick-Service Restaurants (QSR)/Cafes, or Fitness Studios** requires only swapping the OpenStreetMap competitor tag filter in `src/02_sites_and_walksheds.py` and adjusting the MCDA slider weights:

| Target Retail Vertical | OpenStreetMap Competitor Tags | Primary Scoring Drivers |
| :--- | :--- | :--- |
| **Walk-In Clinics & Pharmacies** *(Default)* | `{"amenity": ["clinic", "pharmacy", "doctors"]}` | Transit Access (30%) + Low Cannibalization (25%) |
| **Specialty Grocery / Supermarket** | `{"shop": ["supermarket", "greengrocer", "convenience"]}` | Walk-Shed Population (40%) + Parking Capacity |
| **Coffee Shop / Quick-Service Cafe** | `{"amenity": ["cafe", "fast_food"]}` | Peak Rush-Hour Transit Frequency (45%) |
| **Fitness & Wellness Studio** | `{"leisure": ["fitness_centre", "sports_centre"]}` | Catchment Median Income + Lease Yield (30%) |

---

## System Architecture

```text
┌───────────────────────────────────────────────────────────────────┐
│      Data Ingestion: Winnipeg Transit GTFS + OpenStreetMap        │
│  • Parses 3,920 GTFS stops & peak-hour arrivals (BLUE Line flag)  │
│  • Extracts 136 existing clinics/pharmacies & pedestrian networks │
│  • Ingests Winnipeg neighborhood population & income catchments   │
└─────────────────────────────────┬─────────────────────────────────┘
                                  │
                                  ▼
┌───────────────────────────────────────────────────────────────────┐
│          PostgreSQL 14 + PostGIS Spatial Scoring Engine           │
│  • Projected UTM Zone 14N (`EPSG:32614`) with `GIST` indexes      │
│  • `ST_Intersection` area-weighted 800m walk-shed demographics    │
│  • `ST_DWithin` 400m transit access & Huff competitor gravity     │
│  • `vw_site_suitability_scores` (0–100 Min-Max normalized KPIs)   │
└─────────────────────────────────┬─────────────────────────────────┘
                                  │
                                  ▼
┌───────────────────────────────────────────────────────────────────┐
│            Streamlit + Folium Interactive Web GIS App             │
│  • Live MCDA weighting sliders & corridor filtering               │
│  • Multi-layer Esri World Street Map (Walk-Sheds, Transit, POIs)  │
│  • Real-time property ranking bar chart & due-diligence scorecard │
└───────────────────────────────────────────────────────────────────┘
```

---

## Repository Structure

```text
winnipeg-site-selection/
├── app.py                              # Interactive Streamlit + Folium Web GIS application
├── data/
│   ├── winnipeg_candidate_sites.geojson# 16 candidate Winnipeg commercial properties
│   ├── winnipeg_walksheds.geojson      # 800m pedestrian catchment polygons
│   └── wpg_competitors.geojson         # 136 existing clinic & pharmacy locations
├── sql/
│   └── schema.sql                      # PostGIS tables, UTM projections & MCDA view
├── src/
│   ├── 01_ingest_gtfs_and_demographics.py # Parses Winnipeg Transit GTFS & demographics
│   ├── 02_sites_and_walksheds.py       # Computes OSMnx walk-sheds & loads competitors
│   └── 03_generate_web_map.py          # Exports standalone Leaflet HTML map
├── .env.example                        # Database connection variables template
└── README.md
```

---

## Setup & Execution

1. **Database Setup:** Create `site_selection_db` in PostgreSQL 14, enable PostGIS (`CREATE EXTENSION postgis;`), and run `sql/schema.sql`.
2. **Environment Variables:** Copy `.env.example` to `.env` and configure `DB_USER`, `DB_PASS`, `DB_HOST`, `DB_PORT`, and `DB_NAME=site_selection_db`.
3. **Run Spatial ETL Pipelines:**
   ```bash
   conda activate gis
   pip install osmnx networkx scikit-learn geopandas sqlalchemy psycopg[binary] geoalchemy2 folium streamlit streamlit-folium requests
   python src/01_ingest_gtfs_and_demographics.py
   python src/02_sites_and_walksheds.py
   python src/03_generate_web_map.py
   ```
4. **Launch the Interactive Web GIS Dashboard:**
   ```bash
   streamlit run app.py
   ```
