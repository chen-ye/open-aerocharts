"""Fetch US OpenStreetMap aeroway datasets from QLever OSM Planet with cycle caching."""

import concurrent.futures
import json
import os
import time
from typing import Any

import requests
import shapely
from shapely.geometry import mapping

from src.common.utils import get_cycle_dates

QLEVER_ENDPOINT = "https://qlever.cs.uni-freiburg.de/api/osm-planet"

QLEVER_POLYGONS_QUERY = """
PREFIX osmkey: <https://www.openstreetmap.org/wiki/Key:>
PREFIX osmrel: <https://www.openstreetmap.org/relation/>
PREFIX geo: <http://www.opengis.net/ont/geosparql#>
PREFIX geof: <http://www.opengis.net/def/function/geosparql/>
SELECT ?item (SAMPLE(?aw) AS ?aeroway) (SAMPLE(?r) AS ?ref) (SAMPLE(?n) AS ?name)
       (SAMPLE(?s) AS ?surface) (SAMPLE(?l) AS ?lit) (SAMPLE(?e) AS ?ele)
       (SAMPLE(?h) AS ?height) (SAMPLE(?g) AS ?geom) WHERE {
  osmrel:148838 geo:hasGeometry/geo:asWKT ?us_wkt .
  VALUES ?aw { "apron" "helipad" "terminal" }
  ?item osmkey:aeroway ?aw .
  ?item geo:hasGeometry/geo:asWKT ?g .
  FILTER(geof:sfIntersects(?us_wkt, ?g))
  OPTIONAL { ?item osmkey:ref ?r }
  OPTIONAL { ?item osmkey:name ?n }
  OPTIONAL { ?item osmkey:surface ?s }
  OPTIONAL { ?item osmkey:lit ?l }
  OPTIONAL { ?item osmkey:ele ?e }
  OPTIONAL { ?item osmkey:height ?h }
} GROUP BY ?item
""".strip()

QLEVER_LINES_QUERY = """
PREFIX osmkey: <https://www.openstreetmap.org/wiki/Key:>
PREFIX osmrel: <https://www.openstreetmap.org/relation/>
PREFIX geo: <http://www.opengis.net/ont/geosparql#>
PREFIX geof: <http://www.opengis.net/def/function/geosparql/>
SELECT ?item (SAMPLE(?aw) AS ?aeroway) (SAMPLE(?r) AS ?ref) (SAMPLE(?s) AS ?surface)
       (SAMPLE(?w) AS ?width) (SAMPLE(?b) AS ?bridge) (SAMPLE(?a) AS ?area)
       (SAMPLE(?l) AS ?lit) (SAMPLE(?g) AS ?geom) WHERE {
  osmrel:148838 geo:hasGeometry/geo:asWKT ?us_wkt .
  VALUES ?aw { "taxiway" "taxilane" }
  ?item osmkey:aeroway ?aw .
  ?item geo:hasGeometry/geo:asWKT ?g .
  FILTER(geof:sfIntersects(?us_wkt, ?g))
  OPTIONAL { ?item osmkey:ref ?r }
  OPTIONAL { ?item osmkey:surface ?s }
  OPTIONAL { ?item osmkey:width ?w }
  OPTIONAL { ?item osmkey:bridge ?b }
  OPTIONAL { ?item osmkey:area ?a }
  OPTIONAL { ?item osmkey:lit ?l }
} GROUP BY ?item
""".strip()

QLEVER_POINTS_QUERY = """
PREFIX osmkey: <https://www.openstreetmap.org/wiki/Key:>
PREFIX osmrel: <https://www.openstreetmap.org/relation/>
PREFIX geo: <http://www.opengis.net/ont/geosparql#>
PREFIX geof: <http://www.opengis.net/def/function/geosparql/>
SELECT ?item (SAMPLE(?t) AS ?tag) (SAMPLE(?r) AS ?ref) (SAMPLE(?n) AS ?name)
       (SAMPLE(?d) AS ?direction) (SAMPLE(?hd) AS ?heading) (SAMPLE(?o) AS ?orientation)
       (SAMPLE(?h) AS ?height) (SAMPLE(?e) AS ?ele) (SAMPLE(?l) AS ?lit)
       (SAMPLE(?hp) AS ?holding_position) (SAMPLE(?m) AS ?marking)
       (SAMPLE(?s) AS ?surface) (SAMPLE(?w) AS ?width) (SAMPLE(?g) AS ?geom) WHERE {
  osmrel:148838 geo:hasGeometry/geo:asWKT ?us_wkt .
  {
    VALUES ?t { "parking_position" "gate" "jet_bridge" "holding_position" "windsock" "stopway" "tower" }
    ?item osmkey:aeroway ?t .
  } UNION {
    ?item osmkey:building "control_tower" .
    BIND("control_tower" AS ?t)
  } UNION {
    ?item <https://www.openstreetmap.org/wiki/Key:tower:type> "aircraft_control" .
    BIND("aircraft_control" AS ?t)
  }
  ?item geo:hasGeometry/geo:asWKT ?g .
  FILTER(geof:sfIntersects(?us_wkt, ?g))
  OPTIONAL { ?item osmkey:ref ?r }
  OPTIONAL { ?item osmkey:name ?n }
  OPTIONAL { ?item osmkey:direction ?d }
  OPTIONAL { ?item osmkey:heading ?hd }
  OPTIONAL { ?item osmkey:orientation ?o }
  OPTIONAL { ?item osmkey:height ?h }
  OPTIONAL { ?item osmkey:ele ?e }
  OPTIONAL { ?item osmkey:lit ?l }
  OPTIONAL { ?item osmkey:holding_position ?hp }
  OPTIONAL { ?item osmkey:marking ?m }
  OPTIONAL { ?item osmkey:surface ?s }
  OPTIONAL { ?item osmkey:width ?w }
} GROUP BY ?item
""".strip()

OSM_BATCHES: dict[str, dict[str, Any]] = {
    "polygons": {
        "query": QLEVER_POLYGONS_QUERY,
        "properties": ("aeroway", "ref", "name", "surface", "lit", "ele", "height"),
        "min_features": 15_000,
        "output": "data/osm_aeroways_polygons_raw.geojson",
        "label": "OSM Aeroway Polygons",
    },
    "lines": {
        "query": QLEVER_LINES_QUERY,
        "properties": ("aeroway", "ref", "surface", "width", "bridge", "area", "lit"),
        "min_features": 60_000,
        "output": "data/osm_aeroways_lines_raw.geojson",
        "label": "OSM Aeroway Lines",
    },
    "points": {
        "query": QLEVER_POINTS_QUERY,
        "properties": (
            "tag",
            "ref",
            "name",
            "direction",
            "heading",
            "orientation",
            "height",
            "ele",
            "lit",
            "holding_position",
            "marking",
            "surface",
            "width",
        ),
        "min_features": 45_000,
        "output": "data/osm_aeroways_points_raw.geojson",
        "label": "OSM Aeroway Points & Towers",
    },
}


def _is_cached(output: str, cycle_date: str) -> bool:
    cycle_file = f"{output}.cycle"
    if os.path.exists(output) and os.path.exists(cycle_file):
        with open(cycle_file) as f:
            return f.read().strip() == cycle_date
    return False


def _query_qlever(query: str, *, retries: int = 3, backoff_base: float = 2.0, timeout: int = 180) -> list[dict[str, Any]]:
    last_err: Exception | None = None
    for attempt in range(retries):
        try:
            resp = requests.post(
                QLEVER_ENDPOINT,
                data={"query": query},
                headers={"Accept": "application/sparql-results+json"},
                timeout=timeout,
            )
            if resp.status_code != 200:
                raise RuntimeError(f"Unexpected HTTP {resp.status_code} from {QLEVER_ENDPOINT}")
            payload = resp.json()
            if not isinstance(payload, dict) or "error" in payload or "exception" in payload:
                detail = (payload.get("exception") or payload.get("error")) if isinstance(payload, dict) else "non-dict JSON"
                raise RuntimeError(f"Error payload from {QLEVER_ENDPOINT}: {detail}")
            bindings = (payload.get("results") or {}).get("bindings")
            if not isinstance(bindings, list) or not bindings:
                raise RuntimeError(f"QLever returned no bindings from {QLEVER_ENDPOINT}")
            return bindings
        except (requests.RequestException, ValueError, RuntimeError) as exc:
            last_err = exc
            if attempt < retries - 1:
                time.sleep(backoff_base**attempt)

    assert last_err is not None
    raise last_err


def _bindings_to_features(
    bindings: list[dict[str, Any]],
    prop_keys: tuple[str, ...],
    min_features: int,
    label: str,
) -> list[dict[str, Any]]:
    """Parse QLever WKT bindings into 2D GeoJSON features and enforce a minimum feature count."""
    features: list[dict[str, Any]] = []
    for row in bindings:
        geom_wkt = (row.get("geom") or {}).get("value")
        if not geom_wkt:
            continue
        try:
            geom = shapely.force_2d(shapely.from_wkt(geom_wkt))
        except Exception:
            continue
        if geom.is_empty:
            continue

        props: dict[str, str] = {}
        osm_id = ((row.get("item") or {}).get("value") or "").strip()
        if osm_id:
            props["osm_id"] = osm_id
        for key in prop_keys:
            raw_val = (row.get(key) or {}).get("value")
            if raw_val is None:
                continue
            val = str(raw_val).strip()
            if val:
                props[key] = val

        features.append(
            {
                "type": "Feature",
                "geometry": mapping(geom),
                "properties": props,
            }
        )

    if len(features) < min_features:
        raise RuntimeError(f"{label}: expected at least {min_features} valid features from QLever, got {len(features)}")
    return features


def fetch_osm_batch(key: str, info: dict[str, Any], cycle_date: str) -> None:
    """Download one QLever OSM Planet aeroway batch if not cached for cycle_date."""
    output = str(info["output"])
    label = str(info["label"])
    if _is_cached(output, cycle_date):
        print(f"{label} for cycle {cycle_date} already exists. Skipping download.")
        return

    print(f"Downloading {label} (QLever OSM Planet)...")
    bindings = _query_qlever(str(info["query"]))
    features = _bindings_to_features(
        bindings,
        prop_keys=tuple(info["properties"]),
        min_features=int(info["min_features"]),
        label=label,
    )

    os.makedirs(os.path.dirname(output) or ".", exist_ok=True)
    tmp_path = f"{output}.tmp"
    with open(tmp_path, "w") as f:
        json.dump({"type": "FeatureCollection", "features": features}, f)
    os.replace(tmp_path, output)
    with open(f"{output}.cycle", "w") as f:
        f.write(cycle_date)

    size_mb = os.path.getsize(output) / (1024 * 1024)
    print(f"  Saved {len(features)} features to {output} ({size_mb:.1f} MB)")


def fetch_all_osm(cycle_date: str) -> None:
    """Fetch all 3 US OSM aeroway batches concurrently."""
    with concurrent.futures.ThreadPoolExecutor(max_workers=3) as executor:
        futures = [executor.submit(fetch_osm_batch, key, info, cycle_date) for key, info in OSM_BATCHES.items()]
        concurrent.futures.wait(futures)
        for future in futures:
            future.result()


def main() -> None:
    cycle_date = get_cycle_dates()[0].strftime("%Y-%m-%d")
    fetch_all_osm(cycle_date)


if __name__ == "__main__":
    main()
