# CIFP to PMTiles Data Pipeline

This directory contains a pipeline for automatically downloading and converting
FAA aeronautical datasets into MapLibre/Mapbox compatible 3D PMTiles.

## Pipeline Architecture

The pipeline is split into two distinct phases to ensure data quality and
rendering performance.

### Phase 1: Download & Normalization

In this phase, raw datasets are fetched from multiple FAA portals and normalized
into intermediate bulk geodata formats (**FlatGeobuf** and **GeoJSON**).

- **Data Transformation**:
  - Irrelevant properties are dropped to minimize tile size.
  - Geometries are postprocessed (e.g., coalescing Class E airspace boundaries).
  - Coordinates are mapped to 3D `[lon, lat, elevation]` for engine
    compatibility.
- **Client-Side Optimization**: The resulting schema is tailored for direct
  high-performance rendering in the browser.

### Phase 2: Tileization

Normalized data is processed through `tippecanoe` to produce a collection of
vector PMTiles.

- **Semantic Split**: Archives are organized by data importance and information
  density.
- **Optimal Zoom Levels**: Each archive is compiled with specific zoom
  constraints to balance detail versus performance.
- **Feature Preservation**: High-priority features (e.g., major airports) use
  custom flags to bypass standard density-based truncation.

---

## Data Flow Mapping

| Feature                  | Primary Datasource                       | Intermediate Format         | Final Output / PMTile Archive        |
| :----------------------- | :--------------------------------------- | :-------------------------- | :----------------------------------- |
| **Airports & Heliports** | NASR (`APT_BASE`/`APT_RWY`/`FRQ`) + CIFP | `data/airports.geojson`*    | `airports_navaids.pmtiles`           |
| **Navaids (VHF/NDB)**    | CIFP (ARINC 424) + NASR (`NAV_BASE`/`NAV_RMK`/`NAV_CKPT`) | `data/navaids.fgb` | `airports_navaids.pmtiles` |
| **Airspaces (B/C/D)**    | NFDC Shapefiles                          | `data/airspaces.fgb`        | `airspaces.pmtiles` + `airspaces_3d.bin` |
| **Airspaces (SUA)**      | ADDS ArcGIS                              | `data/airspaces.fgb`        | `airspaces.pmtiles` + `airspaces_3d.bin` |
| **Airspaces (Class E)**      | NFDC Shapefiles                                          | `data/airspaces_e.fgb`                          | `enroute.pmtiles`                    |
| **Airways**                  | CIFP (ARINC 424) + NASR (`AWY_SEG_ALT`)                  | `data/airways.fgb`                              | `enroute.pmtiles`                    |
| **Grid MORA**                | CIFP (ARINC 424 `AS` records)                            | `data/grid_mora_lines.fgb`, `data/grid_mora_labels.fgb` | `enroute.pmtiles`            |
| **Runways & Labels**         | ADDS (`AM_Runway`) + CIFP + NASR (`APT_RWY`/`APT_RWY_END`) | `data/diagrams/runways.geojsonl`, `runway_labels.geojsonl`* | `airport_diagrams.pmtiles`           |
| **Localizers**               | CIFP (ARINC 424)                                         | `data/localizers.fgb`                           | `airports_navaids.pmtiles`           |
| **Waypoints**                | CIFP (ARINC 424) + NASR (`FIX_BASE`/`FIX_CHRT`)          | `data/waypoints.fgb`                            | `waypoints_obstacles.pmtiles`        |
| **Holding Patterns**         | ADDS ArcGIS (`HoldingPattern`)                           | `data/holding_patterns.fgb`                     | `waypoints_obstacles.pmtiles`        |
| **Obstacles**                | ADDS ArcGIS (`Digital_Obstacle_File`)                    | `data/obstacles.fgb`                            | `waypoints_obstacles.pmtiles`        |
| **Parachute Areas**          | NASR (`PJA_BASE.csv`)                                    | `data/parachute_areas.fgb`                      | `waypoints_obstacles.pmtiles`        |
| **VFR Waypoints**            | NASR (`FIX_BASE.csv`, `FIX_CHRT.csv`)                    | `data/vfr_waypoints.fgb`                        | `vfr.pmtiles`                        |
| **Military Training Routes** | ADDS (`MTRSegment`) + NASR (`MTR_BASE`/`MTR_PT`)         | `data/mtrs.fgb`, `data/mtr_corridors.fgb`       | `vfr.pmtiles`                        |
| **Mountain Passes**          | QLever OSM (`mountain_pass=yes`)                         | `data/mountain_passes.fgb`                      | `vfr.pmtiles`                        |
| **Wind Farms**               | USGS USWTDB + FAA DOF (`WINDMILL`)                       | `data/wind_farms.fgb`                           | `vfr.pmtiles`                        |
| **Power Transmission Lines** | HIFLD (`Electric_Power_Transmission_Lines`)              | `data/powerlines.geojson`*                     | `vfr.pmtiles`                        |
| **Airport Surface Diagrams** | ADDS (`AM_Apron`, `AM_Taxiway`, `AM_Stopway`, `AM_Hotspot`, `AM_Wind_Indicator`, `AM_Beacon`, `AM_Building`) + d-TPP APDs & Chart Supplement `all_hotspot.pdf` (`DTPP`) + DOF `CTRL TWR` + NASR + QLever OSM | `data/diagrams/*.geojsonl`* (10 surface layers) | `airport_diagrams.pmtiles`           |
| **Search Index**             | NASR (`APT_BASE.csv`, `FIX_BASE.csv`) + CIFP (ARINC 424) | —                                               | `../client/public/search_index.json.gz` |

_\*All 12 `airport_diagrams.pmtiles` layers are written as RFC 8142 newline-delimited GeoJSON (`.geojsonl`) and compiled with `tippecanoe -Z9 -z14 -d12 -D10 --buffer=2 --simplify-only-low-zooms -S4 -r1 -P --hilbert` so native MVT numeric/boolean types and per-feature `tippecanoe.minzoom` gates are preserved without silent feature drops._

_\*Before invoking Tippecanoe, the 4 migrated PMTiles pipelines (`enroute.pmtiles`, `airports_navaids.pmtiles`, `waypoints_obstacles.pmtiles`, `vfr.pmtiles`) convert their `.fgb` inputs to clean RFC 8142 `.geojsonl` via `fgb_to_geojsonl` to preserve native JSON/MVT numeric and boolean types (zero `Mixed` stringified integer types; `boundary.pmtiles` already had zero). Airports and power transmission lines remain GeoJSON so Tippecanoe respects explicit `minzoom` / priority ranks and voltage-tiered zoom cutoffs (`z6`/`z7`/`z9`)._

---

## Feature Schemas & Examples

### 1. Airports

- **Layer**: `airports`
- **Rank 1**: Major International Hubs (FAR 139 Index D/E) / Large Military (`>= 10,000'`)
- **Rank 2**: Regional/Commercial (FAR 139 A/B/C), Towered (`ATCT*`), or `>= 7,500'` Public/Military
- **Rank 3**: Public `K*` / `>= 4,000'` Airports & Seaplanes; Public/IFR/Military Heliports
- **Rank 4**: Remaining Public Fields & Public Ultralights/Gliderports/Balloonports; `>= 3,000'` or IFR Private Fields
- **Rank 5**: Remaining Private Strips, Private/Medical Heliports, and Private Special-Use Fields

```typescript
interface AirportProperties {
  id: string; // e.g., "KSJC"
  name: string; // e.g., "MINETA SAN JOSE INTL"
  type: "airport";
  facility_type:
    | "private"
    | "civil_hard"
    | "civil_soft"
    | "seaplane"
    | "seaplane_private"
    | "military"
    | "heliport"
    | "ultralight"
    | "gliderport"
    | "balloonport";
  surface: "S" | "H" | "W"; // Soft, Hard, Water
  rank: 1 | 2 | 3 | 4 | 5; // 1=Major, 5=Minor
  longest_runway: number; // in feet
  is_military: boolean;
  is_ifr: boolean;
  has_fuel: boolean; // FBO availability
  elevation: number; // Finite float feet MSL (never "" or null)
  icao_id?: string; // e.g., "KSJC" (omitted if none)
  faa_id?: string; // e.g., "SJC", "Y37"
  has_tower: boolean; // True iff active ATCT (TWR_TYPE_CODE != "NON-ATCT" and non-empty)
  tower_type?: string; // e.g., "ATCT", "ATCT-TRACON"
  far_139?: string; // e.g., "I E", "I C"
  mag_var_deg?: number; // Signed float degrees (East positive, West negative)
  beacon_color?: "WG" | "WY" | "WGY" | "SWG" | "W" | "Y" | "G"; // Genuine NASR BCN_LENS_COLOR (omitted when 'N' or blank)
  frequencies?: string; // JSON-encoded array of { use, freq, sector?, receive_only?, on_request?, remark? } from NASR FRQ.csv
}
```

Example:

```json
{
  "type": "Feature",
  "geometry": { "type": "Point", "coordinates": [-121.92, 37.36, 62.0] },
  "properties": {
    "id": "KSJC",
    "name": "SAN JOSE INTL",
    "rank": 1,
    "type": "airport"
  }
}
```

### 2. Navaids

- **Layer**: `navaids`

```typescript
interface NavaidProperties {
  id: string; // e.g., "SJC"
  name: string; // e.g., "SAN JOSE"
  frequency: number; // e.g., 114.1
  type: "vor" | "vordme" | "vortac" | "tacan" | "dme" | "vhf" | "ndb";
  rank: 2 | 3 | 4 | 5;
  remarks?: string; // JSON-encoded string[] from NASR NAV_RMK.csv
  checkpoints?: string; // JSON-encoded array of { type, bearing, altitude_ft?, airport_id?, description } from NASR NAV_CKPT.csv
}
```

Example:

```json
{
  "properties": {
    "id": "SJC",
    "name": "SAN JOSE",
    "frequency": 114.1,
    "type": "vor"
  }
}
```

### 3. Airspaces

- **Layer**: `airspaces`, `enroute`, `boundary_airspace`, `boundary_lines` (deduplicated single-copy `artcc`/`fir` `LineString` chains with `tier`, `left_name`, `right_name`, and `shared` for non-overlapping borders and sided labels)

```typescript
type AirspaceType =
  | "CLASS_B"
  | "CLASS_C"
  | "CLASS_D"
  | "E"
  | "A"
  | "MOA"
  | "R"
  | "W"
  | "P"
  | "D"
  | "TRSA"
  | "MODE C";
type BoundaryType =
  | "ARTCC"
  | "FIR"
  | "ACC"
  | "CLASS"
  | "SATA"
  | "CTA"
  | "CTA-P"
  | "ADIZ"
  | "DEF"
  | "UTA"
  | "OCA";

interface AirspaceProperties {
  name: string;
  type: AirspaceType | BoundaryType;
  airspace_class?: string;
  is_sua?: boolean;
  upper_limit: string; // e.g., "10000", "FL180", or "UNL"
  lower_limit: string; // e.g., "4000" or "SFC"
  upper_m?: number;
  lower_m?: number;
  upper_is_agl?: boolean;
  lower_is_agl?: boolean;
  local_type?: string;
  // SUA metadata (from ADDS ArcGIS)
  times_of_use?: string;
  gmt_offset?: string;
  dst_code?: string;
  controlling_agency?: string;
  comm_name?: string;
  sector?: string;
  exclusion?: string;
  remarks?: string;
  // Boundary airspace fields
  ident?: string;
}
```

Example:

```json
{
  "properties": {
    "name": "SAN FRANCISCO",
    "type": "CLASS_B",
    "airspace_class": "B",
    "upper_limit": "10000",
    "lower_limit": "4000"
  }
}
```

### 4. Airways

- **Layer**: `airways`

```typescript
interface AirwayProperties {
  airway: string; // e.g., "V230"
  mea: number; // Minimum Enroute Altitude (ft)
  mca?: number; // Minimum Crossing Altitude (ft, max of forward/opposite from NASR AWY_SEG_ALT.csv; 0 if none)
  mca_info?: string; // Formatted MCA summary (e.g., "25000 ft W BND @ AUGER")
  distance: number; // Segment distance in NM
  route_type: string; // e.g., "Victor", "GPS", or ARINC 424 route type
  structure: "Low" | "High";
  rank: 5;
}
```

Example:

```json
{
  "properties": { "airway": "V230", "mea": 5000, "structure": "Low" }
}
```

### 5. Waypoints & Obstacles

- **Layer**: `waypoints`, `vfr_waypoints`, `obstacles`

```typescript
interface WaypointProperties {
  id: string; // e.g., "VINCO"
  name: string;
  type: "named" | "rnav" | "compulsory" | "vfr" | "sectional_fix";
  usage?: "L" | "H" | "B" | ""; // Low, High, Both, Terminal
  charts?: string; // Chart depictions from NASR FIX_BASE.csv / FIX_CHRT.csv
  state?: string;
  compulsory?: boolean;
  rank: 3 | 4 | 5 | 6;
}

interface ObstacleProperties {
  type: string; // e.g., "T-L TWR"
  amsl: number; // Altitude Above Mean Sea Level
  agl: number; // Height Above Ground Level
  lighting: "N" | "U" | "D" | "W" | "R" | "M" | "L" | "S" | "H" | "C" | "F";
}
```

Example:

```json
{
  "properties": { "id": "VINCO", "type": "compulsory" }
}
```

### 6. Grid MORA & VFR Elements

- **`enroute.pmtiles` (`grid_mora_lines`, `grid_mora_labels`)**: Derived from CIFP `AS` records (`1° × 1°` off-route altitude grid with high/low terrain thresholds).
- **`vfr.pmtiles`**: Dedicated VFR overlay archive containing:
  - `vfr_waypoints` (NASR `FIX_BASE.csv` `VP*` waypoints & sectional fixes)
  - `mtrs` (ADDS `MTRSegment` corridors backfilled from NASR `MTR_BASE.csv`/`MTR_PT.csv`)
  - `mountain_passes` (QLever OSM `mountain_pass=yes`)
  - `wind_farms` (USGS USWTDB 5 km AEQD clusters enriched with FAA DOF `WINDMILL` heights)
  - `powerlines` (HIFLD overhead lines `>= 115 kV`, tiered at `z6`/`z7`/`z9`)

### 7. Airport Surface & Diagrams (`airport_diagrams.pmtiles`)

Compiled at `-Z9 -z14 -r1 -P --hilbert` from 12 newline-delimited GeoJSON (`.geojsonl`) layers fusing FAA ADDS `AM_*`, FAA d-TPP APDs & Chart Supplement (`DTPP`, parsed from PDF vector streams with `pypdf`), NASR (`APT_BASE` / `APT_RWY` / `APT_RWY_END`), CIFP, DOF (`CTRL TWR`), and QLever OpenStreetMap (`© OpenStreetMap contributors`, ODbL) under a strict single pavement source per airport (`AM > DTPP > OSM`) and **`AM_Hotspot > DTPP`** hotspot precedence.

| Layer | Geometry | Tile Minzoom | Sources & Key Properties |
| :--- | :--- | :---: | :--- |
| `runways` | Polygon / MultiPolygon | `Z9` (`rank==1` / `>=6000'` / `AM`), `Z10` (`rank==2` / `>=4500'`), `Z11` (`rank==3` / `>=3000'`), `Z12` | `AM` / `CIFP` / `NASR`: `airport_id`, `runway_id`, `length`, `width`, `bearing_1`, `bearing_2`, `end1_lon`, `end1_lat`, `end1_label`, `end1_displaced_thr_ft`, `end1_has_ils`, `end1_ils_type?`, `end2_lon`, `end2_lat`, `end2_label`, `end2_displaced_thr_ft`, `end2_has_ils`, `end2_ils_type?`, `surface_type`, `surface_code`, `rwy_oper`, `edge_lights`, `marking_type`, `centerline_lights`, `tdz_lights`, `rank`, `source` |
| `runway_labels` | Point | `Z12` (`AM` / `rank<=3`), `Z13` | `CIFP` + `NASR` `APT_RWY_END`: `label`, `runway_id`, `airport_id`, true `bearing` / `bearing_true` in `[0.0, 360.0)`, `bearing_mag`, `tdze_ft`, `displaced_thr_ft`, `thr_lat`/`thr_lon`, LAHSO (`lahso_lat`, `lahso_lon`, `lahso_ald_ft`, `lahso_rwy`), `edge_lights`, `marking_type`, `centerline_lights`, `tdz_lights`, `als_type`, `has_rabbit`, `reil`, `vgsi`, `vgsi_angle`, `ils_type` |
| `surface_pavement` | Polygon / MultiPolygon | `Z11` (`AM` / `rank<=3`), `Z12` | Unified pavement layer (`23,653` features; `kind: "taxiway" \| "apron" \| "mixed"`, `source: "AM" \| "DTPP" \| "OSM"`) enforcing one pavement source per airport (`AM > DTPP > OSM`): FAA `AM_Apron` (`kind: "apron"`, `apron_oper`: `"2"`/`"5"`/`"7"`) and dissolved `AM_Taxiway` (`kind: "taxiway"`, `twy_oper`: `"2"`/`"5"`/`"7"`, `designator`) → unified FAA d-TPP civil APD pavement (`kind: "mixed"`, `source: "DTPP"`, runways & stopways subtracted; `14` `surface_overrides.json` fallbacks to OSM) → OSM apron (`kind: "apron"`) and buffered/dissolved taxiway (`kind: "taxiway"`) fallback only at airports absent from both `AM` and `DTPP` (`airport_id`, `kind`, `name?`, `designator?`, `surface?`, `rank`, `source`) |
| `taxiway_centerlines` | LineString | `Z13` (`rank<=2` `taxiway`), `Z14` | Line-merged `OSM`: `airport_id`, `designator`, `kind` (`"taxiway"` \| `"taxilane"` \| `"lead_in"`), `surface`, `width_m`, `bridge`, `source` |
| `stopways` | Polygon / MultiPolygon | `Z13` | FAA `AM_Stopway` primary + OSM fallback (`airport_id`, `runway_end`, `stp_type`, `surface`, `source`) |
| `hold_shorts` | LineString | `Z13` (`rank<=2`), `Z14` | `OSM`: perpendicular hold-short bars clipped flush to `AM`/`DTPP`/`OSM` pavement (`airport_id`, `runway_id`, `taxiway`, `kind`: `"runway"` \| `"ils_critical"`, `facing_deg` in `[0.0, 360.0)`, `source`) |
| `gates` | Point | `Z14` | `OSM`: fused `parking_position` + `gate` (`airport_id`, `ref`, `name`, `kind`: `"stand"` \| `"terminal_gate"`, nose-in `heading` in `[0.0, 360.0)`, `heading_source`, `source`) |
| `jetbridges` | LineString | `Z13` (`rank<=2`), `Z14` | `OSM`: `airport_id`, `gate_ref`, `source` |
| `helipads` | Polygon | `Z13` (`rank<=3`), `Z14` | `OSM`: `airport_id`, `ref`, `surface`, `lit`, `source` (`Point` helipads buffered to `12 m` circles) |
| `windsocks` | Point | `Z13` (`rank<=2`), `Z14` | FAA `AM_Wind_Indicator` primary + deduplicated OSM fallback (`airport_id`, `lit`, `source`) |
| `atc_towers` | Point | `Z12` | Fused `AM_Building` + `OSM` + `DOF` `CTRL TWR` + `AM_Beacon`, gated by NASR `has_tower` (`airport_id`, `tower_type`, `agl_ft`, `amsl_ft`, `oas_number`, `source`) |
| `hotspots` | Polygon / MultiPolygon | `Z12` | Precedence `AM_Hotspot > DTPP`: FAA `AM_Hotspot` (`163` / `74` airports, `source: "AM"`) + FAA d-TPP APD amber rings & Chart Supplement `all_hotspot.pdf` descriptions (`339` / `188` airports absent from `AM_Hotspot`, `source: "DTPP"`, optional `hot_id`, `description`) |

- **Self-Contained Runway Endpoints (`end1_*` / `end2_*`)**: Every `runways` polygon embeds physical WGS84 endpoints (`end1_lon`, `end1_lat`, `end2_lon`, `end2_lat`, 7 decimals), labels (`end1_label`, `end2_label` without `RW` prefix), displaced thresholds (`end1_displaced_thr_ft`, `end2_displaced_thr_ft` as integer feet, `0` when none), and ILS flags (`end1_has_ils`, `end2_has_ils` from NASR `APT_RWY_END` or CIFP `localizers.fgb`, plus optional `end1_ils_type` / `end2_ils_type` omitted when none) so tile-clipped slices at `z16–z18` remain self-contained. Forward WGS84 geodesic azimuth `(end1_lon, end1_lat) → (end2_lon, end2_lat)` matches `bearing_1`, and `(end2_lon, end2_lat) → (end1_lon, end1_lat)` matches `bearing_2`.
- **Cyclic Angles & Units**: All lengths/widths/elevations/heights are numeric feet (except `taxiway_centerlines.width_m` in meters). All cyclic azimuths (`bearing_1`, `bearing_2`, `bearing`, `bearing_true`, `heading`, `facing_deg`) normalize to canonical `[0.0, 360.0)`.
- **ODbL Attribution & `source` Filtering**: Display `© OpenStreetMap contributors` alongside FAA credits when rendering `airport_diagrams.pmtiles`; filter `source != "OSM"` to isolate strictly FAA-authoritative surfaces (`"AM"` and `"DTPP"`).
- **FAA d-TPP Extraction (`src/dtpp/`)**: Cycle `2612` (`261126` / `AFD 29oct2026`) selectively downloads `586` of `923` APDs + `all_hotspot.pdf`, verifies alignment on `548` plates (`93.5%`, incl. `43` width-normalized; `38` rejected to OSM fallback; median IoU `0.9708`, median edge error `0.35 m`) by aligning PDF runway geometry to merged NASR/CIFP runways and snapping IAC-9 graticule hairlines, and emits `339` hotspots (`188` airports absent from `AM_Hotspot`) and `544` raw civil pavement surfaces (`530` emitted in `surface_pavement` after `14` `src/dtpp/surface_overrides.json` entries: `KDEC`, `KGKY`, `KHTH`, `KJAN`, `KJQF`, `KLEB`, `KMCC`, `KMHR`, `KMHV`, `KMYL`, `KOTH`, `KRNM`, `KTHV`, `KTVL`), keeping `airport_diagrams.pmtiles` at `37.159 MiB` (`101.003 MiB` total incl. `airspaces_3d.bin`, `< 105 MiB` cap).

See [../docs/datasources.md](../docs/datasources.md) for detailed dataset URLs, processing rules, and omitted VFR elements rationale, and [reports/dtpp_report.md](reports/dtpp_report.md) for the auto-generated d-TPP alignment report.

---

## Running & Validating

1. **Install Prerequisites**: `tippecanoe`, `uv`
2. **Execute Full Pipeline**:

   ```bash
   uv run build-pmtiles
   ```

3. **Data Quality Validation**:

   ```bash
   uv run spot-check
   ```

   _Note: This utility decodes key tiles to ensure high-priority features (like
   KSJC) were not dropped during Phase 2._

4. **Enumeration Discovery**:

   ```bash
   uv run list-enums
   ```

   _Note: Use this to view all possible unique values for categorical properties
   (like `type` or `lighting`) across all datasets._
   
5. **Outputs**: Files in `output/` are automatically symlinked to
   `client/public/`.

## Project Structure

- **`src/cifp/`**: Handling of FAA CIFP (ARINC 424) datasets.
- **`src/adds/`**: Handling of active `services6.arcgis.com` ADDS FeatureServers (SUA, Boundary, Holding, Mode C, MTR, DOF, and `AM_*` airport mapping layers) and NFDC Shapefiles.
- **`src/nasr/`**: Handling of FAA NASR 28-day CSV datasets (`APT_BASE.csv`, `APT_RWY.csv`, `APT_RWY_END.csv`, `FRQ.csv`, `NAV_BASE.csv`, `NAV_RMK.csv`, `NAV_CKPT.csv`, `AWY_SEG_ALT.csv`, `PJA_BASE.csv`, `FIX_BASE.csv`, `FIX_CHRT.csv`, `MTR_BASE.csv`, `MTR_PT.csv`) for operational facilities, enriched runway/threshold lighting & approach metadata, frequencies, navaid remarks and VOR checkpoints, airway segment altitudes (MCA), parachute jump areas, VFR waypoints/charts, and MTR backfill.
- **`src/osm/`**: Fetching US aeroway polygons, lines, and surface features from QLever OSM Planet SPARQL (`uv run fetch-osm`).
- **`src/dtpp/`**: Selective FAA d-TPP APD PDF & Chart Supplement `all_hotspot.pdf` fetcher (`uv run fetch-dtpp`), `pypdf` vector stream engine, runway/graticule georeferencer, hot spot ring/description extractor, and civil non-`AM` pavement extractor.
- **`src/diagrams/`**: Multi-source airport surface synthesis (`build_surface.py`) emitting unified `surface_pavement` under strict single-source `AM > DTPP > OSM` pavement and `AM_Hotspot > DTPP` hotspot precedence, stand/gate heading solving, perpendicular hold-short bars, and fused ATC tower clustering.
- **`src/vfr/`**: Fetching and converting VFR auxiliary datasets (`uv run fetch-vfr` — ADDS/NASR MTR centerlines & corridors, QLever OSM mountain passes, USWTDB wind farms, and HIFLD high-voltage powerlines).
- **`src/runways/`**: Merging `AM_Runway` + CIFP + NASR `APT_RWY`/`APT_RWY_END` into enriched `runways` and `runway_labels`.
- **`src/pmtiles/`**: Orchestration of the build pipeline (including `build-search-index` during Step 2).
- **`src/tools/`**: Utilities for inspection and validation.
- **`src/search/`**: Compressed search index generation (`uv run build-search-index` → `../client/public/search_index.json.gz`).
   
