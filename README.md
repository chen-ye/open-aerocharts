# open-aerocharts

![open-aerocharts thumbnail](client/public/aero-thumbnail.png)


open-aerocharts is vector-data driven reference aeronautical chart
implementation in MapLibre. The aim is to build high quality vector charts
equivalent to the official raster FAA charts for the US.

The project is split into two packages:

- `faa-ais-pmtiles`: A Python package to fetch and convert FAA AIS (CIFP, NASR,
  ADDS) data to PMTiles format.
- `client`: A reference MapLibre webapp to display the data, with aero chart
  styling.

## Documentation

- [`docs/datasources.md`](docs/datasources.md) — Active aeronautical, airport-surface (`AM > DTPP > OSM`), and auxiliary data sources, plus ODbL attribution notes.
- [`docs/symbology.md`](docs/symbology.md) — Aeronautical point icons, enroute overlays, and `airport_diagrams.pmtiles` layer styling.
- [`docs/references.md`](docs/references.md) — Cartography references, related projects, OSM conflation research, and licensing notes.
- [`faa-ais-pmtiles/README.md`](faa-ais-pmtiles/README.md) — Data pipeline architecture, feature schemas, and build/validation commands.
- [`faa-ais-pmtiles/reports/dtpp_report.md`](faa-ais-pmtiles/reports/dtpp_report.md) — Auto-generated d-TPP APD alignment and extraction report.

The client also renders [Mapterhorn](https://mapterhorn.com/attribution) Terrarium 3D terrain tiles (`tiles.mapterhorn.com`: USGS 3DEP 10 m + 1 m LiDAR, Copernicus GLO-30) and basemaps from CartoCDN, MapTiler, and Protomaps.

## Getting Started

1. Clone the repository.
2. Install dependencies:

   ```bash
   npm install
   ```

3. Start the development server:

   ```bash
   npm run dev
   ```

## Tech Stack

- React + TypeScript + Vite
- MapLibre GL JS + `react-map-gl`
- Radix Themes
- Lucide React Icons

## TODOs

- [ ] Flight Planning route fidelity/visualization improvements
- [ ] Flight Planning navlog support
- [ ] Flight Planning capability improvements
- [ ] Fully support remaining aeronautical layers (Localizers in `airports_navaids.pmtiles`, Holding Patterns in `waypoints_obstacles.pmtiles`, VOR compass roses, etc.)
- [ ] Render terminal instrument procedures (`procedures.fgb` SIDs/STARs/IAPs on chart tiles / dynamic procedures) and support geo-referenced approach plates (`d-TPP`)
- [ ] Show weather/radar + METAR/TAF/FRS
- [ ] Show TFRs/other SWIM data
- [ ] Dedicated Airport/Runway detail sheets (FBOs, pattern/field info, geo-referenced airport diagrams)
- [ ] Custom Aeronautical basemap (light + dark)
- [ ] Show VHF communication frequencies (Tower, CTAF, ATIS, Ground, Approach/Center)
- [ ] Vertical Profile View & terrain/obstacle hazard alerts/shading
- [ ] 3D Airway/Waypoint support
- [ ] 3D Flight Plan Visualization
- [ ] Handle overlapping airways better
- [ ] 3D Airspace polish
- [ ] More datasources
    - [ ] https://geodata.bts.gov/datasets/usdot::aviation-facilities/explore
    - [ ] https://airplanes.live/api-guide/
