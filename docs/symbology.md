# Aeronautical Symbols

Point and surface diagram icons follow the IBM Carbon icon design language (`32×32` grid, crisp `2px` geometric strokes, open negative space, and theme-contrasting halos). Sections below mirror the top-to-bottom order of the in-app **Map Settings** legend and compare `open-aerocharts` renditions against official FAA chart specifications (print-chart swatches shown on white paper cards):

- **FAA VFR Raster:** Sectional & VFR Terminal Area Charts ([CUG effective 9 Jul 2026](https://aeronav.faa.gov/user_guide/cug-complete_20260709.pdf); [IAC 2, 21 Oct 2026](https://www.faa.gov/air_traffic/flight_info/aeronav/iac/media/IAC2/IAC-2-21OCT2026-complete.pdf))
- **FAA IFR Raster:** Enroute Low ([IAC 1, 16 Oct 2026](https://www.faa.gov/air_traffic/flight_info/aeronav/iac/media/IAC1/IAC-1-16OCT2026-complete.pdf)) & Enroute High ([IAC 5, 21 Oct 2026](https://www.faa.gov/air_traffic/flight_info/aeronav/iac/media/IAC5/IAC-5-21OCT2026-complete.pdf))
- **FAA Airport Diagram:** d-TPP Airport Diagrams ([IAC 9, 16 Oct 2026](https://www.faa.gov/air_traffic/flight_info/aeronav/iac/media/IAC9/IAC-9-16OCT2026-complete.pdf))

## 1. Airports

All `apt-*` airport icons and labels render in **crimson** (`crimson.crimson9`), switching to **cyan** only along an active flight plan route. On FAA **VFR** charts, blue = towered, magenta = non-towered, and four radial ticks indicate fuel/services. On FAA **IFR Low/High**, color encodes approach-minima source (blue = High DoD FLIP, green = FAA TPP / DoD FLIP, brown = no IAP, black = foreign) rather than tower status; soft surface is marked with `s` after runway length. For high-zoom surface icons (ATC towers and windsocks), see [Section 2](#2-airport-diagrams).

| Asset | open-aerocharts | FAA VFR Raster | FAA IFR Raster | Notes |
| :--- | :---: | :---: | :---: | :--- |
| `apt-ifr-civil` | <img src="assets/symbology/oac-apt-ifr-civil.svg" alt="open-aerocharts civil hard airport" width="28" height="28" /> | <img src="assets/symbology/vfr-apt-civil-hard.svg" alt="FAA VFR civil paved airport" height="28" /><br><sub>Hard · &gt;8,069' layout</sub> | <img src="assets/symbology/ifr-apt-civil-hard.svg" alt="FAA IFR civil airport by IAP source" height="28" /> | Public paved civil (`civil_hard`) |
| `apt-civil-unpaved` | <img src="assets/symbology/oac-apt-civil-unpaved.svg" alt="open-aerocharts civil unpaved airport" width="28" height="28" /> | <img src="assets/symbology/vfr-apt-civil-unpaved.svg" alt="FAA VFR unpaved civil airport" height="28" /> | <img src="assets/symbology/ifr-apt-civil-unpaved.svg" alt="FAA IFR unpaved civil airport with s suffix" height="28" /> | Public unpaved civil (`civil_soft`) |
| `apt-ifr-military` | <img src="assets/symbology/oac-apt-ifr-military.svg" alt="open-aerocharts military airport" width="28" height="28" /> | <img src="assets/symbology/vfr-apt-military.svg" alt="FAA VFR military airport" height="28" /> | <img src="assets/symbology/ifr-apt-military.svg" alt="FAA IFR military and joint civil-military airport" height="28" /><br><sub>Mil / civil-mil</sub> | `military`; <img src="assets/symbology/oac-apt-ifr-military-civil.svg" alt="apt-ifr-military-civil" width="18" height="18" /> `apt-ifr-military-civil` variant available |
| `apt-seaplane` | <img src="assets/symbology/oac-apt-seaplane.svg" alt="open-aerocharts seaplane base" width="28" height="28" /> | <img src="assets/symbology/vfr-apt-seaplane.svg" alt="FAA VFR seaplane base" height="28" /> | <img src="assets/symbology/ifr-apt-seaplane.svg" alt="FAA IFR Low seaplane base" height="28" /><br><sub>Low (req.); High: —</sub> | `seaplane`, `seaplane_private` |
| `apt-helipad` | <img src="assets/symbology/oac-apt-helipad.svg" alt="open-aerocharts heliport" width="28" height="28" /> | <img src="assets/symbology/vfr-apt-helipad.svg" alt="FAA VFR heliport" height="28" /><br><sub>Selected</sub> | <img src="assets/symbology/ifr-apt-helipad.svg" alt="FAA IFR Low heliport" height="28" /><br><sub>Low (IAP/req.); High: —</sub> | `heliport` |
| `apt-private` | <img src="assets/symbology/oac-apt-private.svg" alt="open-aerocharts private airport" width="28" height="28" /> | <img src="assets/symbology/vfr-apt-private.svg" alt="FAA VFR private airport" height="28" /> | <img src="assets/symbology/ifr-apt-private.svg" alt="FAA IFR private airport" height="28" /> | `private` |
| `apt-ultralight` | <img src="assets/symbology/oac-apt-ultralight.svg" alt="open-aerocharts ultralight flightpark" width="28" height="28" /> | <img src="assets/symbology/vfr-apt-ultralight.svg" alt="FAA VFR ultralight flightpark and activity area" height="28" /> | Not charted | `ultralight` |
| `apt-gliderport` | <img src="assets/symbology/oac-apt-gliderport.svg" alt="open-aerocharts gliderport" width="28" height="28" /> | <img src="assets/symbology/vfr-apt-gliderport.svg" alt="FAA VFR glider activity area" height="28" /> | Not charted | `gliderport` |
| `apt-balloonport` | <img src="assets/symbology/oac-apt-balloonport.svg" alt="open-aerocharts balloonport" width="28" height="28" /> | Not charted | Not charted | `balloonport` |
| `apt-beacon` | <img src="assets/symbology/oac-apt-beacon.svg" alt="open-aerocharts rotating beacon star" width="28" height="28" /> | <img src="assets/symbology/vfr-apt-beacon.svg" alt="FAA VFR rotating beacon star" height="28" /> | Not charted | Dynamic rotating-beacon overlay |

## 2. Airport Diagrams

High-zoom airfield diagrams rendered from `airport_diagrams.pmtiles`. For layer schemas, tile zoom gates, and data-source precedence, see [`docs/datasources.md`](datasources.md) and [`faa-ais-pmtiles/README.md`](../faa-ais-pmtiles/README.md).

Three independent toggles sit under **Airport Diagrams**, plus a **Diagram Opacity** slider (`0–100%`, defaults to `55%` when switching onto Esri World Imagery):
- **Surface & Runways** (default **ON**): aprons, taxiways, stopways, helipads, runways, jetbridges, gates, windsocks, ATC towers, runway designators, and taxiway pills.
- **Surface Markings** (default **ON**): muted slate chart-ink taxiway centerlines, Pattern A hold-short bars, and procedural runway markings.
- **Hotspots** (default **OFF**): amber caution rings and `HS` identifiers.

### Diagram Icons

Rendered in theme-aware neutral slate chart ink (left: dark charcoal on light maps; right: light cool gray on dark maps) to keep chromatic accents reserved for amber hot spots and cyan active routes.

| Asset | open-aerocharts | FAA Airport Diagram (IAC 9) | Notes |
| :--- | :---: | :---: | :--- |
| `diag-windsock` | <img src="assets/symbology/oac-diag-windsock.svg" alt="open-aerocharts windsock light and dark" height="28" /> | <img src="assets/symbology/iac9-diag-windsock.svg" alt="IAC 9 unlit windsock" height="28" /> | Unlit windsock |
| `diag-windsock-lit` | <img src="assets/symbology/oac-diag-windsock-lit.svg" alt="open-aerocharts lighted windsock light and dark" height="28" /> | <img src="assets/symbology/iac9-diag-windsock-lit.svg" alt="IAC 9 lighted windsock" height="28" /> | Lighted windsock (`lit=true`) |
| `diag-atc-tower` | <img src="assets/symbology/oac-diag-atc-tower.svg" alt="open-aerocharts ATC tower light and dark" height="32" /> | <img src="assets/symbology/iac9-diag-atc-tower.svg" alt="IAC 9 ATC tower" height="28" /><br><sub>Star if w/ beacon</sub> | Gated by active ATCT (`"TWR <agl_ft>'"` at high zoom) |

### Surface Layers & Markings

| Feature | open-aerocharts | FAA Airport Diagram (IAC 9) | Notes |
| :--- | :---: | :---: | :--- |
| **Aprons & Taxiways** | <img src="assets/symbology/oac-surf-aprons.svg" alt="open-aerocharts aprons and taxiways" width="72" height="28" /> | <img src="assets/symbology/iac9-surf-aprons.svg" alt="IAC 9 aprons and non-movement area hatch" width="72" height="28" /><br><sub>15% fill · hatch = non-mov.</sub> | Scaled by **Diagram Opacity** |
| **Stopways / Blastpads** | <img src="assets/symbology/oac-surf-stopways.svg" alt="open-aerocharts stopway blastpad" width="72" height="28" /> | <img src="assets/symbology/iac9-surf-stopways.svg" alt="IAC 9 blastpad chevrons" width="72" height="28" /> | Scaled by **Diagram Opacity** |
| **Helipads** | <img src="assets/symbology/oac-surf-helipads.svg" alt="open-aerocharts helipad surface" width="72" height="28" /> | <img src="assets/symbology/iac9-surf-helipads.svg" alt="IAC 9 helipad circle" width="72" height="28" /> | Scaled by **Diagram Opacity** (`ref` or `"H"` fallback) |
| **Runways & Labels** | <img src="assets/symbology/oac-surf-runways.svg" alt="open-aerocharts runway and designator" width="72" height="28" /> | <img src="assets/symbology/iac9-surf-runways.svg" alt="IAC 9 paved, closed, and water runways" width="72" height="28" /><br><sub>Paved / closed / water</sub> | Scaled by **Diagram Opacity** (true-azimuth designator) |
| **Procedural Runway Markings** | <img src="assets/symbology/oac-surf-rwy-markings.svg" alt="open-aerocharts procedural runway markings" width="72" height="28" /> | <img src="assets/symbology/iac9-surf-rwy-markings.svg" alt="IAC 9 solid black runway omitting paint" width="72" height="28" /><br><sub>Omitted in solid fill</sub> | Gated by **Surface Markings** (AC 150/5340-1M tiers below) |
| **Taxiway Centerlines & Pills** | <img src="assets/symbology/oac-surf-twy-centerlines.svg" alt="open-aerocharts taxiway centerline and pill" width="72" height="28" /> | <img src="assets/symbology/iac9-surf-twy-centerlines.svg" alt="IAC 9 taxiway labels without centerline" width="72" height="28" /><br><sub>No centerline<br>M/N/W/Z underlined</sub> | Solid (`taxiway`), dashed (`taxilane`/`lead_in`); pills clipped outside runways & stopways |
| **Hold-Short Lines** | <img src="assets/symbology/oac-surf-hold-short.svg" alt="open-aerocharts Pattern A hold-short line" width="72" height="28" /> | <img src="assets/symbology/iac9-surf-hold-short.svg" alt="IAC 9 hold-short line" width="72" height="28" /><br><sub>Labeled ILS HOLD / LAHSO</sub> | Gated by **Surface Markings** (2 solid taxiway side, 2 dashed runway side) |
| **Gates & Jetbridges** | <img src="assets/symbology/oac-surf-gates.svg" alt="open-aerocharts gate stand and jetbridge" width="72" height="28" /> | <img src="assets/symbology/iac9-surf-gates.svg" alt="IAC 9 terminal footprint only" width="72" height="28" /><br><sub>Terminal footprint only</sub> | True nose-in gate heading |
| **Hot Spots** | <img src="assets/symbology/oac-surf-hotspots.svg" alt="open-aerocharts amber dashed hotspot" width="72" height="28" /> | <img src="assets/symbology/iac9-surf-hotspots.svg" alt="IAC 9 brown hotspot ring and boxed label" width="72" height="28" /> | Gated by **Hotspots** (default **OFF**) |

#### Procedural Runway Marking Tiers (`FAA AC 150/5340-1M`)

Intersecting runways follow §2.1.4 precedence (`PIR`/ILS > `NPI` > `BSC`/visual > unmarked), clipping lower-precedence markings outside higher-precedence runways:

| Tier | Rendition | Marking Elements |
| :--- | :---: | :--- |
| **Unmarked** (`NONE`, `BUOY`, water, unpaved) | <img src="assets/symbology/oac-rwy-tier-none.svg" alt="Unmarked runway tier" width="124" height="26" /> | No painted markings |
| **Basic** (`BSC`, `STOL`, visual w/o ILS) | <img src="assets/symbology/oac-rwy-tier-bsc.svg" alt="Basic runway marking tier" width="124" height="26" /> | `120 ft / 80 ft` dashed centerline, threshold bar, displaced-threshold arrowheads/shafts |
| **Non-Precision** (`NPI`, `LOC`/`LDA`/`SDF`/`IGS`) | <img src="assets/symbology/oac-rwy-tier-npi.svg" alt="Non-precision runway marking tier" width="124" height="26" /> | Basic + width-scaled piano keys, edge stripes (`width ≥ 60 ft`), aiming points (`usable ≥ 4,200 ft`, at `1,020 ft`) |
| **Precision** (`PIR` or any ILS end) | <img src="assets/symbology/oac-rwy-tier-pir.svg" alt="Precision runway marking tier" width="124" height="26" /> | Non-precision + TDZ bar pairs (`usable ≥ 4,000 ft`, `500–3,000 ft` skipping aiming-point slot, `3 → 2 → 2 → 1 → 1` bars/side) |

## 3. Airspace

Polygon boundaries and floor/ceiling labels rendered in 2D and optional 3D walls. On FAA **IFR** charts, controlled airspace and Mode C veils appear on Enroute **Low** charts only (Enroute High charts depict `P`/`R`/`W` SUA only).

| Feature | open-aerocharts | FAA VFR Raster | FAA IFR Raster | Notes |
| :--- | :---: | :---: | :---: | :--- |
| **Controlled — Class B** | <img src="assets/symbology/oac-airspace-b.svg" alt="open-aerocharts Class B" width="72" height="32" /> | <img src="assets/symbology/vfr-airspace-b.svg" alt="FAA VFR Class B" width="72" height="32" /> | <img src="assets/symbology/ifr-airspace-b.svg" alt="FAA IFR Low Class B" width="72" height="32" /><br><sub>Low only</sub> | Badge `B` (`violet9`) |
| **Controlled — Class C** | <img src="assets/symbology/oac-airspace-c.svg" alt="open-aerocharts Class C" width="72" height="32" /> | <img src="assets/symbology/vfr-airspace-c.svg" alt="FAA VFR Class C" width="72" height="32" /> | <img src="assets/symbology/ifr-airspace-c.svg" alt="FAA IFR Low Class C" width="72" height="32" /><br><sub>Low only</sub> | Badge `C` (`crimson9`) |
| **Controlled — Class D** | <img src="assets/symbology/oac-airspace-d.svg" alt="open-aerocharts Class D" width="72" height="32" /> | <img src="assets/symbology/vfr-airspace-d.svg" alt="FAA VFR Class D" width="72" height="32" /> | <img src="assets/symbology/ifr-airspace-d.svg" alt="FAA IFR Low Class D" width="72" height="32" /><br><sub>Low only</sub> | Badge `D` (`indigo9`) |
| **SUA / MOA** | <img src="assets/symbology/oac-airspace-sua.svg" alt="open-aerocharts P/R/W sky and A/MOA gold pinstriped boundaries" width="72" height="32" /><br><sub>P/R/W sky · A/MOA gold</sub> | <img src="assets/symbology/vfr-airspace-sua.svg" alt="FAA VFR P/R/W and A/MOA boundaries" width="72" height="32" /><br><sub>P/R/W blue · A/MOA mag.</sub> | <img src="assets/symbology/ifr-airspace-sua.svg" alt="FAA IFR SUA and MOA boundaries" width="72" height="32" /><br><sub>High: P/R/W only</sub> | Badges `R` (`sky9` dark / `sky11` light, solid + pinstripe) · `M` (`gold9` dark / `gold10` light, dashed + pinstripe) |
| **TRSA** | <img src="assets/symbology/oac-airspace-trsa.svg" alt="open-aerocharts TRSA" width="72" height="32" /> | <img src="assets/symbology/vfr-airspace-trsa.svg" alt="FAA VFR TRSA" width="72" height="32" /> | Not charted | Badge `T` (`slate8`, plain band) |
| **Class E** | <img src="assets/symbology/oac-airspace-e.svg" alt="open-aerocharts Class E" width="72" height="32" /> | <img src="assets/symbology/vfr-airspace-e.svg" alt="FAA VFR Class E 700, 1200, and SFC" width="72" height="32" /><br><sub>700' / 1,200' / SFC</sub> | <img src="assets/symbology/ifr-airspace-e.svg" alt="FAA IFR Low Class E vs Class G" width="72" height="32" /><br><sub>Low only (G brown)</sub> | Badge `E` (`enroute.pmtiles`) |
| **Parachute Area** | <img src="assets/symbology/oac-airspace-pja.svg" alt="open-aerocharts Parachute Area" width="72" height="32" /> | <img src="assets/symbology/vfr-airspace-pja.svg" alt="FAA VFR Parachute Area" width="72" height="32" /> | Not charted | NASR `PJA_BASE.csv` (`purple9`) |
| **Mode C** | <img src="assets/symbology/oac-airspace-mode-c.svg" alt="open-aerocharts Mode C veil" width="72" height="32" /> | <img src="assets/symbology/vfr-airspace-mode-c.svg" alt="FAA VFR Mode C 30 NM veil" width="72" height="32" /> | <img src="assets/symbology/ifr-airspace-mode-c.svg" alt="FAA IFR Low Mode C 30 NM veil" width="72" height="32" /><br><sub>Low only</sub> | Class B 30 NM Mode C veil |

## 4. Airways

High- and low-altitude route centerlines (`1 → 4 px` solid), route badges, MEA, and distance labels.

| Feature | open-aerocharts | FAA VFR Raster | FAA IFR Raster | Notes |
| :--- | :---: | :---: | :---: | :--- |
| **Enroute High (`Q` / `J`)** | <img src="assets/symbology/oac-airway-high.svg" alt="open-aerocharts Q and J high airways" width="76" height="32" /> | Not charted | <img src="assets/symbology/ifr-airway-high.svg" alt="FAA IFR High Q and J airways" width="76" height="32" /><br><sub>Gulf Q: black (Low/High)<br>LF/MF: 25% brown</sub> | Badges `Q` (`blue9`) / `J` (`gray11`) |
| **Enroute Low (`T` / `V`)** | <img src="assets/symbology/oac-airway-low.svg" alt="open-aerocharts T and V low airways" width="76" height="32" /> | <img src="assets/symbology/vfr-airway-low.svg" alt="FAA VFR screened blue Victor airway" width="76" height="32" /> | <img src="assets/symbology/ifr-airway-low.svg" alt="FAA IFR Low T and V airways" width="76" height="32" /><br><sub>Low only · LF/MF brown</sub> | Badges `T` / `V`; non-FAA `H` renders `brown9` (FAA heli RNAV uses `TK` blue) |

## 5. Waypoints & NAVAIDs

Radio navigation aids and reporting fixes. Active flight-plan symbols highlight in cyan. On FAA **IFR** charts, filled NAVAID/RNAV symbols indicate compulsory reporting points (open = non-compulsory); black = VHF/UHF, brown = LF/MF.

| Asset | open-aerocharts | FAA VFR Raster | FAA IFR Raster | Notes |
| :--- | :---: | :---: | :---: | :--- |
| `nav-vor` | <img src="assets/symbology/oac-nav-vor.svg" alt="open-aerocharts VOR" width="28" height="28" /> | <img src="assets/symbology/vfr-nav-vor.svg" alt="FAA VFR VOR" height="28" /> | <img src="assets/symbology/ifr-nav-vor.svg" alt="FAA IFR VOR non-compulsory and compulsory" height="28" /> | VOR |
| `nav-vortac` | <img src="assets/symbology/oac-nav-vortac.svg" alt="open-aerocharts VORTAC" width="28" height="28" /> | <img src="assets/symbology/vfr-nav-vortac.svg" alt="FAA VFR VORTAC" height="28" /> | <img src="assets/symbology/ifr-nav-vortac.svg" alt="FAA IFR VORTAC non-compulsory and compulsory" height="28" /> | VORTAC |
| `nav-vordme` | <img src="assets/symbology/oac-nav-vordme.svg" alt="open-aerocharts VOR/DME" width="28" height="28" /> | <img src="assets/symbology/vfr-nav-vordme.svg" alt="FAA VFR VOR/DME" height="28" /> | <img src="assets/symbology/ifr-nav-vordme.svg" alt="FAA IFR VOR/DME non-compulsory and compulsory" height="28" /> | VOR/DME |
| `nav-dme` | <img src="assets/symbology/oac-nav-dme.svg" alt="open-aerocharts DME" width="28" height="28" /> | <img src="assets/symbology/vfr-nav-dme.svg" alt="FAA VFR DME" height="28" /> | <img src="assets/symbology/ifr-nav-dme.svg" alt="FAA IFR DME non-compulsory and compulsory" height="28" /> | DME |
| `nav-tacan` | <img src="assets/symbology/oac-nav-tacan.svg" alt="open-aerocharts TACAN" width="28" height="28" /> | <img src="assets/symbology/vfr-nav-tacan.svg" alt="FAA VFR TACAN" height="28" /> | <img src="assets/symbology/ifr-nav-tacan.svg" alt="FAA IFR TACAN" height="28" /> | Mostly military |
| `nav-ndb` | <img src="assets/symbology/oac-nav-ndb.svg" alt="open-aerocharts NDB" width="28" height="28" /> | <img src="assets/symbology/vfr-nav-ndb.svg" alt="FAA VFR NDB" height="28" /> | <img src="assets/symbology/ifr-nav-ndb.svg" alt="FAA IFR NDB non-compulsory and compulsory" height="28" /> | NDB |
| `nav-ndb-dme` | <img src="assets/symbology/oac-nav-ndb-dme.svg" alt="open-aerocharts NDB/DME" width="28" height="28" /> | <img src="assets/symbology/vfr-nav-ndb-dme.svg" alt="FAA VFR NDB/DME" height="28" /><br><sub>DME blue text</sub> | <img src="assets/symbology/ifr-nav-ndb-dme.svg" alt="FAA IFR NDB/DME" height="28" /> | NDB/DME |
| `nav-vhfor` | <img src="assets/symbology/oac-nav-vhfor.svg" alt="open-aerocharts VHFOR" width="28" height="28" /> | <img src="assets/symbology/vfr-nav-vhfor.svg" alt="FAA VFR VHFOR" height="28" /> | <img src="assets/symbology/ifr-nav-vhfor.svg" alt="FAA IFR VHFOR" height="28" /> | VHF omnidirectional variant |
| `nav-compass-rose` | <img src="assets/symbology/oac-nav-compass-rose.svg" alt="open-aerocharts compass rose" width="28" height="28" /> | <img src="assets/symbology/vfr-nav-compass-rose.svg" alt="FAA VFR blue VOR rose and magenta rosette" height="28" /><br><sub>VOR / rosette</sub> | <img src="assets/symbology/ifr-nav-compass-rose.svg" alt="FAA IFR 25% black and brown compass roses" height="28" /><br><sub>None on DME</sub> | Centered beneath NAVAIDs (magnetic N) |
| `fix-compulsory` | <img src="assets/symbology/oac-fix-compulsory.svg" alt="open-aerocharts compulsory fix" width="28" height="28" /> | <img src="assets/symbology/vfr-fix-compulsory.svg" alt="FAA Helicopter chart compulsory fix" height="28" /><br><sub>Heli only (not Sectionals)</sub> | <img src="assets/symbology/ifr-fix-compulsory.svg" alt="FAA IFR compulsory fixes VHF and LF/MF" height="28" /> | Compulsory IFR fix |
| `fix-non-compulsory` | <img src="assets/symbology/oac-fix-non-compulsory.svg" alt="open-aerocharts non-compulsory fix" width="28" height="28" /> | <img src="assets/symbology/vfr-fix-non-compulsory.svg" alt="FAA VFR radial intersection and Heli fix" height="28" /><br><sub>Sectional / Heli</sub> | <img src="assets/symbology/ifr-fix-non-compulsory.svg" alt="FAA IFR non-compulsory fixes VHF and LF/MF" height="28" /> | Non-compulsory IFR fix |
| `wpt-rnav-open` | <img src="assets/symbology/oac-wpt-rnav-open.svg" alt="open-aerocharts RNAV waypoint" width="28" height="28" /> | <img src="assets/symbology/vfr-wpt-rnav-open.svg" alt="FAA VFR RNAV waypoint" height="28" /> | <img src="assets/symbology/ifr-wpt-rnav-open.svg" alt="FAA IFR RNAV waypoint open and compulsory" height="28" /> | Filterable `All` / `Low` / `High` |
| `wpt-rnav-solid` | <img src="assets/symbology/oac-wpt-rnav-solid.svg" alt="open-aerocharts VFR waypoint" width="28" height="28" /> | <img src="assets/symbology/vfr-wpt-rnav-solid.svg" alt="FAA VFR VP waypoint" height="28" /> | Not charted | Standalone `VP*` VFR waypoint |
| `wpt-vfr-checkpoint` | <img src="assets/symbology/oac-wpt-vfr-checkpoint.svg" alt="open-aerocharts VFR checkpoint flag" width="28" height="28" /> | <img src="assets/symbology/vfr-wpt-vfr-checkpoint.svg" alt="FAA VFR magenta flag checkpoint" height="28" /> | Not charted | *Reserved — no open FAA feed* |

## 6. VFR Elements

Terrain/hazard overlays and training routes grouped under **VFR Elements**.

| Feature / Asset | open-aerocharts | FAA VFR Raster | FAA IFR Raster | Notes |
| :--- | :---: | :---: | :---: | :--- |
| **Military Training Routes** (`IR`/`VR`/`SR`) | <img src="assets/symbology/oac-vfr-mtr.svg" alt="open-aerocharts MTR line and corridor" width="72" height="28" /> | <img src="assets/symbology/vfr-mtr.svg" alt="FAA VFR MTR gray line and black arrow" width="72" height="28" /><br><sub>SR omitted</sub> | <img src="assets/symbology/ifr-mtr.svg" alt="FAA IFR Low brown MTR line" width="72" height="28" /><br><sub>Low only (excl. VR ≤1,500', SR)</sub> | Subdued sibling of airways (`slate9`) |
| **Mountain Passes** (`pass-mountain`) | <img src="assets/symbology/oac-pass-mountain.svg" alt="open-aerocharts mountain pass saddle" width="28" height="28" /><br><sub>+ elev. (ft)</sub> | <img src="assets/symbology/vfr-pass-mountain.svg" alt="FAA VFR mountain pass saddle and italic elevation" width="72" height="28" /> | Not charted | QLever OSM (`mountain_pass=yes`) |
| **Wind Farms** (`pat-wind-farm`) | <img src="assets/symbology/oac-vfr-wind-farm.svg" alt="open-aerocharts purple wind farm polygon and turbine" width="72" height="30" /> | <img src="assets/symbology/vfr-wind-farm.svg" alt="FAA VFR blue wind farm outline, turbine, and elevation" width="72" height="30" /> | Not charted | USWTDB clusters + DOF `WINDMILL` |
| **Power Transmission Lines** | <img src="assets/symbology/oac-vfr-powerlines.svg" alt="open-aerocharts dashed brown powerline" width="72" height="28" /> | <img src="assets/symbology/vfr-powerlines.svg" alt="FAA VFR black powerline with pylons" width="72" height="28" /><br><sub>Open country</sub> | Not charted | HIFLD `>= 115 kV` |

## 7. Boundaries

Non-controlled airspace and FIR/sector outlines.

| Feature | open-aerocharts | FAA VFR Raster | FAA IFR Raster | Notes |
| :--- | :---: | :---: | :---: | :--- |
| **ARTCC / FIRs** | <img src="assets/symbology/oac-bnd-artcc.svg" alt="open-aerocharts long-dashed teal ARTCC boundary" width="72" height="28" /> | <img src="assets/symbology/vfr-bnd-artcc.svg" alt="FAA VFR FIR blue line with inward ticks" width="72" height="28" /><br><sub>FIR only (ARTCC: —)</sub> | <img src="assets/symbology/ifr-bnd-artcc.svg" alt="FAA IFR square-wave ARTCC and ticked FIR" width="72" height="32" /><br><sub>ARTCC / FIR</sub> | Enroute centers & FIRs (`teal9`) |
| **CTA / ACC** | <img src="assets/symbology/oac-bnd-cta.svg" alt="open-aerocharts short-dashed amber CTA boundary" width="72" height="28" /> | <img src="assets/symbology/vfr-bnd-cta.svg" alt="FAA VFR solid blue CTA and ticked OCA" width="72" height="28" /><br><sub>CTA / OCA</sub> | <img src="assets/symbology/ifr-bnd-cta.svg" alt="FAA IFR ticked CTA and square-wave ACC" width="72" height="32" /><br><sub>CTA / Can. ACC</sub> | Control Areas / ACC (`amber9`) |
| **Special Rules / ADIZ** | <img src="assets/symbology/oac-bnd-special.svg" alt="open-aerocharts dash-dot-dash orange ADIZ boundary" width="72" height="28" /> | <img src="assets/symbology/vfr-bnd-special.svg" alt="FAA VFR SFRA blocks and magenta ADIZ dots" width="72" height="32" /><br><sub>SFRA / ADIZ</sub> | <img src="assets/symbology/ifr-bnd-special.svg" alt="FAA IFR SFRA blocks and blue ADIZ dots" width="72" height="32" /><br><sub>SFRA / ADIZ</sub> | ADIZ & Special Rules areas (`orange9`) |

## 8. Obstacles & Grid MORA

Standalone toggles at the bottom of **Map Settings**.

| Feature / Asset | open-aerocharts | FAA VFR Raster | FAA IFR Raster | Notes |
| :--- | :---: | :---: | :---: | :--- |
| **Minor Obstacle** (`obs-minor`) | <img src="assets/symbology/oac-obs-minor.svg" alt="open-aerocharts minor obstacle" width="28" height="28" /> | <img src="assets/symbology/vfr-obs-minor.svg" alt="FAA VFR minor obstacle" height="28" /><br><sub>200'–999' AGL</sub> | Not charted | `< 1,000'` AGL (`plum9`) |
| **Lighted Minor Obstacle** (`obs-minor-lit`) | <img src="assets/symbology/oac-obs-minor-lit.svg" alt="open-aerocharts lighted minor obstacle" width="28" height="28" /> | <img src="assets/symbology/vfr-obs-minor-lit.svg" alt="FAA VFR lighted minor obstacle" height="28" /> | Not charted | Lighted `< 1,000'` AGL |
| **Major Obstacle** (`obs-major`) | <img src="assets/symbology/oac-obs-major.svg" alt="open-aerocharts major obstacle" width="28" height="28" /> | <img src="assets/symbology/vfr-obs-major.svg" alt="FAA VFR major obstacle" height="28" /><br><sub>≥ 1,000' AGL</sub> | Not charted | `≥ 1,000'` AGL (`plum9`) |
| **Lighted Major Obstacle** (`obs-major-lit`) | <img src="assets/symbology/oac-obs-major-lit.svg" alt="open-aerocharts lighted major obstacle" width="28" height="28" /> | <img src="assets/symbology/vfr-obs-major-lit.svg" alt="FAA VFR lighted major obstacle" height="28" /> | Not charted | Lighted `≥ 1,000'` AGL |
| **Grid MORA** | <img src="assets/symbology/oac-grid-mora.svg" alt="open-aerocharts Grid MORA teal and crimson 1-degree quads" width="76" height="36" /><br><sub>1° × 1° · &lt;14k / ≥14k</sub> | <img src="assets/symbology/vfr-grid-mef.svg" alt="FAA VFR blue MEF" width="68" height="36" /><br><sub>MEF (30' × 30')</sub> | <img src="assets/symbology/ifr-grid-oroca.svg" alt="FAA IFR Low 25% brown OROCA" width="68" height="36" /><br><sub>Low: OROCA (+1k/+2k)<br>High: not charted</sub> | Jeppesen "Grid MORA" term; CIFP `AS` records |
