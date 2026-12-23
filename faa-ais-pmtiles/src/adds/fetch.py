"""Fetch FAA aeronautical data from NFDC shapefiles and ADDS ArcGIS Hub."""

import json
import os
import time
import zipfile
from typing import Any

import requests

from src.common.utils import get_cycle_dates

NFDC_BASE = "https://nfdc.faa.gov/webContent/28DaySub/"
SHAPEFILE_FILENAME = "class_airspace_shape_files.zip"
SHAPEFILE_EXTRACT_DIR = "shapefiles"

ADDS_SERVICES_BASE = "https://services6.arcgis.com/ssFJjBXIUyZDrSYZ/ArcGIS/rest/services"

ADDS_DATASETS: dict[str, dict[str, Any]] = {
    "sua": {
        "query_url": f"{ADDS_SERVICES_BASE}/Special_Use_Airspace/FeatureServer/0/query",
        "where": "1=1",
        "outFields": "*",
        "oid_field": "OBJECTID",
        "output": "data/sua_raw.geojson",
        "label": "Special Use Airspace",
    },
    "boundary": {
        "query_url": f"{ADDS_SERVICES_BASE}/Boundary_Airspace/FeatureServer/0/query",
        "where": "1=1",
        "outFields": "*",
        "oid_field": "OBJECTID",
        "output": "data/boundary_airspace_raw.geojson",
        "label": "Boundary Airspace (ARTCC/FIR)",
    },
    "holding": {
        "query_url": f"{ADDS_SERVICES_BASE}/HoldingPattern/FeatureServer/0/query",
        "where": "1=1",
        "outFields": "*",
        "oid_field": "OBJECTID",
        "output": "data/holding_patterns_raw.geojson",
        "label": "Holding Patterns",
    },
    "dof": {
        "query_url": f"{ADDS_SERVICES_BASE}/Digital_Obstacle_File/FeatureServer/0/query",
        "where": "1=1",
        "outFields": "*",
        "oid_field": "OBJECTID",
        "page_size": 2000,
        "output": "data/dof_raw.geojson",
        "label": "Digital Obstacle File (DOF)",
    },
    "runways": {
        "query_url": f"{ADDS_SERVICES_BASE}/AM_Runway/FeatureServer/0/query",
        "where": "1=1",
        "outFields": "OBJECTID,FAA_ID,ICAO_ID,RWY_ID,DESIGNATOR,SURFACE,RWY_OPER",
        "oid_field": "OBJECTID",
        "geometry_precision": 7,
        "output": "data/am_runways_raw.geojson",
        "label": "Airport Diagram Runways",
    },
    "taxiways": {
        "query_url": f"{ADDS_SERVICES_BASE}/AM_Taxiway/FeatureServer/0/query",
        "where": "1=1",
        "outFields": "OBJECTID,FAA_ID,ICAO_ID,DESIGNATOR,SURFACE,TWY_OPER",
        "oid_field": "OBJECTID",
        "geometry_precision": 7,
        "output": "data/am_taxiways_raw.geojson",
        "label": "Airport Diagram Taxiways",
    },
    "am_aprons": {
        "query_url": f"{ADDS_SERVICES_BASE}/AM_Apron/FeatureServer/0/query",
        "where": "1=1",
        "outFields": "OBJECTID,FAA_ID,ICAO_ID,DESIGNATOR,SURFACE,APRON_OPER",
        "oid_field": "OBJECTID",
        "geometry_precision": 7,
        "output": "data/am_aprons_raw.geojson",
        "label": "Airport Diagram Aprons",
    },
    "am_stopways": {
        "query_url": f"{ADDS_SERVICES_BASE}/AM_Stopway/FeatureServer/0/query",
        "where": "1=1",
        "outFields": "OBJECTID,FAA_ID,ICAO_ID,STP_TYPE,SURFACE,RWY_END",
        "oid_field": "OBJECTID",
        "geometry_precision": 7,
        "output": "data/am_stopways_raw.geojson",
        "label": "Airport Diagram Stopways",
    },
    "am_hotspots": {
        "query_url": f"{ADDS_SERVICES_BASE}/AM_Hotspot/FeatureServer/0/query",
        "where": "1=1",
        "outFields": "OBJECTID,FAA_ID,ICAO_ID,HOT_ID,CS_TEXT",
        "oid_field": "OBJECTID",
        "geometry_precision": 7,
        "output": "data/am_hotspots_raw.geojson",
        "label": "Airport Diagram Hotspots",
    },
    "am_windsocks": {
        "query_url": f"{ADDS_SERVICES_BASE}/AM_Wind_Indicator/FeatureServer/0/query",
        "where": "1=1",
        "outFields": "OBJECTID,FAA_ID,ICAO_ID,WIND_TYPE,LIGHTING",
        "oid_field": "OBJECTID",
        "geometry_precision": 7,
        "output": "data/am_windsocks_raw.geojson",
        "label": "Airport Diagram Wind Indicators",
    },
    "am_beacons": {
        "query_url": f"{ADDS_SERVICES_BASE}/AM_Beacon/FeatureServer/0/query",
        "where": "1=1",
        "outFields": "OBJECTID,FAA_ID,ICAO_ID,BCN_TYPE,DESIGNATOR",
        "oid_field": "OBJECTID",
        "geometry_precision": 7,
        "output": "data/am_beacons_raw.geojson",
        "label": "Airport Diagram Beacons",
    },
    "am_buildings": {
        "query_url": f"{ADDS_SERVICES_BASE}/AM_Building/FeatureServer/0/query",
        "where": "1=1",
        "outFields": "OBJECTID,FAA_ID,ICAO_ID,DESIGNATOR",
        "oid_field": "OBJECTID",
        "geometry_precision": 7,
        "output": "data/am_buildings_raw.geojson",
        "label": "Airport Diagram Buildings",
    },
    "mode_c": {
        "url": (
            f"{ADDS_SERVICES_BASE}/Class_Airspace/FeatureServer/0/query?where=LOCAL_TYPE%3D%27MODE+C%27&outFields=*&outSR=4326&f=geojson"
        ),
        "output": "data/mode_c_raw.geojson",
        "label": "Mode C Veils",
    },
    "mtr": {
        "query_url": f"{ADDS_SERVICES_BASE}/MTRSegment/FeatureServer/0/query",
        "where": "1=1",
        "outFields": "*",
        "oid_field": "OBJECTID",
        "output": "data/mtr_raw.geojson",
        "label": "Military Training Routes (MTR)",
    },
}


def find_latest_cycle() -> tuple[str, str]:
    """Find the latest cycle date and url using deterministic dates."""
    print("Finding latest FAA 28-day ADDS shapefile bundle...")
    dates = get_cycle_dates()

    for cycle_date in dates:
        folder_str = cycle_date.strftime("%Y-%m-%d")
        url = f"{NFDC_BASE}{folder_str}/{SHAPEFILE_FILENAME}"
        try:
            print(f"Checking {url}...")
            resp = requests.get(url, stream=True, timeout=10)
            if resp.status_code == 200:
                resp.close()
                return folder_str, url
            resp.close()
        except requests.RequestException:
            continue

    print("Could not find current cycle shapefile; using fallback logic.")
    return "2026-03-19", f"{NFDC_BASE}2026-03-19/{SHAPEFILE_FILENAME}"


def fetch_class_airspace_shapefiles(cycle_date: str, url: str) -> None:
    """Download and extract FAA Class Airspace shapefiles."""
    cycle_file = os.path.join(SHAPEFILE_EXTRACT_DIR, ".cycle")
    if os.path.exists(cycle_file):
        with open(cycle_file) as f:
            if f.read().strip() == cycle_date:
                print(f"Shapefiles for cycle {cycle_date} already exist. Skipping download.")
                return

    print(f"Downloading Class Airspace shapefiles from {url}...")

    zip_path = SHAPEFILE_FILENAME
    with requests.get(url, stream=True, timeout=120) as r:
        r.raise_for_status()
        with open(zip_path, "wb") as f:
            for chunk in r.iter_content(chunk_size=8192):
                f.write(chunk)

    print(f"Extracting {zip_path} to {SHAPEFILE_EXTRACT_DIR}/...")
    os.makedirs(SHAPEFILE_EXTRACT_DIR, exist_ok=True)
    with zipfile.ZipFile(zip_path, "r") as zf:
        zf.extractall(SHAPEFILE_EXTRACT_DIR)

    os.remove(zip_path)

    with open(cycle_file, "w") as f:
        f.write(cycle_date)

    print("  Done.")


def _fetch_arcgis_geojson_paged(
    base_query_url: str,
    where: str = "1=1",
    out_fields: str = "*",
    oid_field: str = "OBJECTID",
    page_size: int = 2000,
    timeout: int = 120,
    retries: int = 4,
    extra_params: dict[str, str | int] | None = None,
) -> dict:
    """Fetch all GeoJSON features from an ArcGIS FeatureServer via keyset pagination."""
    all_features: list[dict] = []
    last_oid: int | None = None

    while True:
        page_where = where if last_oid is None else f"({where}) AND {oid_field} > {last_oid}"
        params: dict[str, str | int] = {
            "where": page_where,
            "outFields": out_fields,
            "orderByFields": f"{oid_field} ASC",
            "resultRecordCount": page_size,
            "outSR": 4326,
            "f": "geojson",
        }
        if extra_params:
            params.update(extra_params)

        payload: dict | None = None
        last_err: Exception | None = None
        for attempt in range(retries):
            is_rate_limit = False
            try:
                resp = requests.get(base_query_url, params=params, timeout=timeout)
                if resp.status_code == 429:
                    is_rate_limit = True
                    raise RuntimeError(f"HTTP 429 rate limit from {base_query_url}")
                if resp.status_code != 200:
                    raise RuntimeError(f"Unexpected HTTP {resp.status_code} from {base_query_url}")
                data = resp.json()
                if isinstance(data, dict) and isinstance(data.get("error"), dict) and data["error"].get("code") == 429:
                    is_rate_limit = True
                    raise RuntimeError(f"ArcGIS error 429 rate limit from {base_query_url}: {data['error']}")
                if not isinstance(data, dict) or "error" in data or not isinstance(data.get("features"), list):
                    err_detail = data.get("error") if isinstance(data, dict) else "non-dict JSON"
                    raise RuntimeError(f"Invalid ArcGIS GeoJSON payload from {base_query_url}: {err_detail}")
                payload = data
                break
            except (requests.RequestException, ValueError, RuntimeError) as exc:
                last_err = exc
                if attempt < retries - 1:
                    time.sleep(65.0 if is_rate_limit else 2**attempt)

        if payload is None:
            assert last_err is not None
            raise last_err

        features = payload["features"]
        if not features:
            break

        all_features.extend(features)

        page_oids: list[int] = []
        for ft in features:
            raw_oid = (ft.get("properties") or {}).get(oid_field)
            if raw_oid is None:
                raw_oid = ft.get("id")
            if raw_oid is not None and not isinstance(raw_oid, bool):
                try:
                    page_oids.append(int(raw_oid))
                except TypeError, ValueError:
                    continue

        if not page_oids:
            break

        max_oid = max(page_oids)
        if last_oid is not None and max_oid <= last_oid:
            break
        last_oid = max_oid

        props = payload.get("properties") or {}
        if not props.get("exceededTransferLimit"):
            break

    return {"type": "FeatureCollection", "features": all_features}


def fetch_adds_dataset(key: str, info: dict[str, Any], cycle_date: str) -> None:
    """Download a GeoJSON dataset from an FAA ADDS ArcGIS FeatureServer."""
    output = str(info["output"])
    label = str(info["label"])
    cycle_file = f"{output}.cycle"

    if os.path.exists(output) and os.path.exists(cycle_file):
        with open(cycle_file) as f:
            if f.read().strip() == cycle_date:
                print(f"{label} for cycle {cycle_date} already exists. Skipping download.")
                return

    print(f"Downloading {label}...")
    os.makedirs(os.path.dirname(output) or ".", exist_ok=True)

    # DOF is large (~350MB) — use longer timeout
    timeout = 300 if key == "dof" else 120

    if "query_url" in info:
        extra_params: dict[str, str | int] | None = None
        if "geometry_precision" in info:
            extra_params = {"geometryPrecision": int(info["geometry_precision"])}
        data = _fetch_arcgis_geojson_paged(
            str(info["query_url"]),
            where=str(info.get("where", "1=1")),
            out_fields=str(info.get("outFields", "*")),
            oid_field=str(info.get("oid_field", "OBJECTID")),
            page_size=int(info.get("page_size", 2000)),
            timeout=timeout,
            retries=4,
            extra_params=extra_params,
        )
        if "features" not in data or not isinstance(data["features"], list):
            raise RuntimeError(f"Invalid GeoJSON response for {label}: missing 'features'")
        tmp_path = f"{output}.tmp"
        with open(tmp_path, "w") as f:
            json.dump(data, f)
        os.replace(tmp_path, output)
    else:
        url = str(info["url"])
        tmp_path = f"{output}.tmp"
        with requests.get(url, stream=True, timeout=timeout) as r:
            r.raise_for_status()
            if r.status_code != 200:
                raise RuntimeError(f"Unexpected HTTP {r.status_code} downloading {label}")
            with open(tmp_path, "wb") as f:
                for chunk in r.iter_content(chunk_size=8192):
                    f.write(chunk)
        os.replace(tmp_path, output)

    size_mb = os.path.getsize(output) / (1024 * 1024)
    with open(cycle_file, "w") as f:
        f.write(cycle_date)
    print(f"  Saved to {output} ({size_mb:.1f} MB)")


def fetch_all_adds(cycle_date: str) -> None:
    import concurrent.futures

    with concurrent.futures.ThreadPoolExecutor(max_workers=4) as executor:
        futures = []
        for key, info in ADDS_DATASETS.items():
            futures.append(executor.submit(fetch_adds_dataset, key, info, cycle_date))
        concurrent.futures.wait(futures)
        for f in futures:
            f.result()


def main() -> None:
    cycle_date, url = find_latest_cycle()
    fetch_class_airspace_shapefiles(cycle_date, url)
    fetch_all_adds(cycle_date)
    print("All datasets fetched.")


if __name__ == "__main__":
    main()
