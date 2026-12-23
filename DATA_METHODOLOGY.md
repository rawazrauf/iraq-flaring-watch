# Data Methodology — Iraq Flaring Watch

This document explains how each dataset used in Iraq Flaring Watch was sourced, processed, and integrated into the map.

---

## 1. Active Flare Locations (`data/query`)

**Source:** OpenStreetMap via Overpass API  
**Tag:** `man_made=flare`  
**Coverage:** All of Iraq  

### How it was generated

The preloaded dataset is a snapshot queried from the OpenStreetMap Overpass API using:

```
[out:json][timeout:60];
area["ISO3166-1"="IQ"]->.searchArea;
(
  node["man_made"="flare"](area.searchArea);
  way["man_made"="flare"](area.searchArea);
);
out center;
```

The result is stored as `query` in the repo's `data/` folder. The map also supports live querying against three Overpass endpoints with automatic failover.

Field detection (assigning flares to named oil fields) uses a proximity lookup against 24 known field centroids within a 0.25° radius threshold.

---

## 2. Population Exposure (`data/query_population.json`)

**Source:** WorldPop Project — Iraq 2020 UN-adjusted constrained population raster  
**File:** `irq_ppp_2020_UNadj_constrained.tif`  
**Resolution:** ~100m per pixel  
**Projection:** EPSG:4326 (WGS84), reprojected to EPSG:32638 (UTM Zone 38N) for accurate buffering  

### How it was generated

Run locally in Google Colab or any Python environment with the raster file present (script: `tools/worldpop_colab.py`):

```python
!pip install rasterio pyproj shapely requests

import json, rasterio, numpy as np, pyproj, requests
from rasterio.mask import mask
from shapely.geometry import Point
from shapely.ops import transform

# Fetch current flare coordinates from GitHub
url = "https://raw.githubusercontent.com/rawazrauf/iraq-flaring-watch/main/data/query"
flare_data = requests.get(url).json()

# Setup UTM Zone 38N projection for accurate 5km buffering
project_to_meters = pyproj.Transformer.from_crs("EPSG:4326", "EPSG:32638", always_xy=True).transform
project_to_degrees = pyproj.Transformer.from_crs("EPSG:32638", "EPSG:4326", always_xy=True).transform

population_dict = {}

with rasterio.open('irq_ppp_2020_UNadj_constrained.tif') as src:
    for el in flare_data['elements']:
        lat = el.get('lat') or el.get('center', {}).get('lat')
        lon = el.get('lon') or el.get('center', {}).get('lon')
        if not lat or not lon: continue

        # Buffer 5000m in UTM, reproject back to degrees for raster masking
        point_meters = transform(project_to_meters, Point(lon, lat))
        circle_meters = point_meters.buffer(5000)
        circle_degrees = transform(project_to_degrees, circle_meters)

        try:
            out_image, _ = mask(src, [circle_degrees], crop=True)
            pop_sum = int(np.nansum(out_image[out_image > 0]))
            population_dict[str(el['id'])] = pop_sum
        except ValueError:
            population_dict[str(el['id'])] = 0  # Flare outside raster bounds

with open('query_population.json', 'w') as f:
    json.dump(population_dict, f, indent=4)
```

The script fetches the latest `query` file from GitHub automatically, so re-running it after adding new flares to OSM will generate a fully updated `query_population.json`.

**Output:** A flat JSON dictionary mapping OSM element IDs to integer population counts within 5km. Commit it to `data/`.

---

## 3. Emission Plumes (`data/iraq_tanager_plumes.json`)

**Source:** Carbon Mapper — Tanager satellite  
**API:** https://api.carbonmapper.org/api/v1/catalog/plumes/annotated  
**Coverage:** Iraq, all available Tanager detections  
**Gas types:** CH₄ (methane) and CO₂  

### How it was generated

Requires a Carbon Mapper API token. Run in Python (script: `tools/carbon_mapper_query.py`); commit the output to `data/`:

```python
import requests, json, time
from collections import Counter

headers = {
    "Authorization": "Bearer YOUR_API_TOKEN",
    "Accept": "application/json"
}

# Iraq bounding box
IRAQ = {"lon_min": 38.797, "lon_max": 48.569, "lat_min": 29.059, "lat_max": 37.378}

def in_iraq(lon, lat):
    return (IRAQ["lon_min"] <= lon <= IRAQ["lon_max"] and
            IRAQ["lat_min"] <= lat <= IRAQ["lat_max"])

all_iraq_plumes = []
LIMIT = 500

for gas in ["CH4", "CO2"]:
    offset = 0
    pages_checked = 0

    # Get total count first
    r = requests.get(
        "https://api.carbonmapper.org/api/v1/catalog/plumes/annotated",
        headers=headers,
        params={"instrument": "tan", "gas": gas, "limit": 1, "offset": 0}
    )
    total = r.json().get("total_count", 0)
    print(f"\n{gas}: {total} total Tanager plumes globally, scanning for Iraq...")

    while offset < total:
        r = requests.get(
            "https://api.carbonmapper.org/api/v1/catalog/plumes/annotated",
            headers=headers,
            params={"instrument": "tan", "gas": gas, "limit": LIMIT, "offset": offset, "sort": "desc"}
        )
        items = r.json().get("items", [])
        if not items:
            break

        iraq_batch = [
            {
                "plume_id":                    p["plume_id"],
                "gas":                         p["gas"],
                "lat":                         p["geometry_json"]["coordinates"][1],
                "lon":                         p["geometry_json"]["coordinates"][0],
                "timestamp":                   p["scene_timestamp"],
                "emission_kghr":               p.get("emission_auto"),
                "emission_uncertainty_kghr":   p.get("emission_uncertainty_auto"),
                "sector":                      p.get("sector"),
                "wind_speed_ms":               p.get("wind_speed_avg_auto"),
                "wind_direction_deg":          p.get("wind_direction_avg_auto"),
                "plume_png":                   p.get("plume_png", "").split("?")[0].replace(
                                                   "https://catalog.carbonmapper.org/",
                                                   "https://api.carbonmapper.org/api/v1/catalog/asset/"
                                               ) if p.get("plume_png") else None,
                "plume_bounds":                p.get("plume_bounds"),
                "plume_quality":               p.get("plume_quality"),
                "instrument":                  p.get("instrument"),
                "platform":                    p.get("platform"),
                "portal_url":                  f"https://data.carbonmapper.org/?instruments=tan&details={p.get('gas', '')}_{p.get('sector', 'other')}_250m_{p['geometry_json']['coordinates'][0]:.5f}_{p['geometry_json']['coordinates'][1]:.5f}%3Finstruments%3Dtan%26status%3Dnot_deleted&plume_id={p['plume_id']}#13/{p['geometry_json']['coordinates'][1]:.4f}/{p['geometry_json']['coordinates'][0]:.4f}"
            }
            for p in items
            if in_iraq(p["geometry_json"]["coordinates"][0], p["geometry_json"]["coordinates"][1])
        ]

        all_iraq_plumes.extend(iraq_batch)
        pages_checked += 1
        offset += LIMIT

        if pages_checked % 10 == 0:
            iraq_count = len([p for p in all_iraq_plumes if p['gas'] == gas])
            print(f"  {gas} | scanned {offset}/{total} | Iraq found so far: {iraq_count}")

        time.sleep(0.15)

# Summary
ch4 = [p for p in all_iraq_plumes if p["gas"] == "CH4"]
co2 = [p for p in all_iraq_plumes if p["gas"] == "CO2"]
print(f"\n=== IRAQ TANAGER RESULTS ===")
print(f"CH4 plumes: {len(ch4)}")
print(f"CO2 plumes: {len(co2)}")
print(f"Total: {len(all_iraq_plumes)}")

emissions = [p["emission_kghr"] for p in all_iraq_plumes if p.get("emission_kghr")]
if emissions:
    print(f"\nEmission rates (kg/hr):")
    print(f"  Count: {len(emissions)}")
    print(f"  Min:   {min(emissions):.1f}")
    print(f"  Max:   {max(emissions):.1f}")
    print(f"  Avg:   {sum(emissions)/len(emissions):.1f}")

with open("iraq_tanager_plumes.json", "w") as f:
    json.dump(all_iraq_plumes, f, indent=2)
print(f"\nSaved to iraq_tanager_plumes.json")
```

The script paginates through the full global Tanager catalogue in batches of 500, filtering to Iraq's bounding box (38.797°E–48.569°E, 29.059°N–37.378°N). A 0.15s delay between requests respects the API rate limit. Both CH4 and CO2 are fetched in separate passes.

### Fields per record

| Field | Description |
|---|---|
| `lat`, `lon` | Plume centroid coordinates |
| `gas` | Gas type: `CH4` or `CO2` |
| `emission_kghr` | Emission rate in kg/hr (auto-quantified) |
| `emission_uncertainty_kghr` | Uncertainty range in kg/hr |
| `sector` | IPCC sector code (e.g. `1B2` = Oil & Gas Fugitive) |
| `wind_speed_ms` | Wind speed at detection time (m/s) |
| `wind_direction_deg` | Wind direction at detection time (degrees) |
| `timestamp` | Detection datetime (ISO 8601) |
| `plume_png` | URL to satellite detection image |
| `plume_bounds` | Bounding box `[west, south, east, north]` |
| `plume_quality` | Carbon Mapper quality flag |
| `instrument` | Always `tan` (Tanager) |
| `platform` | Satellite platform identifier |
| `portal_url` | Link to Carbon Mapper data portal entry |

### Visualisation

Circle radius is scaled logarithmically by emission rate: `Math.max(6, Math.min(22, Math.log10(emission) * 4))`. All plumes are rendered in cyan (`#06b6d4`) with white border regardless of gas type — the popup card shows the gas type and full metadata.

---

## 4. Gas Volume & Economic Waste (`data/iraq_wb_flares_all_years.json`)

**Source:** World Bank Global Gas Flaring Reduction Partnership (GGFR)  
**Dataset:** 2012–2025 Flare Volume Estimates by Individual Flare Location  
**URL:** https://www.worldbank.org/en/programs/gasflaringreduction/global-flaring-data  

### How it was generated

Filtered from the World Bank Excel file to Iraq only, all years, then restructured as a year-keyed JSON. The map displays the most recent year (**2025**); earlier years are retained in the file for historical comparison.

```python
import pandas as pd, json

df = pd.read_excel('Flare-Volume-Estimates-by-individual-Flare-Location-2012-2025.xlsx')
iraq = df[df['Country'] == 'Iraq'].copy()

output = {}
for year in sorted(iraq['Year'].unique()):
    yr_df = iraq[iraq['Year'] == year]
    records = []
    for _, row in yr_df.iterrows():
        records.append({
            'lat':      round(float(row['Latitude']), 6),
            'lon':      round(float(row['Longitude']), 6),
            'year':     int(row['Year']),
            'field':    str(row['Field Name'])      if pd.notna(row['Field Name'])      else None,
            'type':     str(row['Field  Type'])     if pd.notna(row['Field  Type'])     else None,
            'operator': str(row['Field  Operator']) if pd.notna(row['Field  Operator']) else None,
            'location': str(row['Location'])        if pd.notna(row['Location'])        else None,
            'level':    str(row['Flare Level'])     if pd.notna(row['Flare Level'])     else None,
            'vol_mm3':  round(float(row['Flaring Vol (million m3)']), 6),
            'bcm':      round(float(row['bcm']), 8),
            'mmscfd':   round(float(row['MMscfd']), 6)
        })
    output[str(int(year))] = records

with open('iraq_wb_flares_all_years.json', 'w') as f:
    json.dump(output, f)
```

**Total records:** 4,144 across all years (Iraq only, 2012–2025, including zero-volume entries). The displayed 2025 year holds 296 records, of which **136** pass the $1M/year display filter (see *Display filter* below) and appear on the map. The national totals use all 296.

### Economic value calculation

```
GAS_PRICE_MMBTU = 3.50   # USD per MMBtu

valueUSD_millions = vol_mm3 × 35,315 × GAS_PRICE_MMBTU / 1,000,000
```

**Unit explanation:**
- `vol_mm3` is in millions of cubic metres per year
- 1 million m³ = 35,315 MMBtu
- Dividing by 1,000,000 converts USD to USD millions

**Price basis:**
$3.50/MMBtu is the minimum domestic gas price officially adopted by the Iraqi Council of Ministers in Cabinet Session 49 (2025), as published by the Prime Minister's Office:
https://pmo.iq/?article=3907

This rate is also consistent with the World Bank GGFR methodology for associated gas valuation in producing countries without LNG export infrastructure. S&P Global Commodity Insights (July 2025) separately estimates Iraq's flared gas capture cost at ~$2/MMBtu against import prices of ~$8/MMBtu, placing the $3.50/MMBtu figure within a well-supported range.

### Electricity equivalent calculation

```
mwPotential     = (vol_mm3 × 4,400 × 0.35) / 8,760
homesEquivalent = (vol_mm3 × 4,400 × 0.35 × 1,000) / 5,000
```

**Assumptions:**
- Gas calorific content: ~4,400 kWh of thermal energy per thousand m³ of gas
- Power-plant efficiency: ~35% (the `× 0.35` factor) — applied to BOTH the MW and homes figures so they are mutually consistent
- Continuous generation basis: 8,760 hours/year (for the MW capacity figure)
- Iraqi household annual consumption: 5,000 kWh/year
- Derived from IEA Iraq electricity data (1.377 MWh/capita) × 2024 census 
  (46.12M population ÷ 8.05M households = 5.73 persons/household), 
  assuming 60-65% residential share of total consumption
- Methodology reviewed by Ahmed Gailani, Senior Energy Modeller at NESO 
  (National Energy System Operator, Great Britain)
  https://scholar.google.com/citations?user=IpmavsIAAAAJ&hl=en

### Display filter

Sites with estimated value loss below $1M/year are excluded from the map to reduce clutter. This threshold corresponds to approximately 8.1 M m³/year equivalent (1,000,000 ÷ 35,315 ÷ 3.50).

### Bubble sizing

```
radius = Math.max(6, Math.min(45, Math.pow(vol_mm3, 0.4) × 1.5))
```

Power scaling (`^0.4`) provides readable differentiation across the full range from ~2 M m³ to ~2,755 M m³.

---

## Key national figures (Iraq, 2025)

Computed from the displayed 2025 World Bank slice using the formulas above.

| Metric | Value |
|---|---|
| National flaring total | ~24,122 M m³/yr (~24.1 BCM) |
| Estimated value of wasted gas | ~$2.98 billion/yr |
| Electricity generation potential | ~4,241 MW |
| People within 5 km of a flare | ~5.2 million |
| Largest single site | West Qurna 2 – Yamama (LUKOIL), ~2,755 M m³/yr |
| Estimated value — West Qurna 2 | ~$341M/yr |
| Total WB records displayed (≥$1M) | 136 of 296 sites |

---

## 5. Population Impact (`data/iraq_flaring_impact.json`)

**Source:** WorldPop Project — Iraq 2020 UN-adjusted constrained population raster  
**Script:** `tools/population_impact.py`  
**Output:** `data/iraq_flaring_impact.json`  

### How it was generated

Run `tools/population_impact.py` in Google Colab with `irq_ppp_2020_UNadj_constrained.tif` uploaded to the session. The script fetches the latest flare locations from GitHub automatically, so re-running after adding new flares to OSM will produce an updated figure.

### Methodology

Each flare is buffered by 5km in UTM Zone 38N (EPSG:32638) for accurate metric distance calculation. All 5km circles are unioned into a single polygon using `shapely.ops.unary_union` before the population query — this eliminates all double-counting of people who live near multiple flares. The WorldPop raster is then masked with the union polygon and all population pixels within the area are summed.

### Updating

1. Add new flares to OpenStreetMap with tag `man_made=flare`
2. Open `tools/population_impact.py` in Google Colab
3. Upload `irq_ppp_2020_UNadj_constrained.tif` to the Colab session
4. Run the script
5. Download the output `iraq_flaring_impact.json`
6. Commit it to the `data/` folder
7. The website reads this file on load and updates the stat automatically

### Key result (October 2026)

Based on the 2 October 2026 OSM snapshot. The live OpenStreetMap count can be slightly higher as new flares are mapped; the figure updates when the script is re-run.

| Metric | Value |
|---|---|
| Flares analysed | 437 |
| Impacted population | 5,181,870 |
| As % of Iraq population | 11.2% |
| Buffer radius | 5km |
| Raster resolution | ~100m per pixel |
| Iraq population reference | 2024 Census (46,118,793) |

---

## 6. Flare Activity Status — VIIRS Last Detection (`data/flare_viirs_status.json`)

**Source:** NASA FIRMS — VIIRS S-NPP thermal anomaly / active fire detections  
**API:** https://firms.modaps.eosdis.nasa.gov/api/area/ (Area API, CSV)  
**Products:** `VIIRS_SNPP_SP` (science-quality) + `VIIRS_SNPP_NRT` (near-real-time)  
**Window:** Trailing 365 days  
**Match radius:** 500 m  

### What it reports

For every mapped flare, this dataset records **the date it was last detected burning by satellite** and **how many times it was detected** over the past 12 months. It deliberately applies **no "active" / "inactive" label** — it reports only the verifiable fact. A flare with no detection in the window may be genuinely shut in (several Iraqi fields have been idled amid regional disruption), burning below VIIRS's detection threshold, or slightly mislocated in OpenStreetMap. Leaving the interpretation to the reader keeps the claim defensible.

### How it was generated

A VIIRS thermal detection is attributed to a flare when it falls within **500 m** of the mapped point, measured as great-circle (haversine) distance. 500 m was chosen after inspecting multiple Iraqi flares against VIIRS detections; a 1 km radius proved too wide and pulled in neighbouring stacks, while 500 m cleanly isolates individual flares.

The dataset is rebuilt **quarterly** via a Google Colab notebook that calls the FIRMS Area API directly (no manual download/upload). Because the Area API returns at most 5 days per request, the notebook steps through the 365-day window in 5-day chunks:

- **`VIIRS_SNPP_SP`** (science-quality) is pulled across the full window — the correct product for historical/archival analysis.
- **`VIIRS_SNPP_NRT`** tops up the most recent ~60 days, since SP processing lags by a month or two. Without this, the tail of the window would falsely show recently-active flares as "gone dark."
- The two products are merged and de-duplicated on `(lat, lon, acq_date)`.

Detections are binned into a ~0.01° spatial grid so each flare only compares against detections in its own and neighbouring cells, keeping the match fast across ~150,000 detections. For each flare the notebook records the most recent detection date and the total detection count in the window, then writes `flare_viirs_status.json`, which is committed to the `data/` folder.

```python
# Core match (simplified)
MATCH_RADIUS_M = 500
WINDOW_DAYS    = 365

def haversine_m(lat1, lon1, lat2, lon2):
    R = 6371000.0
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dphi   = math.radians(lat2 - lat1)
    dlmb   = math.radians(lon2 - lon1)
    a = math.sin(dphi/2)**2 + math.cos(p1)*math.cos(p2)*math.sin(dlmb/2)**2
    return 2 * R * math.asin(math.sqrt(a))

for f in flares:
    last_date, count = None, 0
    for (lat, lon, d) in nearby_detections(f):           # grid-limited candidates
        if haversine_m(f['lat'], f['lon'], lat, lon) <= MATCH_RADIUS_M:
            count += 1
            if last_date is None or d > last_date:
                last_date = d
    status[str(f['id'])] = {
        'last_detection': last_date.isoformat() if last_date else None,
        'detections': count
    }
```

The flare list is read live from the repo's `data/query` file, so flare IDs always match the website exactly.

### Output structure

```json
{
  "_meta": {
    "generated": "2026-10-08",
    "window_days": 365,
    "match_radius_m": 500,
    "source": "NASA FIRMS VIIRS S-NPP (SP + NRT topup)",
    "bbox": "38.7,29.0,48.6,37.4",
    "flares": 437,
    "detections_in_window": 148485
  },
  "flares": {
    "13302378269": { "last_detection": "2026-10-07", "detections": 1207 },
    "13915525284": { "last_detection": null,         "detections": 0 }
  }
}
```

| Field | Description |
|---|---|
| `last_detection` | ISO date of the most recent VIIRS detection within 500 m, or `null` if none in the window |
| `detections` | Number of VIIRS detections attributed to the flare in the 365-day window |

### Visualisation

In each flare popup the map shows **"Last satellite detection"** (the date, or "none in last 12 months") and **"Satellite sightings (past year)"** (the detection count). On the map itself, flares **not** seen within the last 30 days carry a coloured ring around the orange dot — the dot colour is never changed, only a halo is added:

| Ring | Meaning (time since last detection) |
|---|---|
| Amber solid | 1–3 months |
| Red solid | 3–12 months |
| Grey dashed | No detection in the past 12 months |

Ring **thickness** is scaled to detection frequency (thin for sparse, thick for constant burners), so a flare that burned heavily then stopped reads as a bold ring — the signature of a shut-in rather than a marginal site.

### Updating

1. Open the VIIRS matcher notebook (`tools/iraq_flaring_viirs_match.ipynb`) in Google Colab
2. Provide your FIRMS `MAP_KEY` (stored as a Colab Secret `FIRMS_MAP_KEY` after the first run)
3. Run all cells — the notebook pulls SP + NRT directly from the FIRMS API and performs the 500 m match
4. Download the generated `flare_viirs_status.json`
5. Commit it to the `data/` folder
6. The website reads this file on load and populates the popup line and status rings automatically

### Key result (October 2026)

| Metric | Value |
|---|---|
| Flares analysed | 437 |
| Detections in window | 148,485 |
| Seen within last 30 days | 372 |
| Last seen > 90 days ago | 22 |
| No detection in 12 months | 34 |
| Match radius | 500 m |
| Window | 365 days |
| Source | NASA FIRMS VIIRS S-NPP (SP + NRT top-up) |

### Note on the S-NPP feed (November 2026)

NASA's `VIIRS_SNPP_NRT` feed stopped returning data in November 2026. The October 2026 status file above was built before this and is unaffected. Before the next quarterly run (due around January 2027), the notebook's near-real-time top-up has to move to the NOAA-20 / NOAA-21 feeds, and the science-quality archive source needs checking. Any change of sensor will be reviewed and documented here before the new file is published.

---

## 7. Live Fire Detections (map layer)

**Source:** NASA FIRMS Area API (CSV), fetched in the browser on page load  
**Products:** `VIIRS_NOAA20_NRT` and `VIIRS_NOAA21_NRT` (near-real-time)  
**Window:** last 3 days  
**Area:** Iraq bounding box `38.7,29.0,48.6,37.4`

Both feeds are requested in parallel and merged; identical rows are removed. If one feed fails, the other is still shown. Until November 2026 this layer used `VIIRS_SNPP_NRT`, which stopped returning data. Each red dot's popup shows the detection time, confidence and fire radiative power (FRP).

This layer is a live view of what is burning now. It is separate from the 12-month activity status in section 6, which is pre-computed quarterly.

---

## 8. Night Lights Background

**Source:** NASA GIBS, layer `VIIRS_NOAA20_DayNightBand_At_Sensor_Radiance` (Web Mercator, max native zoom 8, ~600 m per pixel)  
**Coverage:** one recent night, chosen automatically  

The Day/Night Band image is not corrected for moonlight, so a moonlit night washes out the desert and lowers contrast. The site therefore picks the night as follows:

1. **Lunar check.** NOAA-20 passes over Iraq at about 01:30 local time (about 22:35 UTC on the GIBS date). For each of the last 35 days the site computes the moon's altitude and illuminated fraction at that moment over Baghdad (an inline port of SunCalc, BSD-2-Clause). A night is usable when *illuminated fraction × sin(altitude)* is below 0.15, i.e. the moon is down, or low and dim.
2. **Image check.** For the most recent usable nights, the site reads one desert tile (zoom 6, covering western Iraq and Baghdad) and accepts the first night whose tile has data and a median brightness below 50 (0–255). Moonlit desert measures 60+; dark nights 20–40. This also skips a night whose data has not arrived yet.

If the tile cannot be read, the lunar choice is used. Around full moon the background can be up to about 12 days old. The chosen date is shown in the map attribution ("night of …").

This is a background only. Bright spots include cities, roads and greenhouses as well as flares; flare locations and detections come from sections 1 and 7.

---

## 9. Oil Wells and Well Sites (background context, `data/iraq_wells.json`)

**Source:** OpenStreetMap via Overpass API  
**Tags:** `man_made=petroleum_well` (wells) and `industrial=wellsite` (well-site areas, usually with `landuse=industrial`)  
**Coverage:** All of Iraq  
**Shown:** from zoom 11, on the three imagery backgrounds only (High Resolution Satellite, Satellite Archive, Sentinel-2 Cloudless), as part of the background (not a layer, not clickable). It is hidden on Night Lights and Dark Canvas, and on OpenStreetMap, which already draws well sites itself

The map draws every mapped oil well as a small dot and every well site as a faint outline under the flares, so a flare can be read against the field and pad it sits on. It is context only: no figures on the site are calculated from it.

### How it is generated

`tools/wells_snapshot.py` runs this Overpass query and writes a compact file (wells as `[lat, lon]`, well sites as outer rings of `[lat, lon]`, rounded to 5 decimals):

```
[out:json][timeout:300];
area["ISO3166-1"="IQ"][admin_level=2]->.iq;
nwr["man_made"="petroleum_well"](area.iq)->.wells;
(
  way["industrial"="wellsite"](area.iq);
  relation["industrial"="wellsite"](area.iq);
)->.sites;
.wells out center;
.sites out geom;
```

Wells mapped as areas are reduced to their centre point. Inner rings of multipolygon well sites are dropped.

### Updating

The **Wells snapshot** workflow runs automatically once a month (1st of the month, 03:17 UTC). It can also be run any time from the repo's Actions tab ("Run workflow"), e.g. after a mapping session. Each run is a single Overpass query for all of Iraq, and it commits `data/iraq_wells.json` only if the wells or well sites changed. Live OSM mode does not fetch wells; the background always uses this snapshot.

---

## 10. Monthly OSM Flare Backup (`data/osm/`)

**Source:** OpenStreetMap via Overpass API  
**Tag:** `man_made=flare`, all of Iraq  
**Schedule:** 1st of each month, 03:41 UTC (GitHub Action "Flares backup"), or on demand from the Actions tab

A backup of the flare data as it stands in OSM, kept for two reasons: so vandalised or wrongly deleted flares can be checked and restored, and so anyone can download the data for their own analysis.

```
[out:xml][timeout:180];
area["ISO3166-1"="IQ"][admin_level=2]->.iq;
nwr["man_made"="flare"](area.iq)->.flares;
(.flares; .flares >;);
out meta;
```

`tools/flares_backup.py` writes:

- `data/osm/iraq_flares.osm`: the Overpass response as OSM XML, with IDs, versions, timestamps, changesets, editors and the nodes of any flare drawn as a way. It opens in JOSM.
- `data/osm/iraq_flares.geojson`: one feature per flare (Point for nodes; Polygon or LineString for ways) with OSM type, ID, link, version, timestamp, changeset and all tags. Editor names are left out of this file.
- `data/osm/archive/YYYY-MM/`: a copy of both files for that month.

Files are only rewritten when the flare data changed, so an unchanged month produces no commit. Git history keeps every earlier version as well.

This backup is separate from the map's preloaded snapshot (`data/query`, section 1), which is still updated by hand as a checked baseline, so a vandalised edit in OSM can't reach the map's default view automatically.

### Using it after vandalism

Compare the latest backup with the current OSM data (for example by opening both in JOSM, or loading both GeoJSON files in QGIS). The `.osm` file gives the exact tags, positions and version numbers that flares had before the change. Restore through a normal OSM edit (or JOSM's reverter plugin for whole changesets), not by uploading the old file directly.

