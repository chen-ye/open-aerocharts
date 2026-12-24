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
| **Runway & Threshold Enrichment**   | `APT_RWY.csv`, `APT_RWY_END.csv`         | ✅ Implemented | `data/nasr_runways.json` (runway lighting `HIRL`/`MIRL`/`LIRL`, markings, `als_type`, `has_rabbit`, `reil`, `centerline_lights`, `tdz_lights`, `vgsi`/`vgsi_angle`, `ils_type`, displaced thresholds, LAHSO, TDZE, geodesic true bearings; paved military runways with `surface_type` `H`/`1` and published ILS/LOC approaches `end*_has_ils` promote NASR `marking_type: "NONE"` to `"PIR"` / `"NPI"`, while unpaved stays `"NONE"`) |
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

- **Base URL:** `https://services6.arcgis.com/ssFJjBXIUyZDrSYZ/ArcGIS/rest/services`
- **Query pattern:** `{base}/{ServiceName}/FeatureServer/0/query`
  - Paged GeoJSON with `geometryPrecision=7` on `AM_*` airport mapping layers
  - `outFields` projection and keyset pagination
  - HTTP/JSON `429` retry backoff and bounded `max_workers=4` concurrency
- **Why not Hub v3 bulk downloads:** `adds-faa.opendata.arcgis.com/api/v3/datasets/...` still responds HTTP `200 OK`, but serves unprojected S3-cached whole-dataset snapshots (observed `AM_Runway` serving `440` features / `190` airports vs. `502` features / `227` airports on the live FeatureServer), so the pipeline queries `services6.arcgis.com` directly.

| Layer                                    | FeatureServer Service              | Status         | Output                                                      |
| ---------------------------------------- | ---------------------------------- | -------------- | ----------------------------------------------------------- |
| Special Use Airspace                     | `Special_Use_Airspace`             | ✅ Implemented | `data/airspaces.fgb` (merged)                               |
| Boundary Airspace (ARTCC/FIR/CTA)        | `Boundary_Airspace`                | ✅ Implemented | `data/boundary_airspace.fgb` + deduplicated sided-label `data/boundary_lines.fgb` (`→ boundary.pmtiles`; `TRSA` routed into `airspaces.pmtiles` + `airspaces_3d.bin`) |
| Mode C Veil                              | `Class_Airspace` (`LOCAL_TYPE='MODE C'`) | ✅ Implemented | `data/airspaces.fgb` (merged)                         |
| Holding Pattern                          | `HoldingPattern` (internal layer `name`: `Holding_Pattern`; `Holding_Pattern/FeatureServer/0` returns ArcGIS JSON error `400 Invalid URL`) | ✅ Implemented | `data/holding_patterns.fgb` |
| Digital Obstacle File (DOF)              | `Digital_Obstacle_File`            | ✅ Implemented | `data/obstacles.fgb`, plus `CTRL TWR` height fusion (`atc_towers`) |
| Military Training Routes (`MTR_Segment`) | `MTRSegment`                       | ✅ Implemented | `data/mtrs.fgb`, `data/mtr_corridors.fgb` (`→ vfr.pmtiles`) |
| Airport Mapping — Runways                | `AM_Runway`                        | ✅ Implemented | `data/diagrams/runways.geojsonl` (`→ airport_diagrams.pmtiles`) |
| Airport Mapping — Taxiways               | `AM_Taxiway`                       | ✅ Implemented | `data/diagrams/surface_pavement.geojsonl` (`kind: "taxiway"`, `→ airport_diagrams.pmtiles`) |
| Airport Mapping — Aprons                 | `AM_Apron`                         | ✅ Implemented | `data/diagrams/surface_pavement.geojsonl` (`kind: "apron"`, `→ airport_diagrams.pmtiles`) |
| Airport Mapping — Stopways / Blastpads   | `AM_Stopway`                       | ✅ Implemented | `data/diagrams/stopways.geojsonl` (`→ airport_diagrams.pmtiles`) |
| Airport Mapping — Hot Spots              | `AM_Hotspot`                       | ✅ Implemented | `data/diagrams/hotspots.geojsonl` (`→ airport_diagrams.pmtiles`) |
| Airport Mapping — Wind Indicators        | `AM_Wind_Indicator`                | ✅ Implemented | `data/diagrams/windsocks.geojsonl` (`→ airport_diagrams.pmtiles`) |
| Airport Mapping — Beacons                | `AM_Beacon`                        | ✅ Implemented | Auxiliary tower anchor fusion (`atc_towers`)                |
| Airport Mapping — Buildings              | `AM_Building`                      | ✅ Implemented | Tower anchor (`TWR`) & terminal orientation (`atc_towers`, `gates`) |

---

### From FAA d-TPP Airport Diagrams & Chart Supplement (`aeronav.faa.gov`)

Selective extraction from FAA d-TPP PDFs (`src/dtpp/`, using `pypdf`) for airports not yet covered by ADDS `AM_*` (`Cycle 2612` / `261126` / `AFD 29oct2026`):

| Layer | Source & Processing | Status | Output |
| :--- | :--- | :--- | :--- |
| **Hot Spots** | Chart Supplement `all_hotspot.pdf` descriptions + `RGB(0.584, 0.318, 0.004)` amber rings/arcs/callouts extracted via `pypdf` content-stream walker, Fitzgibbon ellipse arc merging, and `16×24` glyph IoU templates | ✅ Implemented | `data/dtpp_hotspots_raw.geojson` (`339` features across `188` airports absent from `AM_Hotspot`) → `hotspots.geojsonl` |
| **Civil APD Pavement** | Selective `d-TPP_Metafile.xml` civil APDs (`586` downloaded of `923` total; `548` verified alignment to merged NASR/CIFP runways + IAC-9 graticule snapping, incl. `43` width-normalized; `38` rejected to OSM fallback; `0.39 pt` inset-box masking, `RGB(0.812, 0.812, 0.812)` even-odd fill extraction, fail-closed unmasked-inset guard) | ✅ Implemented | `data/dtpp_pavement_raw.geojson` (`544` distinct civil airports absent from `AM_Apron`/`AM_Taxiway`; `530` emitted after `14` manual overrides) → `surface_pavement.geojsonl` (`kind: "mixed"`, `source: "DTPP"`) |

Download: `https://aeronav.faa.gov/d-tpp/{yynn}/xml_data/d-TPP_Metafile.xml`, `https://aeronav.faa.gov/d-tpp/{yynn}/{pdf_name}`, and `https://aeronav.faa.gov/afd/{ddmmmyyyy}/all_hotspot.pdf` (template placeholders `{yynn}` / `{ddmmmyyyy}`; 28-day d-TPP + 56-day Chart Supplement `[0, -28d, +28d, -56d]` fallback, cached under `data/dtpp/`).

#### d-TPP Selection & Alignment Funnel

See [`dtpp_report.md`](../faa-ais-pmtiles/reports/dtpp_report.md) (auto-generated each cycle by `uv run dtpp-report`) for the current cycle's selection funnel, alignment verification metrics, rejection breakdown, and OSM taxiway centerline containment warnings.

- OSM is **not** used as geometric truth for alignment (only as a tie-breaker on 180°-symmetric single-runway fields when text, north-arrow, and graticule cues are inconclusive).

#### Georeferencing Strategy

- **Primary reference:** Merged NASR + CIFP runway polygons (`data/diagrams/runways.geojsonl`), matched against solid black PDF runway fills (`RGB(0, 0, 0)`), not printed graticules.
- **Why FAA graticules are not primary:** FAA PDFs are drafted in ellipsoidal WGS84/NAD83 rather than NAD27/spherical coordinates, but full-line `1'` grids show `5–16 m` rigid shifts or `0.3–3.3%` scale differences relative to NASR runways and OSM taxiways (`KOWB`, `KUES`, `KGYH`, `KACT`), and interior `30"` crosshairs can be mis-spaced (`KCSM` `-1.88%`).
- **Gated graticule snapping:** Ignores short `30"` tick dashes (`max_len_pt < 15.0` and `span_pt < 40.0`). Snapping runs only when `m_init` is weak (`init_iou < 0.90` or `init_err > 1.0 m`, e.g., `KOAK`/`KLRU`) or pre-snap residuals agree within `2.5 m` shift and `0.25%` scale per axis. Length-normalized graticule weight is capped at `<= 0.75` on multi-runway plates, and pass-2 re-snapping is skipped when pass 1 rolls back.
- **Width-collapse guard:** Multi-runway refinement switches to centerline midlines when PDF fill width differs by `> 5%` from NASR `width_ft`.
- **Manual override fallback:** `src/dtpp/surface_overrides.json` (`force_osm_pavement`) provides manual per-airport fallback to OSM on stale, shifted, or incomplete APDs (`14` entries: `KDEC`, `KGKY`, `KHTH`, `KJAN`, `KJQF`, `KLEB`, `KMCC`, `KMHR`, `KMHV`, `KMYL`, `KOTH`, `KRNM`, `KTHV`, `KTVL`).

---

### Airport Surface & Auxiliary Open Data Sources (QLever OSM Planet, USWTDB, HIFLD)

| Layer                        | Source & Processing                                                                                              | Status         | Output                                    |
| ---------------------------- | ---------------------------------------------------------------------------------------------------------------- | -------------- | ----------------------------------------- |
| **US Aeroway Polygons**      | QLever OSM Planet SPARQL (`geof:sfIntersects` US relation `148838`: `apron`, `helipad`, `terminal`)              | ✅ Implemented | `surface_pavement` (`kind: "apron"`, single-source fallback when absent from both `AM` and `DTPP`), `helipads`, terminal facade orientation (`→ airport_diagrams.pmtiles`) |
| **US Aeroway Lines**         | QLever OSM Planet SPARQL (`taxiway`, `taxilane`)                                                                 | ✅ Implemented | `taxiway_centerlines`, buffered `surface_pavement` (`kind: "taxiway"`, single-source fallback when absent from both `AM` and `DTPP`, `→ airport_diagrams.pmtiles`) |
| **US Aeroway Surface Features** | QLever OSM Planet SPARQL (`parking_position`, `gate`, `jet_bridge`, `holding_position`, `windsock`, `stopway`, `tower` / `control_tower`) | ✅ Implemented | `gates`, `jetbridges`, synthesized `hold_shorts`, fallback `stopways` / `windsocks`, fused `atc_towers` (`→ airport_diagrams.pmtiles`) |
| **Mountain Passes**          | QLever OSM Planet SPARQL (`geof:sfIntersects`, `mountain_pass=yes`, US relation `148838`)                        | ✅ Implemented | `data/mountain_passes.fgb` (`→ vfr.pmtiles`) |
| **Wind Farms**               | USGS USWTDB (`uswtdbGeoJSON.zip`) clustered in 5 km AEQD + FAA DOF `WINDMILL` `AMSL`/`AGL` enrichment            | ✅ Implemented | `data/wind_farms.fgb` (`→ vfr.pmtiles`)   |
| **Power Transmission Lines** | HIFLD `Electric_Power_Transmission_Lines/FeatureServer/0` (`>= 115 kV` overhead, tiered at `z6`/`z7`/`z9`)       | ✅ Implemented | `data/powerlines.geojson` (`→ vfr.pmtiles`) |

#### OpenStreetMap ODbL Attribution & `source` Filtering

`airport_diagrams.pmtiles` fuses authoritative FAA datasets (`AM_*`, `DTPP`, `NASR`, `CIFP`, `DOF`) with OpenStreetMap aeroway geometry fetched via QLever OSM Planet (`© OpenStreetMap contributors`, licensed under the [Open Database License (ODbL)](https://www.openstreetmap.org/copyright)).

- **Attribution**: Any client rendering `airport_diagrams.pmtiles` must include OpenStreetMap attribution (`FAA ADDS/d-TPP/NASR/CIFP/DOF · © OpenStreetMap contributors`).
- **Provenance Filtering (`source`)**: Every feature in `airport_diagrams.pmtiles` carries an explicit `source` property (`"AM"`, `"DTPP"`, `"CIFP"`, `"NASR"`, `"DOF"`, or `"OSM"`). The unified `surface_pavement` layer (`23,653` features; `kind: "taxiway" | "apron" | "mixed"`) enforces a strict single pavement source per airport under **`AM > DTPP > OSM`** precedence (`AM`: `11,165` features / `229` airports — `880` aprons / `227` airports, `10,285` taxiways / `229` airports; `DTPP`: `530` `kind: "mixed"` features / `530` civil non-`AM` airports after `14` `surface_overrides.json` fallbacks; `OSM`: `11,958` features / `4,792` airports — `6,686` aprons / `3,429` airports, `5,272` taxiways / `4,515` airports; `0` mixed-source airports). Hot spots enforce **`AM_Hotspot > DTPP`** (`AM`: `163` / `74` airports; `DTPP`: `339` / `188` airports; `0` overlap). Downstream consumers needing strictly federal-only surfaces can filter `source != "OSM"`.

---

### Terrain DEM & Basemaps

- **3D Terrain & Hillshade**: **[Mapterhorn](https://mapterhorn.com/attribution)** (`https://tiles.mapterhorn.com/{z}/{x}/{y}.webp`), Terrarium-encoded 512 px WebP `raster-dem` tiles served across `z0–z15` (combining USGS 3DEP 10 m + 1 m LiDAR in the US and Copernicus GLO-30 globally). Replaces AWS Open Data Registry Terrarium Tiles; client sets `encoding="terrarium"` explicitly (`maplibre-gl` defaults to `"mapbox"`).
- **Basemaps**: CartoCDN, MapTiler, and Protomaps vector/raster styles, plus optional Esri World Imagery.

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
