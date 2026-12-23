# Data Sources

Tracking document for all aeronautical data sources used in the open-aerocharts
pipeline.

## Active Sources

### From CIFP (ARINC 424)

| Layer                     | Status         | Output                                           |
| ------------------------- | -------------- | ------------------------------------------------ |
| **Airports & Heliports**  | ✅ Implemented | `data/airports.geojson`*                         |
| **Navaids (VHF/NDB)**     | ✅ Implemented | `data/navaids.fgb`                               |
| **Procedures (SID/STAR)** | ✅ Implemented | `data/procedures.fgb`                            |
| **Airways**               | ✅ Implemented | `data/airways.fgb`                               |
| **Grid MORA (`AS` records)** | ✅ Implemented | `data/grid_mora_lines.fgb`, `data/grid_mora_labels.fgb` (`→ enroute.pmtiles`) |
| **Runways**               | ✅ Implemented | `data/runways.fgb`                               |
| **Localizers**            | ✅ Implemented | `data/localizers.fgb`                            |
| **Waypoints**             | ✅ Implemented | `data/waypoints.fgb`                             |

\*_Merged with operational NASR facilities (`APT_BASE.csv` + `APT_RWY.csv`) and written as GeoJSON so Tippecanoe respects explicit `minzoom` and rank-based feature preservation. Runways merge CIFP + ADDS._

CIFP download: https://aeronav.faa.gov/Upload_313-d/cifp/

---

### From NASR 28-Day Subscription (CSV)

| Layer                               | Source Files                             | Status         | Output                                                       |
| ----------------------------------- | ---------------------------------------- | -------------- | ------------------------------------------------------------ |
| **Airport & Heliport Facilities**   | `APT_BASE.csv`, `APT_RWY.csv`            | ✅ Implemented | `data/nasr_facilities.json`, `data/nasr_metadata.json` (`elevation`, `icao_id`, `faa_id`, `has_tower`, `tower_type`, `far_139`, `mag_var_deg`, genuine `beacon_color`) |
| **Runway & Threshold Enrichment**   | `APT_RWY.csv`, `APT_RWY_END.csv`         | ✅ Implemented | `data/nasr_runways.json` (runway lighting `HIRL`/`MIRL`/`LIRL`, markings, `als_type`, `has_rabbit`, `reil`, `centerline_lights`, `tdz_lights`, `vgsi`/`vgsi_angle`, `ils_type`, displaced thresholds, LAHSO, TDZE, geodesic true bearings) |
| **Airport Communication Frequencies** | `FRQ.csv`                              | ✅ Implemented | Enriches `data/airports.geojson` (`frequencies` JSON array)  |
| **Navaid Remarks & VOR Checkpoints** | `NAV_BASE.csv`, `NAV_RMK.csv`, `NAV_CKPT.csv` | ✅ Implemented | Enriches `data/navaids.fgb` (`remarks`, `checkpoints`)       |
| **Airway Segment Altitudes (MCA)**  | `AWY_SEG_ALT.csv`                        | ✅ Implemented | Enriches `data/airways.fgb` (`mca`, `mca_info`)              |
| **Parachute Jump Areas (PJA)**      | `PJA_BASE.csv`                           | ✅ Implemented | `data/pja_raw.geojson` → `data/parachute_areas.fgb`          |
| **VFR Waypoints & Charted Fixes**   | `FIX_BASE.csv`, `FIX_CHRT.csv`           | ✅ Implemented | `data/vfr_waypoints.fgb` (`→ vfr.pmtiles`), `data/waypoints.fgb` |
| **Military Training Routes (MTR)**  | `MTR_BASE.csv`, `MTR_PT.csv`             | ✅ Implemented | Backfills `data/mtrs.fgb` (`→ vfr.pmtiles`)                 |
| **Client Search Index**             | `APT_BASE.csv`, `FIX_BASE.csv` + CIFP    | ✅ Implemented | `../client/public/search_index.json.gz` (gzipped compact JSON) |

Download:
`https://nfdc.faa.gov/webContent/28DaySub/{cycle-date}/28DaySubscription_CSV.zip` (fallback `extra/{dd_Mon_YYYY}_CSV.zip`)

---

### From NFDC 28-Day Subscription (Shapefiles)

| Layer                    | Status         | Output                        |
| ------------------------ | -------------- | ----------------------------- |
| Class Airspace (B/C/D/E) | ✅ Implemented | `data/airspaces.fgb` (merged) |

Download:
`https://nfdc.faa.gov/webContent/28DaySub/{cycle-date}/class_airspace_shape_files.zip`

---

### From ADDS ArcGIS FeatureServers (`services6.arcgis.com`)

Base URL: `https://services6.arcgis.com/ssFJjBXIUyZDrSYZ/ArcGIS/rest/services`
Query pattern: `{base}/{ServiceName}/FeatureServer/0/query` (paged GeoJSON with `geometryPrecision=7` on `AM_*` airport mapping layers, HTTP/JSON `429` retry backoff, and bounded `max_workers=4` concurrency). Hub v3 bulk-download URLs (`adds-faa.opendata.arcgis.com/api/v3/datasets/...`) still respond HTTP `200 OK`, but return unprojected S3-cached whole-dataset snapshots (observed `AM_Runway` serving `440` features / `190` airports vs. `502` features / `227` airports on the live FeatureServer), so the pipeline queries `services6.arcgis.com` directly for live data, `outFields` projection, `geometryPrecision=7`, keyset pagination, and `429` retry handling.

| Layer                                    | FeatureServer Service              | Status         | Output                                                      |
| ---------------------------------------- | ---------------------------------- | -------------- | ----------------------------------------------------------- |
| Special Use Airspace                     | `Special_Use_Airspace`             | ✅ Implemented | `data/airspaces.fgb` (merged)                               |
| Boundary Airspace (ARTCC/FIR)            | `Boundary_Airspace`                | ✅ Implemented | `data/boundary_airspace.fgb`                                |
| Mode C Veil                              | `Class_Airspace` (`LOCAL_TYPE='MODE C'`) | ✅ Implemented | `data/airspaces.fgb` (merged)                         |
| Holding Pattern                          | `HoldingPattern` (internal layer `name`: `Holding_Pattern`; `Holding_Pattern/FeatureServer/0` returns ArcGIS JSON error `400 Invalid URL`) | ✅ Implemented | `data/holding_patterns.fgb` |
| Digital Obstacle File (DOF)              | `Digital_Obstacle_File`            | ✅ Implemented | `data/obstacles.fgb`, plus `CTRL TWR` height fusion (`atc_towers`) |
| Military Training Routes (`MTR_Segment`) | `MTRSegment`                       | ✅ Implemented | `data/mtrs.fgb`, `data/mtr_corridors.fgb` (`→ vfr.pmtiles`) |
| Airport Mapping — Runways                | `AM_Runway`                        | ✅ Implemented | `data/diagrams/runways.geojsonl` (`→ airport_diagrams.pmtiles`) |
| Airport Mapping — Taxiways               | `AM_Taxiway`                       | ✅ Implemented | `data/diagrams/am_taxiways.geojsonl` (`→ airport_diagrams.pmtiles`) |
| Airport Mapping — Aprons                 | `AM_Apron`                         | ✅ Implemented | `data/diagrams/am_aprons.geojsonl` (`→ airport_diagrams.pmtiles`) |
| Airport Mapping — Stopways / Blastpads   | `AM_Stopway`                       | ✅ Implemented | `data/diagrams/stopways.geojsonl` (`→ airport_diagrams.pmtiles`) |
| Airport Mapping — Hot Spots              | `AM_Hotspot`                       | ✅ Implemented | `data/diagrams/hotspots.geojsonl` (`→ airport_diagrams.pmtiles`) |
| Airport Mapping — Wind Indicators        | `AM_Wind_Indicator`                | ✅ Implemented | `data/diagrams/windsocks.geojsonl` (`→ airport_diagrams.pmtiles`) |
| Airport Mapping — Beacons                | `AM_Beacon`                        | ✅ Implemented | Auxiliary tower anchor fusion (`atc_towers`)                |
| Airport Mapping — Buildings              | `AM_Building`                      | ✅ Implemented | Tower anchor (`TWR`) & terminal orientation (`atc_towers`, `gates`) |

---

### Airport Surface & Auxiliary Open Data Sources (QLever OSM Planet, USWTDB, HIFLD)

| Layer                        | Source & Processing                                                                                              | Status         | Output                                    |
| ---------------------------- | ---------------------------------------------------------------------------------------------------------------- | -------------- | ----------------------------------------- |
| **US Aeroway Polygons**      | QLever OSM Planet SPARQL (`geof:sfIntersects` US relation `148838`: `apron`, `helipad`, `terminal`)              | ✅ Implemented | `am_aprons` (non-`AM` fallback), `helipads`, terminal facade orientation (`→ airport_diagrams.pmtiles`) |
| **US Aeroway Lines**         | QLever OSM Planet SPARQL (`taxiway`, `taxilane`)                                                                 | ✅ Implemented | `taxiway_centerlines`, buffered `am_taxiways` fallback (non-`AM` airports, `→ airport_diagrams.pmtiles`) |
| **US Aeroway Surface Features** | QLever OSM Planet SPARQL (`parking_position`, `gate`, `jet_bridge`, `holding_position`, `windsock`, `stopway`, `tower` / `control_tower`) | ✅ Implemented | `gates`, `jetbridges`, synthesized `hold_shorts`, fallback `stopways` / `windsocks`, fused `atc_towers` (`→ airport_diagrams.pmtiles`) |
| **Mountain Passes**          | QLever OSM Planet SPARQL (`geof:sfIntersects`, `mountain_pass=yes`, US relation `148838`)                        | ✅ Implemented | `data/mountain_passes.fgb` (`→ vfr.pmtiles`) |
| **Wind Farms**               | USGS USWTDB (`uswtdbGeoJSON.zip`) clustered in 5 km AEQD + FAA DOF `WINDMILL` `AMSL`/`AGL` enrichment            | ✅ Implemented | `data/wind_farms.fgb` (`→ vfr.pmtiles`)   |
| **Power Transmission Lines** | HIFLD `Electric_Power_Transmission_Lines/FeatureServer/0` (`>= 115 kV` overhead, tiered at `z6`/`z7`/`z9`)       | ✅ Implemented | `data/powerlines.geojson` (`→ vfr.pmtiles`) |

#### OpenStreetMap ODbL Attribution & `source` Filtering

`airport_diagrams.pmtiles` fuses authoritative FAA datasets (`AM_*`, `NASR`, `CIFP`, `DOF`) with OpenStreetMap aeroway geometry fetched via QLever OSM Planet (`© OpenStreetMap contributors`, licensed under the [Open Database License (ODbL)](https://www.openstreetmap.org/copyright)).

- **Attribution**: Any client rendering `airport_diagrams.pmtiles` must include OpenStreetMap attribution (`FAA ADDS/NASR/CIFP/DOF · © OpenStreetMap contributors`).
- **Provenance Filtering (`source`)**: Every feature in `airport_diagrams.pmtiles` carries an explicit `source` property (`"AM"`, `"CIFP"`, `"NASR"`, `"DOF"`, or `"OSM"`). For `am_aprons` and `am_taxiways`, FAA `AM_*` polygons win exclusively per airport so zero FAA/OSM duplicates coexist inside the tiles; downstream consumers needing strictly federal-only surfaces can filter `source != "OSM"`.

#### Why FAA d-TPP Airport Diagram (APD) PDFs Are Excluded

FAA Digital Terminal Procedures Publication (`d-TPP`) Airport Diagram (`APD`) plates are excluded from this initial surface pipeline in favor of structured `AM_*` + `NASR` + `DOF` + `OSM` vector fusion (verified against Cycle `2613`, `24 DEC 2026 – 21 JAN 2027`):

- `d-TPP` publishes **`930` unique APD airports** (`798` civil + `132` military, `932` PDFs) vs. `227` live (`271` pending `24 Dec 2026`) airports in ADDS `AM_*`.
- They are excluded from this initial pipeline not because their vectors are unusable, but because `RGB(0.812)` PDF fills do not separate `am_aprons` from `am_taxiways`, lack per-polygon taxiway designators/lighting attributes, require automated Runway+Graticule georeferencing (civil APDs omit GeoPDF `/VP` metadata), and require inset-box masking (~7% of civil plates).
- Georeferenced `d-TPP` APD extraction remains a high-value future backfill specifically for FAA Hot Spot rings (`RGB(0.584, 0.318, 0.004)`, missing at `213` airports outside `AM_Hotspot`) and paved surface geometry for the `~535–578` non-`AM` civil APD airports.
- For this initial release, fusing active FAA ADDS `AM_*` polygons/hotspots/windsocks, NASR `APT_BASE`/`APT_RWY`/`APT_RWY_END` metadata, DOF `CTRL TWR` heights, and QLever OSM aeroway networks produces compact, strictly typed 13-layer MVT vector tiles (`airport_diagrams.pmtiles`) across both major commercial hubs and GA fields.

---

## Omitted VFR Elements & Basemap Rationale

The following VFR chart elements are intentionally excluded from the aeronautical overlay pipeline:

- **`pop-village` (Populated Places)**: Already rendered across all Protomaps (`places` `kind="locality"`), CartoCDN, and MapTiler basemap themes; adding an aeronautical overlay duplicates and collides with basemap place labels.
- **`relief-peak` (Mountain Peaks)**: Present in Protomaps `pois` (`kind="peak"`, `elevation` in meters at `z11`–`z14`, rendered in `light`/`dark`) and MapTiler Outdoor (feet, `z7`–`z14`); omitted to avoid cluttering and duplicating basemap terrain labels.
- **Visual Landmarks (`lm-lookout`, `lm-mine`, `lm-outdoor-theater`, `lm-cg-station`)**: Omitted from Protomaps (except unstyled `quarry` centroids and stripped `cinema` tags lacking `drive_in=yes`), and USGS GNIS dropped `Tower` and `Mine` feature classes in Oct 2026, leaving no authoritative federal open dataset.
- **Named VFR Checkpoints** (magenta call-in flags such as *"Sunol Grade"*): FAA NASR and ADDS open vector feeds do not publish named VFR checkpoints (`FIX_BASE.csv` carries only `VP*` 5-letter VFR waypoints with blank `CHARTING_REMARK`).

---

## Potential Future Sources (ADDS ArcGIS)

| Dataset                           | Item ID | Notes                                   |
| --------------------------------- | ------- | --------------------------------------- |
| Designated_Point (Waypoints)      | _TBD_   | Richer than CIFP waypoints              |
| ATS_Route / RoutePortion          | _TBD_   | Pre-built airway geometry               |
| NAVAID_System / NAVAID_Component  | _TBD_   | Could replace CIFP navaids              |
| ILS_System / ILS_Component        | _TBD_   | Richer ILS data than CIFP localizers    |
| MSA_Center / MSA_Arc              | _TBD_   | Minimum Sector Altitudes                |
| Terminal_Arrival_Area (TAA)       | _TBD_   | RNAV arrival areas                      |
| TFR_Area                          | _TBD_   | Temporary Flight Restrictions (dynamic) |
