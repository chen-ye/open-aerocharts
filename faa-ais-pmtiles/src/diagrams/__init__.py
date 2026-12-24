"""Airport surface diagram synthesis utilities and canonical geometric helpers."""

import json
import math
import os
from collections.abc import Iterable
from typing import Any

import numpy as np
import shapely
from shapely.geometry.base import BaseGeometry

WGS84_A = 6378137.0
WGS84_E2 = 0.0066943799901413165
DEG_TO_RAD = math.pi / 180.0
RAD_TO_DEG = 180.0 / math.pi


def normalize_angle(deg: float, decimals: int = 2) -> float:
    """Wrap a cyclic true/magnetic angle into canonical [0.0, 360.0) without 360.0 or -0.0."""
    wrapped = round(float(deg) % 360.0, decimals) % 360.0
    return 0.0 if wrapped == 0.0 else wrapped


def clean_properties(raw: dict[str, Any]) -> dict[str, Any]:
    """Omit None, empty strings, and non-finite floats while preserving native bool/int/float types."""
    out: dict[str, Any] = {}
    for key, val in raw.items():
        if val is None:
            continue
        if isinstance(val, (bool, np.bool_)):
            out[key] = bool(val)
        elif isinstance(val, (int, np.integer)):
            out[key] = int(val)
        elif isinstance(val, (float, np.floating)):
            fval = float(val)
            if math.isfinite(fval):
                out[key] = 0.0 if fval == 0.0 else fval
        elif isinstance(val, str):
            stripped = val.strip()
            if stripped:
                out[key] = stripped
        else:
            out[key] = val
    return out


def _local_radii(lat0_deg: float) -> tuple[float, float]:
    phi0 = lat0_deg * DEG_TO_RAD
    sin_p = math.sin(phi0)
    denom = 1.0 - WGS84_E2 * sin_p * sin_p
    sqrt_denom = math.sqrt(denom)
    n_rad = WGS84_A / sqrt_denom
    m_rad = WGS84_A * (1.0 - WGS84_E2) / (denom * sqrt_denom)
    return n_rad, m_rad


def project_to_aeqd(geom: BaseGeometry, lon0: float, lat0: float) -> BaseGeometry:
    """Project a WGS84 geometry into local ellipsoidal AEQD meters (x East, y North) around (lon0, lat0)."""
    if geom.is_empty:
        return geom
    n_rad, m_rad = _local_radii(lat0)

    def _fwd(coords: np.ndarray) -> np.ndarray:
        dlon = ((coords[:, 0] - lon0 + 180.0) % 360.0 - 180.0) * DEG_TO_RAD
        dlat = (coords[:, 1] - lat0) * DEG_TO_RAD
        phi = coords[:, 1] * DEG_TO_RAD
        cos_phi = np.cos(phi)
        x = dlon * n_rad * cos_phi
        y = dlat * m_rad + 0.5 * n_rad * np.sin(phi) * cos_phi * (dlon * dlon)
        return np.column_stack((x, y))

    return shapely.transform(geom, _fwd)


def project_array_to_aeqd(geoms: np.ndarray, lon0: float, lat0: float) -> np.ndarray:
    """Vectorized projection of an array of WGS84 Shapely geometries into local AEQD meters."""
    if len(geoms) == 0:
        return geoms
    n_rad, m_rad = _local_radii(lat0)

    def _fwd(coords: np.ndarray) -> np.ndarray:
        dlon = ((coords[:, 0] - lon0 + 180.0) % 360.0 - 180.0) * DEG_TO_RAD
        dlat = (coords[:, 1] - lat0) * DEG_TO_RAD
        phi = coords[:, 1] * DEG_TO_RAD
        cos_phi = np.cos(phi)
        x = dlon * n_rad * cos_phi
        y = dlat * m_rad + 0.5 * n_rad * np.sin(phi) * cos_phi * (dlon * dlon)
        return np.column_stack((x, y))

    return shapely.transform(geoms, _fwd)


def project_from_aeqd(geom: BaseGeometry, lon0: float, lat0: float) -> BaseGeometry:
    """Inverse-project local ellipsoidal AEQD meters (x East, y North) back to WGS84 (lon, lat)."""
    if geom.is_empty:
        return geom
    n_rad, m_rad = _local_radii(lat0)

    def _inv(xy: np.ndarray) -> np.ndarray:
        lat1 = lat0 + (xy[:, 1] / m_rad) * RAD_TO_DEG
        phi1 = lat1 * DEG_TO_RAD
        cos_phi1 = np.maximum(np.cos(phi1), 1e-9)
        dlon = xy[:, 0] / (n_rad * cos_phi1)
        lat = lat0 + ((xy[:, 1] - 0.5 * n_rad * np.sin(phi1) * cos_phi1 * (dlon * dlon)) / m_rad) * RAD_TO_DEG
        phi2 = lat * DEG_TO_RAD
        cos_phi2 = np.maximum(np.cos(phi2), 1e-9)
        lon = lon0 + (xy[:, 0] / (n_rad * cos_phi2)) * RAD_TO_DEG
        return np.column_stack((lon, lat))

    return shapely.transform(geom, _inv)


def _round_coords_recursive(coords: Any, decimals: int) -> Any:
    if isinstance(coords, (list, tuple)):
        if coords and isinstance(coords[0], (int, float)):
            return [round(float(coords[0]), decimals), round(float(coords[1]), decimals)]
        return [_round_coords_recursive(c, decimals) for c in coords]
    return coords


def geometry_to_rounded_geojson(geom: BaseGeometry, decimals: int = 6) -> dict[str, Any] | None:
    """Serialize a 2D Shapely geometry to a rounded GeoJSON geometry dict."""
    if geom is None or geom.is_empty:
        return None
    geom_2d = shapely.force_2d(geom)
    raw = shapely.geometry.mapping(geom_2d)
    return {
        "type": raw["type"],
        "coordinates": _round_coords_recursive(raw["coordinates"], decimals),
    }


def make_geojsonl_feature(
    geom: BaseGeometry | dict[str, Any],
    properties: dict[str, Any],
    minzoom: int | None = None,
    decimals: int = 6,
) -> dict[str, Any] | None:
    """Build a strict-typed GeoJSON feature with optional tippecanoe.minzoom and rounded coordinates."""
    if isinstance(geom, BaseGeometry):
        geom_dict = geometry_to_rounded_geojson(geom, decimals=decimals)
    else:
        geom_dict = {
            "type": geom["type"],
            "coordinates": _round_coords_recursive(geom["coordinates"], decimals),
        }
    if geom_dict is None:
        return None
    feature: dict[str, Any] = {
        "type": "Feature",
        "geometry": geom_dict,
        "properties": clean_properties(properties),
    }
    if minzoom is not None:
        feature["tippecanoe"] = {"minzoom": int(minzoom)}
    return feature


def write_geojsonl(features: Iterable[dict[str, Any] | None], output_path: str) -> int:
    """Write RFC 8142 newline-delimited GeoJSON (.geojsonl) for Tippecanoe -P."""
    os.makedirs(os.path.dirname(output_path) or ".", exist_ok=True)
    count = 0
    with open(output_path, "w", encoding="utf-8") as f:
        for ft in features:
            if ft is None:
                continue
            f.write(json.dumps(ft, separators=(",", ":")))
            f.write("\n")
            count += 1
    return count
