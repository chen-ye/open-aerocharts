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

## Client Datasources

- **3D Terrain**: Global AWS Open Data Registry Terrarium Tiles integrated
  natively with MapLibre mountain hillshading.
- **Aeronautical Data**: FAA AIS-derived and auxiliary vector tiles providing
  airspaces, airways, Grid MORA (`enroute.pmtiles`), navaids, enriched airports
  (`airports_navaids.pmtiles`: elevation, tower status, magnetic variation,
  NASR beacon codes, frequencies), obstacles, VFR elements (`vfr.pmtiles`: VFR
  waypoints, military training routes, mountain passes, wind farms, and
  high-voltage power transmission lines), and 13-layer high-zoom airport
  surface diagrams (`airport_diagrams.pmtiles`: aprons, taxiways, taxiway
  centerlines, stopways, hold-shorts, runways & true-bearing rotated runway
  labels with lighting/approach metadata, gates, jetbridges, helipads,
  windsocks, ATC towers, and FAA hot spots). Surface diagrams fuse active FAA
  ADDS `services6.arcgis.com` `AM_*` FeatureServers, NASR, CIFP, DOF, and
  QLever OpenStreetMap (`© OpenStreetMap contributors`, ODbL) with per-feature
  `source` filtering—avoiding brittle scraping of unstructured FAA d-TPP APD
  PDFs. See the [`faa-ais-pmtiles` README](faa-ais-pmtiles/README.md) and
  [datasources.md](faa-ais-pmtiles/datasources.md) for full details.
- **Basemap**: Tilelized FAA Chart Rasters + general vector basemaps from CartoCDN, MapTiler, and Protomaps.

## References + Resources

### Aeronautical Cartography + Related Projects
- [FAA Aeronautical Chart User's Guide](https://www.faa.gov/air_traffic/flight_info/aeronav/digital_products/aero_guide)
- [ForeFlight Web](https://plan.foreflight.com/)
- [Garmin Pilot Web](https://pilotweb.garmin.com/)
- [MSFS Flight Planner](https://planner.flightsimulator.com/landing.html)
- [OpenAIP](https://www.openaip.net/)
- [enhance-faa-cifp](https://github.com/wallaceicy06/enhance-faa-cifp)
- [openaip-yaixm-to-geojson](https://github.com/openAIP/openaip-yaixm-to-geojson/tree/master)
- [3D Airspace Visualizer](https://airspace.llew.net/san-francisco) ([GitHub](https://github.com/L13w/airspace/tree/main))

### Visuals
- [Mapbox Maki Iconset](https://github.com/mapbox/maki)
- [IBM Carbon Icons](https://carbondesignsystem.com/elements/icons/library/)

### General Resources
- [Tippecanoe](https://github.com/felt/tippecanoe)
- [PMTiles Viewer](https://pmtiles.io/)
- [Geoverse](https://geoverse.mikoding.com/)

### Datasources
- [FAA Aeronautical Data Delivery System (ADDS) Portal](https://adds-faa.opendata.arcgis.com/search)
- [FAA ADDS ArcGIS Services endpoint](https://services6.arcgis.com/ssFJjBXIUyZDrSYZ/ArcGIS/rest/services)
- [QLever OpenStreetMap Planet SPARQL](https://qlever.cs.uni-freiburg.de/osm-planet) ([© OpenStreetMap contributors](https://www.openstreetmap.org/copyright), ODbL)
- [Open Meteo Maps](https://maps.open-meteo.com/)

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
