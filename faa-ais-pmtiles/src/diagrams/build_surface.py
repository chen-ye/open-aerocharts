"""
Synthesize all 13 zoom-gated airport surface diagram layers into RFC 8142 GeoJSONL
(`data/diagrams/*.geojsonl`) for compilation into `output/airport_diagrams.pmtiles`.

Combines authoritative FAA Airport Mapping (`AM_*`), FAA d-TPP Airport Diagrams (`DTPP`),
NASR (`APT_BASE`, `APT_RWY`, `APT_RWY_END`), CIFP, FAA Digital Obstacle File (`DOF CTRL TWR`),
and QLever OpenStreetMap Planet aeroways.
"""

import json
import math
import os
import re
import time
from collections import defaultdict
from dataclasses import dataclass, field
from typing import Any

import numpy as np
import shapely
from shapely import STRtree
from shapely.geometry import (
    GeometryCollection,
    LineString,
    MultiLineString,
    MultiPolygon,
    Point,
    Polygon,
    box,
    shape,
)
from shapely.geometry.base import BaseGeometry
from shapely.ops import nearest_points

from src.diagrams import (
    clean_properties,
    make_geojsonl_feature,
    normalize_angle,
    project_array_to_aeqd,
    project_from_aeqd,
    project_to_aeqd,
    write_geojsonl,
)
from src.runways.merge import (
    load_airport_and_nasr_context,
    resolve_canonical_airport_id,
)

_TWR_WORD_RE = re.compile(r"\bTWR\b", re.IGNORECASE)
_NUM_TOKEN_RE = re.compile(r"[-+]?\d+(?:\.\d+)?")
_NORM_REF_RE = re.compile(r"[\s\-_]+")
_CARDINAL_BEARINGS: dict[str, float] = {
    "N": 0.0,
    "NNE": 22.5,
    "NE": 45.0,
    "ENE": 67.5,
    "E": 90.0,
    "ESE": 112.5,
    "SE": 135.0,
    "SSE": 157.5,
    "S": 180.0,
    "SSW": 202.5,
    "SW": 225.0,
    "WSW": 247.5,
    "W": 270.0,
    "WNW": 292.5,
    "NW": 315.0,
    "NNW": 337.5,
}
_LIT_TRUE_VALUES = frozenset({"yes", "true", "1", "24/7", "automatic", "sunset-sunrise"})
_LIT_FALSE_VALUES = frozenset({"no", "false", "0", "disused"})


@dataclass
class AirportSurfaceContext:
    airport_id: str
    lon0: float
    lat0: float
    rank: int = 5
    faa_id: str = ""
    icao_id: str = ""
    longest_runway_ft: int = 0
    has_tower: bool = False
    tower_type: str = ""
    has_runways: bool = False
    core_aeqd: BaseGeometry = field(default_factory=lambda: Point(0.0, 0.0))
    footprint_buffer_m: float = 1200.0
    wgs84_bbox: BaseGeometry = field(default_factory=Polygon)
    # (poly_aeqd, runway_id, width_m)
    runways_aeqd: list[tuple[BaseGeometry, str, float | None]] = field(default_factory=list)
    rwy_union_aeqd: BaseGeometry = field(default_factory=Polygon)
    twy_polys_aeqd: list[tuple[BaseGeometry, str]] = field(default_factory=list)
    twy_union_aeqd: BaseGeometry | None = None
    apron_polys_aeqd: list[BaseGeometry] = field(default_factory=list)
    pavement_union_aeqd: BaseGeometry | None = None
    am_stopways_aeqd: list[BaseGeometry] = field(default_factory=list)
    terminal_exteriors_aeqd: list[BaseGeometry] = field(default_factory=list)


def _extract_polygonal(geom: BaseGeometry | None) -> Polygon | MultiPolygon | None:
    """Extract clean valid Polygon or MultiPolygon components, dropping degenerate lines/points."""
    if geom is None or geom.is_empty:
        return None
    if not geom.is_valid:
        geom = shapely.make_valid(geom)
    if geom.is_empty:
        return None
    if isinstance(geom, Polygon):
        return geom if geom.area > 0.0 else None
    if isinstance(geom, MultiPolygon):
        polys = [p for p in geom.geoms if not p.is_empty and p.area > 0.0]
        if not polys:
            return None
        return polys[0] if len(polys) == 1 else MultiPolygon(polys)
    if isinstance(geom, GeometryCollection):
        polys: list[Polygon] = []
        for sub in geom.geoms:
            extracted = _extract_polygonal(sub)
            if isinstance(extracted, Polygon):
                polys.append(extracted)
            elif isinstance(extracted, MultiPolygon):
                polys.extend(extracted.geoms)
        if not polys:
            return None
        return polys[0] if len(polys) == 1 else MultiPolygon(polys)
    return None


def _extract_polygon_list(geom: BaseGeometry | None) -> list[Polygon]:
    """Extract all valid Polygon components with positive area from any geometry."""
    extracted = _extract_polygonal(geom)
    if isinstance(extracted, Polygon):
        return [extracted]
    if isinstance(extracted, MultiPolygon):
        return list(extracted.geoms)
    return []


def _filter_min_area_polygonal(geom: BaseGeometry | None, min_area_m2: float) -> Polygon | MultiPolygon | None:
    """Keep only valid Polygon components with area >= min_area_m2."""
    polys = [p for p in _extract_polygon_list(geom) if p.area >= min_area_m2]
    if not polys:
        return None
    return polys[0] if len(polys) == 1 else MultiPolygon(polys)


def _project_aeqd_to_snapped_wgs84(geom_aeqd: BaseGeometry, lon0: float, lat0: float) -> Polygon | MultiPolygon | None:
    """Project AEQD polygonal geometry to WGS84 snapped topologically onto the 1e-6 deg GeoJSON grid."""
    wgs = _extract_polygonal(project_from_aeqd(geom_aeqd, lon0, lat0))
    if wgs is None:
        return None
    snapped = shapely.set_precision(wgs, grid_size=1e-6)
    polys = _extract_polygon_list(snapped)
    if not polys:
        return None
    final_wgs: BaseGeometry = polys[0] if len(polys) == 1 else MultiPolygon(polys)
    if not final_wgs.is_valid:
        final_wgs = shapely.unary_union(polys, grid_size=1e-6)
    return _extract_polygonal(final_wgs)


def _extract_disjoint_osm_supplement(
    poly_aeqd: BaseGeometry,
    dtpp_aeqd: BaseGeometry,
    dtpp_buf_45: BaseGeometry,
    *,
    min_area_m2: float = 400.0,
    min_compactness_m: float = 2.5,
    flush_pad_m: float = 5.0,
    min_out_area_m2: float = 20.0,
) -> list[Polygon]:
    """Return disjoint newer OSM ramp/taxiway components abutting DTPP pavement with zero slivers."""
    eroded_diff = poly_aeqd.difference(dtpp_buf_45)
    surviving = [
        comp
        for comp in _extract_polygon_list(eroded_diff)
        if comp.area >= min_area_m2 and (comp.area / max(comp.length, 1.0)) >= min_compactness_m
    ]
    if not surviving:
        return []
    kept_union = shapely.unary_union(surviving) if len(surviving) > 1 else surviving[0]
    flush = poly_aeqd.intersection(kept_union.buffer(flush_pad_m)).difference(dtpp_aeqd)
    return [p for p in _extract_polygon_list(flush) if p.area >= min_out_area_m2]


def _resolve_osm_stopways_for_airport(
    ctx: AirportSurfaceContext,
    raw_stopways: list[tuple[BaseGeometry, dict[str, Any]]],
) -> tuple[list[BaseGeometry], list[dict[str, Any]]]:
    """Build deduplicated OSM fallback stopways in AEQD and as RFC 8142 GeoJSONL features."""
    am_stp_union = shapely.unary_union(ctx.am_stopways_aeqd) if ctx.am_stopways_aeqd else None
    polys_aeqd: list[BaseGeometry] = []
    features: list[dict[str, Any]] = []
    for g_wgs, props in raw_stopways:
        poly_aeqd: Polygon | MultiPolygon | None = None
        matched_rwy_id: str | None = None

        if isinstance(g_wgs, (Polygon, MultiPolygon)):
            poly_aeqd = _extract_polygonal(project_to_aeqd(g_wgs, ctx.lon0, ctx.lat0))
        elif isinstance(g_wgs, LineString):
            ln_aeqd = project_to_aeqd(g_wgs, ctx.lon0, ctx.lat0)
            if not isinstance(ln_aeqd, LineString) or ln_aeqd.length < 2.0:
                continue
            best_rwy: tuple[BaseGeometry, str, float | None] | None = None
            best_d = 80.0 + 1e-6
            for r_poly, r_id, r_w_m in ctx.runways_aeqd:
                d = r_poly.distance(ln_aeqd)
                if d <= 80.0 and d < best_d:
                    best_d = d
                    best_rwy = (r_poly, r_id, r_w_m)
            if best_rwy is None:
                continue
            r_poly, r_id, r_w_m = best_rwy
            matched_rwy_id = r_id
            osm_w_m = _parse_osm_length_m(props.get("width"))
            if r_w_m is not None and r_w_m > 0:
                half_w = 0.5 * r_w_m
            elif osm_w_m is not None and osm_w_m > 0:
                half_w = 0.5 * osm_w_m
            else:
                mrr = r_poly.minimum_rotated_rectangle
                half_w = 22.5
                if isinstance(mrr, Polygon) and len(mrr.exterior.coords) >= 4:
                    c = list(mrr.exterior.coords)
                    s1 = math.hypot(c[1][0] - c[0][0], c[1][1] - c[0][1])
                    s2 = math.hypot(c[2][0] - c[1][0], c[2][1] - c[1][1])
                    short_side = min(s1, s2)
                    if short_side >= 4.0:
                        half_w = 0.5 * short_side
            buf = ln_aeqd.buffer(half_w, cap_style="flat")
            if ctx.has_runways and not ctx.rwy_union_aeqd.is_empty:
                buf = buf.difference(ctx.rwy_union_aeqd)
            poly_aeqd = _extract_polygonal(buf)

        if poly_aeqd is None or poly_aeqd.area < 50.0:
            continue
        if am_stp_union is not None and not am_stp_union.is_empty:
            overlap = poly_aeqd.intersection(am_stp_union).area
            if overlap / poly_aeqd.area >= 0.15:
                continue
        poly_wgs = _extract_polygonal(project_from_aeqd(poly_aeqd, ctx.lon0, ctx.lat0))
        if poly_wgs is None:
            continue
        polys_aeqd.append(poly_aeqd)
        stp_props = clean_properties(
            {
                "airport_id": ctx.airport_id,
                "runway_end": props.get("ref") or matched_rwy_id,
                "surface": props.get("surface"),
                "source": "OSM",
            }
        )
        out_ft = make_geojsonl_feature(poly_wgs, stp_props, minzoom=13, decimals=6)
        if out_ft is not None:
            features.append(out_ft)
    return polys_aeqd, features


def _extract_lines(geom: BaseGeometry | None) -> list[LineString]:
    if geom is None or geom.is_empty:
        return []
    if isinstance(geom, LineString):
        return [geom] if len(geom.coords) >= 2 and geom.length > 0.0 else []
    if isinstance(geom, MultiLineString):
        return [ln for ln in geom.geoms if len(ln.coords) >= 2 and ln.length > 0.0]
    if isinstance(geom, GeometryCollection):
        out: list[LineString] = []
        for sub in geom.geoms:
            out.extend(_extract_lines(sub))
        return out
    return []


def _polygon_to_centerline(poly: Polygon | MultiPolygon) -> LineString | None:
    """Convert an elongated Polygon (e.g. way-mapped jet_bridge) into its axial LineString."""
    rect = poly.minimum_rotated_rectangle
    if not isinstance(rect, Polygon) or rect.is_empty:
        return None
    coords = list(rect.exterior.coords)
    if len(coords) < 5:
        return None
    p0, p1, p2, p3 = Point(coords[0]), Point(coords[1]), Point(coords[2]), Point(coords[3])
    d01 = p0.distance(p1)
    d12 = p1.distance(p2)
    if d01 >= d12:
        m_a = Point(0.5 * (p3.x + p0.x), 0.5 * (p3.y + p0.y))
        m_b = Point(0.5 * (p1.x + p2.x), 0.5 * (p1.y + p2.y))
    else:
        m_a = Point(0.5 * (p0.x + p1.x), 0.5 * (p0.y + p1.y))
        m_b = Point(0.5 * (p2.x + p3.x), 0.5 * (p2.y + p3.y))
    if m_a.distance(m_b) <= 0.5:
        return None
    return LineString([(m_a.x, m_a.y), (m_b.x, m_b.y)])


def _parse_osm_length_m(raw: Any) -> float | None:
    """Parse an OSM length/width/height string into positive meters."""
    if raw is None:
        return None
    text = str(raw).strip().lower()
    if not text:
        return None
    # Feet & inches e.g. 65'6" or 65'
    if "'" in text:
        parts = text.split("'", 1)
        try:
            ft = float(parts[0].strip())
            inches = float(parts[1].replace('"', "").strip() or "0") if len(parts) > 1 else 0.0
            val_m = (ft + inches / 12.0) * 0.3048
            return val_m if math.isfinite(val_m) and val_m > 0 else None
        except ValueError:
            return None
    m = _NUM_TOKEN_RE.search(text)
    if not m:
        return None
    try:
        val = float(m.group(0))
    except ValueError:
        return None
    if not math.isfinite(val) or val <= 0:
        return None
    if "ft" in text or "feet" in text or "foot" in text:
        return val * 0.3048
    return val


def _parse_osm_direction_deg(props: dict[str, Any]) -> float | None:
    """Parse explicit OSM direction/heading/orientation tag into canonical [0.0, 360.0)."""
    for key in ("direction", "heading", "orientation"):
        raw = props.get(key)
        if raw is None:
            continue
        text = str(raw).strip().upper()
        if not text:
            continue
        if text in _CARDINAL_BEARINGS:
            return _CARDINAL_BEARINGS[text]
        m = _NUM_TOKEN_RE.search(text)
        if m:
            try:
                deg = float(m.group(0))
                if math.isfinite(deg):
                    return normalize_angle(deg, 1)
            except ValueError:
                continue
    return None


def _parse_osm_lit(raw: Any) -> bool | None:
    if raw is None:
        return None
    val = str(raw).strip().lower()
    if val in _LIT_TRUE_VALUES:
        return True
    if val in _LIT_FALSE_VALUES:
        return False
    return None


def _default_taxiway_half_width_m(longest_runway_ft: int) -> float:
    if longest_runway_ft >= 7500:
        return 11.5
    if longest_runway_ft >= 5000:
        return 9.0
    if longest_runway_ft >= 3000:
        return 6.0
    return 4.5


def _load_geojson_features(path: str) -> list[dict[str, Any]]:
    if not path or not os.path.exists(path):
        return []
    with open(path, encoding="utf-8") as f:
        data = json.load(f)
    return data.get("features") or []


def _load_dtpp_surface_overrides(
    path: str,
    alias_to_canonical: dict[str, str],
) -> dict[str, dict[str, Any]]:
    """Load per-airport DTPP pavement overrides from JSON.

    Expected schema:
        {
            "force_osm_pavement": {
                "<AIRPORT_ID>": { "reason": "...", "added": "YYYY-MM-DD" }
            }
        }
    """
    if not path or not os.path.exists(path):
        return {}
    with open(path, encoding="utf-8") as f:
        data = json.load(f)
    raw_map = data.get("force_osm_pavement") or {}
    if not isinstance(raw_map, dict):
        raise ValueError(f"Expected 'force_osm_pavement' object in {path}")
    overrides: dict[str, dict[str, Any]] = {}
    for raw_id, meta in raw_map.items():
        key = str(raw_id or "").strip().upper()
        if not key:
            continue
        entry = meta if isinstance(meta, dict) else {"reason": str(meta)}
        overrides[key] = entry
        cid = resolve_canonical_airport_id(key, key, key, alias_to_canonical)
        if cid:
            overrides[cid] = entry
    return overrides


def _load_runways_geojsonl_or_fgb(
    runways_geojsonl_path: str,
    runways_fgb_path: str,
) -> list[tuple[BaseGeometry, dict[str, Any]]]:
    out: list[tuple[BaseGeometry, dict[str, Any]]] = []
    if runways_geojsonl_path and os.path.exists(runways_geojsonl_path):
        with open(runways_geojsonl_path, encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if not line:
                    continue
                ft = json.loads(line)
                geom_dict = ft.get("geometry")
                if not geom_dict:
                    continue
                geom = shapely.force_2d(shape(geom_dict))
                if not geom.is_empty:
                    out.append((geom, ft.get("properties") or {}))
        return out

    if runways_fgb_path and os.path.exists(runways_fgb_path):
        import geopandas as gpd

        gdf = gpd.read_file(runways_fgb_path, engine="pyogrio")
        for _, row in gdf.iterrows():
            if row.geometry is not None and not row.geometry.is_empty:
                props = {k: v for k, v in row.to_dict().items() if k != "geometry"}
                out.append((shapely.force_2d(row.geometry), props))
    return out


def extract_dof_ctrl_towers(dof_path: str) -> list[dict[str, Any]]:
    """Fast extraction of 'CTRL TWR' obstacle features from DOF GeoJSON (handles 365 MB files in < 0.7s)."""
    if not dof_path or not os.path.exists(dof_path):
        return []
    with open(dof_path, "rb") as f:
        raw = f.read()
    if not raw:
        return []
    if len(raw) < 5_000_000:
        data = json.loads(raw)
        return [
            ft
            for ft in (data.get("features") or [])
            if str((ft.get("properties") or {}).get("Type_Code") or "").strip().upper() == "CTRL TWR"
        ]

    decoder = json.JSONDecoder()
    results: list[dict[str, Any]] = []
    seen_starts: set[int] = set()
    feat_pat = re.compile(rb'\{\s*"type"\s*:\s*"Feature"')
    for m in re.finditer(rb'"Type_Code"\s*:\s*"CTRL TWR\s*"', raw, re.IGNORECASE):
        win_start = max(0, m.start() - 4096)
        starts = list(feat_pat.finditer(raw, win_start, m.start()))
        if not starts:
            continue
        f_start = starts[-1].start()
        if f_start in seen_starts:
            continue
        seen_starts.add(f_start)
        snippet = raw[f_start : min(len(raw), m.end() + 4096)].decode("utf-8", errors="replace")
        try:
            obj, _ = decoder.raw_decode(snippet)
        except json.JSONDecodeError:
            continue
        if str((obj.get("properties") or {}).get("Type_Code") or "").strip().upper() == "CTRL TWR":
            results.append(obj)
    return results


class AirportSpatialIndex:
    """STRtree-accelerated airport footprint index in local ellipsoidal AEQD meters."""

    def __init__(self, contexts: dict[str, AirportSurfaceContext]) -> None:
        self.contexts_by_id = contexts
        self.ordered: list[AirportSurfaceContext] = []
        bboxes: list[BaseGeometry] = []
        for ctx in contexts.values():
            minx, miny, maxx, maxy = ctx.core_aeqd.bounds
            pad = ctx.footprint_buffer_m + 50.0
            aeqd_box = box(minx - pad, miny - pad, maxx + pad, maxy + pad)
            wgs_poly = project_from_aeqd(aeqd_box, ctx.lon0, ctx.lat0)
            bx0, by0, bx1, by1 = wgs_poly.bounds
            # Guard anti-meridian wrap on bounding box
            if bx1 - bx0 > 180.0:
                wgs_box = box(-180.0, max(-90.0, by0), 180.0, min(90.0, by1))
            else:
                wgs_box = box(max(-180.0, bx0), max(-90.0, by0), min(180.0, bx1), min(90.0, by1))
            ctx.wgs84_bbox = wgs_box
            self.ordered.append(ctx)
            bboxes.append(wgs_box)
        self.tree = STRtree(bboxes) if bboxes else None

    def assign(
        self,
        geoms: list[BaseGeometry],
        *,
        prefer_runway_airports: bool = True,
    ) -> list[str | None]:
        n = len(geoms)
        if n == 0 or self.tree is None or not self.ordered:
            return [None] * n

        geoms_arr = np.empty(n, dtype=object)
        geoms_arr[:] = geoms
        feat_idx, apt_idx = self.tree.query(geoms_arr, predicate="intersects")
        if len(feat_idx) == 0:
            return [None] * n

        best_rwy_dist = np.full(n, np.inf, dtype=np.float64)
        best_rwy_apt: list[str | None] = [None] * n
        best_rwy_rank = np.full(n, 99, dtype=np.int32)

        best_any_dist = np.full(n, np.inf, dtype=np.float64)
        best_any_apt: list[str | None] = [None] * n
        best_any_rank = np.full(n, 99, dtype=np.int32)

        order = np.argsort(apt_idx, kind="mergesort")
        sorted_apt = apt_idx[order]
        sorted_feat = feat_idx[order]

        unique_apts, split_starts = np.unique(sorted_apt, return_index=True)
        for idx_pos, a_i in enumerate(unique_apts):
            start = split_starts[idx_pos]
            end = split_starts[idx_pos + 1] if idx_pos + 1 < len(split_starts) else len(sorted_apt)
            f_ids = sorted_feat[start:end]
            ctx = self.ordered[int(a_i)]

            proj_geoms = project_array_to_aeqd(geoms_arr[f_ids], ctx.lon0, ctx.lat0)
            dists = np.asarray(shapely.distance(proj_geoms, ctx.core_aeqd), dtype=np.float64)

            within_mask = dists <= ctx.footprint_buffer_m
            if not np.any(within_mask):
                continue

            valid_f = f_ids[within_mask]
            valid_d = dists[within_mask]
            cid = ctx.airport_id
            rnk = ctx.rank

            for fid, d in zip(valid_f.tolist(), valid_d.tolist()):
                if d < best_any_dist[fid] - 1e-6 or (abs(d - best_any_dist[fid]) <= 1e-6 and rnk < best_any_rank[fid]):
                    best_any_dist[fid] = d
                    best_any_apt[fid] = cid
                    best_any_rank[fid] = rnk
                if ctx.has_runways:
                    if d < best_rwy_dist[fid] - 1e-6 or (abs(d - best_rwy_dist[fid]) <= 1e-6 and rnk < best_rwy_rank[fid]):
                        best_rwy_dist[fid] = d
                        best_rwy_apt[fid] = cid
                        best_rwy_rank[fid] = rnk

        if not prefer_runway_airports:
            return best_any_apt
        return [best_rwy_apt[i] if best_rwy_apt[i] is not None else best_any_apt[i] for i in range(n)]


def _solve_gates_and_jetbridges_for_airport(
    ctx: AirportSurfaceContext,
    raw_stands: list[tuple[BaseGeometry, dict[str, Any]]],
    raw_gates: list[tuple[BaseGeometry, dict[str, Any]]],
    raw_jetbridges: list[tuple[BaseGeometry, dict[str, Any]]],
    taxilane_lines_aeqd: list[LineString],
    taxiway_lines_aeqd: list[LineString],
) -> tuple[list[dict[str, Any]], list[dict[str, Any]], BaseGeometry | None]:
    """Fuse parking_position + gate per airport, solve nose heading in [0.0, 360.0), and match jetbridges."""
    stands: list[dict[str, Any]] = []
    for geom_wgs, props in raw_stands:
        pt_wgs = geom_wgs if isinstance(geom_wgs, Point) else geom_wgs.centroid
        pt_aeqd = project_to_aeqd(pt_wgs, ctx.lon0, ctx.lat0)
        way_aeqd: LineString | None = None
        if isinstance(geom_wgs, LineString) and len(geom_wgs.coords) >= 2:
            proj_way = project_to_aeqd(geom_wgs, ctx.lon0, ctx.lat0)
            if isinstance(proj_way, LineString) and proj_way.length >= 2.0:
                way_aeqd = proj_way
        ref_raw = str(props.get("ref") or "").strip()
        stands.append(
            {
                "pt_wgs": pt_wgs,
                "pt_aeqd": pt_aeqd,
                "way_aeqd": way_aeqd,
                "ref": ref_raw,
                "ref_norm": _NORM_REF_RE.sub("", ref_raw.upper()),
                "name": str(props.get("name") or "").strip(),
                "props": props,
            }
        )

    gates: list[dict[str, Any]] = []
    for geom_wgs, props in raw_gates:
        pt_wgs = geom_wgs if isinstance(geom_wgs, Point) else geom_wgs.centroid
        pt_aeqd = project_to_aeqd(pt_wgs, ctx.lon0, ctx.lat0)
        ref_raw = str(props.get("ref") or "").strip()
        gates.append(
            {
                "pt_wgs": pt_wgs,
                "pt_aeqd": pt_aeqd,
                "ref": ref_raw,
                "ref_norm": _NORM_REF_RE.sub("", ref_raw.upper()),
                "name": str(props.get("name") or "").strip(),
                "props": props,
            }
        )

    matched_stands: set[int] = set()
    matched_gates: set[int] = set()
    stand_to_gate: dict[int, int] = {}

    # Pass 1: exact normalized ref within 150 m
    if stands and gates:
        gates_by_ref: dict[str, list[int]] = defaultdict(list)
        for g_idx, g in enumerate(gates):
            if g["ref_norm"]:
                gates_by_ref[g["ref_norm"]].append(g_idx)

        ref_pairs: list[tuple[float, int, int]] = []
        for s_idx, s in enumerate(stands):
            rnorm = s["ref_norm"]
            if not rnorm or rnorm not in gates_by_ref:
                continue
            for g_idx in gates_by_ref[rnorm]:
                dist = s["pt_aeqd"].distance(gates[g_idx]["pt_aeqd"])
                if dist <= 150.0:
                    ref_pairs.append((dist, s_idx, g_idx))
        ref_pairs.sort(key=lambda x: x[0])
        for _, s_idx, g_idx in ref_pairs:
            if s_idx not in matched_stands and g_idx not in matched_gates:
                matched_stands.add(s_idx)
                matched_gates.add(g_idx)
                stand_to_gate[s_idx] = g_idx

        # Pass 2: mutual nearest unmatched neighbor within 55 m when at least one lacks ref
        unmatched_s = [i for i in range(len(stands)) if i not in matched_stands]
        unmatched_g = [j for j in range(len(gates)) if j not in matched_gates]
        if unmatched_s and unmatched_g:
            nearest_g_for_s: dict[int, tuple[int, float]] = {}
            nearest_s_for_g: dict[int, tuple[int, float]] = {}
            for s_idx in unmatched_s:
                s = stands[s_idx]
                for g_idx in unmatched_g:
                    g = gates[g_idx]
                    if s["ref_norm"] and g["ref_norm"]:
                        continue
                    dist = s["pt_aeqd"].distance(g["pt_aeqd"])
                    if dist <= 55.0:
                        if s_idx not in nearest_g_for_s or dist < nearest_g_for_s[s_idx][1]:
                            nearest_g_for_s[s_idx] = (g_idx, dist)
                        if g_idx not in nearest_s_for_g or dist < nearest_s_for_g[g_idx][1]:
                            nearest_s_for_g[g_idx] = (s_idx, dist)
            for s_idx, (g_idx, _) in sorted(nearest_g_for_s.items(), key=lambda kv: kv[1][1]):
                rec = nearest_s_for_g.get(g_idx)
                if rec is not None and rec[0] == s_idx:
                    matched_stands.add(s_idx)
                    matched_gates.add(g_idx)
                    stand_to_gate[s_idx] = g_idx

    fused_items: list[dict[str, Any]] = []
    stand_endpoints_aeqd: list[Point] = []

    for s_idx, s in enumerate(stands):
        g = gates[stand_to_gate[s_idx]] if s_idx in stand_to_gate else None
        ref_out = s["ref"] or (g["ref"] if g else "")
        name_out = s["name"] or (g["name"] if g else "")
        explicit_deg = _parse_osm_direction_deg(s["props"])
        if explicit_deg is None and g is not None:
            explicit_deg = _parse_osm_direction_deg(g["props"])
        stand_endpoints_aeqd.append(s["pt_aeqd"])
        if s["way_aeqd"] is not None:
            coords = list(s["way_aeqd"].coords)
            stand_endpoints_aeqd.append(Point(coords[0]))
            stand_endpoints_aeqd.append(Point(coords[-1]))
        fused_items.append(
            {
                "kind": "stand",
                "pt_wgs": s["pt_wgs"],
                "pt_aeqd": s["pt_aeqd"],
                "way_aeqd": s["way_aeqd"],
                "ref": ref_out,
                "name": name_out,
                "explicit_deg": explicit_deg,
            }
        )

    for g_idx, g in enumerate(gates):
        if g_idx in matched_gates:
            continue
        fused_items.append(
            {
                "kind": "terminal_gate",
                "pt_wgs": g["pt_wgs"],
                "pt_aeqd": g["pt_aeqd"],
                "way_aeqd": None,
                "ref": g["ref"],
                "name": g["name"],
                "explicit_deg": _parse_osm_direction_deg(g["props"]),
            }
        )

    # Project jetbridges and terminal exteriors into local AEQD for heading solver + gate_ref matching
    jb_records: list[tuple[LineString, BaseGeometry]] = []
    for geom_wgs, _ in raw_jetbridges:
        if isinstance(geom_wgs, (Polygon, MultiPolygon)):
            poly_aeqd = project_to_aeqd(geom_wgs, ctx.lon0, ctx.lat0)
            if isinstance(poly_aeqd, (Polygon, MultiPolygon)):
                cl_aeqd = _polygon_to_centerline(poly_aeqd)
                if cl_aeqd is not None:
                    jb_records.append((cl_aeqd, project_from_aeqd(cl_aeqd, ctx.lon0, ctx.lat0)))
        else:
            for ln_wgs in _extract_lines(geom_wgs):
                ln_aeqd = project_to_aeqd(ln_wgs, ctx.lon0, ctx.lat0)
                if isinstance(ln_aeqd, LineString) and ln_aeqd.length >= 1.0:
                    jb_records.append((ln_aeqd, ln_wgs))

    jb_lines_aeqd = [r[0] for r in jb_records]
    terminal_union_aeqd = shapely.unary_union(ctx.terminal_exteriors_aeqd) if ctx.terminal_exteriors_aeqd else None
    taxiway_union_aeqd = shapely.unary_union(taxiway_lines_aeqd) if taxiway_lines_aeqd else None

    # Build endpoint degree counts across taxilanes (+ stand LineString ways) snapped at 0.5 m
    all_spur_lines: list[LineString] = list(taxilane_lines_aeqd)
    for item in fused_items:
        if item["way_aeqd"] is not None:
            all_spur_lines.append(item["way_aeqd"])

    vertex_degree: dict[tuple[int, int], int] = defaultdict(int)
    for ln in all_spur_lines:
        coords = list(ln.coords)
        k_start = (int(round(coords[0][0] * 2.0)), int(round(coords[0][1] * 2.0)))
        k_end = (int(round(coords[-1][0] * 2.0)), int(round(coords[-1][1] * 2.0)))
        vertex_degree[k_start] += 1
        if k_end != k_start:
            vertex_degree[k_end] += 1
        else:
            vertex_degree[k_start] += 1
        # Interior vertices of through-ways are degree >= 2 so T-junctions landing on an interior vertex count >= 2
        for c in coords[1:-1]:
            k_mid = (int(round(c[0] * 2.0)), int(round(c[1] * 2.0)))
            vertex_degree[k_mid] += 2

    def _is_spur_tip(pt: Point) -> bool:
        key = (int(round(pt.x * 2.0)), int(round(pt.y * 2.0)))
        if vertex_degree.get(key, 0) != 1:
            return False
        if taxiway_union_aeqd is not None and taxiway_union_aeqd.distance(pt) <= 1.5:
            return False
        return True

    taxilane_tree = STRtree(taxilane_lines_aeqd) if taxilane_lines_aeqd else None
    jb_tree = STRtree(jb_lines_aeqd) if jb_lines_aeqd else None

    def _nearest_building_or_jb_target(pt: Point, max_dist_m: float) -> tuple[Point | None, str]:
        """Return (target_point_toward_terminal, 'jetbridge' | 'terminal' | '')."""
        best_jb: LineString | None = None
        best_jb_dist = max_dist_m + 1.0
        if jb_tree is not None:
            cand_idxs = jb_tree.query(pt.buffer(max_dist_m))
            for ci in cand_idxs:
                jb = jb_lines_aeqd[int(ci)]
                d = jb.distance(pt)
                if d <= max_dist_m and d < best_jb_dist:
                    best_jb_dist = d
                    best_jb = jb
        if best_jb is not None:
            c0 = Point(best_jb.coords[0])
            c1 = Point(best_jb.coords[-1])
            if terminal_union_aeqd is not None:
                root = c0 if terminal_union_aeqd.distance(c0) <= terminal_union_aeqd.distance(c1) else c1
                tip = c1 if root is c0 else c0
            else:
                root = c0 if pt.distance(c0) >= pt.distance(c1) else c1
                tip = c1 if root is c0 else c0
            if pt.distance(root) < 2.0 and tip.distance(root) >= 1.0:
                # Point sits right at bridge root -> orient from tip toward root
                return Point(pt.x + (root.x - tip.x), pt.y + (root.y - tip.y)), "jetbridge"
            return root, "jetbridge"

        if terminal_union_aeqd is not None:
            d_term = terminal_union_aeqd.distance(pt)
            if d_term <= max_dist_m:
                near_term = nearest_points(pt, terminal_union_aeqd)[1]
                if pt.distance(near_term) >= 0.5:
                    return near_term, "terminal"
        return None, ""

    gate_features: list[dict[str, Any]] = []
    gated_points_with_ref: list[tuple[Point, str]] = []

    for item in fused_items:
        pt_aeqd: Point = item["pt_aeqd"]
        heading: float | None = None
        heading_source: str | None = None

        # 1. Explicit OSM tag
        if item["explicit_deg"] is not None:
            heading = normalize_angle(item["explicit_deg"], 1)
            heading_source = "tag"

        # 2. Taxilane lead-in spur tangent (or stand's own lead-in LineString way)
        if heading is None and item["kind"] == "stand":
            best_tl: LineString | None = None
            best_tl_dist = 13.0
            if taxilane_tree is not None:
                for ci in taxilane_tree.query(pt_aeqd.buffer(12.0)):
                    tl = taxilane_lines_aeqd[int(ci)]
                    d = tl.distance(pt_aeqd)
                    if d <= 12.0 and d < best_tl_dist:
                        best_tl_dist = d
                        best_tl = tl

            own_way: LineString | None = item["way_aeqd"]
            candidate_line = best_tl if best_tl is not None else own_way

            if candidate_line is not None and candidate_line.length >= 1.0:
                L = candidate_line.length
                p_start = Point(candidate_line.coords[0])
                p_end = Point(candidate_line.coords[-1])
                start_is_tip = _is_spur_tip(p_start)
                end_is_tip = _is_spur_tip(p_end)

                chosen_tip_at_end: bool | None = None
                if candidate_line is own_way and best_tl is None:
                    # Stand was mapped as the lead-in LineString way itself
                    if end_is_tip and not start_is_tip:
                        chosen_tip_at_end = True
                    elif start_is_tip and not end_is_tip:
                        chosen_tip_at_end = False
                    elif start_is_tip and end_is_tip:
                        tgt, _ = _nearest_building_or_jb_target(pt_aeqd, 70.0)
                        if tgt is not None:
                            chosen_tip_at_end = p_end.distance(tgt) <= p_start.distance(tgt)
                else:
                    d_start = pt_aeqd.distance(p_start) if start_is_tip else 999.0
                    d_end = pt_aeqd.distance(p_end) if end_is_tip else 999.0
                    if min(d_start, d_end) <= 8.0:
                        chosen_tip_at_end = d_end <= d_start

                if chosen_tip_at_end is not None:
                    d_back = min(15.0, 0.8 * L)
                    if chosen_tip_at_end:
                        v_tip = p_end
                        p_back = candidate_line.interpolate(max(0.0, L - d_back))
                    else:
                        v_tip = p_start
                        p_back = candidate_line.interpolate(min(L, d_back))
                    vx, vy = v_tip.x - p_back.x, v_tip.y - p_back.y
                    if math.hypot(vx, vy) > 1e-4:
                        heading = normalize_angle(math.degrees(math.atan2(vx, vy)), 1)
                        heading_source = "taxilane"
                else:
                    # Mid-segment on a through-taxilane: disambiguate using jetbridge/terminal within 70 m
                    s_proj = candidate_line.project(pt_aeqd)
                    p1 = candidate_line.interpolate(max(0.0, s_proj - 4.0))
                    p2 = candidate_line.interpolate(min(L, s_proj + 4.0))
                    tx, ty = p2.x - p1.x, p2.y - p1.y
                    t_len = math.hypot(tx, ty)
                    if t_len > 1e-4:
                        tx /= t_len
                        ty /= t_len
                        tgt, _ = _nearest_building_or_jb_target(pt_aeqd, 70.0)
                        if tgt is not None:
                            wx, wy = tgt.x - pt_aeqd.x, tgt.y - pt_aeqd.y
                            w_len = math.hypot(wx, wy)
                            if w_len > 1e-4:
                                wx /= w_len
                                wy /= w_len
                                dot_t = tx * wx + ty * wy
                                if abs(dot_t) >= 0.45:
                                    fx, fy = (tx, ty) if dot_t >= 0.0 else (-tx, -ty)
                                else:
                                    nx, ny = -ty, tx
                                    dot_n = nx * wx + ny * wy
                                    fx, fy = (nx, ny) if dot_n >= 0.0 else (-nx, -ny)
                                heading = normalize_angle(math.degrees(math.atan2(fx, fy)), 1)
                                heading_source = "taxilane"

        # 3. Jetbridge / Terminal facade fallback within 65 m
        if heading is None:
            tgt, src_kind = _nearest_building_or_jb_target(pt_aeqd, 65.0)
            if tgt is not None:
                dx, dy = tgt.x - pt_aeqd.x, tgt.y - pt_aeqd.y
                if math.hypot(dx, dy) >= 0.5:
                    heading = normalize_angle(math.degrees(math.atan2(dx, dy)), 1)
                    heading_source = src_kind

        props = clean_properties(
            {
                "airport_id": ctx.airport_id,
                "ref": item["ref"] or None,
                "name": item["name"] or None,
                "kind": item["kind"],
                "heading": heading,
                "heading_source": heading_source if heading is not None else None,
                "source": "OSM",
            }
        )
        ft = make_geojsonl_feature(item["pt_wgs"], props, minzoom=14, decimals=7)
        if ft is not None:
            gate_features.append(ft)
        if item["ref"]:
            gated_points_with_ref.append((pt_aeqd, item["ref"]))

    # Emit jetbridges matched to nearest fused gate.ref within 60 m
    jetbridge_features: list[dict[str, Any]] = []
    jb_minzoom = 13 if ctx.rank <= 2 else 14
    for jb_aeqd, jb_wgs in jb_records:
        best_ref: str | None = None
        best_d = 60.0 + 1e-6
        for g_pt, g_ref in gated_points_with_ref:
            d = jb_aeqd.distance(g_pt)
            if d <= 60.0 and d < best_d:
                best_d = d
                best_ref = g_ref
        jb_props = clean_properties(
            {
                "airport_id": ctx.airport_id,
                "gate_ref": best_ref,
                "source": "OSM",
            }
        )
        ft = make_geojsonl_feature(jb_wgs, jb_props, minzoom=jb_minzoom, decimals=6)
        if ft is not None:
            jetbridge_features.append(ft)

    stand_union = shapely.unary_union(stand_endpoints_aeqd) if stand_endpoints_aeqd else None
    return gate_features, jetbridge_features, stand_union


def _clip_bar_to_pavement(
    bar_aeqd: LineString,
    hold_pt: Point,
    pavement_union: BaseGeometry,
    min_len_m: float = 3.0,
) -> LineString | None:
    """Clip a hold-short bar strictly inside pavement_union and pick the segment closest to hold_pt."""
    lines = _extract_lines(bar_aeqd.intersection(pavement_union))
    if len(lines) > 1:
        lines = _extract_lines(shapely.line_merge(MultiLineString(lines)))
    candidates = [seg for seg in lines if seg.length >= min_len_m]
    if not candidates:
        return None
    return min(candidates, key=lambda seg: (seg.distance(hold_pt), -seg.length))


def _solve_hold_shorts_for_airport(
    ctx: AirportSurfaceContext,
    raw_holds: list[tuple[BaseGeometry, dict[str, Any]]],
    centerlines_aeqd: list[tuple[LineString, str, float | None]],
) -> list[dict[str, Any]]:
    """Synthesize perpendicular hold-short bars clipped strictly to host taxiway/apron pavement with facing_deg in [0.0, 360.0)."""
    if not raw_holds:
        return []

    cl_geoms = [c[0] for c in centerlines_aeqd]
    cl_tree = STRtree(cl_geoms) if cl_geoms else None
    twy_union = ctx.twy_union_aeqd
    if twy_union is None and ctx.twy_polys_aeqd:
        twy_union = shapely.unary_union([p[0] for p in ctx.twy_polys_aeqd])
        ctx.twy_union_aeqd = twy_union
    pavement_union = ctx.pavement_union_aeqd
    if pavement_union is None:
        pavement_parts = [g for g in (twy_union, *ctx.apron_polys_aeqd) if g is not None and not g.is_empty]
        pavement_union = shapely.unary_union(pavement_parts) if pavement_parts else None
        ctx.pavement_union_aeqd = pavement_union
    has_pavement = pavement_union is not None and not pavement_union.is_empty
    has_twys = twy_union is not None and not twy_union.is_empty

    default_width_m = 18.0 if ctx.longest_runway_ft >= 5000 else 10.5
    out: list[dict[str, Any]] = []

    for geom_wgs, props in raw_holds:
        hp_tag = str(props.get("holding_position") or "").strip().lower()
        mk_tag = str(props.get("marking") or "").strip().lower()
        kind = "ils_critical" if (hp_tag == "ils" or mk_tag == "ils") else "runway"

        geom_aeqd = project_to_aeqd(geom_wgs, ctx.lon0, ctx.lat0)
        is_existing_way = isinstance(geom_aeqd, LineString) and geom_aeqd.length >= 2.0
        hold_pt: Point = (
            geom_aeqd
            if isinstance(geom_aeqd, Point)
            else (geom_aeqd.interpolate(0.5, normalized=True) if isinstance(geom_aeqd, LineString) else geom_aeqd.centroid)
        )

        # Nearest host taxiway centerline within 25 m
        host_cl: LineString | None = None
        taxiway_ref: str = ""
        host_width_m: float | None = None
        best_cl_dist = 25.0 + 1e-6
        if cl_tree is not None:
            for ci in cl_tree.query(hold_pt.buffer(25.0)):
                idx = int(ci)
                ln, ref, w_m = centerlines_aeqd[idx]
                d = ln.distance(hold_pt)
                if d <= 25.0 and d < best_cl_dist:
                    best_cl_dist = d
                    host_cl = ln
                    taxiway_ref = ref
                    host_width_m = w_m

        if not taxiway_ref and ctx.twy_polys_aeqd:
            for poly_aeqd, desig in ctx.twy_polys_aeqd:
                if desig and poly_aeqd.distance(hold_pt) <= 1.0:
                    taxiway_ref = desig
                    break

        tx: float | None = None
        ty: float | None = None
        if host_cl is not None and host_cl.length > 0.2:
            s_proj = host_cl.project(hold_pt)
            p_a = host_cl.interpolate(max(0.0, s_proj - 2.0))
            p_b = host_cl.interpolate(min(host_cl.length, s_proj + 2.0))
            dx, dy = p_b.x - p_a.x, p_b.y - p_a.y
            t_len = math.hypot(dx, dy)
            if t_len > 1e-5:
                tx, ty = dx / t_len, dy / t_len

        # Nearest protected runway polygon within 300 m
        runway_id: str | None = None
        ux: float | None = None
        uy: float | None = None
        best_rwy_dist = 300.0 + 1e-6
        best_rwy_poly: BaseGeometry | None = None
        for rwy_poly, rwy_id, _ in ctx.runways_aeqd:
            d = rwy_poly.distance(hold_pt)
            if d <= 300.0 and d < best_rwy_dist:
                best_rwy_dist = d
                best_rwy_poly = rwy_poly
                runway_id = rwy_id

        if best_rwy_poly is not None:
            near_pt = nearest_points(hold_pt, best_rwy_poly)[1]
            vx, vy = near_pt.x - hold_pt.x, near_pt.y - hold_pt.y
            v_len = math.hypot(vx, vy)
            if v_len < 1e-3:
                c_pt = best_rwy_poly.centroid
                vx, vy = c_pt.x - hold_pt.x, c_pt.y - hold_pt.y
                v_len = math.hypot(vx, vy)
            if v_len > 1e-5:
                ux, uy = vx / v_len, vy / v_len

        facing_deg: float | None = None
        bar_wgs: BaseGeometry | None = None

        if is_existing_way and isinstance(geom_aeqd, LineString):
            c0 = geom_aeqd.coords[0]
            c1 = geom_aeqd.coords[-1]
            bx, by = c1[0] - c0[0], c1[1] - c0[1]
            b_len = math.hypot(bx, by)
            if b_len > 1e-5 and ux is not None and uy is not None:
                mx, my = -by / b_len, bx / b_len
                if mx * ux + my * uy < 0.0:
                    mx, my = -mx, -my
                facing_deg = normalize_angle(math.degrees(math.atan2(mx, my)), 1)
            if has_pavement and pavement_union is not None:
                if geom_aeqd.intersects(pavement_union):
                    clipped_bar = _clip_bar_to_pavement(geom_aeqd, hold_pt, pavement_union, min_len_m=3.0)
                    if clipped_bar is None:
                        continue
                    bar_wgs = project_from_aeqd(clipped_bar, ctx.lon0, ctx.lat0)
                elif (
                    has_twys
                    or (ctx.has_runways and not ctx.rwy_union_aeqd.is_empty and hold_pt.distance(ctx.rwy_union_aeqd) <= 1.0)
                    or pavement_union.distance(hold_pt) > 25.0
                ):
                    continue
                else:
                    bar_wgs = geom_wgs
            else:
                bar_wgs = geom_wgs
        else:
            # Determine normal vector n = (nx, ny) for perpendicular bar across taxiway
            if tx is not None and ty is not None:
                nx, ny = -ty, tx
                if ux is not None and uy is not None:
                    dot_tu = tx * ux + ty * uy
                    if abs(dot_tu) > 0.2:
                        fx, fy = (tx, ty) if dot_tu >= 0.0 else (-tx, -ty)
                    else:
                        fx, fy = ux, uy
                    facing_deg = normalize_angle(math.degrees(math.atan2(fx, fy)), 1)
            elif ux is not None and uy is not None:
                nx, ny = -uy, ux
                facing_deg = normalize_angle(math.degrees(math.atan2(ux, uy)), 1)
            else:
                nx, ny = 1.0, 0.0

            bar_aeqd: LineString | None = None
            probe = LineString(
                [
                    (hold_pt.x - 40.0 * nx, hold_pt.y - 40.0 * ny),
                    (hold_pt.x + 40.0 * nx, hold_pt.y + 40.0 * ny),
                ]
            )
            if twy_union is not None and not twy_union.is_empty and twy_union.distance(hold_pt) <= 1.0:
                clipped = probe.intersection(twy_union)
                best_seg: LineString | None = None
                best_seg_d = 2.0
                for seg in _extract_lines(clipped):
                    d_seg = seg.distance(hold_pt)
                    if d_seg <= 1.5 and 6.0 <= seg.length <= 45.0 and d_seg < best_seg_d:
                        best_seg_d = d_seg
                        best_seg = seg
                if best_seg is not None:
                    bar_aeqd = LineString([best_seg.coords[0], best_seg.coords[-1]])

            if bar_aeqd is None and has_pavement and pavement_union is not None and pavement_union.distance(hold_pt) <= 1.0:
                clipped_p = probe.intersection(pavement_union)
                best_seg_p: LineString | None = None
                best_seg_pd = 2.0
                for seg in _extract_lines(clipped_p):
                    d_seg = seg.distance(hold_pt)
                    if d_seg <= 1.5 and 3.0 <= seg.length <= 45.0 and d_seg < best_seg_pd:
                        best_seg_pd = d_seg
                        best_seg_p = seg
                if best_seg_p is not None:
                    bar_aeqd = LineString([best_seg_p.coords[0], best_seg_p.coords[-1]])

            if bar_aeqd is None:
                span_m = min(max(host_width_m, 6.0), 45.0) if host_width_m is not None else default_width_m
                half = 0.5 * span_m
                bar_aeqd = LineString(
                    [
                        (hold_pt.x - half * nx, hold_pt.y - half * ny),
                        (hold_pt.x + half * nx, hold_pt.y + half * ny),
                    ]
                )

            if has_pavement and pavement_union is not None:
                if bar_aeqd.intersects(pavement_union):
                    clipped_bar = _clip_bar_to_pavement(bar_aeqd, hold_pt, pavement_union, min_len_m=3.0)
                    if clipped_bar is None:
                        continue
                    bar_aeqd = clipped_bar
                elif (
                    has_twys
                    or (ctx.has_runways and not ctx.rwy_union_aeqd.is_empty and hold_pt.distance(ctx.rwy_union_aeqd) <= 1.0)
                    or pavement_union.distance(hold_pt) > 25.0
                ):
                    continue

            bar_wgs = project_from_aeqd(bar_aeqd, ctx.lon0, ctx.lat0)

        if bar_wgs is None or bar_wgs.is_empty:
            continue

        hs_props = clean_properties(
            {
                "airport_id": ctx.airport_id,
                "runway_id": runway_id,
                "taxiway": taxiway_ref or None,
                "kind": kind,
                "facing_deg": facing_deg,
                "source": "OSM",
            }
        )
        hs_minzoom = 13 if ctx.rank <= 2 else 14
        ft = make_geojsonl_feature(bar_wgs, hs_props, minzoom=hs_minzoom, decimals=7)
        if ft is not None:
            out.append(ft)

    return out


def _cluster_atc_towers_for_airport(
    ctx: AirportSurfaceContext,
    candidates: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    """Cluster multi-source tower candidates within 75.0 m in AEQD, gated strictly by NASR has_tower."""
    if not ctx.has_tower or not candidates:
        return []

    tower_type = ctx.tower_type or "ATCT"
    pts_aeqd = [project_to_aeqd(Point(c["lon"], c["lat"]), ctx.lon0, ctx.lat0) for c in candidates]
    m = len(candidates)
    visited = [False] * m
    out: list[dict[str, Any]] = []

    for i in range(m):
        if visited[i]:
            continue
        cluster_idxs: list[int] = []
        queue = [i]
        visited[i] = True
        while queue:
            curr = queue.pop()
            cluster_idxs.append(curr)
            p_curr = pts_aeqd[curr]
            for j in range(m):
                if not visited[j] and p_curr.distance(pts_aeqd[j]) <= 75.0:
                    visited[j] = True
                    queue.append(j)

        members = [candidates[k] for k in cluster_idxs]
        # Coordinate priority: AM_Building (0) > OSM (1) > DOF (2) > AM_Beacon (3)
        members.sort(key=lambda c: c["coord_priority"])
        best_coord_member = members[0]

        # Height priority: DOF (agl_ft / amsl_ft / oas_number) > OSM (agl_ft)
        dof_members = [c for c in members if c["source"] == "DOF" and c.get("agl_ft") is not None]
        agl_ft: int | None = None
        amsl_ft: int | None = None
        oas_number: str | None = None

        if dof_members:
            best_dof = max(dof_members, key=lambda c: c.get("agl_ft") or 0)
            agl_ft = best_dof.get("agl_ft")
            amsl_ft = best_dof.get("amsl_ft")
            oas_number = best_dof.get("oas_number")
        else:
            osm_heights = [c["agl_ft"] for c in members if c.get("agl_ft") is not None]
            if osm_heights:
                agl_ft = max(osm_heights)
            dof_any = [c for c in members if c["source"] == "DOF"]
            if dof_any:
                amsl_ft = dof_any[0].get("amsl_ft")
                oas_number = dof_any[0].get("oas_number")

        props = clean_properties(
            {
                "airport_id": ctx.airport_id,
                "tower_type": tower_type,
                "agl_ft": agl_ft,
                "amsl_ft": amsl_ft,
                "oas_number": oas_number,
                "source": best_coord_member["source"],
            }
        )
        ft = make_geojsonl_feature(
            Point(best_coord_member["lon"], best_coord_member["lat"]),
            props,
            minzoom=12,
            decimals=6,
        )
        if ft is not None:
            out.append(ft)

    return out


def build_all_surface_layers(
    *,
    airports_path: str = "data/airports.geojson",
    nasr_facilities_path: str = "data/nasr_facilities.json",
    nasr_runways_path: str = "data/nasr_runways.json",
    runways_geojsonl_path: str = "data/diagrams/runways.geojsonl",
    runways_fgb_path: str = "data/runways.fgb",
    am_aprons_path: str = "data/am_aprons_raw.geojson",
    am_taxiways_path: str = "data/am_taxiways_raw.geojson",
    am_stopways_path: str = "data/am_stopways_raw.geojson",
    am_hotspots_path: str = "data/am_hotspots_raw.geojson",
    am_windsocks_path: str = "data/am_windsocks_raw.geojson",
    am_beacons_path: str = "data/am_beacons_raw.geojson",
    am_buildings_path: str = "data/am_buildings_raw.geojson",
    dof_path: str = "data/dof_raw.geojson",
    dtpp_hotspots_path: str = "data/dtpp_hotspots_raw.geojson",
    dtpp_pavement_path: str = "data/dtpp_pavement_raw.geojson",
    dtpp_overrides_path: str = "src/dtpp/surface_overrides.json",
    osm_polygons_path: str = "data/osm_aeroways_polygons_raw.geojson",
    osm_lines_path: str = "data/osm_aeroways_lines_raw.geojson",
    osm_points_path: str = "data/osm_aeroways_points_raw.geojson",
    diagrams_dir: str = "data/diagrams",
) -> dict[str, int]:
    """Synthesize all airport surface layers and write .geojsonl files into diagrams_dir.

    `dtpp_overrides_path` points to an optional JSON config with schema:
        { "force_osm_pavement": { "<AIRPORT_ID>": { "reason": "...", "added": "YYYY-MM-DD" } } }
    Airports listed under `force_osm_pavement` skip DTPP pavement ingestion and fall back to OSM
    without affecting FAA `AM_*` layers or `dtpp_hotspots_path`.
    """
    t0 = time.perf_counter()
    os.makedirs(diagrams_dir, exist_ok=True)

    alias_to_canonical, airport_info, _ = load_airport_and_nasr_context(
        airports_path=airports_path,
        nasr_facilities_path=nasr_facilities_path,
        nasr_runways_path=nasr_runways_path,
    )

    merged_runways = _load_runways_geojsonl_or_fgb(runways_geojsonl_path, runways_fgb_path)
    runways_by_apt: dict[str, list[tuple[BaseGeometry, dict[str, Any]]]] = defaultdict(list)
    for geom, props in merged_runways:
        cid = resolve_canonical_airport_id(None, None, props.get("airport_id"), alias_to_canonical)
        if cid:
            runways_by_apt[cid].append((geom, props))

    # Build per-airport surface contexts & STRtree spatial index
    contexts: dict[str, AirportSurfaceContext] = {}
    all_cids = set(airport_info.keys()) | set(runways_by_apt.keys())
    for cid in all_cids:
        meta = airport_info.get(cid) or {}
        lon0 = meta.get("lon")
        lat0 = meta.get("lat")
        apt_rwys = runways_by_apt.get(cid) or []
        if (lon0 is None or lat0 is None) and apt_rwys:
            rep = shapely.unary_union([g for g, _ in apt_rwys]).centroid
            lon0, lat0 = float(rep.x), float(rep.y)
        if lon0 is None or lat0 is None:
            continue

        rank = int(meta.get("rank") or 5)
        longest_ft = int(meta.get("longest_runway") or 0)
        for _, rp in apt_rwys:
            r_len = rp.get("length")
            if isinstance(r_len, (int, float)) and math.isfinite(r_len) and int(r_len) > longest_ft:
                longest_ft = int(r_len)

        ctx = AirportSurfaceContext(
            airport_id=cid,
            lon0=float(lon0),
            lat0=float(lat0),
            rank=rank,
            faa_id=str(meta.get("faa_id") or "").strip(),
            icao_id=str(meta.get("icao_id") or "").strip(),
            longest_runway_ft=longest_ft,
            has_tower=bool(meta.get("has_tower", False)),
            tower_type=str(meta.get("tower_type") or "").strip().upper(),
        )
        if apt_rwys:
            rwy_polys_aeqd: list[BaseGeometry] = []
            for r_geom, r_props in apt_rwys:
                proj = _extract_polygonal(project_to_aeqd(r_geom, ctx.lon0, ctx.lat0))
                if proj is not None:
                    w_ft = r_props.get("width")
                    w_m = float(w_ft) * 0.3048 if isinstance(w_ft, (int, float)) and w_ft > 0 else None
                    ctx.runways_aeqd.append((proj, str(r_props.get("runway_id") or "").strip(), w_m))
                    rwy_polys_aeqd.append(proj)
            if rwy_polys_aeqd:
                ctx.has_runways = True
                ctx.rwy_union_aeqd = shapely.unary_union(rwy_polys_aeqd)
                ctx.core_aeqd = ctx.rwy_union_aeqd
                ctx.footprint_buffer_m = 2500.0

        contexts[cid] = ctx

    spatial_index = AirportSpatialIndex(contexts)

    def _ensure_context(cid: str, fallback_geom: BaseGeometry) -> AirportSurfaceContext:
        ctx = contexts.get(cid)
        if ctx is None:
            c = fallback_geom.centroid
            ctx = AirportSurfaceContext(airport_id=cid, lon0=float(c.x), lat0=float(c.y))
            contexts[cid] = ctx
        return ctx

    # ------------------------------------------------------------------
    # 1. FAA AM_* Primary Datasets
    # ------------------------------------------------------------------
    apron_features: list[dict[str, Any]] = []
    faa_apron_airports: set[str] = set()
    am_apron_groups: dict[tuple[str, str, str, str], list[BaseGeometry]] = defaultdict(list)
    for ft in _load_geojson_features(am_aprons_path):
        geom_dict = ft.get("geometry")
        if not geom_dict:
            continue
        poly = _extract_polygonal(shapely.force_2d(shape(geom_dict)))
        if poly is None:
            continue
        raw = ft.get("properties") or {}
        cid = resolve_canonical_airport_id(raw.get("ICAO_ID"), raw.get("FAA_ID"), None, alias_to_canonical)
        if not cid:
            continue
        ctx = _ensure_context(cid, poly)
        faa_apron_airports.add(cid)
        apron_aeqd = _extract_polygonal(project_to_aeqd(poly, ctx.lon0, ctx.lat0))
        if apron_aeqd is None:
            continue
        name_val = str(raw.get("DESIGNATOR") or "").strip()
        surf_val = str(raw.get("SURFACE") or "").strip()
        apron_oper = str(raw.get("APRON_OPER") or "").strip()
        am_apron_groups[(cid, name_val, surf_val, apron_oper)].append(apron_aeqd)

    for (cid, name_val, surf_val, apron_oper), apron_polys in am_apron_groups.items():
        ctx = contexts[cid]
        dissolved_aeqd = _extract_polygonal(shapely.unary_union(apron_polys))
        if dissolved_aeqd is None:
            continue
        simp_apron = _extract_polygonal(dissolved_aeqd.simplify(0.45, preserve_topology=True)) or dissolved_aeqd
        ctx.apron_polys_aeqd.append(simp_apron)
        poly_wgs = _extract_polygonal(project_from_aeqd(simp_apron, ctx.lon0, ctx.lat0))
        if poly_wgs is None:
            continue
        props = clean_properties(
            {
                "airport_id": cid,
                "name": name_val or None,
                "surface": surf_val or None,
                "apron_oper": apron_oper or None,
                "rank": ctx.rank,
                "source": "AM",
            }
        )
        out_ft = make_geojsonl_feature(poly_wgs, props, minzoom=11, decimals=6)
        if out_ft is not None:
            apron_features.append(out_ft)

    taxiway_features: list[dict[str, Any]] = []
    faa_twy_airports: set[str] = set()
    am_twy_groups: dict[tuple[str, str, str, str, str, str], list[BaseGeometry]] = defaultdict(list)
    for ft in _load_geojson_features(am_taxiways_path):
        geom_dict = ft.get("geometry")
        if not geom_dict:
            continue
        poly = _extract_polygonal(shapely.force_2d(shape(geom_dict)))
        if poly is None:
            continue
        raw = ft.get("properties") or {}
        faa_raw = str(raw.get("FAA_ID") or "").strip()
        icao_raw = str(raw.get("ICAO_ID") or "").strip()
        cid = resolve_canonical_airport_id(icao_raw, faa_raw, None, alias_to_canonical)
        if not cid:
            continue
        ctx = _ensure_context(cid, poly)
        faa_twy_airports.add(cid)
        desig = str(raw.get("DESIGNATOR") or "").strip()
        surf_val = str(raw.get("SURFACE") or "").strip()
        oper_val = str(raw.get("TWY_OPER") or "").strip()
        poly_aeqd = _extract_polygonal(project_to_aeqd(poly, ctx.lon0, ctx.lat0))
        if poly_aeqd is None:
            continue
        am_twy_groups[(cid, faa_raw or ctx.faa_id, icao_raw or ctx.icao_id, desig, surf_val, oper_val)].append(poly_aeqd)

    for (cid, faa_val, icao_val, desig, surf_val, oper_val), twy_polys in am_twy_groups.items():
        ctx = contexts[cid]
        dissolved_aeqd = _extract_polygonal(shapely.unary_union(twy_polys))
        if dissolved_aeqd is None:
            continue
        simp_twy = _extract_polygonal(dissolved_aeqd.simplify(0.45, preserve_topology=True)) or dissolved_aeqd
        ctx.twy_polys_aeqd.append((simp_twy, desig))
        poly_wgs = _extract_polygonal(project_from_aeqd(simp_twy, ctx.lon0, ctx.lat0))
        if poly_wgs is None:
            continue
        props = clean_properties(
            {
                "airport_id": cid,
                "faa_id": faa_val or None,
                "icao_id": icao_val or None,
                "designator": desig or None,
                "surface": surf_val or None,
                "twy_oper": oper_val or None,
                "rank": ctx.rank,
                "source": "AM",
            }
        )
        out_ft = make_geojsonl_feature(poly_wgs, props, minzoom=11, decimals=6)
        if out_ft is not None:
            taxiway_features.append(out_ft)

    stopway_features: list[dict[str, Any]] = []
    for ft in _load_geojson_features(am_stopways_path):
        geom_dict = ft.get("geometry")
        if not geom_dict:
            continue
        poly = _extract_polygonal(shapely.force_2d(shape(geom_dict)))
        if poly is None:
            continue
        raw = ft.get("properties") or {}
        cid = resolve_canonical_airport_id(raw.get("ICAO_ID"), raw.get("FAA_ID"), None, alias_to_canonical)
        if not cid:
            continue
        ctx = _ensure_context(cid, poly)
        poly_aeqd = _extract_polygonal(project_to_aeqd(poly, ctx.lon0, ctx.lat0))
        if poly_aeqd is not None:
            ctx.am_stopways_aeqd.append(poly_aeqd)
        props = clean_properties(
            {
                "airport_id": cid,
                "runway_end": raw.get("RWY_END"),
                "stp_type": raw.get("STP_TYPE"),
                "surface": raw.get("SURFACE"),
                "source": "AM",
            }
        )
        out_ft = make_geojsonl_feature(poly, props, minzoom=13, decimals=6)
        if out_ft is not None:
            stopway_features.append(out_ft)

    hotspot_features: list[dict[str, Any]] = []
    am_hotspot_airports: set[str] = set()
    for ft in _load_geojson_features(am_hotspots_path):
        geom_dict = ft.get("geometry")
        if not geom_dict:
            continue
        poly = _extract_polygonal(shapely.force_2d(shape(geom_dict)))
        if poly is None:
            continue
        raw = ft.get("properties") or {}
        cid = resolve_canonical_airport_id(raw.get("ICAO_ID"), raw.get("FAA_ID"), None, alias_to_canonical)
        raw_hot = raw.get("HOT_ID")
        if not cid or raw_hot is None:
            continue
        hot_str = str(raw_hot).strip().upper()
        if not hot_str:
            continue
        if hot_str.startswith("HS"):
            suffix = hot_str[2:].strip()
            hot_id = f"HS {suffix}" if suffix else "HS"
        else:
            try:
                hot_id = f"HS {int(float(hot_str))}"
            except ValueError:
                hot_id = f"HS {hot_str}"
        desc = str(raw.get("CS_TEXT") or "").strip()
        props = clean_properties(
            {
                "airport_id": cid,
                "hot_id": hot_id,
                "description": desc or None,
                "source": "AM",
            }
        )
        out_ft = make_geojsonl_feature(poly, props, minzoom=12, decimals=6)
        if out_ft is not None:
            hotspot_features.append(out_ft)
            am_hotspot_airports.add(cid)

    # Option 1 (AM_Hotspot > DTPP): backfill hotspots only for airports absent from FAA AM_Hotspot
    for ft in _load_geojson_features(dtpp_hotspots_path):
        geom_dict = ft.get("geometry")
        if not geom_dict:
            continue
        poly = _extract_polygonal(shapely.force_2d(shape(geom_dict)))
        if poly is None:
            continue
        raw = ft.get("properties") or {}
        cid = resolve_canonical_airport_id(raw.get("ICAO_ID"), raw.get("FAA_ID"), raw.get("airport_id"), alias_to_canonical)
        if not cid or cid in am_hotspot_airports:
            continue
        hot_id = str(raw.get("hot_id") or "").strip() or None
        desc = str(raw.get("description") or "").strip() or None
        props = clean_properties(
            {
                "airport_id": cid,
                "hot_id": hot_id,
                "description": desc,
                "source": "DTPP",
            }
        )
        out_ft = make_geojsonl_feature(poly, props, minzoom=12, decimals=6)
        if out_ft is not None:
            hotspot_features.append(out_ft)

    windsock_features: list[dict[str, Any]] = []
    am_windsock_pts_by_apt: dict[str, list[Point]] = defaultdict(list)
    am_windsock_wgs_all: list[Point] = []
    for ft in _load_geojson_features(am_windsocks_path):
        geom_dict = ft.get("geometry")
        if not geom_dict:
            continue
        g = shapely.force_2d(shape(geom_dict))
        if g.is_empty:
            continue
        pt = g if isinstance(g, Point) else g.centroid
        raw = ft.get("properties") or {}
        cid = resolve_canonical_airport_id(raw.get("ICAO_ID"), raw.get("FAA_ID"), None, alias_to_canonical)
        if not cid:
            continue
        ctx = _ensure_context(cid, pt)
        am_windsock_pts_by_apt[cid].append(project_to_aeqd(pt, ctx.lon0, ctx.lat0))
        am_windsock_wgs_all.append(pt)
        lit = str(raw.get("LIGHTING") or "").strip().upper() == "YES"
        props = {"airport_id": cid, "lit": lit, "source": "AM"}
        ws_minzoom = 13 if ctx.rank <= 2 else 14
        out_ft = make_geojsonl_feature(pt, props, minzoom=ws_minzoom, decimals=6)
        if out_ft is not None:
            windsock_features.append(out_ft)

    tower_candidates_by_apt: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for ft in _load_geojson_features(am_buildings_path):
        geom_dict = ft.get("geometry")
        if not geom_dict:
            continue
        raw = ft.get("properties") or {}
        cid = resolve_canonical_airport_id(raw.get("ICAO_ID"), raw.get("FAA_ID"), None, alias_to_canonical)
        if not cid:
            continue
        g = shapely.force_2d(shape(geom_dict))
        if g.is_empty:
            continue
        desig = str(raw.get("DESIGNATOR") or "").strip()
        if desig and _TWR_WORD_RE.search(desig):
            c = g.centroid
            tower_candidates_by_apt[cid].append(
                {
                    "lon": float(c.x),
                    "lat": float(c.y),
                    "source": "AM",
                    "coord_priority": 0,
                }
            )
        else:
            ctx = contexts.get(cid)
            if ctx is not None:
                poly = _extract_polygonal(project_to_aeqd(g, ctx.lon0, ctx.lat0))
                if isinstance(poly, Polygon):
                    ctx.terminal_exteriors_aeqd.append(LineString(poly.exterior.coords))
                elif isinstance(poly, MultiPolygon):
                    for sub in poly.geoms:
                        ctx.terminal_exteriors_aeqd.append(LineString(sub.exterior.coords))

    for ft in _load_geojson_features(am_beacons_path):
        geom_dict = ft.get("geometry")
        if not geom_dict:
            continue
        raw = ft.get("properties") or {}
        bcn_type = str(raw.get("BCN_TYPE") or "").strip()
        desig = str(raw.get("DESIGNATOR") or "").strip()
        if bcn_type not in {"05", "06"} and not (desig and _TWR_WORD_RE.search(desig)):
            continue
        cid = resolve_canonical_airport_id(raw.get("ICAO_ID"), raw.get("FAA_ID"), None, alias_to_canonical)
        if not cid:
            continue
        g = shapely.force_2d(shape(geom_dict))
        if g.is_empty:
            continue
        c = g if isinstance(g, Point) else g.centroid
        tower_candidates_by_apt[cid].append(
            {
                "lon": float(c.x),
                "lat": float(c.y),
                "source": "AM",
                "coord_priority": 3,
            }
        )

    # DOF CTRL TWR candidates
    dof_twrs = extract_dof_ctrl_towers(dof_path)
    if dof_twrs:
        dof_geoms: list[BaseGeometry] = []
        dof_valid: list[dict[str, Any]] = []
        for ft in dof_twrs:
            gd = ft.get("geometry")
            if not gd:
                continue
            g = shapely.force_2d(shape(gd))
            if not g.is_empty:
                dof_geoms.append(g if isinstance(g, Point) else g.centroid)
                dof_valid.append(ft)
        dof_apts = spatial_index.assign(dof_geoms, prefer_runway_airports=True)
        for pt, ft, cid in zip(dof_geoms, dof_valid, dof_apts):
            if not cid:
                continue
            raw = ft.get("properties") or {}
            agl_raw = raw.get("AGL")
            amsl_raw = raw.get("AMSL")
            agl_ft: int | None = None
            amsl_ft: int | None = None
            try:
                if agl_raw is not None and float(agl_raw) > 0:
                    agl_ft = int(round(float(agl_raw)))
            except TypeError, ValueError:
                pass
            try:
                if amsl_raw is not None and math.isfinite(float(amsl_raw)):
                    amsl_ft = int(round(float(amsl_raw)))
            except TypeError, ValueError:
                pass
            oas = str(raw.get("OAS_Number") or "").strip() or None
            tower_candidates_by_apt[cid].append(
                {
                    "lon": float(pt.x),
                    "lat": float(pt.y),
                    "source": "DOF",
                    "coord_priority": 2,
                    "agl_ft": agl_ft,
                    "amsl_ft": amsl_ft,
                    "oas_number": oas,
                }
            )

    # ------------------------------------------------------------------
    # 2. QLever OSM Polygons (collect aprons for AM > DTPP > OSM fusion; emit helipads & terminals)
    # ------------------------------------------------------------------
    helipad_features: list[dict[str, Any]] = []
    osm_aprons_by_apt: dict[str, list[tuple[BaseGeometry, dict[str, Any]]]] = defaultdict(list)
    raw_poly_fts = _load_geojson_features(osm_polygons_path)
    if raw_poly_fts:
        apron_t_geoms: list[BaseGeometry] = []
        apron_t_items: list[tuple[str, BaseGeometry, dict[str, Any]]] = []
        heli_geoms: list[BaseGeometry] = []
        heli_items: list[tuple[BaseGeometry, dict[str, Any]]] = []

        for ft in raw_poly_fts:
            gd = ft.get("geometry")
            if not gd:
                continue
            props = ft.get("properties") or {}
            aw = str(props.get("aeroway") or "").strip().lower()
            g = shapely.force_2d(shape(gd))
            if g.is_empty:
                continue
            if aw == "helipad":
                heli_geoms.append(g)
                heli_items.append((g, props))
            elif aw in {"apron", "terminal"}:
                apron_t_geoms.append(g)
                apron_t_items.append((aw, g, props))

        apron_t_apts = spatial_index.assign(apron_t_geoms, prefer_runway_airports=True)
        for (aw, g, props), cid in zip(apron_t_items, apron_t_apts):
            if not cid or cid not in contexts:
                continue
            ctx = contexts[cid]
            if aw == "terminal":
                poly = _extract_polygonal(project_to_aeqd(g, ctx.lon0, ctx.lat0))
                if isinstance(poly, Polygon):
                    ctx.terminal_exteriors_aeqd.append(LineString(poly.exterior.coords))
                elif isinstance(poly, MultiPolygon):
                    for sub in poly.geoms:
                        ctx.terminal_exteriors_aeqd.append(LineString(sub.exterior.coords))
            elif aw == "apron":
                if cid in faa_apron_airports:
                    continue
                if not isinstance(g, (Polygon, MultiPolygon)):
                    continue
                osm_aprons_by_apt[cid].append((g, props))

        heli_apts = spatial_index.assign(heli_geoms, prefer_runway_airports=False)
        for (g, props), cid in zip(heli_items, heli_apts):
            if not cid or cid not in contexts:
                continue
            ctx = contexts[cid]
            if isinstance(g, Point):
                pt_aeqd = project_to_aeqd(g, ctx.lon0, ctx.lat0)
                poly_aeqd = pt_aeqd.buffer(6.0, quad_segs=5)
                poly_wgs = _extract_polygonal(project_from_aeqd(poly_aeqd, ctx.lon0, ctx.lat0))
            elif isinstance(g, (Polygon, MultiPolygon)):
                poly_aeqd = _extract_polygonal(project_to_aeqd(g, ctx.lon0, ctx.lat0))
                if poly_aeqd is None:
                    continue
                simp_aeqd = _extract_polygonal(poly_aeqd.simplify(0.5, preserve_topology=True))
                poly_wgs = _extract_polygonal(project_from_aeqd(simp_aeqd, ctx.lon0, ctx.lat0)) if simp_aeqd else None
            else:
                continue
            if poly_wgs is None:
                continue
            hp_props = clean_properties(
                {
                    "airport_id": cid,
                    "ref": props.get("ref"),
                    "surface": props.get("surface"),
                    "lit": _parse_osm_lit(props.get("lit")),
                    "source": "OSM",
                }
            )
            hp_minzoom = 13 if ctx.rank <= 3 else 14
            out_ft = make_geojsonl_feature(poly_wgs, hp_props, minzoom=hp_minzoom, decimals=6)
            if out_ft is not None:
                helipad_features.append(out_ft)

    # ------------------------------------------------------------------
    # 3. QLever OSM Points & Ways (stands, gates, jetbridges, holds, stopways, windsocks, towers)
    # ------------------------------------------------------------------
    stands_by_apt: dict[str, list[tuple[BaseGeometry, dict[str, Any]]]] = defaultdict(list)
    gates_by_apt: dict[str, list[tuple[BaseGeometry, dict[str, Any]]]] = defaultdict(list)
    jb_by_apt: dict[str, list[tuple[BaseGeometry, dict[str, Any]]]] = defaultdict(list)
    holds_by_apt: dict[str, list[tuple[BaseGeometry, dict[str, Any]]]] = defaultdict(list)
    osm_stopways_by_apt: dict[str, list[tuple[BaseGeometry, dict[str, Any]]]] = defaultdict(list)
    osm_windsocks_by_apt: dict[str, list[tuple[Point, dict[str, Any]]]] = defaultdict(list)

    raw_pt_fts = _load_geojson_features(osm_points_path)
    if raw_pt_fts:
        p_geoms: list[BaseGeometry] = []
        p_items: list[tuple[str, BaseGeometry, dict[str, Any]]] = []
        for ft in raw_pt_fts:
            gd = ft.get("geometry")
            if not gd:
                continue
            props = ft.get("properties") or {}
            tag = str(props.get("tag") or props.get("aeroway") or "").strip().lower()
            if not tag:
                continue
            g = shapely.force_2d(shape(gd))
            if g.is_empty:
                continue
            p_geoms.append(g)
            p_items.append((tag, g, props))

        p_apts = spatial_index.assign(p_geoms, prefer_runway_airports=True)
        for (tag, g, props), cid in zip(p_items, p_apts):
            if not cid or cid not in contexts:
                continue
            if tag == "parking_position":
                stands_by_apt[cid].append((g, props))
            elif tag == "gate":
                gates_by_apt[cid].append((g, props))
            elif tag == "jet_bridge":
                jb_by_apt[cid].append((g, props))
            elif tag == "holding_position":
                holds_by_apt[cid].append((g, props))
            elif tag == "stopway":
                osm_stopways_by_apt[cid].append((g, props))
            elif tag == "windsock":
                pt = g if isinstance(g, Point) else g.centroid
                osm_windsocks_by_apt[cid].append((pt, props))
            elif tag in {"tower", "control_tower", "aircraft_control"}:
                pt = g if isinstance(g, Point) else g.centroid
                h_m = _parse_osm_length_m(props.get("height"))
                osm_agl = int(round(h_m * 3.28084)) if h_m is not None and h_m > 0 else None
                tower_candidates_by_apt[cid].append(
                    {
                        "lon": float(pt.x),
                        "lat": float(pt.y),
                        "source": "OSM",
                        "coord_priority": 1,
                        "agl_ft": osm_agl,
                    }
                )

    # ------------------------------------------------------------------
    # 4. QLever OSM Lines (taxiway, taxilane)
    # ------------------------------------------------------------------
    osm_twy_areas_by_apt: dict[str, list[tuple[BaseGeometry, dict[str, Any]]]] = defaultdict(list)
    osm_twy_lines_by_apt: dict[str, list[tuple[LineString, dict[str, Any]]]] = defaultdict(list)
    osm_tl_lines_by_apt: dict[str, list[tuple[LineString, dict[str, Any]]]] = defaultdict(list)

    raw_ln_fts = _load_geojson_features(osm_lines_path)
    if raw_ln_fts:
        l_geoms: list[BaseGeometry] = []
        l_items: list[tuple[str, BaseGeometry, dict[str, Any]]] = []
        for ft in raw_ln_fts:
            gd = ft.get("geometry")
            if not gd:
                continue
            props = ft.get("properties") or {}
            aw = str(props.get("aeroway") or "").strip().lower()
            if aw not in {"taxiway", "taxilane"}:
                continue
            g = shapely.force_2d(shape(gd))
            if g.is_empty:
                continue
            l_geoms.append(g)
            l_items.append((aw, g, props))

        l_apts = spatial_index.assign(l_geoms, prefer_runway_airports=True)
        for (aw, g, props), cid in zip(l_items, l_apts):
            if not cid or cid not in contexts:
                continue
            if isinstance(g, (Polygon, MultiPolygon)):
                if aw == "taxiway":
                    osm_twy_areas_by_apt[cid].append((g, props))
            else:
                for ln in _extract_lines(g):
                    if aw == "taxiway":
                        osm_twy_lines_by_apt[cid].append((ln, props))
                    else:
                        osm_tl_lines_by_apt[cid].append((ln, props))

    # ------------------------------------------------------------------
    # 4b. Resolve OSM Stopways & Ingest Option 2 DTPP Pavement (AM > DTPP > OSM)
    # ------------------------------------------------------------------
    osm_stopways_aeqd_by_apt: dict[str, list[BaseGeometry]] = {}
    for cid in sorted(osm_stopways_by_apt):
        ctx = contexts.get(cid)
        if ctx is None:
            continue
        stp_polys, stp_fts = _resolve_osm_stopways_for_airport(ctx, osm_stopways_by_apt[cid])
        if stp_polys:
            osm_stopways_aeqd_by_apt[cid] = stp_polys
        stopway_features.extend(stp_fts)

    force_osm_pavement = _load_dtpp_surface_overrides(dtpp_overrides_path, alias_to_canonical)
    logged_dtpp_overrides: set[str] = set()
    dtpp_pavement_by_airport: dict[str, BaseGeometry] = {}
    dtpp_buf_45_by_airport: dict[str, BaseGeometry] = {}
    dtpp_raw_by_apt: dict[str, list[BaseGeometry]] = defaultdict(list)
    for ft in _load_geojson_features(dtpp_pavement_path):
        geom_dict = ft.get("geometry")
        if not geom_dict:
            continue
        poly = _extract_polygonal(shapely.force_2d(shape(geom_dict)))
        if poly is None:
            continue
        raw = ft.get("properties") or {}
        cid = resolve_canonical_airport_id(raw.get("ICAO_ID"), raw.get("FAA_ID"), raw.get("airport_id"), alias_to_canonical)
        if not cid or cid in faa_apron_airports or cid in faa_twy_airports:
            continue
        if cid in force_osm_pavement:
            if cid not in logged_dtpp_overrides:
                reason = str(force_osm_pavement[cid].get("reason") or "unspecified").strip()
                added = str(force_osm_pavement[cid].get("added") or "").strip()
                suffix = f", added {added}" if added else ""
                print(f"  [DTPP override] {cid}: skipping DTPP pavement -> OSM fallback ({reason}{suffix})", flush=True)
                logged_dtpp_overrides.add(cid)
            continue
        dtpp_raw_by_apt[cid].append(poly)

    for cid in sorted(dtpp_raw_by_apt):
        polys_wgs = dtpp_raw_by_apt[cid]
        ctx = _ensure_context(cid, polys_wgs[0])
        proj_polys = [p for g in polys_wgs if (p := _extract_polygonal(project_to_aeqd(g, ctx.lon0, ctx.lat0))) is not None]
        if not proj_polys:
            continue
        dtpp_aeqd: BaseGeometry = proj_polys[0] if len(proj_polys) == 1 else shapely.unary_union(proj_polys)
        if ctx.has_runways and not ctx.rwy_union_aeqd.is_empty:
            dtpp_aeqd = dtpp_aeqd.difference(ctx.rwy_union_aeqd)
        stopways_to_sub = list(ctx.am_stopways_aeqd) + osm_stopways_aeqd_by_apt.get(cid, [])
        if stopways_to_sub:
            dtpp_aeqd = dtpp_aeqd.difference(shapely.unary_union(stopways_to_sub))
        clean_dtpp = _filter_min_area_polygonal(dtpp_aeqd, 20.0)
        if clean_dtpp is None:
            continue
        dtpp_pavement_by_airport[cid] = clean_dtpp
        ctx.apron_polys_aeqd.append(clean_dtpp)
        poly_wgs = _project_aeqd_to_snapped_wgs84(clean_dtpp, ctx.lon0, ctx.lat0)
        if poly_wgs is None:
            continue
        minzoom = 11 if ctx.rank <= 3 else 12
        dtpp_props = clean_properties(
            {
                "airport_id": cid,
                "rank": ctx.rank,
                "source": "DTPP",
            }
        )
        out_ft = make_geojsonl_feature(poly_wgs, dtpp_props, minzoom=minzoom, decimals=6)
        if out_ft is not None:
            apron_features.append(out_ft)

    # 4c. OSM Apron Fallback & Disjoint Newer-Ramp Supplement (zero slivers at DTPP airports)
    for cid in sorted(osm_aprons_by_apt):
        ctx = contexts[cid]
        minzoom = 11 if ctx.rank <= 3 else 12
        dtpp_aeqd_opt = dtpp_pavement_by_airport.get(cid)
        dtpp_buf_45 = dtpp_buf_45_by_airport.setdefault(cid, dtpp_aeqd_opt.buffer(4.5)) if dtpp_aeqd_opt is not None else None
        for g, props in osm_aprons_by_apt[cid]:
            poly_aeqd = _extract_polygonal(project_to_aeqd(g, ctx.lon0, ctx.lat0))
            if poly_aeqd is None:
                continue
            simp_aeqd = _extract_polygonal(poly_aeqd.simplify(0.6, preserve_topology=True))
            if simp_aeqd is None:
                continue
            if dtpp_aeqd_opt is not None and dtpp_buf_45 is not None:
                out_polys = _extract_disjoint_osm_supplement(simp_aeqd, dtpp_aeqd_opt, dtpp_buf_45)
            else:
                out_polys = [simp_aeqd]
            for out_poly_aeqd in out_polys:
                ctx.apron_polys_aeqd.append(out_poly_aeqd)
                poly_wgs = _project_aeqd_to_snapped_wgs84(out_poly_aeqd, ctx.lon0, ctx.lat0)
                if poly_wgs is None:
                    continue
                ap_props = clean_properties(
                    {
                        "airport_id": cid,
                        "name": props.get("name") or props.get("ref"),
                        "surface": props.get("surface"),
                        "rank": ctx.rank,
                        "source": "OSM",
                    }
                )
                out_ft = make_geojsonl_feature(poly_wgs, ap_props, minzoom=minzoom, decimals=6)
                if out_ft is not None:
                    apron_features.append(out_ft)

    # ------------------------------------------------------------------
    # 5. Per-Airport Geometric Synthesis Loop
    # ------------------------------------------------------------------
    centerline_features: list[dict[str, Any]] = []
    gate_features: list[dict[str, Any]] = []
    jetbridge_features: list[dict[str, Any]] = []
    hold_short_features: list[dict[str, Any]] = []
    tower_features: list[dict[str, Any]] = []

    active_cids = (
        set(osm_twy_areas_by_apt.keys())
        | set(osm_twy_lines_by_apt.keys())
        | set(osm_tl_lines_by_apt.keys())
        | set(stands_by_apt.keys())
        | set(gates_by_apt.keys())
        | set(jb_by_apt.keys())
        | set(holds_by_apt.keys())
        | set(osm_windsocks_by_apt.keys())
        | set(tower_candidates_by_apt.keys())
    )

    for cid in sorted(active_cids):
        ctx = contexts.get(cid)
        if ctx is None:
            continue

        # Project airport's taxiway & taxilane centerlines once into AEQD
        twy_lines_aeqd: list[LineString] = []
        tl_lines_aeqd: list[LineString] = []
        all_cl_aeqd_for_holds: list[tuple[LineString, str, float | None]] = []
        twy_line_pairs: list[tuple[LineString, LineString, dict[str, Any], float | None]] = []
        tl_line_pairs: list[tuple[LineString, LineString, dict[str, Any], float | None]] = []

        for ln_wgs, props in osm_twy_lines_by_apt.get(cid, ()):
            ln_aeqd = project_to_aeqd(ln_wgs, ctx.lon0, ctx.lat0)
            if isinstance(ln_aeqd, LineString) and ln_aeqd.length >= 0.5:
                w_m = _parse_osm_length_m(props.get("width"))
                ref = str(props.get("ref") or "").strip()
                twy_lines_aeqd.append(ln_aeqd)
                all_cl_aeqd_for_holds.append((ln_aeqd, ref, w_m))
                twy_line_pairs.append((ln_wgs, ln_aeqd, props, w_m))

        for ln_wgs, props in osm_tl_lines_by_apt.get(cid, ()):
            ln_aeqd = project_to_aeqd(ln_wgs, ctx.lon0, ctx.lat0)
            if isinstance(ln_aeqd, LineString) and ln_aeqd.length >= 0.5:
                w_m = _parse_osm_length_m(props.get("width"))
                ref = str(props.get("ref") or "").strip()
                tl_lines_aeqd.append(ln_aeqd)
                all_cl_aeqd_for_holds.append((ln_aeqd, ref, w_m))
                tl_line_pairs.append((ln_wgs, ln_aeqd, props, w_m))

        # 5a. OSM fallback / disjoint-supplement am_taxiways polygons (only for airports NOT in FAA AM_Taxiway)
        if cid not in faa_twy_airports and (cid in osm_twy_areas_by_apt or twy_line_pairs):
            by_surface: dict[str, list[BaseGeometry]] = defaultdict(list)
            def_half_w = _default_taxiway_half_width_m(ctx.longest_runway_ft)
            dtpp_aeqd_opt = dtpp_pavement_by_airport.get(cid)
            dtpp_buf_60 = dtpp_aeqd_opt.buffer(6.0) if dtpp_aeqd_opt is not None else None
            dtpp_buf_45 = dtpp_buf_45_by_airport.setdefault(cid, dtpp_aeqd_opt.buffer(4.5)) if dtpp_aeqd_opt is not None else None

            for area_wgs, props in osm_twy_areas_by_apt.get(cid, ()):
                p_aeqd = _extract_polygonal(project_to_aeqd(area_wgs, ctx.lon0, ctx.lat0))
                if p_aeqd is not None:
                    surf_key = str(props.get("surface") or "").strip()
                    by_surface[surf_key].append(p_aeqd)

            for _, ln_aeqd, props, w_m in twy_line_pairs:
                if dtpp_buf_60 is not None and ln_aeqd.length > 0.0:
                    if ln_aeqd.intersection(dtpp_buf_60).length / ln_aeqd.length >= 0.50:
                        continue
                half_w = min(max(w_m, 3.0), 40.0) * 0.5 if w_m is not None else def_half_w
                buf_poly = ln_aeqd.buffer(half_w, cap_style="round", join_style="round", quad_segs=2)
                if not buf_poly.is_empty:
                    surf_key = str(props.get("surface") or "").strip()
                    by_surface[surf_key].append(buf_poly)

            minzoom_twy = 11 if ctx.rank <= 3 else 12
            for surf_key, polys in by_surface.items():
                dissolved = shapely.unary_union(polys)
                if ctx.has_runways and not ctx.rwy_union_aeqd.is_empty:
                    dissolved = dissolved.difference(ctx.rwy_union_aeqd)
                clean_aeqd = _extract_polygonal(dissolved)
                if clean_aeqd is None:
                    continue
                simp_aeqd = _extract_polygonal(clean_aeqd.simplify(0.75, preserve_topology=True))
                if simp_aeqd is None:
                    continue
                if dtpp_aeqd_opt is not None and dtpp_buf_45 is not None:
                    out_polys = _extract_disjoint_osm_supplement(simp_aeqd, dtpp_aeqd_opt, dtpp_buf_45)
                else:
                    out_polys = [simp_aeqd]
                for out_poly_aeqd in out_polys:
                    ctx.twy_polys_aeqd.append((out_poly_aeqd, ""))
                    poly_wgs = _extract_polygonal(project_from_aeqd(out_poly_aeqd, ctx.lon0, ctx.lat0))
                    if poly_wgs is None:
                        continue
                    twy_props = clean_properties(
                        {
                            "airport_id": cid,
                            "faa_id": ctx.faa_id or None,
                            "icao_id": ctx.icao_id or None,
                            "surface": surf_key or None,
                            "rank": ctx.rank,
                            "source": "OSM",
                        }
                    )
                    out_ft = make_geojsonl_feature(poly_wgs, twy_props, minzoom=minzoom_twy, decimals=6)
                    if out_ft is not None:
                        taxiway_features.append(out_ft)

        # 5b. Gates & Jetbridges
        stand_union_aeqd: BaseGeometry | None = None
        if cid in stands_by_apt or cid in gates_by_apt or cid in jb_by_apt:
            g_fts, jb_fts, stand_union_aeqd = _solve_gates_and_jetbridges_for_airport(
                ctx,
                stands_by_apt.get(cid, []),
                gates_by_apt.get(cid, []),
                jb_by_apt.get(cid, []),
                tl_lines_aeqd,
                twy_lines_aeqd,
            )
            gate_features.extend(g_fts)
            jetbridge_features.extend(jb_fts)

        # 5c. Taxiway Centerlines (ALL airports, both AM and OSM; merge contiguous segments per attribute tuple)
        cl_groups: dict[tuple[str, str, str, float | None, bool, int], list[LineString]] = defaultdict(list)
        twy_cl_minzoom = 13 if ctx.rank <= 2 else 14
        for _, ln_aeqd, props, w_m in twy_line_pairs:
            bridge = str(props.get("bridge") or "").strip().lower() in {"yes", "viaduct"}
            desig_cl = str(props.get("ref") or "").strip()
            surf_cl = str(props.get("surface") or "").strip()
            w_round = round(w_m, 2) if w_m is not None else None
            cl_groups[(desig_cl, "taxiway", surf_cl, w_round, bridge, twy_cl_minzoom)].append(ln_aeqd)

        for _, ln_aeqd, props, w_m in tl_line_pairs:
            is_lead_in = stand_union_aeqd is not None and ln_aeqd.distance(stand_union_aeqd) <= 10.0
            bridge = str(props.get("bridge") or "").strip().lower() in {"yes", "viaduct"}
            desig_cl = str(props.get("ref") or "").strip()
            surf_cl = str(props.get("surface") or "").strip()
            w_round = round(w_m, 2) if w_m is not None else None
            kind_cl = "lead_in" if is_lead_in else "taxilane"
            cl_groups[(desig_cl, kind_cl, surf_cl, w_round, bridge, 14)].append(ln_aeqd)

        for (desig_cl, kind_cl, surf_cl, w_round, bridge, cl_mz), lines_aeqd in cl_groups.items():
            merged_geom = lines_aeqd[0] if len(lines_aeqd) == 1 else shapely.line_merge(MultiLineString(lines_aeqd))
            cl_props = clean_properties(
                {
                    "airport_id": cid,
                    "designator": desig_cl or None,
                    "kind": kind_cl,
                    "surface": surf_cl or None,
                    "width_m": w_round,
                    "bridge": bridge,
                    "source": "OSM",
                }
            )
            for seg_aeqd in _extract_lines(merged_geom):
                simp_seg = seg_aeqd.simplify(0.45, preserve_topology=True) if len(seg_aeqd.coords) > 2 else seg_aeqd
                if not isinstance(simp_seg, LineString) or len(simp_seg.coords) < 2:
                    simp_seg = seg_aeqd
                seg_wgs = project_from_aeqd(simp_seg, ctx.lon0, ctx.lat0)
                out_ft = make_geojsonl_feature(seg_wgs, cl_props, minzoom=cl_mz, decimals=6)
                if out_ft is not None:
                    centerline_features.append(out_ft)

        # 5d. Hold-Short Bars
        if cid in holds_by_apt:
            hold_short_features.extend(_solve_hold_shorts_for_airport(ctx, holds_by_apt[cid], all_cl_aeqd_for_holds))

        # 5e. OSM Windsocks (dedup within 40 m of FAA AM_Wind_Indicator)
        if cid in osm_windsocks_by_apt:
            am_pts = am_windsock_pts_by_apt.get(cid) or []
            for pt_wgs, props in osm_windsocks_by_apt[cid]:
                pt_aeqd = project_to_aeqd(pt_wgs, ctx.lon0, ctx.lat0)
                if any(pt_aeqd.distance(ap) <= 40.0 for ap in am_pts):
                    continue
                lit_bool = bool(_parse_osm_lit(props.get("lit")))
                ws_props = {"airport_id": cid, "lit": lit_bool, "source": "OSM"}
                ws_minzoom = 13 if ctx.rank <= 2 else 14
                out_ft = make_geojsonl_feature(pt_wgs, ws_props, minzoom=ws_minzoom, decimals=6)
                if out_ft is not None:
                    windsock_features.append(out_ft)

        # 5f. ATC Towers (75 m clustering, strictly gated by NASR has_tower)
        if cid in tower_candidates_by_apt:
            tower_features.extend(_cluster_atc_towers_for_airport(ctx, tower_candidates_by_apt[cid]))

    # ------------------------------------------------------------------
    # 6. Write All 11 Synthesized Surface GeoJSONL Files
    # ------------------------------------------------------------------
    layer_outputs: list[tuple[str, list[dict[str, Any]]]] = [
        ("am_aprons", apron_features),
        ("am_taxiways", taxiway_features),
        ("taxiway_centerlines", centerline_features),
        ("stopways", stopway_features),
        ("hold_shorts", hold_short_features),
        ("gates", gate_features),
        ("jetbridges", jetbridge_features),
        ("helipads", helipad_features),
        ("windsocks", windsock_features),
        ("atc_towers", tower_features),
        ("hotspots", hotspot_features),
    ]

    counts: dict[str, int] = {}
    for layer_name, feats in layer_outputs:
        out_path = os.path.join(diagrams_dir, f"{layer_name}.geojsonl")
        counts[layer_name] = write_geojsonl(feats, out_path)

    for existing_layer in ("runways", "runway_labels"):
        p = os.path.join(diagrams_dir, f"{existing_layer}.geojsonl")
        if os.path.exists(p):
            with open(p, encoding="utf-8") as f:
                counts[existing_layer] = sum(1 for ln in f if ln.strip())

    elapsed = time.perf_counter() - t0
    print(f"Built airport surface diagram layers in {elapsed:.2f}s: {counts}", flush=True)
    return counts


def main() -> None:
    build_all_surface_layers()


if __name__ == "__main__":
    main()
