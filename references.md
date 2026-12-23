# References & Research Notes

Curated references, related open-source projects, and research notes informing `open-aerocharts`. For active pipeline sources, formats, and precedence rules, see [`faa-ais-pmtiles/datasources.md`](faa-ais-pmtiles/datasources.md).

## Aeronautical Cartography & Related Projects

- [FAA Aeronautical Chart User's Guide](https://www.faa.gov/air_traffic/flight_info/aeronav/digital_products/aero_guide)
- [ForeFlight Web](https://plan.foreflight.com/)
- [Garmin Pilot Web](https://pilotweb.garmin.com/)
- [MSFS Flight Planner](https://planner.flightsimulator.com/landing.html)
- [OpenAIP](https://www.openaip.net/) ([API/export discussion](https://github.com/openAIP/openaip/issues/292))
- [enhance-faa-cifp](https://github.com/wallaceicy06/enhance-faa-cifp)
- [openaip-yaixm-to-geojson](https://github.com/openAIP/openaip-yaixm-to-geojson/tree/master)
- [3D Airspace Visualizer](https://airspace.llew.net/san-francisco) ([GitHub](https://github.com/L13w/airspace/tree/main))
- [Vihaan2012-cmyk/Free-Airport-Mapping-DB](https://github.com/Vihaan2012-cmyk/Free-Airport-Mapping-DB) — Rust pipeline fusing X-Plane Gateway `apt.dat` > FAA `AM_*` > OSM (+ `>500 m²` apron diffs) + NASR runway-end enrichment via local-meter boolean operations.
- [fzshwmdf4z-crypto/AeroPulseData](https://github.com/fzshwmdf4z-crypto/AeroPulseData) — Python FAA-only pipeline registering vector d-TPP Airport Diagrams against NASR `APT_RWY_END` (`tools/apd_georef.py`) and fetching 9 `AM_*` layers (`tools/taxi_build.py`).
- [Appforge-Solution/osm-runway-kit](https://github.com/Appforge-Solution/osm-runway-kit) — TypeScript fusion library where OSM owns geometry/thresholds and OurAirports + OpenAIP fill attribute gaps.
- [ducks/shadow-tower](https://github.com/ducks/shadow-tower) — Experimental Rust/Python ground-layout explorer keeping OSM and FAA `AM_Taxiway` separate, bridged via SHA-256-pinned manual review overlays.
- [jlmcgraw/processFaaData](https://github.com/jlmcgraw/processFaaData) — Python FAA-only ETL (NASR, CIFP, airspace, DOF, weather, TFRs) into SQLite/SpatiaLite.
- [FlightGear/terragear](https://github.com/FlightGear/terragear) — Legacy C++ scenery pipeline built on `apt.dat` (manual Gateway/WED updates, no live FAA/OSM aeroway conflation).

## US OpenStreetMap Aeroway Sourcing & Conflation

### How US OSM Taxiways & Aprons Are Typically Sourced

- **Geometry (aerial imagery tracing):** Manually traced inside JOSM/iD from OSM-permitted layers:
  - [Esri World Imagery](https://wiki.openstreetmap.org/wiki/Esri) (including *Clarity*, whose multi-year mosaics can introduce seam offsets)
  - [Bing Maps Aerial](https://wiki.openstreetmap.org/wiki/Bing_Maps) (alignment varies across zoom levels; OSM Wiki notes scheduled shutdown on 30 June 2028)
  - [USDA NAIP](https://wiki.openstreetmap.org/wiki/National_Agriculture_Imagery_Program) (public-domain 1 m imagery) and public-domain [USGS HRO](https://wiki.openstreetmap.org/wiki/USGS_High_Resolution_Orthoimagery) / state & county orthos
  - Off-nadir parallax, ortho-rectification distortion, mixed-year mosaics, and GPS trace error explain why traced OSM features commonly drift several meters relative to surveyed FAA coordinates ([Using aerial imagery](https://wiki.openstreetmap.org/wiki/Using_aerial_imagery)).
- **Attributes & designators:** Cross-checked against public-domain FAA Airport Diagrams (`source_ref=nnnnnAD`), Chart Supplement, NASR (`FAA:LFSN`), ADDS/ADIP, and local ground surveys ([United States/Resources](https://wiki.openstreetmap.org/wiki/United_States/Resources), [`aeroway=taxiway`](https://wiki.openstreetmap.org/wiki/Tag:aeroway%3Dtaxiway), [`aeroway=apron`](https://wiki.openstreetmap.org/wiki/Tag:aeroway=apron), [`aeroway=holding_position`](https://wiki.openstreetmap.org/wiki/Tag:aeroway=holding_position), [`aeroway=parking_position`](https://wiki.openstreetmap.org/wiki/Tag:aeroway=parking_position)).
- **Tagging caveats:** Legacy imports seed small GA fields as points; [`aeroway=taxilane`](https://wiki.openstreetmap.org/wiki/Tag:aeroway=taxilane) is `de facto` for non-movement areas but unrendered on OSM Standard (Carto), so `taxiway` vs. `taxilane` tagging is inconsistent; holding positions appear as both legacy nodes and modern ways; US data is explicitly marked not for aeronautical use ([Aeroways](https://wiki.openstreetmap.org/wiki/Aeroways)).

### Preexisting FAA ↔ OSM Conflation Efforts

No active unattended pipeline pushes FAA ADDS `AM_*` or NASR surface updates into OpenStreetMap. Even though FAA data is public domain (ODbL-compatible), automated surface pushes are blocked by OSM's [Import Guidelines](https://wiki.openstreetmap.org/wiki/Import/Guidelines) and [Automated Edits Code of Conduct](https://wiki.openstreetmap.org/wiki/Automated_Edits_code_of_conduct) (human verification required for every edit), un-georeferenced d-TPP PDFs, polygon-vs.-centerline topology mismatch, and limited `AM_*` coverage (~187–230 airports).

- **Historical point/metadata imports only:** [USGS GNIS (2009)](https://wiki.openstreetmap.org/wiki/USGS_GNIS) (archived/stale for airports), [Wikipedia/infochimps (2009)](https://wiki.openstreetmap.org/wiki/Airports_Import_Wikipedia), and [OurAirports (2010)](https://wiki.openstreetmap.org/wiki/Airports_Import_OurAirports) (~14,000 airport points). No nationwide bulk import of `AM_Taxiway` or `AM_Apron` is listed in OSM's [Import Catalogue](https://wiki.openstreetmap.org/wiki/Import/Catalogue).
- **Human-gated machine-assisted workflow (closest model for upstream contributions):** uAvionix ([Organised Editing](https://wiki.openstreetmap.org/wiki/Organised_Editing/Activities/uAvionix_airport_surface_markings), [Automated edits/ckronenburg](https://wiki.openstreetmap.org/wiki/Automated_edits/ckronenburg), [Forum #147259](https://community.openstreetmap.org/t/adding-missing-airport-holding-position-markings-from-faa-sources/147259)) generates candidate holding-position/connector/designator edits from FAA d-TPP, ADDS AMDB, Esri World Imagery, and on-site surveys, then manually reviews every object against imagery and uploads via JOSM. At `KRIC` (Sep 2026), human review adjusted 18 of 21 generated holding lines (6 wrong line, 12 rotated 1–3.5°).
- **Generic OSM conflation tools (not FAA-specific):** [ngageoint/hootenanny](https://github.com/ngageoint/hootenanny) (GPL-3.0, ML/geometry conflation + review UI), [mapsme/osm_conflate](https://github.com/mapsme/osm_conflate) (Apache-2.0, stale since Feb 2021, point-only), [JOSM/conflation](https://github.com/JOSM/conflation) (experimental plugin), and [kshitijrajsharma/osmconflator](https://github.com/kshitijrajsharma/osmconflator) (MIT, duplicate flagging).

## Licensing & Format Specifications

- **OSM ODbL compatibility:** Copyrighted sources (Google Maps, commercial charts) are prohibited ([OSMF Legal FAQ](https://wiki.osmfoundation.org/wiki/Licence/Licence_and_Legal_FAQ)). GNU GPL/LGPL/AGPL datasets—including X-Plane `apt.dat`—are classified incompatible with ODbL for OSM imports ([Import/ODbL Compatibility](https://wiki.openstreetmap.org/wiki/Import/ODbL_Compatibility)).
- **X-Plane Scenery Gateway & `apt.dat` 12.00:**
  - [apt.dat 12.00 Specification](https://developer.x-plane.com/article/airport-data-apt-dat-12-00-file-format-specification/) and [X-Plane 11/12 Navdata paths](https://developer.x-plane.com/article/navdata-in-x-plane-11/) (`<X-Plane 12>/Global Scenery/Global Airports/Earth nav data/apt.dat`).
  - [Gateway Upload Terms PDF](https://gateway.x-plane.com/docs/TermsAndConditionsForUploadOfAirportScenery.pdf) grants GPLv2 (note: generated pack `README.txt` states GPLv2+); [OBJ8 Specification](https://developer.x-plane.com/article/obj8-file-format-specification/) `.obj`/`.dds`/`.png` art assets are proprietary Laminar Research IP, excluded from Gateway packs.
  - [Gateway API Terms](https://gateway.x-plane.com/api) restrict server access to X-Plane ecosystem uses while confirming terms govern server access only (separate from GPL rights on received data). Therefore `open-aerocharts` uses `apt.dat` strictly as an offline, local-only QA oracle (`uv run qa-oracle`), never in CI or redistributed outputs.
- **Python helpers inspected:** [X-Plane/xplane_airports](https://github.com/X-Plane/xplane_airports) (MIT, stale 2020 `RowCode` enum lacks XP12 codes `1205`/`1402`/`1500`–`1502` and crashes on `##` comments) and [CarlosBergillos/xplane_apt_convert](https://github.com/CarlosBergillos/xplane_apt_convert) (MIT, depends on `xplane_airports`, tested on `apt.dat` 1100).

## Visuals

- [Mapbox Maki Iconset](https://github.com/mapbox/maki)
- [IBM Carbon Icons](https://carbondesignsystem.com/elements/icons/library/)

## General Resources

- [Tippecanoe](https://github.com/felt/tippecanoe)
- [PMTiles Viewer](https://pmtiles.io/)
- [Geoverse](https://geoverse.mikoding.com/)

## Candidate Future Sources (Not Currently Used)

- [Open Meteo Maps](https://maps.open-meteo.com/) *(weather — listed historically in README; not wired into the pipeline or client)*
