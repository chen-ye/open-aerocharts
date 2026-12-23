# Aeronautical Symbols

Point and surface diagram icons follow the IBM Carbon icon design language (`32×32` grid, crisp `2px` geometric strokes, open negative space, and theme-contrasting halos). Sections below mirror the top-to-bottom order of the in-app **Map Settings** legend and compare against official FAA chart specifications:

- **FAA VFR Raster:** Sectional & VFR Terminal Area Charts ([CUG effective 9 Jul 2026](https://aeronav.faa.gov/user_guide/cug-complete_20260709.pdf); [IAC 2, 21 Oct 2026](https://www.faa.gov/air_traffic/flight_info/aeronav/iac/media/IAC2/IAC-2-21OCT2026-complete.pdf))
- **FAA IFR Raster:** Enroute Low ([IAC 1, 16 Oct 2026](https://www.faa.gov/air_traffic/flight_info/aeronav/iac/media/IAC1/IAC-1-16OCT2026-complete.pdf)) & Enroute High ([IAC 5, 21 Oct 2026](https://www.faa.gov/air_traffic/flight_info/aeronav/iac/media/IAC5/IAC-5-21OCT2026-complete.pdf))
- **FAA Airport Diagram:** d-TPP Airport Diagrams ([IAC 9, 16 Oct 2026](https://www.faa.gov/air_traffic/flight_info/aeronav/iac/media/IAC9/IAC-9-16OCT2026-complete.pdf))

## 1. Airports

All `apt-*` airport icons and labels render in **crimson** (`crimson.crimson9`), switching to **cyan** only along an active flight plan route. On FAA **IFR Low/High**, color encodes approach-minima source (blue = High DoD FLIP, green = FAA TPP / DoD FLIP, brown = no IAP, black = foreign) rather than tower status; soft surface is marked with `s` after runway length. For high-zoom surface icons (ATC towers and windsocks), see [Section 2](#2-airport-diagrams).

| Icon | Asset Name | open-aerocharts | FAA VFR Raster | FAA IFR Raster | Notes |
| :---: | :--- | :--- | :--- | :--- | :--- |
| ![apt-ifr-civil](../client/src/assets/icons/carbon/apt-ifr-civil.svg) | `apt-ifr-civil` | Crimson ticked circle | Blue (towered) / magenta (non-towered) filled circle w/ white runways (+ ticks if fuel), or runway layout (`>8,069'`) | Ticked circle (blue/green/brown by IAP source) | Public paved civil (`civil_hard`) |
| ![apt-civil-unpaved](../client/src/assets/icons/carbon/apt-civil-unpaved.svg) | `apt-civil-unpaved` | Crimson open circle | Blue/magenta open circle (+ ticks if fuel) | Ticked circle w/ `s` after length (where charted) | Public unpaved civil (`civil_soft`) |
| ![apt-ifr-military](../client/src/assets/icons/carbon/apt-ifr-military.svg) | `apt-ifr-military` | Crimson double concentric circle w/ dot | Blue/magenta double circle (no fuel ticks) or runway layout | Double circle (no ticks; civil-mil adds 4 ticks) | `military`; ![apt-ifr-military-civil](../client/src/assets/icons/carbon/apt-ifr-military-civil.svg) `apt-ifr-military-civil` variant available |
| ![apt-seaplane](../client/src/assets/icons/carbon/apt-seaplane.svg) | `apt-seaplane` | Crimson anchor in ticked circle | Blue/magenta anchor (ticked circle if fuel) | Low: ticked circle w/ anchor (on request); High: not charted | `seaplane`, `seaplane_private` |
| ![apt-helipad](../client/src/assets/icons/carbon/apt-helipad.svg) | `apt-helipad` | Crimson circle w/ `"H"` | Blue/magenta circle w/ `"H"` (selected) | Low: circle w/ `"H"` (IAP/requested); High: not charted | `heliport` |
| ![apt-private](../client/src/assets/icons/carbon/apt-private.svg) | `apt-private` | Crimson circle w/ `"R"` | Magenta open circle w/ `"R"` | Standard civil symbol + `Pvt` (where charted) | `private` |
| ![apt-ultralight](../client/src/assets/icons/carbon/apt-ultralight.svg) | `apt-ultralight` | Crimson circle w/ `"F"` | Magenta circle w/ `"F"` (or wing/diamond `"U"` area) | Not charted | `ultralight` |
| ![apt-gliderport](../client/src/assets/icons/carbon/apt-gliderport.svg) | `apt-gliderport` | Crimson circle w/ `"G"` | Magenta wing/diamond `"G"` activity area (no airport icon) | Not charted | `gliderport` |
| ![apt-balloonport](../client/src/assets/icons/carbon/apt-balloonport.svg) | `apt-balloonport` | Crimson circle w/ `"B"` | Not charted | Not charted | `balloonport` |
| ![apt-beacon](../client/src/assets/icons/carbon/apt-beacon.svg) | `apt-beacon` | Open 5-point star overlay | Blue/magenta open 5-point star beside airport | Not charted | Dynamic rotating-beacon overlay |

## 2. Airport Diagrams

High-zoom airfield diagrams rendered from `airport_diagrams.pmtiles`. For layer schemas, tile zoom gates, and data-source precedence, see [`docs/datasources.md`](datasources.md) and [`faa-ais-pmtiles/README.md`](../faa-ais-pmtiles/README.md).

Three independent toggles sit under **Airport Diagrams**, plus a **Diagram Opacity** slider (`0–100%`, defaults to `55%` when switching onto Esri World Imagery):
- **Surface & Runways** (default **ON**): aprons, taxiways, stopways, helipads, runways, jetbridges, gates, windsocks, ATC towers, runway designators, and taxiway pills.
- **Surface Markings** (default **ON**): muted slate chart-ink taxiway centerlines, Pattern A hold-short bars, and procedural runway markings.
- **Hotspots** (default **OFF**): amber caution rings and `HS` identifiers.

### Diagram Icons

Rendered in theme-aware neutral slate chart ink (dark charcoal on light maps, light cool gray on dark maps) to keep chromatic accents reserved for amber hot spots and cyan active routes.

| Icon | Asset Name | open-aerocharts | FAA Airport Diagram (IAC 9) | Notes |
| :---: | :--- | :--- | :--- | :--- |
| ![diag-windsock](../client/src/assets/icons/carbon/diag-windsock.svg) | `diag-windsock` | Neutral slate wind cone on mast | Black open wind cone on mast/circle | Unlit windsock |
| ![diag-windsock-lit](../client/src/assets/icons/carbon/diag-windsock-lit.svg) | `diag-windsock-lit` | Neutral slate wind cone w/ light rays | Solid black wind cone w/ radiating light ticks | Lighted windsock (`lit=true`) |
| ![diag-atc-tower](../client/src/assets/icons/carbon/diag-atc-tower.svg) | `diag-atc-tower` | Neutral slate tower + `"TWR"` (`"TWR <agl_ft>'"` at high zoom) | Small solid black square labeled `TWR` (star if collocated w/ beacon) | Gated by active ATCT |

### Surface Layers & Markings

| Feature | open-aerocharts | FAA Airport Diagram (IAC 9) | Notes |
| :--- | :--- | :--- | :--- |
| **Aprons & Taxiways** | Flat cool-slate / concrete polygons w/ subtle taxiway outline | Light gray screened fill (`15%` black); diagonal hatch for Non-Movement areas | Scaled by **Diagram Opacity** |
| **Stopways / Blastpads** | Darker charcoal/gray fill w/ muted slate border | Black chevron pattern over light gray fill | Scaled by **Diagram Opacity** |
| **Helipads** | Translucent neutral slate polygon w/ outline & `ref` (`"H"` fallback) | Black open circle w/ `"H"` (labeled e.g. `H1`) | Scaled by **Diagram Opacity** |
| **Runways & Labels** | Opaque slate polygon w/ true-azimuth end designator (`28R`) offset past piano keys | Solid black fill (paved); open outline w/ `X` (closed); dashed outline (water) | Scaled by **Diagram Opacity** |
| **Procedural Runway Markings** | Off-white chart markings gated by FAA AC 150/5340-1M tier (below) | Painted markings omitted inside solid black fills | Gated by **Surface Markings** |
| **Taxiway Centerlines & Pills** | Solid slate line (`taxiway`), dashed (`taxilane`/`lead_in`), 9-slice bordered pills | Centerlines not charted (labels solid black parallel to taxiway; `M/N/W/Z` underlined) | Pills clipped outside runways & stopways |
| **Hold-Short Lines** | Slate Pattern A 4-bar line (2 solid taxiway side, 2 dashed runway side) w/ casing | Black 2-solid + 2-dashed hold line; labeled `ILS HOLD` / `LAHSO` | Gated by **Surface Markings** |
| **Gates & Jetbridges** | Small stand dot w/ `ref` label; subtle bridge stroke from terminal to gate | Not charted (generic terminal footprint only; gates noted in text) | True nose-in gate heading |
| **Hot Spots** | Dashed **amber** caution ring (`12%` fill) w/ bold amber `HS` label | **Brown** open circle/ellipse leadered to brown boxed `HS N` label | Gated by **Hotspots** (default **OFF**) |

#### Procedural Runway Marking Tiers (`FAA AC 150/5340-1M`)

Intersecting runways follow §2.1.4 precedence (`PIR`/ILS > `NPI` > `BSC`/visual > unmarked), clipping lower-precedence markings outside higher-precedence runways:

- **Unmarked (`NONE`, `BUOY`, water, unpaved):** no painted markings.
- **Basic (`BSC`, `STOL`, visual without ILS):** `120 ft / 80 ft` dashed centerline, threshold bar, and displaced-threshold arrowheads/shafts.
- **Non-Precision (`NPI` or `LOC`/`LDA`/`SDF`/`IGS`):** basic markings plus width-scaled piano keys, edge stripes (`width >= 60 ft`), and aiming points (`usable >= 4,200 ft`, `1,020 ft` from landing threshold).
- **Precision (`PIR` or any ILS end):** non-precision markings plus touchdown zone bar pairs (`usable >= 4,000 ft`, `500–3,000 ft` skipping the `1,000 ft` aiming-point slot, tapering `3 → 2 → 2 → 1 → 1` bars/side).

## 3. Airspace

Polygon boundaries and floor/ceiling labels rendered in 2D and optional 3D walls.

| Feature | open-aerocharts | FAA VFR Raster | FAA IFR Raster | Notes |
| :--- | :--- | :--- | :--- | :--- |
| **Controlled — Class B** | Violet (`violet9`) hairline, inner band & fill | Solid blue outer & sector lines w/ blue floor/ceiling | Low: screened blue w/ solid blue outline; High: not charted | Badge `B` |
| **Controlled — Class C** | Crimson (`crimson9`) boundary, inner band & fill | Solid magenta line w/ magenta floor/ceiling | Low: screened blue w/ dashed blue outline + boxed `C`; High: not charted | Badge `C` |
| **Controlled — Class D** | Indigo (`indigo9`) boundary, inner band & fill | Dashed blue line w/ bracketed ceiling | Low: open white + boxed `D` at airport; High: not charted | Badge `D` |
| **SUA / MOA** | Slate (`slate8`) boundary & fill | `P`/`R`/`W`: blue hatched; `A`/MOA: magenta hatched | Low: `P`/`R`/`W` blue hatched, `A`/MOA brown hatched; High: `P`/`R`/`W` only | Badge `S` |
| **TRSA** | Slate (`slate8`) boundary & fill | Screened gray outer & sector lines; solid black labels | Not charted | Badge `T` |
| **Class E** | Crimson (`crimson9`) boundary | Magenta faded vignette (`700'`), blue (`1,200'`), dashed magenta (`SFC`) | Low: open white (Class G brown); High: not charted | Badge `E` (`enroute.pmtiles`) |
| **Parachute Area** | Purple (`purple9`) dashed circle w/ inner band | Magenta parachute canopy symbol (+ ATC freq) | Not charted | NASR `PJA_BASE.csv` |
| **Mode C** | Crimson (`crimson9`) solid veil ring | Thin solid magenta 30 NM circle | Low: solid blue 30 NM circle; High: not charted | Class B Mode C veil |

## 4. Airways

High- and low-altitude route centerlines, route badges, MEA, and distance labels.

| Feature | open-aerocharts | FAA VFR Raster | FAA IFR Raster | Notes |
| :--- | :--- | :--- | :--- | :--- |
| **Enroute High (`Q` / `J`)** | `Q`: blue (`blue9`); `J`: gray (`gray11`), `1 → 4 px` solid | Not charted | High: `Q` solid **blue** (Gulf black), `J` solid **black** (LF/MF 25% brown); Low: Gulf `Q` only | Badges `Q` / `J` |
| **Enroute Low (`T` / `V`)** | `T`: blue (`blue9`); `V`: gray (`gray11`), `1 → 4 px` solid | Solid screened **blue** band (`.060"`) w/ blue ID | Low: `T` solid **blue**, `V` solid **black** (LF/MF brown); High: not charted | Badges `T` / `V`; non-FAA `H` style renders brown (`brown9`) — FAA helicopter RNAV uses `TK` (blue) |

## 5. Waypoints & NAVAIDs

Radio navigation aids and reporting fixes. Active flight-plan symbols highlight in cyan.

| Icon | Asset Name | open-aerocharts | FAA VFR Raster | FAA IFR Raster | Notes |
| :---: | :--- | :--- | :--- | :--- | :--- |
| ![nav-vor](../client/src/assets/icons/carbon/nav-vor.svg) | `nav-vor` | Indigo hexagon w/ dot | Blue open hexagon | Black hexagon (filled if compulsory) | VOR |
| ![nav-vortac](../client/src/assets/icons/carbon/nav-vortac.svg) | `nav-vortac` | Indigo hexagon w/ 3 rectangles | Blue 3-lobe shield | Black 3-lobe shield (filled if compulsory) | VORTAC |
| ![nav-vordme](../client/src/assets/icons/carbon/nav-vordme.svg) | `nav-vordme` | Indigo hexagon in square | Blue hexagon in square | Black hexagon in square (filled if compulsory) | VOR/DME |
| ![nav-dme](../client/src/assets/icons/carbon/nav-dme.svg) | `nav-dme` | Teal square w/ dot | Blue square | Black square (filled if compulsory) | DME |
| ![nav-tacan](../client/src/assets/icons/carbon/nav-tacan.svg) | `nav-tacan` | Teal open triangle w/ 3 rectangles | Blue 3-lobe TACAN | Black 3-lobe TACAN | Mostly military |
| ![nav-ndb](../client/src/assets/icons/carbon/nav-ndb.svg) | `nav-ndb` | Brown concentric dotted circle | Magenta stippled concentric circle | Brown stippled circle (solid center dot if compulsory) | NDB |
| ![nav-ndb-dme](../client/src/assets/icons/carbon/nav-ndb-dme.svg) | `nav-ndb-dme` | Brown dotted array in square | Magenta circle around square (DME blue text) | Brown stippled circle w/ black DME square | NDB/DME |
| ![nav-vhfor](../client/src/assets/icons/carbon/nav-vhfor.svg) | `nav-vhfor` | Indigo ticked hexagon | Blue hexagon | Black hexagon | VHF omnidirectional variant |
| <img src="../client/src/assets/icons/nav-compass-rose.svg" width="32" height="32" alt="nav-compass-rose" /> | `nav-compass-rose` | Tick-marked ring (magnetic N) | Blue on VOR/TACAN (magenta rosette if void of VOR) | `25%` black (VHF/UHF) or brown (LF/MF); none on DME | Centered beneath NAVAIDs |
| ![fix-compulsory](../client/src/assets/icons/carbon/fix-compulsory.svg) | `fix-compulsory` | Solid indigo triangle | Not distinguished on Sectionals (solid blue on Heli charts) | Solid triangle (black VHF/UHF, brown LF/MF) | Compulsory IFR fix |
| ![fix-non-compulsory](../client/src/assets/icons/carbon/fix-non-compulsory.svg) | `fix-non-compulsory` | Open indigo triangle | Intersecting radials w/ arrows (open blue on Heli charts) | Open triangle (black VHF/UHF, brown LF/MF) | Non-compulsory IFR fix |
| ![wpt-rnav-open](../client/src/assets/icons/carbon/wpt-rnav-open.svg) | `wpt-rnav-open` | Open indigo 4-point star | Blue open 4-point star | Blue 4-point star (open = non-comp., solid = comp.) | Filterable `All` / `Low` / `High` |
| ![wpt-rnav-solid](../client/src/assets/icons/carbon/wpt-rnav-solid.svg) | `wpt-rnav-solid` | Solid crimson 4-point star | Black filled 4-point star (`VP*`) | Not charted | Standalone `VP*` VFR waypoint |
| ![wpt-vfr-checkpoint](../client/src/assets/icons/carbon/wpt-vfr-checkpoint.svg) | `wpt-vfr-checkpoint` | Crimson pennant/flag | Magenta flag w/ underlined name | Not charted | *Reserved — no open FAA feed* |

## 6. VFR Elements

Terrain/hazard overlays and training routes grouped under **VFR Elements**.

| Icon | Feature / Asset | open-aerocharts | FAA VFR Raster | FAA IFR Raster | Notes |
| :---: | :--- | :--- | :--- | :--- | :--- |
| — | **Military Training Routes** (`IR`/`VR`/`SR`) | Subdued slate solid line (`1.0 px`, `0.55` op.) + faint corridor (`0.05`) | `.030"` solid gray (`25%` black) + solid black arrows/ID (`SR` omitted) | Low: `15%` brown `.020"`/`0.035"` (excl. `VR ≤1,500'`, `SR`); High: not charted | Subdued sibling of airways |
| ![pass-mountain](../client/src/assets/icons/carbon/pass-mountain.svg) | **Mountain Passes** (`pass-mountain`) | Brown `)(` saddle + elevation (ft) | Black `)(` saddle + uppercase name & italic MSL elev. | Not charted | QLever OSM (`mountain_pass=yes`) |
| ![pat-wind-farm](../client/src/assets/icons/pat-wind-farm.svg) | **Wind Farms** (`pat-wind-farm`) | Purple hatched polygon + MSL/AGL label + ![obs-wind-turbine](../client/src/assets/icons/carbon/obs-wind-turbine.svg) | Blue dotted outline, diagonal hatching, turbine icon & boxed MSL elev. | Not charted | USWTDB clusters + DOF `WINDMILL` |
| — | **Power Transmission Lines** | Dashed amber (`amber9`) line | Solid black line w/ perpendicular pylons (open country) | Not charted | HIFLD `>= 115 kV` |

## 7. Boundaries

Non-controlled airspace and FIR/sector outlines.

| Feature | open-aerocharts | FAA VFR Raster | FAA IFR Raster | Notes |
| :--- | :--- | :--- | :--- | :--- |
| **ARTCC / FIRs** | Long-dashed teal (`teal9`, `8 4`) | ARTCC: not charted; FIR: solid blue w/ inward ticks | ARTCC: blue square-wave; FIR: blue w/ inward ticks | Enroute centers & FIRs |
| **CTA / ACC** | Short-dashed amber (`amber9`, `4 4`) | CTA: solid blue (inward ticks for OCA) | CTA: blue w/ inward ticks; Canadian ACC: blue square-wave | Control Areas / ACC |
| **Special Rules / ADIZ** | Dash-dot-dash orange (`orange9`) w/ inner band | SFRA: blue w/ inner blocks; ADIZ: magenta w/ dotted band | SFRA: blue w/ inner blocks; ADIZ: blue w/ dotted band | ADIZ & Special Rules areas |

## 8. Obstacles & Grid MORA

Standalone toggles at the bottom of **Map Settings**.

| Icon | Feature / Asset | open-aerocharts | FAA VFR Raster | FAA IFR Raster | Notes |
| :---: | :--- | :--- | :--- | :--- | :--- |
| ![obs-minor](../client/src/assets/icons/carbon/obs-minor.svg) | **Minor Obstacle** (`obs-minor`) | Plum upward chevron w/ dot | Blue open inverted `V` w/ dot (`200'–999' AGL`) | Not charted | `< 1,000'` AGL |
| ![obs-minor-lit](../client/src/assets/icons/carbon/obs-minor-lit.svg) | **Lighted Minor Obstacle** (`obs-minor-lit`) | Plum chevron w/ light rays | Blue inverted `V` w/ radiating strobe rays | Not charted | Lighted `< 1,000'` AGL |
| ![obs-major](../client/src/assets/icons/carbon/obs-major.svg) | **Major Obstacle** (`obs-major`) | Plum tower/Eiffel-shape w/ dot | Blue elongated inverted `V` w/ dot (`≥ 1,000' AGL`) | Not charted | `≥ 1,000'` AGL |
| ![obs-major-lit](../client/src/assets/icons/carbon/obs-major-lit.svg) | **Lighted Major Obstacle** (`obs-major-lit`) | Plum tower w/ light rays | Blue elongated inverted `V` w/ radiating strobe rays | Not charted | Lighted `≥ 1,000'` AGL |
| — | **Grid MORA** | `1° × 1°` grid: teal (`< 14k ft`) / crimson (`≥ 14k ft`), superscript hundreds | **MEF:** blue thousands + raised hundreds per `30' × 30'` quad | Low: **OROCA** (`25%` brown, `+1k/+2k` buffer); High: not charted | Jeppesen "Grid MORA" term; CIFP `AS` records |
