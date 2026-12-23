# Aeronautical Symbols

Point and surface diagram icons follow the IBM Carbon icon design language (`32×32` grid, crisp `2px` geometric strokes, open negative space, and theme-contrasting halos). Sections below follow the exact top-to-bottom order of the in-app **Map Settings** legend.

## 1. Airports

Core point markers for landing facilities. All `apt-*` airport icons and labels render in **crimson** (`crimson.crimson9`), switching to **cyan** only when highlighted along an active flight plan route. For high-zoom airport surface icons (ATC towers and windsocks), see [Section 2](#2-airport-diagrams).

| Icon | Asset Name | Visual Description | Notes |
| :---: | :--- | :--- | :--- |
| ![apt-ifr-civil](../client/src/assets/icons/carbon/apt-ifr-civil.svg) | `apt-ifr-civil` | Open circle with 12, 3, 6, and 9 o'clock ticks | Public paved civil airports (`civil_hard`) |
| ![apt-civil-unpaved](../client/src/assets/icons/carbon/apt-civil-unpaved.svg) | `apt-civil-unpaved` | Open circle | Public unpaved civil airports (`civil_soft`) |
| ![apt-ifr-military](../client/src/assets/icons/carbon/apt-ifr-military.svg) | `apt-ifr-military` | Double concentric circle with central dot | Military airports (`military`); ![apt-ifr-military-civil](../client/src/assets/icons/carbon/apt-ifr-military-civil.svg) `apt-ifr-military-civil` variant also available |
| ![apt-seaplane](../client/src/assets/icons/carbon/apt-seaplane.svg) | `apt-seaplane` | Anchor symbol inside ticked circle | Public and private seaplane bases (`seaplane`, `seaplane_private`) |
| ![apt-helipad](../client/src/assets/icons/carbon/apt-helipad.svg) | `apt-helipad` | Open circle with an "H" inside | Public, private, and military heliports/vertiports (`heliport`) |
| ![apt-private](../client/src/assets/icons/carbon/apt-private.svg) | `apt-private` | Open circle with an "R" inside | Private-use airports (`private`) |
| ![apt-ultralight](../client/src/assets/icons/carbon/apt-ultralight.svg) | `apt-ultralight` | Open circle with an "F" inside | Ultralight flightparks (`ultralight`) |
| ![apt-gliderport](../client/src/assets/icons/carbon/apt-gliderport.svg) | `apt-gliderport` | Open circle with a "G" inside | Gliderports (`gliderport`) |
| ![apt-balloonport](../client/src/assets/icons/carbon/apt-balloonport.svg) | `apt-balloonport` | Open circle with a "B" inside | Balloonports (`balloonport`) |
| ![apt-beacon](../client/src/assets/icons/carbon/apt-beacon.svg) | `apt-beacon` | Open 5-point star | Dynamic beacon overlay superimposed on base airport icons |

## 2. Airport Diagrams

High-zoom airfield diagrams rendered from `airport_diagrams.pmtiles`. For layer schemas, tile zoom gates, and data-source precedence, see [`docs/datasources.md`](datasources.md) and [`faa-ais-pmtiles/README.md`](../faa-ais-pmtiles/README.md).

Three independent toggles sit under **Airport Diagrams**, plus a **Diagram Opacity** slider (`0–100%`, defaults to `55%` when switching onto Esri World Imagery):
- **Surface & Runways** (default **ON**): aprons, taxiways, stopways, helipads, runways, jetbridges, gates, windsocks, ATC towers, runway designators, and taxiway pills.
- **Surface Markings** (default **ON**): muted slate chart-ink taxiway centerlines, Pattern A hold-short bars, and procedural runway markings.
- **Hotspots** (default **OFF**): amber caution rings and `HS` identifiers.

### Diagram Icons

Rendered in theme-aware neutral slate chart ink (dark charcoal on light maps, light cool gray on dark maps) to keep chromatic accents reserved for amber hot spots and cyan active routes.

| Icon | Asset Name | Visual Description | Notes |
| :---: | :--- | :--- | :--- |
| ![diag-windsock](../client/src/assets/icons/carbon/diag-windsock.svg) | `diag-windsock` | Wind cone on mast | Unlit windsock |
| ![diag-windsock-lit](../client/src/assets/icons/carbon/diag-windsock-lit.svg) | `diag-windsock-lit` | Wind cone with radiating light rays | Lighted windsock (`lit=true`) |
| ![diag-atc-tower](../client/src/assets/icons/carbon/diag-atc-tower.svg) | `diag-atc-tower` | Control tower with `"TWR"` label | Shows `"TWR <agl_ft>'"` at high zoom; gated by active ATCT |

### Surface Layers & Markings

| Feature | Visual Description | Notes |
| :--- | :--- | :--- |
| **Aprons & Taxiways** | Flat cool-slate / concrete polygons with subtle taxiway edge outline | Scaled by **Diagram Opacity** |
| **Stopways / Blastpads** | Darker charcoal/gray pad fill with muted slate border | Scaled by **Diagram Opacity** |
| **Helipads** | Translucent neutral slate circle/polygon with crisp outline and `ref` label (`"H"` fallback) | Scaled by **Diagram Opacity** |
| **Runways & Labels** | Opaque slate runway polygon with true-azimuth end designator (`28R`) offset inward past piano keys | Scaled by **Diagram Opacity** |
| **Procedural Runway Markings** | Crisp off-white chart markings gated by FAA AC 150/5340-1M tier (see below) | Gated by **Surface Markings** |
| **Taxiway Centerlines & Pills** | Solid muted slate line (`taxiway`), thinner dashed line (`taxilane`/`lead_in`), and 9-slice bordered designator pills | Pills clipped outside runways and stopways |
| **Hold-Short Lines** | Muted slate Pattern A 4-bar morphology (2 solid on taxiway side, 2 dashed on runway side) over thin contrasting casing | Gated by **Surface Markings** |
| **Gates & Jetbridges** | Small stand dot with `ref` label beneath; subtle recessed bridge stroke from terminal to gate | True nose-in gate heading |
| **Hot Spots** | Dashed amber caution ring (`12%` translucent fill) with bold amber `HS` label | Gated by **Hotspots** (default **OFF**) |

#### Procedural Runway Marking Tiers (`FAA AC 150/5340-1M`)

Intersecting runways follow §2.1.4 precedence (`PIR`/ILS > `NPI` > `BSC`/visual > unmarked), clipping lower-precedence markings outside higher-precedence runways:

- **Unmarked (`NONE`, `BUOY`, water, unpaved):** no painted markings.
- **Basic (`BSC`, `STOL`, visual without ILS):** `120 ft / 80 ft` dashed centerline, threshold bar, and displaced-threshold arrowheads/shafts.
- **Non-Precision (`NPI` or `LOC`/`LDA`/`SDF`/`IGS`):** basic markings plus width-scaled piano keys, edge stripes (`width >= 60 ft`), and aiming points (`usable >= 4,200 ft`, `1,020 ft` from landing threshold).
- **Precision (`PIR` or any ILS end):** non-precision markings plus touchdown zone bar pairs (`usable >= 4,000 ft`, `500–3,000 ft` skipping the `1,000 ft` aiming-point slot, tapering `3 → 2 → 2 → 1 → 1` bars/side).

## 3. Airspace

Polygon boundaries and floor/ceiling labels rendered in 2D and optional 3D walls.

| Feature | Visual Description | Notes |
| :--- | :--- | :--- |
| **Controlled — Class B** | Violet (`violet9`) boundary hairline with translucent inner band and fill | Badge `B` in legend |
| **Controlled — Class C** | Crimson (`crimson9`) boundary with translucent inner band and fill | Badge `C` in legend |
| **Controlled — Class D** | Indigo (`indigo9`) boundary with translucent inner band and fill | Badge `D` in legend |
| **SUA / MOA** | Slate (`slate8`) boundary with fill and controlling-agency metadata | Restricted, Prohibited, Warning, Alert, MOA; badge `S` |
| **TRSA** | Slate (`slate8`) boundary with fill | Terminal Radar Service Area; badge `T` |
| **Class E** | Crimson (`crimson9`) transition-area boundary | Enroute (`enroute.pmtiles`); badge `E` |
| **Parachute Area** | Purple (`purple9`) dashed circle with translucent inner band | NASR `PJA_BASE.csv` |
| **Mode C** | Crimson (`crimson9`) solid veil ring | 30 NM Mode C veil around Class B airports |

## 4. Airways

High- and low-altitude route centerlines, route badges, MEA, and distance labels.

| Feature | Visual Description | Notes |
| :--- | :--- | :--- |
| **Enroute High (`Q` / `J`)** | Solid centerline (`1 → 4 px` by zoom): **blue** (`blue9`) for RNAV `Q`-routes, **gray** (`gray11`) for Jet `J`-routes | Badges `Q` / `J` in legend |
| **Enroute Low (`T` / `V`)** | Solid centerline (`1 → 4 px` by zoom): **blue** (`blue9`) for RNAV `T`-routes, **gray** (`gray11`) for Victor `V`-routes | Badges `T` / `V` in legend; helicopter `H`-routes render in **brown** (`brown9`) |

## 5. Waypoints & NAVAIDs

Radio navigation aids and reporting fixes. Active flight-plan symbols highlight in cyan.

| Icon | Asset Name | Visual Description | Notes |
| :---: | :--- | :--- | :--- |
| ![nav-vor](../client/src/assets/icons/carbon/nav-vor.svg) | `nav-vor` | Indigo hexagon with central dot | VOR |
| ![nav-vortac](../client/src/assets/icons/carbon/nav-vortac.svg) | `nav-vortac` | Indigo hexagon with 3 solid rectangles attached | VORTAC |
| ![nav-vordme](../client/src/assets/icons/carbon/nav-vordme.svg) | `nav-vordme` | Indigo hexagon inside a square | VOR/DME |
| ![nav-dme](../client/src/assets/icons/carbon/nav-dme.svg) | `nav-dme` | Teal square with central dot | DME |
| ![nav-tacan](../client/src/assets/icons/carbon/nav-tacan.svg) | `nav-tacan` | Teal open triangle with 3 solid rectangles | Mostly military |
| ![nav-ndb](../client/src/assets/icons/carbon/nav-ndb.svg) | `nav-ndb` | Brown concentric circles with inner dot array | NDB |
| ![nav-ndb-dme](../client/src/assets/icons/carbon/nav-ndb-dme.svg) | `nav-ndb-dme` | Brown concentric dot array inside a square | NDB/DME |
| ![nav-vhfor](../client/src/assets/icons/carbon/nav-vhfor.svg) | `nav-vhfor` | Indigo hexagon with outer tick marks | VHF omnidirectional range variant |
| <img src="../client/src/assets/icons/nav-compass-rose.svg" width="32" height="32" alt="nav-compass-rose" /> | `nav-compass-rose` | Tick-marked outer ring oriented to magnetic north | Centered beneath NAVAIDs |
| ![fix-compulsory](../client/src/assets/icons/carbon/fix-compulsory.svg) | `fix-compulsory` | Solid indigo triangle | Compulsory IFR reporting fix |
| ![fix-non-compulsory](../client/src/assets/icons/carbon/fix-non-compulsory.svg) | `fix-non-compulsory` | Open indigo triangle | Non-compulsory IFR fix |
| ![wpt-rnav-open](../client/src/assets/icons/carbon/wpt-rnav-open.svg) | `wpt-rnav-open` | Open indigo 4-point starburst | IFR RNAV waypoint (filterable `All` / `Low` / `High`) |
| ![wpt-rnav-solid](../client/src/assets/icons/carbon/wpt-rnav-solid.svg) | `wpt-rnav-solid` | Solid crimson 4-point starburst | Standalone `VP*` VFR waypoint (NASR `FIX_BASE.csv`) |
| ![wpt-vfr-checkpoint](../client/src/assets/icons/carbon/wpt-vfr-checkpoint.svg) | `wpt-vfr-checkpoint` | Crimson pennant/flag icon | *Reserved — not currently populated from open FAA feeds (no legend toggle)* |

## 6. VFR Elements

Terrain/hazard overlays and training routes grouped under **VFR Elements**.

| Icon | Feature / Asset | Visual Description | Notes |
| :---: | :--- | :--- | :--- |
| — | **Military Training Routes** (`IR` / `VR` / `SR`) | Subdued neutral slate continuous centerline (`1.0 px`, `0.55` opacity) with faint translucent width corridor (`0.05` opacity) and quiet route/altitude labels | Styled as a subdued sibling of Victor/Jet airways |
| ![pass-mountain](../client/src/assets/icons/carbon/pass-mountain.svg) | **Mountain Passes** (`pass-mountain`) | Brown opposing curved brackets `)(` with elevation label (ft) | QLever OSM (`mountain_pass=yes`) |
| ![pat-wind-farm](../client/src/assets/icons/pat-wind-farm.svg) | **Wind Farms** (`pat-wind-farm`) | Purple hatched polygon with outline and MSL/AGL height label | USGS USWTDB clusters + FAA DOF `WINDMILL`; ![obs-wind-turbine](../client/src/assets/icons/carbon/obs-wind-turbine.svg) `obs-wind-turbine` icon |
| — | **Power Transmission Lines** | Dashed amber (`amber9`) lines | Overhead lines `>= 115 kV` (HIFLD), tiered at `z6`/`z7`/`z9` |

## 7. Boundaries

Non-controlled airspace and FIR/sector outlines.

| Feature | Visual Description | Notes |
| :--- | :--- | :--- |
| **ARTCC / FIRs** | Long-dashed teal (`teal9`, `8 4`) boundary line | Enroute Air Route Traffic Control Centers and FIRs |
| **CTA / ACC** | Short-dashed amber (`amber9`, `4 4`) boundary line | Control Areas / Area Control Centers |
| **Special Rules / ADIZ** | Dash-dot-dash orange (`orange9`, `6.5 2.5 2 2.5 6.5`) line with translucent inner band | Air Defense Identification Zones & Special Rules areas |

## 8. Obstacles & Grid MORA

Standalone toggles at the bottom of **Map Settings**.

| Icon | Feature / Asset | Visual Description | Notes |
| :---: | :--- | :--- | :--- |
| ![obs-minor](../client/src/assets/icons/carbon/obs-minor.svg) | **Minor Obstacle** (`obs-minor`) | Plum upward chevron with dot | `< 1,000'` AGL |
| ![obs-minor-lit](../client/src/assets/icons/carbon/obs-minor-lit.svg) | **Lighted Minor Obstacle** (`obs-minor-lit`) | Minor obstacle with radiating light rays | Lighted `< 1,000'` AGL |
| ![obs-major](../client/src/assets/icons/carbon/obs-major.svg) | **Major Obstacle** (`obs-major`) | Plum tower/Eiffel-shape with dot | `≥ 1,000'` AGL |
| ![obs-major-lit](../client/src/assets/icons/carbon/obs-major-lit.svg) | **Lighted Major Obstacle** (`obs-major-lit`) | Major obstacle with radiating light rays | Lighted `≥ 1,000'` AGL |
| — | **Grid MORA** | `1° × 1°` lat/lon grid with two-tone split labels: teal (`< 14,000 ft`) / crimson (`≥ 14,000 ft`) and superscripted hundreds digit | Derived from CIFP `AS` records (`enroute.pmtiles`) |
