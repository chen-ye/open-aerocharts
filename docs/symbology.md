# Aeronautical Symbols

Point and surface diagram icons follow the IBM Carbon icon design language (`32×32` grid, crisp `2px` geometric strokes, open negative space, and theme-contrasting halos).

## 1. Airports & Heliports

These are the core point markers for landing facilities. For high-zoom airport surface icons (ATC towers and windsocks), see [Section 6](#6-airport-surface--diagrams-airport_diagramspmtiles).

| Icon | Asset Name | Visual Description | Notes |
| :---: | :--- | :--- | :--- |
| ![apt-civil-unpaved](../client/src/assets/icons/carbon/apt-civil-unpaved.svg) | `apt-civil-unpaved` | Open circle | Public unpaved civil airports (`civil_soft`) |
| ![apt-ifr-civil](../client/src/assets/icons/carbon/apt-ifr-civil.svg) | `apt-ifr-civil` | Open circle with 12, 3, 6, and 9 o'clock ticks | Public paved civil airports (`civil_hard`); world-space runway polygons render underneath at high zoom |
| ![apt-ifr-military](../client/src/assets/icons/carbon/apt-ifr-military.svg) | `apt-ifr-military` | Double concentric circle with central dot | Military airports (`military`); ![apt-ifr-military-civil](../client/src/assets/icons/carbon/apt-ifr-military-civil.svg) `apt-ifr-military-civil` variant also available |
| ![apt-private](../client/src/assets/icons/carbon/apt-private.svg) | `apt-private` | Open circle with an "R" inside | Private-use airports (`private`) |
| ![apt-helipad](../client/src/assets/icons/carbon/apt-helipad.svg) | `apt-helipad` | Open circle with an "H" inside | Public, private, and military heliports/vertiports (`heliport`) |
| ![apt-seaplane](../client/src/assets/icons/carbon/apt-seaplane.svg) | `apt-seaplane` | Anchor symbol inside ticked circle | Public and private seaplane bases (`seaplane`, `seaplane_private`) |
| ![apt-ultralight](../client/src/assets/icons/carbon/apt-ultralight.svg) | `apt-ultralight` | Open circle with an "F" inside | Ultralight flightparks (`ultralight`) |
| ![apt-gliderport](../client/src/assets/icons/carbon/apt-gliderport.svg) | `apt-gliderport` | Open circle with a "G" inside | Gliderports (`gliderport`) |
| ![apt-balloonport](../client/src/assets/icons/carbon/apt-balloonport.svg) | `apt-balloonport` | Open circle with a "B" inside | Balloonports (`balloonport`) |

### Overlays + Variants

Coloring indicates whether airport is towered (cyan) or not (magenta).

| Icon | Asset Name | Visual Description | Notes |
| :---: | :--- | :--- | :--- |
| ![apt-fuel-ticks](../client/src/assets/icons/apt-fuel-ticks.svg) | `apt-fuel-ticks` | Small same-color tick marks sticking out at 12, 3, 6, and 9 o'clock | Legacy overlay; variant icons incorporate ticks directly |
| ![apt-beacon](../client/src/assets/icons/carbon/apt-beacon.svg) | `apt-beacon` | Open 5-point star | Can be dynamically superimposed on base airport icons |

## 2. NAVAIDs

These icons indicate radio navigation aids.

| Icon | Asset Name | Visual Description | Notes |
| :---: | :--- | :--- | :--- |
| ![nav-vor](../client/src/assets/icons/carbon/nav-vor.svg) | `nav-vor` | Hexagon with a central dot | |
| ![nav-vortac](../client/src/assets/icons/carbon/nav-vortac.svg) | `nav-vortac` | Hexagon with 3 solid rectangles attached | |
| ![nav-vordme](../client/src/assets/icons/carbon/nav-vordme.svg) | `nav-vordme` | Hexagon inside a square | |
| ![nav-dme](../client/src/assets/icons/carbon/nav-dme.svg) | `nav-dme` | Square with a central dot | |
| ![nav-tacan](../client/src/assets/icons/carbon/nav-tacan.svg) | `nav-tacan` | Open triangle with 3 solid rectangles unioned | Mostly military |
| ![nav-ndb](../client/src/assets/icons/carbon/nav-ndb.svg) | `nav-ndb` | Concentric circles with an inner dot array | |
| ![nav-ndb-dme](../client/src/assets/icons/carbon/nav-ndb-dme.svg) | `nav-ndb-dme` | Concentric dot array inside a square | |
| ![nav-vhfor](../client/src/assets/icons/carbon/nav-vhfor.svg) | `nav-vhfor` | Hexagon with outer tick marks | |
| <img src="../client/src/assets/icons/nav-compass-rose.svg" width="32" height="32" alt="nav-compass-rose" /> | `nav-compass-rose` | Tick-marked outer ring oriented to magnetic north | Often rendered as an icon centered beneath the NAVAID |

## 3. Fixes, Waypoints & Routing

Icons representing specific coordinate points in the sky and VFR routing elements.

| Icon | Asset Name | Visual Description | Notes |
| :---: | :--- | :--- | :--- |
| ![fix-compulsory](../client/src/assets/icons/carbon/fix-compulsory.svg) | `fix-compulsory` | Solid triangle | |
| ![fix-non-compulsory](../client/src/assets/icons/carbon/fix-non-compulsory.svg) | `fix-non-compulsory` | Open triangle | |
| ![wpt-rnav-solid](../client/src/assets/icons/carbon/wpt-rnav-solid.svg) | `wpt-rnav-solid` | Solid 4-point starburst (crimson/magenta) | Standalone `VP*` VFR waypoints (NASR `FIX_BASE.csv`); sectional-charted IFR fixes fall back to `fix-compulsory` / `fix-non-compulsory` when IFR Waypoints are hidden |
| ![wpt-rnav-open](../client/src/assets/icons/carbon/wpt-rnav-open.svg) | `wpt-rnav-open` | Open 4-point starburst (indigo) | IFR RNAV waypoints |
| ![wpt-vfr-checkpoint](../client/src/assets/icons/carbon/wpt-vfr-checkpoint.svg) | `wpt-vfr-checkpoint` | FAA crimson/magenta pennant/flag icon | Reserved for named visual VFR checkpoints (not published in FAA NASR/ADDS open vector feeds) |
| ![pass-mountain](../client/src/assets/icons/carbon/pass-mountain.svg) | `pass-mountain` | Brown opposing curved brackets `)(` + elevation label (ft) | Identifies mountain passes |

### Military Training Routes (`IR` / `VR` / `SR`)

| Feature | Representation | Visual Description | Notes |
| :--- | :--- | :--- | :--- |
| **Military Training Routes** (`IR` / `VR` / `SR`) | Line + corridor polygon + label | Subdued neutral slate continuous centerline (`1.0 px`, `0.55` opacity) with faint translucent width corridor (`0.05` opacity) and quiet route/altitude labels — styled as a subdued sibling of Victor/Jet airways | ADDS `MTRSegment` + NASR `MTR_BASE`/`MTR_PT` |

## 4. Obstructions & Relief

Markers for hazards to flight.

| Icon | Asset Name | Visual Description | Notes |
| :---: | :--- | :--- | :--- |
| ![obs-minor](../client/src/assets/icons/carbon/obs-minor.svg) | `obs-minor` | Upward pointing chevron with dot | Obstacle < 1000' AGL |
| ![obs-major](../client/src/assets/icons/carbon/obs-major.svg) | `obs-major` | Tower/Eiffel-shape with dot | Obstacle ≥ 1000' AGL |
| ![obs-wind-turbine](../client/src/assets/icons/carbon/obs-wind-turbine.svg) | `obs-wind-turbine` | Wind turbine icon | |
| ![pat-wind-farm](../client/src/assets/icons/pat-wind-farm.svg) | `pat-wind-farm` | Hatched polygon + outline + FAA MSL/AGL height label | Wind turbine clusters (USGS USWTDB 5 km AEQD + FAA DOF `WINDMILL`) |

### Overlays + Variants

| Icon | Asset Name | Visual Description | Notes |
| :---: | :--- | :--- | :--- |
| ![obs-minor-lit](../client/src/assets/icons/carbon/obs-minor-lit.svg) | `obs-minor-lit` | Minor obstacle with radiating light rays | Lighted obstacle < 1000' AGL |
| ![obs-major-lit](../client/src/assets/icons/carbon/obs-major-lit.svg) | `obs-major-lit` | Major obstacle with radiating light rays | Lighted obstacle ≥ 1000' AGL |
| ![obs-lighted-mod](../client/src/assets/icons/obs-lighted-mod.svg) | `obs-lighted-mod` | Radiating light rays | Legacy overlay placed on top of standard obstacle icons |

## 5. Enroute Grid & Infrastructure

Vector-rendered grid overlays and linear infrastructure hazards.

| Feature | Visual Description | Notes |
| :--- | :--- | :--- |
| **Power Transmission Lines** | Dashed bronze/amber lines | Overhead lines `>= 115 kV` (HIFLD), voltage-tiered at `z6`/`z7`/`z9` |
| **Grid MORA** | `1° × 1°` latitude/longitude grid with Jeppesen two-tone split labels: teal (`< 14,000 ft`) / crimson (`>= 14,000 ft`) and superscripted hundreds digit | Minimum Off-Route Altitude derived from CIFP `AS` records (`enroute.pmtiles`) |

## 6. Airport Surface & Diagrams (`airport_diagrams.pmtiles`)

High-zoom vector airfield layouts compiled into 13 layers (`-Z9 -z14 -r1`) from FAA ADDS `AM_*`, d-TPP (`DTPP`), NASR, CIFP, DOF, and QLever OpenStreetMap (`© OpenStreetMap contributors`). In `AeroMap.tsx`, layers split strictly across the single-pass 3D terrain RTT boundary: draped `fill`/`line` surfaces mount before `anchor-airspaces`, and live `circle`/`symbol` layers mount before `anchor-labels-airspaces`. The **Airport Diagrams** section provides three independent peer toggles plus a **Diagram Opacity** slider (`0–100%`, URL-synced via `?diagramOpacity=`, auto-defaulted to `55%` when switching to Esri World Imagery from `100%`):
- **Surface & Runways** (`airportDiagrams`, default **ON**): gates `am_aprons`, `am_taxiways`, `stopways`, `helipads`, `runways`, `jetbridges`, `gates`, `windsocks`, `atc_towers`, `runways-label`, and clipped `taxiway-centerlines-label*`. Polygon fills and outlines scale with **Diagram Opacity** so underlying satellite imagery can be compared directly against crisp vector markings.
- **Surface Markings** (`surfaceMarkings`, default **ON**): uses a cohesive **Muted Gray/Slate chart-ink palette** and gates `taxiway-centerlines-line`, Pattern A `hold_shorts`, and procedural `runways` markings independently of surface fills.
- **Hotspots** (`airportHotspots`, default **OFF**): gates `hotspots-fill`, `hotspots-outline`, and `hotspots-label`.

### Draped Surface Band (`fill` & `line`, bottom-to-top before `anchor-airspaces`)

| Source Layer | MapLibre Layer(s) | Tile / Render Zoom | Visual Description | Notes |
| :--- | :--- | :---: | :--- | :--- |
| `am_aprons` | `am-aprons-fill` | `Z11–12` / `z11` | Cool-slate (`#282a36` dark) / concrete (`#d6d8de` light) apron fill (`0.65` opacity) | Precedence `AM > DTPP > OSM`: FAA `AM_Apron` primary (`Z11`) → unified `DTPP` civil APD pavement → OSM fallback (`Z11` rank ≤ 3, `Z12` rank > 3) + disjoint `>= 400 m²` newer-ramp supplements |
| `am_taxiways` | `am-taxiways-fill`, `am-taxiways-outline` | `Z11–12` / `z11` (`0.5px` outline `z13+`) | Slate taxiway polygons (`#3a3c4e` dark / `#bcbec8` light, `0.78` opacity) with subtle casing | FAA `AM_Taxiway` primary (`Z11`), dissolved/buffered OSM fallback (`Z11`/`Z12`) clipped against runways |
| `taxiway_centerlines` | `taxiway-centerlines-line` | `Z13–14` / `z13` | Muted chart-ink slate (`#8e98a8` dark / `#646e80` light): `1.2px` solid for `taxiway`, `0.8px` dashed `[2, 1.5]` for `taxilane` / `lead_in` | Gated by **Surface Markings**; line-merged OSM centerline network across both `AM` and non-`AM` airfields |
| `stopways` | `stopways-fill`, `stopways-outline` | `Z13` / `z13` | Charcoal/gray blastpad fill (`#454554` / `#888892`) with muted slate blastpad border (`#7c8698` dark / `#647084` light) | FAA `AM_Stopway` primary + OSM `aeroway=stopway` fallback |
| `helipads` | `helipads-fill`, `helipads-outline` | `Z13–14` / `z13` | Theme-aware neutral Radix `slate` fill (`slate.slate11` light / `slateDark.slate11` dark at `0.22` opacity) with `1.4px` chart-ink outline (`slate.slate12` `#1c2024` light / `slateDark.slate11` `#b0b4ba` dark) | OSM `aeroway=helipad` polygons (point helipads buffered to `12 m` circles) |
| `runways` | `runways-fill`, `runways-outline` | `Z9–12` / `z9` | Opaque dark slate (`#505161` dark / `#686a73` light) with `1px` edge stroke | Merged FAA `AM_Runway` + CIFP + NASR `APT_RWY` / `APT_RWY_END` lighting, surface, and physical endpoint/ILS metadata (`end1_*` / `end2_*`) |
| `runways` *(procedural ENU)* | `proc-rwy-intersection-mask`, `proc-rwy-edge-stripes`, `proc-rwy-centerline`, `proc-rwy-aiming-points`, `proc-rwy-tdz-bars`, `proc-rwy-piano-keys`, `proc-rwy-thr-bar-end`, `proc-rwy-thr-bar-displaced`, `proc-rwy-displaced-shaft`, `proc-rwy-displaced-arrowhead` | `z12.5–13+` | Crisp off-white chart markings (`#e8edf5` dark / `#f8fafc` light) gated by **FAA AC 150/5340-1M** `marking_type` & `surface_type`: `NONE`, `BUOY`, water (`W`), and unpaved (`S`, `5`) emit no painted markings; `BSC`/`STOL`/visual (`""` without ILS) emit `120 ft / 80 ft` centerline dashes, threshold bars, and displaced-threshold arrows; `NPI` adds piano keys, edge stripes (`width >= 60 ft`, inset `1.5 m`), and ground-scale aiming points (`usable >= 4,200 ft`, `1,020–1,170 ft` from landing threshold, `30 × 150 ft` scaled to `min(W, 150 ft)`); `PIR` (or any ILS end) adds ground-scale TDZ bar pairs (`usable >= 4,000 ft`, `75 ft` long at `500/1500/2000/2500/3000 ft` skipping the `1,000 ft` aiming-point slot, tapering `3 → 2 → 2 → 1 → 1` bars/side and omitted past `0.45 × usable`) | Gated by **Surface Markings** (`runwayMarkings.ts`, memoized over visible deduplicated features). Enforces **FAA AC 150/5340-1M §2.1.4** intersection precedence (`PIR`/any ILS > `NPI` > `BSC`/visual > `NONE`/unpaved/water, tie-broken by `CAT III > CAT II > ILS/DME / ILS > LOC`, length, width, ALS, and `runway_id`), clipping inferior lines and ground-scale aiming-point/TDZ rectangles outside higher-precedence marked runway rectangles |
| `hold_shorts` *(Pattern A ENU)* | `hold-shorts-hit`, `proc-hold-shorts-casing`, `proc-hold-shorts-solid`, `proc-hold-shorts-dashed` | `Z13–14` / `z13` | Muted **FAA AC 150/5340-1M Pattern A** 4-bar morphology (`#b8c2d0` dark / `#3f4858` light over `#101319` / `#eef1f5` casing): **2 solid lines** on the holding/taxiway side + **2 phase-aligned dashed lines** on the runway side | Gated by **Surface Markings**; relies on true Pattern A solid/dashed morphology along runway-facing `facing_deg` (`[0, 360)`) rather than bright yellow/red coloring, with transparent `hold-shorts-hit` preserving click/hover inspection |
| `jetbridges` | `jetbridges-line` | `Z13–14` / `z14.5` | Subtle architectural background strokes (`#646e7d` dark / `#949eae` light, `0.9px → 1.8px` width, `0.25 → 0.45` opacity at `z14.5–z17`) | OSM `aeroway=jet_bridge` linked to nearest gate `ref`; toned down to recede behind gates and stand labels |
| `hotspots` | `hotspots-fill`, `hotspots-outline` | `Z12` / `z12` | FAA APD amber caution ring (`amber9`, `0.12` fill opacity, `1.8px` dashed `[3, 2]` outline) | Gated by **Hotspots** (`airportHotspots`, default **OFF**); precedence `AM_Hotspot > DTPP` — FAA `AM_Hotspot` polygons + d-TPP APD amber rings & Chart Supplement descriptions carrying `hot_id` and caution notes |

### Live Symbol & Label Band (`circle` & `symbol`, before `anchor-labels-airspaces`)

| Icon | Source Layer | MapLibre Layer(s) | Tile / Render Zoom | Visual Description | Notes |
| :---: | :--- | :--- | :---: | :--- | :--- |
| — | `taxiway_centerlines` *(clipped ENU)* | `taxiway-centerlines-label`, `taxiway-centerlines-label-short` | `Z13–14` / `z14` | Stretchable 9-slice muted chart-ink pill (`diag-twy-badge`: `#181c24` fill, `#6c7689` border, `#d4d8e0` text on dark; `#f4f6f9` fill, `#6b768a` border, `#1e2430` text on light) | Gated by **Surface & Runways** (`airportDiagrams`); clipped outside padded `runways` and `stopways` envelopes so connector pills (e.g., `KABQ` `A1`) center cleanly on taxiways and never overlap runway thresholds or blastpads |
| — | `gates` | `gates-circle`, `gates-label` | `Z14` / `z14.5` | Compact stand dot (`2.5px → 4px`) with `ref` label underneath | Fused OSM `parking_position` + `gate` carrying true nose-in `heading` in `[0.0, 360.0)` |
| — | `helipads` | `helipads-label` | `Z13–14` / `z14` | Bold theme-aware neutral Radix `slate` `ref` label (`slate.slate12` `#1c2024` light / `slateDark.slate11` `#b0b4ba` dark; falls back to `"H"`) with theme halo | Centered on helipad polygon |
| ![diag-windsock](../client/src/assets/icons/carbon/diag-windsock.svg) ![diag-windsock-lit](../client/src/assets/icons/carbon/diag-windsock-lit.svg) | `windsocks` | `windsocks-symbol` | `Z13–14` / `z13.5` | Carbon-language theme-aware neutral Radix `slate` wind cone (`diag-windsock`, `slate.slate12` `#1c2024` light / `slateDark.slate11` `#b0b4ba` dark); adds radiating light ticks when `lit=true` (`diag-windsock-lit`) | FAA `AM_Wind_Indicator` primary + deduplicated OSM `windsock` fallback |
| ![diag-atc-tower](../client/src/assets/icons/carbon/diag-atc-tower.svg) | `atc_towers` | `atc-towers-symbol`, `atc-towers-osm-minor` | `Z12` / `z12.5` (`z14.5` minor) | Carbon-language theme-aware neutral Radix `slate` control-tower icon (`diag-atc-tower`, `slate.slate12` `#1c2024` light / `slateDark.slate11` `#b0b4ba` dark) + `"TWR"` badge, expanding to `"TWR <agl_ft>'"` at `z14+` | Multi-source fused `AM_Building` + OSM + DOF `CTRL TWR` + `AM_Beacon`, gated by NASR `has_tower` |
| — | `hotspots` | `hotspots-label` | `Z12` / `z12.5` | Bold `amber11` hot spot identifier (e.g., `"HS 1"`) with theme halo | Gated by **Hotspots** (`airportHotspots`, default **OFF**); paired with dashed caution polygon |
| — | `runway_labels` | `runways-label` | `Z12–13` / `z12` | High-contrast runway end designator (e.g., `"28R"`) rotated to exact WGS84 true azimuth (`text-rotate: bearing`, map-aligned & pitch-aligned) and exponentially offset inward past piano-key stripes when **Surface Markings** are active | Carries per-end lighting/approach inspector metadata (`als_type`, `has_rabbit`, `vgsi`, `reil`, `displaced_thr_ft`, `tdze_ft`, `ils_type`, LAHSO) |
