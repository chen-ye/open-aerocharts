"""
Shared utility functions for geospatial calculations and file I/O.

Includes Haversine distance, altitude parsing, coordinate unwrapping (anti-meridian handling),
and FlatGeobuf saving.
"""

import datetime
import math

import geopandas as gpd

from src.diagrams import make_geojsonl_feature, write_geojsonl


def haversine(lon1, lat1, lon2, lat2):
    R = 3440.065  # Earth radius in NM
    dLat = math.radians(lat2 - lat1)
    dLon = math.radians(lon2 - lon1)
    a = math.sin(dLat / 2) * math.sin(dLat / 2) + math.cos(math.radians(lat1)) * math.cos(math.radians(lat2)) * math.sin(
        dLon / 2
    ) * math.sin(dLon / 2)
    c = 2 * math.atan2(math.sqrt(a), math.sqrt(1 - a))
    return R * c


def parse_altitude(alt_str):
    if not alt_str:
        return 0.0
    alt_str = str(alt_str).strip().upper()
    if alt_str in ("GND", "SFC"):
        return 0.0
    if alt_str == "UNL":
        return 65000.0
    if alt_str.startswith("FL"):
        try:
            return float(alt_str[2:]) * 100
        except ValueError:
            return 0.0
    if alt_str.endswith(" AGL") or alt_str.endswith(" MSL"):
        alt_str = alt_str[:-4].strip()
    try:
        return float(alt_str)
    except ValueError:
        return 0.0


def unwrap_coordinates(coords):
    if not coords:
        return coords
    unwrapped = [coords[0]]
    for i in range(1, len(coords)):
        prev_lon = unwrapped[-1][0]
        curr_lon, lat, elev = coords[i]

        while curr_lon - prev_lon > 180:
            curr_lon -= 360
        while curr_lon - prev_lon < -180:
            curr_lon += 360

        unwrapped.append((curr_lon, lat, elev))
    return unwrapped


def save_fgb(features, output_path):
    if isinstance(features, gpd.GeoDataFrame):
        if features.empty:
            print(f"  No features for {output_path}, skipping.")
            return
        gdf = features
        if gdf.crs is None:
            gdf.set_crs("EPSG:4326", inplace=True)
    else:
        if not features:
            print(f"  No features for {output_path}, skipping.")
            return
        gdf = gpd.GeoDataFrame.from_features(features, crs="EPSG:4326")

    if "rank" in gdf.columns:
        gdf.sort_values(by="rank", ascending=True, inplace=True)
    gdf.geometry = gdf.geometry.force_2d()
    # Disable spatial index to ensure linear reading order by tippecanoe
    gdf.to_file(
        output_path,
        driver="FlatGeobuf",
        engine="pyogrio",
        layer_options={"SPATIAL_INDEX": "NO"},
    )


def fgb_to_geojsonl(fgb_path: str, geojsonl_path: str, decimals: int = 6) -> int:
    """Convert a FlatGeobuf file to RFC 8142 .geojsonl with native JSON types and rank sorting."""
    gdf = gpd.read_file(fgb_path)
    if gdf.empty:
        return write_geojsonl([], geojsonl_path)
    if "rank" in gdf.columns:
        gdf = gdf.sort_values(by="rank", ascending=True, kind="mergesort")
    cols = [c for c in gdf.columns if c != "geometry"]
    # Extract column lists once to avoid per-row Series overhead on large layers (e.g. obstacles).
    col_arrays = [gdf[c].tolist() for c in cols]
    geoms = gdf.geometry.tolist()

    def _iter_features():
        for geom, *vals in zip(geoms, *col_arrays):
            if geom is None or geom.is_empty:
                continue
            yield make_geojsonl_feature(geom, dict(zip(cols, vals)), minzoom=None, decimals=decimals)

    return write_geojsonl(_iter_features(), geojsonl_path)


def get_cycle_dates() -> list[datetime.date]:
    """Return a list of datetime.date for the current and recent past 28-day cycles.
    Known cycle anchor: 2024-03-21.
    Does not return future subscriptions.
    """
    anchor = datetime.date(2024, 3, 21)
    today = datetime.date.today()

    delta = today - anchor
    cycles_passed = delta.days // 28

    # Return the current active cycle and the one before it as fallback
    # offset=0 is current, offset=-1 is previous
    return [anchor + datetime.timedelta(days=(cycles_passed + offset) * 28) for offset in (0, -1)]
