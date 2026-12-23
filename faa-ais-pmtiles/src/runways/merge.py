"""
Merges, deduplicates, and enriches runway polygons and runway threshold labels from
FAA Airport Mapping (AM_Runway), CIFP, and NASR (APT_RWY.csv + APT_RWY_END.csv).

Emits both FlatGeobuf (`data/runways.fgb`, `data/runway_labels.fgb`) and strict-typed,
zoom-gated RFC 8142 GeoJSONL (`data/diagrams/runways.geojsonl`, `data/diagrams/runway_labels.geojsonl`).
"""

import json
import math
import os
import re
from collections import defaultdict
from typing import Any

import geopandas as gpd
import pandas as pd
import shapely
from pyproj import Geod
from shapely.geometry import LineString, MultiPolygon, Point, Polygon
from shapely.geometry.base import BaseGeometry

from src.cifp.convert import compute_airport_rank
from src.common.utils import save_fgb
from src.diagrams import (
    clean_properties,
    make_geojsonl_feature,
    normalize_angle,
    project_from_aeqd,
    project_to_aeqd,
    write_geojsonl,
)
from src.nasr.facilities import _is_hard_surface, _surface_tokens
from src.runways.geometry import get_opposite_runway_id

_WGS84_GEOD = Geod(ellps="WGS84")
MARKING_PRIORITY: dict[str, int] = {
    "PIR": 6,
    "NPI": 5,
    "BSC": 4,
    "STOL": 3,
    "BUOY": 2,
    "NONE": 1,
}
_SINGLE_DIGIT_RWY_RE = re.compile(r"^(\d)([LRCW]?)$")
_LEADING_RWY_NUM_RE = re.compile(r"^(\d{1,2})[LRCW]?$")
_CARDINAL_OPPOSITES: dict[str, str] = {
    "N": "S",
    "S": "N",
    "E": "W",
    "W": "E",
    "NE": "SW",
    "SW": "NE",
    "NW": "SE",
    "SE": "NW",
}
_CARDINAL_BEARINGS: dict[str, float] = {
    "N": 0.0,
    "NE": 45.0,
    "E": 90.0,
    "SE": 135.0,
    "S": 180.0,
    "SW": 225.0,
    "W": 270.0,
    "NW": 315.0,
}


def normalize_runway_end(end_str: str | None) -> str:
    """Normalize a single runway end designator (e.g. 'RW8L' -> '08L', '28R' -> '28R')."""
    if not end_str:
        return ""
    clean = str(end_str).strip().upper()
    if clean.startswith("RW"):
        clean = clean[2:].strip()
    m = _SINGLE_DIGIT_RWY_RE.match(clean)
    if m:
        return f"0{m.group(1)}{m.group(2)}"
    return clean


def normalize_runway_id(rid: str | None) -> tuple[str, ...]:
    """
    Normalize a runway ID to a sorted tuple of zero-padded end designators.
    Examples:
      "RW19R" -> ("19R",)
      "01L/19R" -> ("01L", "19R")
      "19R-1L" -> ("01L", "19R")
    """
    if not rid:
        return ()
    clean_id = str(rid).strip().upper().replace("RW", "").strip()
    parts = re.split(r"[/-]", clean_id)
    ends = [normalize_runway_end(p) for p in parts if p.strip()]
    return tuple(sorted(e for e in ends if e))


def _finite_float(val: Any) -> float | None:
    if val is None or isinstance(val, bool):
        return None
    try:
        num = float(val)
    except TypeError, ValueError:
        return None
    return num if math.isfinite(num) else None


def _positive_number(val: Any) -> int | float | None:
    num = _finite_float(val)
    if num is None or num <= 0:
        return None
    rounded = round(num, 1)
    return int(rounded) if rounded.is_integer() else rounded


def _infer_marking_from_ils_types(end_ils_types: list[tuple[bool, str | None]]) -> str | None:
    """Infer FAA runway marking category ('PIR' or 'NPI') from approach types on a paved runway."""
    inferred: str | None = None
    for has_ils, ils_type in end_ils_types:
        if not has_ils and not ils_type:
            continue
        tok = (ils_type or "").strip().upper()
        if any(p in tok for p in ("ILS", "CAT", "GS")):
            return "PIR"
        if any(n in tok for n in ("LOC", "LDA", "SDF")) or has_ils:
            inferred = "NPI"
    return inferred


def _derive_legacy_surface_type(surface_code: str | None, fallback_surface: str = "S") -> str:
    tokens = _surface_tokens(surface_code)
    if tokens:
        if "WATER" in tokens:
            return "W"
        if _is_hard_surface(tokens):
            return "H"
        return "S"
    fb = (fallback_surface or "S").strip().upper()
    return fb if fb in {"H", "S", "W"} else "S"


def _synthesize_runway_polygon(
    lon1: float,
    lat1: float,
    lon2: float,
    lat2: float,
    width_ft: float,
) -> Polygon | None:
    """Build a crisp 2D WGS84 runway rectangle between two threshold coordinates using local AEQD meters."""
    lon0 = 0.5 * (lon1 + lon2)
    lat0 = 0.5 * (lat1 + lat2)
    line_wgs = LineString([(lon1, lat1), (lon2, lat2)])
    line_aeqd = project_to_aeqd(line_wgs, lon0, lat0)
    if line_aeqd.length < 5.0:
        return None
    half_width_m = max(width_ft * 0.3048, 3.0) * 0.5
    poly_aeqd = line_aeqd.buffer(half_width_m, cap_style="flat", join_style="mitre")
    if poly_aeqd.is_empty or not isinstance(poly_aeqd, Polygon):
        return None
    poly_wgs = project_from_aeqd(poly_aeqd, lon0, lat0)
    return poly_wgs if isinstance(poly_wgs, Polygon) and not poly_wgs.is_empty else None


def _angular_diff(a: float, b: float) -> float:
    """Return shortest cyclic angular distance in [0.0, 180.0] between two degrees."""
    diff = (a - b) % 360.0
    return 360.0 - diff if diff > 180.0 else diff


def _nominal_end_true_bearing(end_label: str, mag_var_deg: float | None) -> float | None:
    """Infer nominal expected true azimuth [0.0, 360.0) from a runway end label (e.g. '10L' -> ~100+var)."""
    m = _LEADING_RWY_NUM_RE.match(end_label)
    if m:
        num = int(m.group(1))
        if 1 <= num <= 36:
            mag_deg = float((num * 10) % 360)
            return normalize_angle(mag_deg + (mag_var_deg or 0.0), 2)
    if end_label in _CARDINAL_BEARINGS:
        return _CARDINAL_BEARINGS[end_label]
    return None


def _extract_polygon_axis_ends(
    geom_wgs: BaseGeometry,
    hint_bearing_deg: float | None = None,
) -> tuple[tuple[float, float], tuple[float, float]] | None:
    """Extract WGS84 physical centerline endpoints from a runway polygon's axial extremes."""
    if geom_wgs is None or geom_wgs.is_empty:
        return None
    c = geom_wgs.centroid
    lon0, lat0 = float(c.x), float(c.y)
    poly_aeqd = project_to_aeqd(geom_wgs, lon0, lat0)
    mrr = poly_aeqd.minimum_rotated_rectangle
    if not isinstance(mrr, Polygon) or mrr.is_empty or len(mrr.exterior.coords) < 5:
        return None
    coords = list(mrr.exterior.coords)
    p0, p1, p2, p3 = Point(coords[0]), Point(coords[1]), Point(coords[2]), Point(coords[3])
    if p0.distance(p1) >= p1.distance(p2):
        ma = (0.5 * (p3.x + p0.x), 0.5 * (p3.y + p0.y))
        mb = (0.5 * (p1.x + p2.x), 0.5 * (p1.y + p2.y))
    else:
        ma = (0.5 * (p0.x + p1.x), 0.5 * (p0.y + p1.y))
        mb = (0.5 * (p2.x + p3.x), 0.5 * (p2.y + p3.y))
    cx, cy = 0.5 * (ma[0] + mb[0]), 0.5 * (ma[1] + mb[1])
    dx, dy = mb[0] - ma[0], mb[1] - ma[1]
    axis_len = math.hypot(dx, dy)
    if axis_len <= 0.5:
        return None
    ux, uy = dx / axis_len, dy / axis_len
    if hint_bearing_deg is not None:
        rad = math.radians(hint_bearing_deg)
        hx, hy = math.sin(rad), math.cos(rad)
        if abs(ux * hx + uy * hy) >= 0.85:
            ux, uy = hx, hy

    polys = [poly_aeqd] if isinstance(poly_aeqd, Polygon) else (list(poly_aeqd.geoms) if isinstance(poly_aeqd, MultiPolygon) else [])
    s_min = float("inf")
    s_max = float("-inf")
    for sub in polys:
        for vx, vy in sub.exterior.coords:
            s = (vx - cx) * ux + (vy - cy) * uy
            if s < s_min:
                s_min = s
            if s > s_max:
                s_max = s
    if not (math.isfinite(s_min) and math.isfinite(s_max)) or (s_max - s_min) <= 0.5:
        return None

    w_start = project_from_aeqd(Point(cx + s_min * ux, cy + s_min * uy), lon0, lat0)
    w_end = project_from_aeqd(Point(cx + s_max * ux, cy + s_max * uy), lon0, lat0)
    return (float(w_start.x), float(w_start.y)), (float(w_end.x), float(w_end.y))


def load_airport_and_nasr_context(
    airports_path: str = "data/airports.geojson",
    nasr_facilities_path: str = "data/nasr_facilities.json",
    nasr_runways_path: str = "data/nasr_runways.json",
) -> tuple[dict[str, str], dict[str, dict[str, Any]], dict[str, dict[str, Any]]]:
    """Load airport rank/metadata, ICAO/FAA LID alias map, and NASR runway/end lookups."""
    alias_to_canonical: dict[str, str] = {}
    airport_info: dict[str, dict[str, Any]] = {}
    nasr_runways: dict[str, dict[str, Any]] = {}

    if airports_path and os.path.exists(airports_path):
        with open(airports_path, encoding="utf-8") as f:
            fc = json.load(f)
        for ft in fc.get("features", []):
            props = ft.get("properties") or {}
            cid = str(props.get("id") or "").strip()
            if not cid:
                continue
            coords = (ft.get("geometry") or {}).get("coordinates") or []
            lon = _finite_float(coords[0]) if len(coords) >= 2 else None
            lat = _finite_float(coords[1]) if len(coords) >= 2 else None
            rank_raw = _finite_float(props.get("rank"))
            rank = int(rank_raw) if rank_raw is not None and 1 <= int(rank_raw) <= 5 else 5
            icao_id = str(props.get("icao_id") or "").strip()
            faa_id = str(props.get("faa_id") or "").strip()
            airport_info[cid] = {
                "id": cid,
                "icao_id": icao_id,
                "faa_id": faa_id,
                "lon": lon,
                "lat": lat,
                "rank": rank,
                "surface": str(props.get("surface") or "S").strip() or "S",
                "longest_runway": int(_finite_float(props.get("longest_runway")) or 0),
                "has_tower": bool(props.get("has_tower", False)),
                "tower_type": str(props.get("tower_type") or "").strip().upper(),
                "mag_var_deg": _finite_float(props.get("mag_var_deg")),
                "facility_type": str(props.get("facility_type") or "").strip(),
            }
            alias_to_canonical[cid] = cid
            if icao_id:
                alias_to_canonical.setdefault(icao_id, cid)
            if faa_id:
                alias_to_canonical.setdefault(faa_id, cid)

    if nasr_facilities_path and os.path.exists(nasr_facilities_path):
        with open(nasr_facilities_path, encoding="utf-8") as f:
            facs = json.load(f)
        for fac in facs:
            cid = str(fac.get("id") or "").strip()
            if not cid:
                continue
            icao_id = str(fac.get("icao_id") or "").strip()
            faa_id = str(fac.get("arpt_id") or "").strip()
            alias_to_canonical[cid] = cid
            if icao_id:
                alias_to_canonical.setdefault(icao_id, cid)
            if faa_id:
                alias_to_canonical.setdefault(faa_id, cid)

            existing = airport_info.get(cid)
            has_tower = bool(fac.get("has_tower", False))
            tower_type = str(fac.get("tower_type") or "").strip().upper()
            mag_var = _finite_float(fac.get("mag_var_deg"))
            longest_rwy = int(_finite_float(fac.get("longest_runway")) or 0)
            fac_type = str(fac.get("facility_type") or "civil_soft").strip()
            surface = str(fac.get("surface") or "S").strip() or "S"

            if existing is None:
                rank = compute_airport_rank(
                    ident=cid,
                    facility_type=fac_type,
                    facility_use=str(fac.get("facility_use") or "PU").strip().upper(),
                    longest_runway=longest_rwy,
                    has_tower=has_tower,
                    far_139=str(fac.get("far_139") or "").strip(),
                    is_ifr=False,
                    is_military=bool(fac.get("is_military", False)),
                )
                airport_info[cid] = {
                    "id": cid,
                    "icao_id": icao_id,
                    "faa_id": faa_id,
                    "lon": _finite_float(fac.get("lon")),
                    "lat": _finite_float(fac.get("lat")),
                    "rank": rank,
                    "surface": surface,
                    "longest_runway": longest_rwy,
                    "has_tower": has_tower,
                    "tower_type": tower_type,
                    "mag_var_deg": mag_var,
                    "facility_type": fac_type,
                }
            else:
                if icao_id and not existing.get("icao_id"):
                    existing["icao_id"] = icao_id
                if faa_id and not existing.get("faa_id"):
                    existing["faa_id"] = faa_id
                existing["has_tower"] = has_tower
                if tower_type:
                    existing["tower_type"] = tower_type
                if mag_var is not None:
                    existing["mag_var_deg"] = mag_var
                if longest_rwy > existing.get("longest_runway", 0):
                    existing["longest_runway"] = longest_rwy
                if fac_type and not existing.get("facility_type"):
                    existing["facility_type"] = fac_type

    if nasr_runways_path and os.path.exists(nasr_runways_path):
        with open(nasr_runways_path, encoding="utf-8") as f:
            raw_nr = json.load(f)
        for key, entry in raw_nr.items():
            cid = str(entry.get("airport_id") or key or "").strip()
            if not cid:
                continue
            resolved_cid = alias_to_canonical.get(cid, cid)
            alias_to_canonical.setdefault(resolved_cid, resolved_cid)
            icao_id = str(entry.get("icao_id") or "").strip()
            faa_id = str(entry.get("faa_id") or "").strip()
            if icao_id:
                alias_to_canonical.setdefault(icao_id, resolved_cid)
            if faa_id:
                alias_to_canonical.setdefault(faa_id, resolved_cid)
            nasr_runways[resolved_cid] = entry

    return alias_to_canonical, airport_info, nasr_runways


def resolve_canonical_airport_id(
    icao_id: Any,
    faa_id: Any,
    fallback_id: Any = None,
    alias_to_canonical: dict[str, str] | None = None,
) -> str:
    """Resolve (icao_id, faa_id, fallback_id) into a non-empty canonical airport_id (or '' if all blank)."""
    icao = "" if icao_id is None or pd.isna(icao_id) else str(icao_id).strip()
    faa = "" if faa_id is None or pd.isna(faa_id) else str(faa_id).strip()
    fb = "" if fallback_id is None or pd.isna(fallback_id) else str(fallback_id).strip()
    raw = icao or faa or fb
    if not raw:
        return ""
    if alias_to_canonical:
        return alias_to_canonical.get(raw, raw)
    return raw


def merge_runways(
    cifp_path: str = "data/cifp_runways.fgb",
    cifp_labels_path: str = "data/cifp_runway_labels.fgb",
    am_path: str = "data/am_runways.fgb",
    output_path: str = "data/runways.fgb",
    output_labels_path: str = "data/runway_labels.fgb",
    nasr_runways_path: str = "data/nasr_runways.json",
    airports_path: str = "data/airports.geojson",
    nasr_facilities_path: str = "data/nasr_facilities.json",
    diagrams_dir: str | None = "data/diagrams",
    localizers_path: str | None = None,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    print(f"Merging runways from {cifp_path} and {am_path}...", flush=True)

    cifp_exists = bool(cifp_path) and os.path.exists(cifp_path)
    am_exists = bool(am_path) and os.path.exists(am_path)
    labels_exists = bool(cifp_labels_path) and os.path.exists(cifp_labels_path)
    effective_loc_path = ("data/localizers.fgb" if cifp_path else "") if localizers_path is None else localizers_path
    loc_exists = bool(effective_loc_path) and os.path.exists(effective_loc_path)

    alias_to_canonical, airport_info, nasr_runways = load_airport_and_nasr_context(
        airports_path=airports_path,
        nasr_facilities_path=nasr_facilities_path,
        nasr_runways_path=nasr_runways_path,
    )

    if not cifp_exists and not am_exists and not nasr_runways:
        print("No runway data found. Skipping merge.")
        return [], []

    # Pre-load CIFP threshold coordinates and CIFP localizers for runway end & ILS matching
    cifp_label_rows: list[dict[str, Any]] = []
    cifp_label_by_id: dict[tuple[str, str], dict[str, Any]] = {}
    if labels_exists:
        labels_gdf = gpd.read_file(cifp_labels_path, engine="pyogrio")
        if not labels_gdf.empty:
            for _, row in labels_gdf.iterrows():
                geom = row.geometry
                if geom is None or geom.is_empty:
                    continue
                pt = geom if isinstance(geom, Point) else geom.centroid
                cid_lbl = resolve_canonical_airport_id(None, None, row.get("airport_id"), alias_to_canonical)
                label_norm = normalize_runway_end(row.get("label"))
                rwy_norm = normalize_runway_id(row.get("runway_id"))
                if not cid_lbl or not label_norm:
                    continue
                lbl_entry = {
                    "airport_id": cid_lbl,
                    "label": label_norm,
                    "rwy_norm": rwy_norm,
                    "lon": float(pt.x),
                    "lat": float(pt.y),
                    "cifp_mag_bearing": _finite_float(row.get("bearing")),
                }
                cifp_label_rows.append(lbl_entry)
                cifp_label_by_id.setdefault((cid_lbl, label_norm), lbl_entry)

    cifp_loc_ends: set[tuple[str, str]] = set()
    if loc_exists:
        loc_gdf = gpd.read_file(effective_loc_path, engine="pyogrio")
        if not loc_gdf.empty:
            apt_col = "airport" if "airport" in loc_gdf.columns else "airport_id"
            rwy_col = "runway" if "runway" in loc_gdf.columns else "runway_id"
            for _, row in loc_gdf.iterrows():
                cid_loc = resolve_canonical_airport_id(None, None, row.get(apt_col), alias_to_canonical)
                end_loc = normalize_runway_end(row.get(rwy_col))
                if cid_loc and end_loc:
                    cifp_loc_ends.add((cid_loc, end_loc))

    # Index NASR runways & ends per canonical airport ID
    nasr_rwy_by_key: dict[tuple[str, tuple[str, ...]], dict[str, Any]] = {}
    nasr_rwy_by_end: dict[tuple[str, str], dict[str, Any]] = {}
    nasr_ends_by_key: dict[tuple[str, tuple[str, ...]], list[dict[str, Any]]] = defaultdict(list)
    nasr_end_by_id: dict[tuple[str, str], dict[str, Any]] = {}

    for cid, entry in nasr_runways.items():
        for rwy_id_raw, rwy_dict in (entry.get("runways") or {}).items():
            norm = normalize_runway_id(rwy_id_raw)
            if not norm:
                continue
            nasr_rwy_by_key[(cid, norm)] = rwy_dict
            for end_tok in norm:
                nasr_rwy_by_end.setdefault((cid, end_tok), rwy_dict)
        for end_id_raw, end_dict in (entry.get("ends") or {}).items():
            end_norm = normalize_runway_end(end_id_raw)
            rwy_norm = normalize_runway_id(end_dict.get("rwy_id") or end_id_raw)
            if end_norm:
                nasr_end_by_id[(cid, end_norm)] = end_dict
            if rwy_norm:
                nasr_ends_by_key[(cid, rwy_norm)].append(end_dict)

    records: list[dict[str, Any]] = []
    am_lookup: dict[tuple[str, tuple[str, ...]], list[int]] = defaultdict(list)
    covered_keys: set[tuple[str, tuple[str, ...]]] = set()
    covered_ends: set[tuple[str, str]] = set()

    if am_exists:
        am_gdf = gpd.read_file(am_path, engine="pyogrio")
        if not am_gdf.empty:
            for col in ("icao_id", "faa_id", "airport_id"):
                if col in am_gdf.columns:
                    am_gdf[col] = am_gdf[col].astype("string").str.strip().replace("", pd.NA)
            for _, row in am_gdf.iterrows():
                geom = row.geometry
                if geom is None or geom.is_empty or not isinstance(geom, (Polygon, MultiPolygon)):
                    continue
                geom_2d = shapely.force_2d(geom)
                apt_id = resolve_canonical_airport_id(
                    row.get("icao_id"),
                    row.get("faa_id"),
                    row.get("airport_id"),
                    alias_to_canonical,
                )
                rwy_raw = str(row.get("rwy_id") or row.get("runway_id") or "").strip()
                if not apt_id or not rwy_raw:
                    continue
                norm = normalize_runway_id(rwy_raw)
                if not norm:
                    continue
                rec_idx = len(records)
                surf_raw = str(row.get("surface") if "surface" in am_gdf.columns else row.get("surface_type") or "").strip()
                oper_raw = str(row.get("rwy_oper") or "").strip()
                records.append(
                    {
                        "airport_id": apt_id,
                        "runway_id": rwy_raw,
                        "norm_id": norm,
                        "length": _positive_number(row.get("length")),
                        "width": _positive_number(row.get("width")),
                        "cifp_b1": _finite_float(row.get("bearing_1")),
                        "cifp_b2": _finite_float(row.get("bearing_2")),
                        "surface_type": surf_raw,
                        "rwy_oper": oper_raw,
                        "source": "AM",
                        "geometry": geom_2d,
                    }
                )
                am_lookup[(apt_id, norm)].append(rec_idx)
                covered_keys.add((apt_id, norm))
                for end_tok in norm:
                    am_lookup[(apt_id, (end_tok,))].append(rec_idx)
                    covered_ends.add((apt_id, end_tok))

    if cifp_exists:
        cifp_gdf = gpd.read_file(cifp_path, engine="pyogrio")
        if not cifp_gdf.empty:
            kept_cifp = 0
            enriched_am = 0
            for _, row in cifp_gdf.iterrows():
                raw_apt = row.get("airport") if "airport" in cifp_gdf.columns else row.get("airport_id")
                apt_id = resolve_canonical_airport_id(None, None, raw_apt, alias_to_canonical)
                rwy_raw = str((row.get("runway") if "runway" in cifp_gdf.columns else row.get("runway_id")) or "").strip()
                if not apt_id or not rwy_raw:
                    continue
                norm = normalize_runway_id(rwy_raw)
                if not norm:
                    continue

                matches: set[int] = set()
                if (apt_id, norm) in am_lookup:
                    matches.update(am_lookup[(apt_id, norm)])
                for end_tok in norm:
                    if (apt_id, (end_tok,)) in am_lookup:
                        matches.update(am_lookup[(apt_id, (end_tok,))])

                c_len = _positive_number(row.get("length"))
                c_wid = _positive_number(row.get("width"))
                c_b1 = _finite_float(row.get("bearing_1"))
                c_b2 = _finite_float(row.get("bearing_2"))

                if matches:
                    enriched_am += 1
                    for rec_idx in matches:
                        target = records[rec_idx]
                        if target["length"] is None and c_len is not None:
                            target["length"] = c_len
                        if target["width"] is None and c_wid is not None:
                            target["width"] = c_wid
                        if target["cifp_b1"] is None and c_b1 is not None:
                            target["cifp_b1"] = c_b1
                        if target["cifp_b2"] is None and c_b2 is not None:
                            target["cifp_b2"] = c_b2
                    continue

                geom = row.geometry
                if geom is None or geom.is_empty or not isinstance(geom, (Polygon, MultiPolygon)):
                    continue
                records.append(
                    {
                        "airport_id": apt_id,
                        "runway_id": rwy_raw.replace("RW", "").strip(),
                        "norm_id": norm,
                        "length": c_len,
                        "width": c_wid,
                        "cifp_b1": c_b1,
                        "cifp_b2": c_b2,
                        "surface_type": str(row.get("surface_type") or "").strip(),
                        "rwy_oper": "",
                        "source": "CIFP",
                        "geometry": shapely.force_2d(geom),
                    }
                )
                covered_keys.add((apt_id, norm))
                for end_tok in norm:
                    covered_ends.add((apt_id, end_tok))
                kept_cifp += 1
            print(f"  Kept {kept_cifp} CIFP runways (enriched {enriched_am} AM matches).")

    # Backfill surveyed non-CIFP, non-AM fixed-wing land runways from NASR
    restrict_to_known_airports = bool(airport_info)
    nasr_added = 0
    for (cid, norm), ends in nasr_ends_by_key.items():
        if restrict_to_known_airports and cid not in airport_info:
            continue
        if (cid, norm) in covered_keys or len(ends) != 2:
            continue
        if any((cid, e) in covered_ends for e in norm):
            continue
        rwy_meta = nasr_rwy_by_key.get((cid, norm)) or {}
        rwy_id_str = str(rwy_meta.get("rwy_id") or "/".join(norm)).strip()
        if rwy_id_str.upper().startswith("H"):
            continue
        surf_code = str(rwy_meta.get("surface_code") or "").strip().upper()
        if "WATER" in _surface_tokens(surf_code):
            continue
        end_a, end_b = ends
        lat_a, lon_a = _finite_float(end_a.get("end_lat")), _finite_float(end_a.get("end_lon"))
        lat_b, lon_b = _finite_float(end_b.get("end_lat")), _finite_float(end_b.get("end_lon"))
        if lat_a is None or lon_a is None or lat_b is None or lon_b is None:
            continue
        width_ft = float(_positive_number(rwy_meta.get("width_ft")) or 75.0)
        poly = _synthesize_runway_polygon(lon_a, lat_a, lon_b, lat_b, width_ft)
        if poly is None:
            continue
        records.append(
            {
                "airport_id": cid,
                "runway_id": rwy_id_str,
                "norm_id": norm,
                "length": _positive_number(rwy_meta.get("length_ft")),
                "width": _positive_number(rwy_meta.get("width_ft")),
                "cifp_b1": None,
                "cifp_b2": None,
                "surface_type": "",
                "rwy_oper": "",
                "source": "NASR",
                "geometry": poly,
            }
        )
        covered_keys.add((cid, norm))
        for end_tok in norm:
            covered_ends.add((cid, end_tok))
        nasr_added += 1

    if nasr_added:
        print(f"  Synthesized {nasr_added} VFR runways from NASR reciprocal threshold coordinates.")

    if not records:
        print("No runway features to save.")
        return [], []

    runway_geojsonl_features: list[dict[str, Any]] = []
    fgb_rows: list[dict[str, Any]] = []
    valid_runway_by_key: dict[tuple[str, tuple[str, ...]], dict[str, Any]] = {}
    valid_runway_by_end: dict[tuple[str, str], dict[str, Any]] = {}
    emitted_cifp_pairs: set[tuple[str, tuple[str, ...]]] = set()

    for rec in records:
        cid = rec["airport_id"]
        norm = rec["norm_id"]
        source = rec["source"]
        apt_meta = airport_info.get(cid) or {}
        rank = int(apt_meta.get("rank") or 5)
        mag_var_deg = _finite_float(apt_meta.get("mag_var_deg"))

        rwy_meta = nasr_rwy_by_key.get((cid, norm))
        if rwy_meta is None:
            for end_tok in norm:
                rwy_meta = nasr_rwy_by_end.get((cid, end_tok))
                if rwy_meta is not None:
                    break

        rwy_meta_norm = normalize_runway_id(rwy_meta.get("rwy_id")) if rwy_meta else ()
        if len(norm) >= 2:
            tok_a, tok_b = norm[0], norm[1]
        elif len(norm) == 1:
            tok_0 = norm[0]
            if len(rwy_meta_norm) == 2 and tok_0 in rwy_meta_norm:
                tok_a, tok_b = rwy_meta_norm[0], rwy_meta_norm[1]
            else:
                opp_cand = normalize_runway_end(get_opposite_runway_id(tok_0) or _CARDINAL_OPPOSITES.get(tok_0))
                tok_a = tok_0
                tok_b = opp_cand if (opp_cand and opp_cand != tok_0) else tok_0
        else:
            continue

        pair_key = tuple(sorted({tok_a, tok_b}))
        if source == "CIFP" and len(pair_key) == 2 and (cid, pair_key) in emitted_cifp_pairs:
            continue
        matched_ends = list(nasr_ends_by_key.get((cid, pair_key)) or nasr_ends_by_key.get((cid, norm)) or [])
        if not matched_ends:
            for end_tok in dict.fromkeys((tok_a, tok_b)):
                if (cid, end_tok) in nasr_end_by_id:
                    matched_ends.append(nasr_end_by_id[(cid, end_tok)])

        length = rec["length"]
        width = rec["width"]
        if length is None and rwy_meta is not None:
            length = _positive_number(rwy_meta.get("length_ft"))
        if width is None and rwy_meta is not None:
            width = _positive_number(rwy_meta.get("width_ft"))

        surface_code = str((rwy_meta or {}).get("surface_code") or "").strip().upper() or None
        surface_type = rec["surface_type"]
        if not surface_type:
            surface_type = _derive_legacy_surface_type(surface_code, str(apt_meta.get("surface") or "S"))

        edge_lights = str((rwy_meta or {}).get("edge_lights") or "").strip() or None
        centerline_lights: bool | None = None
        tdz_lights: bool | None = None
        marking_type: str | None = None

        if matched_ends:
            centerline_lights = any(bool(e.get("centerline_lights")) for e in matched_ends)
            tdz_lights = any(bool(e.get("tdz_lights")) for e in matched_ends)
            best_mark = max(
                (str(e.get("marking_type") or "NONE").strip().upper() for e in matched_ends),
                key=lambda m: MARKING_PRIORITY.get(m, 0),
                default="",
            )
            if best_mark in MARKING_PRIORITY:
                marking_type = best_mark

        # Initial true bearings [0.0, 360.0) hint before physical endpoint geodesic solve
        true_bearings: list[float] = []
        for e in matched_ends:
            ta = _finite_float(e.get("true_alignment"))
            if ta is not None:
                true_bearings.append(normalize_angle(ta, 2))
        if not true_bearings:
            for cb in (rec["cifp_b1"], rec["cifp_b2"]):
                if cb is not None:
                    adj = cb + (mag_var_deg if mag_var_deg is not None else 0.0)
                    true_bearings.append(normalize_angle(adj, 2))
        true_bearings.sort()
        hint_b1 = true_bearings[0] if len(true_bearings) >= 1 else None
        hint_b2 = true_bearings[1] if len(true_bearings) >= 2 else None

        # Source priority for physical runway ends:
        # (1) NASR APT_RWY_END end_lon/end_lat -> (2) CIFP threshold coords -> (3) polygon centerline extremes
        def _lookup_end_coords(end_tok: str) -> tuple[float, float] | None:
            nasr_e = nasr_end_by_id.get((cid, end_tok))
            if nasr_e is not None:
                elon = _finite_float(nasr_e.get("end_lon"))
                elat = _finite_float(nasr_e.get("end_lat"))
                if elon is not None and elat is not None:
                    return (elon, elat)
            cifp_e = cifp_label_by_id.get((cid, end_tok))
            if cifp_e is not None:
                return (cifp_e["lon"], cifp_e["lat"])
            return None

        coord_a = _lookup_end_coords(tok_a)
        coord_b = _lookup_end_coords(tok_b) if tok_b != tok_a else None

        if coord_a is None or coord_b is None:
            poly_ends = _extract_polygon_axis_ends(rec["geometry"], hint_bearing_deg=hint_b1)
            if poly_ends is not None:
                poly_p, poly_q = poly_ends
                if coord_a is not None and coord_b is None:
                    _, _, d_p = _WGS84_GEOD.inv(coord_a[0], coord_a[1], poly_p[0], poly_p[1])
                    _, _, d_q = _WGS84_GEOD.inv(coord_a[0], coord_a[1], poly_q[0], poly_q[1])
                    coord_b = poly_p if d_p >= d_q else poly_q
                elif coord_b is not None and coord_a is None:
                    _, _, d_p = _WGS84_GEOD.inv(coord_b[0], coord_b[1], poly_p[0], poly_p[1])
                    _, _, d_q = _WGS84_GEOD.inv(coord_b[0], coord_b[1], poly_q[0], poly_q[1])
                    coord_a = poly_p if d_p >= d_q else poly_q
                else:
                    fwd_pq, back_pq, dist_pq = _WGS84_GEOD.inv(poly_p[0], poly_p[1], poly_q[0], poly_q[1])
                    if math.isfinite(fwd_pq) and math.isfinite(back_pq) and dist_pq > 0.5:
                        az_pq = normalize_angle(fwd_pq, 2)
                        az_qp = normalize_angle(back_pq, 2)
                        nom_a = _nominal_end_true_bearing(tok_a, mag_var_deg)
                        nom_b = _nominal_end_true_bearing(tok_b, mag_var_deg)
                        err_direct = (_angular_diff(az_pq, nom_a) if nom_a is not None else 0.0) + (
                            _angular_diff(az_qp, nom_b) if nom_b is not None else 0.0
                        )
                        err_swapped = (_angular_diff(az_qp, nom_a) if nom_a is not None else 0.0) + (
                            _angular_diff(az_pq, nom_b) if nom_b is not None else 0.0
                        )
                        if err_swapped < err_direct:
                            coord_a, coord_b = poly_q, poly_p
                        else:
                            coord_a, coord_b = poly_p, poly_q
                    else:
                        coord_a, coord_b = poly_p, poly_q

        def _build_end_meta(end_tok: str, coord: tuple[float, float] | None) -> dict[str, Any]:
            nasr_e = nasr_end_by_id.get((cid, end_tok)) or {}
            disp_raw = _finite_float(nasr_e.get("displaced_thr_ft"))
            disp_ft = int(round(disp_raw)) if disp_raw is not None and disp_raw > 0 else 0
            ils_type_val = str(nasr_e.get("ils_type") or "").strip().upper() or None
            has_ils_val = bool(ils_type_val or ((cid, end_tok) in cifp_loc_ends))
            return {
                "label": end_tok,
                "lon": round(coord[0], 7) if coord is not None else None,
                "lat": round(coord[1], 7) if coord is not None else None,
                "displaced_thr_ft": disp_ft,
                "has_ils": has_ils_val,
                "ils_type": ils_type_val,
            }

        meta_a = _build_end_meta(tok_a, coord_a)
        meta_b = _build_end_meta(tok_b, coord_b)

        bearing_1 = hint_b1
        bearing_2 = hint_b2
        end1_meta = meta_a
        end2_meta = meta_b

        if meta_a["lon"] is not None and meta_a["lat"] is not None and meta_b["lon"] is not None and meta_b["lat"] is not None:
            fwd_ab, back_ab, dist_ab = _WGS84_GEOD.inv(
                meta_a["lon"],
                meta_a["lat"],
                meta_b["lon"],
                meta_b["lat"],
            )
            if math.isfinite(fwd_ab) and math.isfinite(back_ab) and dist_ab > 1.0:
                az_ab = normalize_angle(fwd_ab, 2)
                az_ba = normalize_angle(back_ab, 2)
                if az_ab <= az_ba:
                    bearing_1 = az_ab
                    bearing_2 = az_ba
                    end1_meta = meta_a
                    end2_meta = meta_b
                else:
                    bearing_1 = az_ba
                    bearing_2 = az_ab
                    end1_meta = meta_b
                    end2_meta = meta_a

        if (
            (marking_type is None or marking_type == "NONE")
            and surface_type in {"H", "1"}
            and (end1_meta["has_ils"] or end2_meta["has_ils"])
        ):
            promoted = _infer_marking_from_ils_types(
                [
                    (bool(end1_meta["has_ils"]), end1_meta["ils_type"]),
                    (bool(end2_meta["has_ils"]), end2_meta["ils_type"]),
                ]
            )
            if promoted is not None:
                marking_type = promoted

        rwy_oper = rec["rwy_oper"] if source == "AM" and rec["rwy_oper"] else None
        if rank == 1 or (length is not None and length >= 6000) or source == "AM":
            minzoom = 9
        elif rank == 2 or (length is not None and length >= 4500):
            minzoom = 10
        elif rank == 3 or (length is not None and length >= 3000):
            minzoom = 11
        else:
            minzoom = 12

        props = clean_properties(
            {
                "airport_id": cid,
                "runway_id": rec["runway_id"],
                "length": length,
                "width": width,
                "bearing_1": bearing_1,
                "bearing_2": bearing_2,
                "end1_lon": end1_meta["lon"],
                "end1_lat": end1_meta["lat"],
                "end1_label": end1_meta["label"],
                "end1_displaced_thr_ft": end1_meta["displaced_thr_ft"],
                "end1_has_ils": end1_meta["has_ils"],
                "end1_ils_type": end1_meta["ils_type"],
                "end2_lon": end2_meta["lon"],
                "end2_lat": end2_meta["lat"],
                "end2_label": end2_meta["label"],
                "end2_displaced_thr_ft": end2_meta["displaced_thr_ft"],
                "end2_has_ils": end2_meta["has_ils"],
                "end2_ils_type": end2_meta["ils_type"],
                "surface_type": surface_type,
                "surface_code": surface_code,
                "rwy_oper": rwy_oper,
                "edge_lights": edge_lights,
                "marking_type": marking_type,
                "centerline_lights": centerline_lights,
                "tdz_lights": tdz_lights,
                "rank": rank,
                "source": source,
            }
        )

        out_geom = rec["geometry"]
        out_rwy_id = rec["runway_id"]
        if source == "CIFP":
            if len(pair_key) == 2:
                emitted_cifp_pairs.add((cid, pair_key))
            if rwy_meta is not None and rwy_meta.get("rwy_id") and "/" not in out_rwy_id:
                out_rwy_id = str(rwy_meta["rwy_id"]).strip()
            ne_a = nasr_end_by_id.get((cid, tok_a))
            ne_b = nasr_end_by_id.get((cid, tok_b)) if tok_b != tok_a else None
            if (
                ne_a is not None
                and ne_b is not None
                and _finite_float(ne_a.get("end_lon")) is not None
                and _finite_float(ne_a.get("end_lat")) is not None
                and _finite_float(ne_b.get("end_lon")) is not None
                and _finite_float(ne_b.get("end_lat")) is not None
            ):
                synth = _synthesize_runway_polygon(
                    float(ne_a["end_lon"]),
                    float(ne_a["end_lat"]),
                    float(ne_b["end_lon"]),
                    float(ne_b["end_lat"]),
                    float(width or 75.0),
                )
                if synth is not None:
                    out_geom = synth
                    props["runway_id"] = out_rwy_id
        elif source == "AM":
            c_rwy = out_geom.centroid
            rwy_aeqd = project_to_aeqd(out_geom, float(c_rwy.x), float(c_rwy.y)).simplify(0.2, preserve_topology=True)
            if not rwy_aeqd.is_empty and isinstance(rwy_aeqd, (Polygon, MultiPolygon)):
                out_geom = project_from_aeqd(rwy_aeqd, float(c_rwy.x), float(c_rwy.y))

        ft = make_geojsonl_feature(out_geom, props, minzoom=minzoom, decimals=6)
        if ft is not None:
            runway_geojsonl_features.append(ft)

        fgb_rows.append({**props, "geometry": out_geom})

        summary_norm = pair_key if len(pair_key) == 2 else norm
        rwy_summary = {
            "airport_id": cid,
            "runway_id": rec["runway_id"],
            "norm_id": summary_norm,
            "source": source,
            "rank": rank,
            "edge_lights": edge_lights,
            "mag_var_deg": mag_var_deg,
        }
        valid_runway_by_key[(cid, norm)] = rwy_summary
        valid_runway_by_key.setdefault((cid, summary_norm), rwy_summary)
        for end_tok in summary_norm:
            valid_runway_by_end.setdefault((cid, end_tok), rwy_summary)

    # Save FlatGeobuf runways
    if output_path and fgb_rows:
        merged_gdf = gpd.GeoDataFrame(fgb_rows, geometry="geometry", crs="EPSG:4326")
        head_cols = [
            "airport_id",
            "runway_id",
            "length",
            "width",
            "bearing_1",
            "bearing_2",
            "surface_type",
            "rank",
            "source",
        ]
        cols = merged_gdf.columns.tolist()
        ordered_head = [c for c in head_cols if c in cols]
        tail_cols = [c for c in cols if c not in ordered_head and c != "geometry"]
        merged_gdf = merged_gdf[ordered_head + tail_cols + ["geometry"]]
        save_fgb(merged_gdf, output_path)
        print(f"Saved {len(merged_gdf)} merged runways to {output_path}")

    # Build & enrich runway_labels (CIFP thresholds + NASR end backfill)
    raw_label_entries: dict[tuple[str, str], dict[str, Any]] = {}

    for lbl_entry in cifp_label_rows:
        cid = lbl_entry["airport_id"]
        label_norm = lbl_entry["label"]
        rwy_norm = lbl_entry["rwy_norm"]
        parent = valid_runway_by_key.get((cid, rwy_norm)) or valid_runway_by_end.get((cid, label_norm))
        if parent is None:
            continue
        raw_label_entries[(cid, label_norm)] = {
            "airport_id": cid,
            "label": label_norm,
            "parent": parent,
            "lon": lbl_entry["lon"],
            "lat": lbl_entry["lat"],
            "cifp_mag_bearing": lbl_entry["cifp_mag_bearing"],
        }

    # Backfill missing runway ends from NASR APT_RWY_END.csv for valid merged runways
    for (cid, norm), parent in valid_runway_by_key.items():
        for end_tok in norm:
            if (cid, end_tok) in raw_label_entries:
                continue
            end_info = nasr_end_by_id.get((cid, end_tok))
            if end_info is None:
                continue
            lon = _finite_float(end_info.get("thr_lon"))
            lat = _finite_float(end_info.get("thr_lat"))
            if lon is None or lat is None:
                lon = _finite_float(end_info.get("end_lon"))
                lat = _finite_float(end_info.get("end_lat"))
            if lon is None or lat is None:
                continue
            raw_label_entries[(cid, end_tok)] = {
                "airport_id": cid,
                "label": end_tok,
                "parent": parent,
                "lon": lon,
                "lat": lat,
                "cifp_mag_bearing": None,
            }

    label_geojsonl_features: list[dict[str, Any]] = []
    label_fgb_rows: list[dict[str, Any]] = []

    for (cid, label_norm), item in raw_label_entries.items():
        parent = item["parent"]
        norm_tuple: tuple[str, ...] = parent["norm_id"]
        opp_norm = next((e for e in norm_tuple if e != label_norm), None) if len(norm_tuple) == 2 else None

        end_info = nasr_end_by_id.get((cid, label_norm)) or {}
        opp_end_info = nasr_end_by_id.get((cid, opp_norm)) if opp_norm else None
        opp_label_entry = raw_label_entries.get((cid, opp_norm)) if opp_norm else None

        # Exact WGS84 geodesic true bearing
        raw_true: float | None = None
        e_lon, e_lat = _finite_float(end_info.get("end_lon")), _finite_float(end_info.get("end_lat"))
        o_lon = _finite_float(opp_end_info.get("end_lon")) if opp_end_info else None
        o_lat = _finite_float(opp_end_info.get("end_lat")) if opp_end_info else None
        if e_lon is not None and e_lat is not None and o_lon is not None and o_lat is not None:
            fwd_az, _, dist_m = _WGS84_GEOD.inv(e_lon, e_lat, o_lon, o_lat)
            if math.isfinite(fwd_az) and dist_m > 1.0:
                raw_true = fwd_az

        if raw_true is None and opp_label_entry is not None:
            fwd_az, _, dist_m = _WGS84_GEOD.inv(item["lon"], item["lat"], opp_label_entry["lon"], opp_label_entry["lat"])
            if math.isfinite(fwd_az) and dist_m > 1.0:
                raw_true = fwd_az

        if raw_true is None:
            raw_true = _finite_float(end_info.get("true_alignment"))

        mag_var_deg = parent["mag_var_deg"]
        cifp_mag = item["cifp_mag_bearing"]
        if raw_true is None and cifp_mag is not None:
            raw_true = cifp_mag + (mag_var_deg if mag_var_deg is not None else 0.0)

        bearing_true = normalize_angle(raw_true if raw_true is not None else 0.0, 2)
        bearing = bearing_true

        bearing_mag: float | None = None
        if cifp_mag is not None:
            bearing_mag = normalize_angle(cifp_mag, 2)
        elif mag_var_deg is not None:
            bearing_mag = normalize_angle(bearing_true - mag_var_deg, 2)

        thr_lat = _finite_float(end_info.get("thr_lat"))
        thr_lon = _finite_float(end_info.get("thr_lon"))
        lahso_lat = _finite_float(end_info.get("lahso_lat"))
        lahso_lon = _finite_float(end_info.get("lahso_lon"))
        lahso_ald = _positive_number(end_info.get("lahso_ald_ft"))
        disp_raw = _finite_float(end_info.get("displaced_thr_ft"))
        displaced_thr_ft = int(round(disp_raw)) if disp_raw is not None and disp_raw >= 0 else None
        tdze_raw = _finite_float(end_info.get("tdze_ft"))
        vgsi_angle = _finite_float(end_info.get("vgsi_angle"))

        rank = int(parent["rank"])
        minzoom = 12 if (rank <= 3 or parent["source"] == "AM") else 13

        l_props = clean_properties(
            {
                "label": label_norm,
                "runway_id": parent["runway_id"],
                "airport_id": cid,
                "bearing": bearing,
                "bearing_true": bearing_true,
                "bearing_mag": bearing_mag,
                "tdze_ft": round(tdze_raw, 1) if tdze_raw is not None else None,
                "displaced_thr_ft": displaced_thr_ft,
                "thr_lat": round(thr_lat, 7) if thr_lat is not None else None,
                "thr_lon": round(thr_lon, 7) if thr_lon is not None else None,
                "lahso_lat": round(lahso_lat, 7) if lahso_lat is not None else None,
                "lahso_lon": round(lahso_lon, 7) if lahso_lon is not None else None,
                "lahso_ald_ft": int(lahso_ald) if lahso_ald is not None else None,
                "lahso_rwy": end_info.get("lahso_rwy"),
                "edge_lights": parent["edge_lights"],
                "marking_type": end_info.get("marking_type"),
                "centerline_lights": end_info.get("centerline_lights"),
                "tdz_lights": end_info.get("tdz_lights"),
                "als_type": end_info.get("als_type"),
                "has_rabbit": end_info.get("has_rabbit"),
                "reil": end_info.get("reil"),
                "vgsi": end_info.get("vgsi"),
                "vgsi_angle": round(vgsi_angle, 2) if vgsi_angle is not None and vgsi_angle > 0 else None,
                "ils_type": end_info.get("ils_type"),
                "type": "runway_label",
                "rank": rank,
            }
        )

        pt_geom = Point(item["lon"], item["lat"])
        ft = make_geojsonl_feature(pt_geom, l_props, minzoom=minzoom, decimals=7)
        if ft is not None:
            label_geojsonl_features.append(ft)
        label_fgb_rows.append({**l_props, "geometry": pt_geom})

    if output_labels_path and label_fgb_rows:
        labels_out_gdf = gpd.GeoDataFrame(label_fgb_rows, geometry="geometry", crs="EPSG:4326")
        save_fgb(labels_out_gdf, output_labels_path)
        print(f"Saved {len(labels_out_gdf)} runway labels to {output_labels_path}")

    if diagrams_dir:
        os.makedirs(diagrams_dir, exist_ok=True)
        r_count = write_geojsonl(runway_geojsonl_features, os.path.join(diagrams_dir, "runways.geojsonl"))
        l_count = write_geojsonl(label_geojsonl_features, os.path.join(diagrams_dir, "runway_labels.geojsonl"))
        print(f"Wrote {r_count} runways and {l_count} runway_labels to {diagrams_dir}/")

    return runway_geojsonl_features, label_geojsonl_features


def main() -> None:
    merge_runways()


if __name__ == "__main__":
    main()
