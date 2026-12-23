"""Strictly local, offline, read-only QA oracle for airport surface geometry.

This module is NEVER called by CI or ``build.py``, makes zero network requests,
and NEVER emits or commits raw oracle geometries or vertex diffs. It produces
only aggregate pass/fail metrics and error deltas per airport.
"""

from __future__ import annotations

import argparse
import json
import math
import statistics
from abc import ABC, abstractmethod
from collections.abc import Iterable, Iterator, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from pyproj import Transformer
from shapely.geometry import LineString, MultiPolygon, Point, Polygon, shape
from shapely.geometry.base import BaseGeometry
from shapely.ops import transform as shapely_transform
from shapely.ops import unary_union

_BEZIER_STEPS = 10
_HOLD_SHORT_CODES = frozenset({"4", "54"})
_SUPPORTED_JEPPESEN_KINDS = frozenset({"runway", "pavement", "taxiway", "hold_short", "gate", "tower", "windsock"})


@dataclass
class OracleAirportRef:
    """Reference surface geometry for a single airport (WGS84 lon/lat)."""

    airport_id: str
    runways: list[BaseGeometry] = field(default_factory=list)
    pavements: list[BaseGeometry] = field(default_factory=list)
    taxi_edges: list[BaseGeometry] = field(default_factory=list)
    hold_shorts: list[BaseGeometry] = field(default_factory=list)
    gates: list[tuple[float, float, float | None, str]] = field(default_factory=list)
    towers: list[tuple[float, float, float | None]] = field(default_factory=list)
    windsocks: list[tuple[float, float, bool]] = field(default_factory=list)


class OracleAdapter(ABC):
    """Pluggable local-only QA oracle adapter."""

    name: str

    @abstractmethod
    def iter_airports(self, airports_filter: set[str] | None = None) -> Iterator[OracleAirportRef]:
        """Yield reference airports, optionally filtered to uppercase ICAO/FAA IDs."""


def _make_aeqd_transformers(lon0: float, lat0: float) -> tuple[Transformer, Transformer]:
    proj_str = f"+proj=aeqd +lat_0={lat0} +lon_0={lon0} +datum=WGS84 +units=m +no_defs"
    to_m = Transformer.from_crs("EPSG:4326", proj_str, always_xy=True)
    to_wgs = Transformer.from_crs(proj_str, "EPSG:4326", always_xy=True)
    return to_m, to_wgs


def _flatten_bezier_segment(
    p0: tuple[float, float],
    c0: tuple[float, float] | None,
    c1: tuple[float, float] | None,
    p1: tuple[float, float],
    steps: int = _BEZIER_STEPS,
) -> list[tuple[float, float]]:
    """Flatten a linear, quadratic, or cubic Bézier segment excluding ``p0``."""
    if p0 == p1:
        return []
    if c0 is None and c1 is None:
        return [p1]
    pts: list[tuple[float, float]] = []
    if c0 is not None and c1 is not None:
        for i in range(1, steps + 1):
            t = i / steps
            mt = 1.0 - t
            x = mt**3 * p0[0] + 3 * mt**2 * t * c0[0] + 3 * mt * t**2 * c1[0] + t**3 * p1[0]
            y = mt**3 * p0[1] + 3 * mt**2 * t * c0[1] + 3 * mt * t**2 * c1[1] + t**3 * p1[1]
            pts.append((x, y))
        return pts
    ctrl = c0 if c0 is not None else c1
    assert ctrl is not None
    for i in range(1, steps + 1):
        t = i / steps
        mt = 1.0 - t
        x = mt**2 * p0[0] + 2 * mt * t * ctrl[0] + t**2 * p1[0]
        y = mt**2 * p0[1] + 2 * mt * t * ctrl[1] + t**2 * p1[1]
        pts.append((x, y))
    return pts


def _flatten_apt_loop(nodes: list[tuple[float, float, float | None, float | None]]) -> list[tuple[float, float]]:
    """Flatten a closed apt.dat node loop with optional Bézier handles.

    Each node is ``(lon, lat, ctrl_lon, ctrl_lat)``. The control point in apt.dat
    represents the outgoing handle; the incoming handle is mirrored across the node:
    ``C_in = 2*P - C_out``.
    """
    n = len(nodes)
    if n < 2:
        return []
    coords: list[tuple[float, float]] = [(nodes[0][0], nodes[0][1])]
    for i in range(n):
        lon0, lat0, c0_lon, c0_lat = nodes[i]
        lon1, lat1, c1_lon, c1_lat = nodes[(i + 1) % n]
        p0 = (lon0, lat0)
        p1 = (lon1, lat1)
        c0 = (c0_lon, c0_lat) if (c0_lon is not None and c0_lat is not None) else None
        c1 = (2.0 * lon1 - c1_lon, 2.0 * lat1 - c1_lat) if (c1_lon is not None and c1_lat is not None) else None
        coords.extend(_flatten_bezier_segment(p0, c0, c1, p1))
    if coords[0] != coords[-1]:
        coords.append(coords[0])
    return coords


def _signed_area(ring: Sequence[tuple[float, float]]) -> float:
    if len(ring) < 3:
        return 0.0
    total = 0.0
    for i in range(len(ring) - 1):
        x1, y1 = ring[i]
        x2, y2 = ring[i + 1]
        total += x1 * y2 - x2 * y1
    return 0.5 * total


def _build_pavement_geometry(loops: list[list[tuple[float, float]]]) -> list[BaseGeometry]:
    """Assemble apt.dat CCW outer loops and CW hole loops into valid polygons."""
    if not loops:
        return []
    polys: list[Polygon] = []
    current_shell: list[tuple[float, float]] | None = None
    current_holes: list[list[tuple[float, float]]] = []

    def _flush() -> None:
        if current_shell is None or len(current_shell) < 4:
            return
        poly = Polygon(current_shell, [h for h in current_holes if len(h) >= 4])
        if not poly.is_valid:
            poly = poly.buffer(0)
        if not poly.is_empty and poly.area > 0:
            if isinstance(poly, MultiPolygon):
                polys.extend(p for p in poly.geoms if p.area > 0)
            elif isinstance(poly, Polygon):
                polys.append(poly)

    for ring in loops:
        if len(ring) < 4:
            continue
        area = _signed_area(ring)
        if current_shell is None:
            current_shell = ring
            current_holes = []
        elif area < 0:
            current_holes.append(ring)
        else:
            _flush()
            current_shell = ring
            current_holes = []
    _flush()
    return polys


def _safe_float(val: str) -> float | None:
    try:
        return float(val)
    except TypeError, ValueError:
        return None


def _build_runway_polygon(
    width_m: float,
    lat1: float,
    lon1: float,
    lat2: float,
    lon2: float,
    overrun1_m: float = 0.0,
    overrun2_m: float = 0.0,
) -> Polygon | None:
    if width_m <= 0:
        return None
    mid_lon = 0.5 * (lon1 + lon2)
    mid_lat = 0.5 * (lat1 + lat2)
    to_m, to_wgs = _make_aeqd_transformers(mid_lon, mid_lat)
    x1, y1 = to_m.transform(lon1, lat1)
    x2, y2 = to_m.transform(lon2, lat2)
    dx, dy = x2 - x1, y2 - y1
    length = math.hypot(dx, dy)
    if length < 1.0:
        return None
    ux, uy = dx / length, dy / length
    # Extend only for non-zero overruns if present; otherwise exact threshold-to-threshold
    if overrun1_m > 0:
        x1 -= ux * overrun1_m
        y1 -= uy * overrun1_m
    if overrun2_m > 0:
        x2 += ux * overrun2_m
        y2 += uy * overrun2_m
    half_w = 0.5 * width_m
    nx, ny = -uy * half_w, ux * half_w
    poly_m = Polygon(
        [
            (x1 + nx, y1 + ny),
            (x2 + nx, y2 + ny),
            (x2 - nx, y2 - ny),
            (x1 - nx, y1 - ny),
            (x1 + nx, y1 + ny),
        ]
    )
    return shapely_transform(to_wgs.transform, poly_m)


class XPlaneAptDatAdapter(OracleAdapter):
    """Streaming ``apt.dat`` 12.00 parser for local-only QA evaluation."""

    name = "xplane"

    def __init__(self, apt_dat_path: str | Path) -> None:
        self.apt_dat_path = Path(apt_dat_path)
        if not self.apt_dat_path.is_file():
            raise FileNotFoundError(f"X-Plane apt.dat not found: {self.apt_dat_path}")

    def iter_airports(self, airports_filter: set[str] | None = None) -> Iterator[OracleAirportRef]:
        norm_filter = {code.upper() for code in airports_filter} if airports_filter else None

        in_airport = False
        header_id = ""
        meta_ids: dict[str, str] = {}
        ref: OracleAirportRef | None = None

        # Active polygon / line state
        mode: str | None = None  # "pavement" | "linear"
        active_loops: list[list[tuple[float, float]]] = []
        active_nodes: list[tuple[float, float, float | None, float | None]] = []
        active_line_codes: set[str] = set()

        # Taxiway routing network (1201 / 1202)
        taxi_nodes: dict[str, tuple[float, float]] = {}
        taxi_edges_raw: list[tuple[str, str]] = []

        def _flush_active_shape() -> None:
            nonlocal mode, active_loops, active_nodes, active_line_codes
            if ref is None or mode is None:
                mode = None
                active_loops = []
                active_nodes = []
                active_line_codes = set()
                return
            if mode == "pavement":
                if active_nodes:
                    active_loops.append(_flatten_apt_loop(active_nodes))
                ref.pavements.extend(_build_pavement_geometry(active_loops))
            elif mode == "linear":
                if active_nodes and (active_line_codes & _HOLD_SHORT_CODES):
                    coords = [(n[0], n[1]) for n in active_nodes]
                    if len(coords) >= 2:
                        ref.hold_shorts.append(LineString(coords))
            mode = None
            active_loops = []
            active_nodes = []
            active_line_codes = set()

        def _resolve_airport_id() -> str:
            return (meta_ids.get("icao") or meta_ids.get("faa") or header_id).upper()

        def _matches_filter() -> bool:
            if norm_filter is None:
                return True
            candidates = {header_id.upper()}
            for v in meta_ids.values():
                if v:
                    candidates.add(v.upper())
            return bool(candidates & norm_filter)

        def _finalize_airport() -> OracleAirportRef | None:
            nonlocal ref
            if not in_airport or ref is None:
                return None
            _flush_active_shape()
            if not _matches_filter():
                ref = None
                return None
            ref.airport_id = _resolve_airport_id()
            for start_id, end_id in taxi_edges_raw:
                n1 = taxi_nodes.get(start_id)
                n2 = taxi_nodes.get(end_id)
                if n1 is not None and n2 is not None and n1 != n2:
                    ref.taxi_edges.append(LineString([n1, n2]))
            finished = ref
            ref = None
            return finished

        with self.apt_dat_path.open("r", encoding="utf-8", errors="replace") as fh:
            for raw_line in fh:
                line = raw_line.strip()
                if not line or line.startswith("##"):
                    continue
                parts = line.split()
                code = parts[0]

                # New airport header (1=land, 16=seaplane, 17=heliport)
                if code in {"1", "16", "17"} and len(parts) >= 5:
                    finished = _finalize_airport()
                    if finished is not None:
                        yield finished
                    in_airport = True
                    header_id = parts[4].upper()
                    meta_ids = {}
                    taxi_nodes = {}
                    taxi_edges_raw = []
                    ref = OracleAirportRef(airport_id=header_id)
                    continue

                if not in_airport or ref is None:
                    continue

                if code == "1302" and len(parts) >= 3:
                    key = parts[1].lower()
                    val = " ".join(parts[2:]).strip()
                    if key in {"icao_code", "icao_id"}:
                        meta_ids["icao"] = val.upper()
                    elif key in {"faa_code", "faa_id"}:
                        meta_ids["faa"] = val.upper()
                    continue

                # Close any active 110/120 shape when a non-node row arrives
                if code not in {"111", "112", "113", "114", "115", "116"}:
                    _flush_active_shape()

                if code == "110":
                    mode = "pavement"
                    active_loops = []
                    active_nodes = []
                    active_line_codes = set()
                elif code == "120":
                    mode = "linear"
                    active_loops = []
                    active_nodes = []
                    active_line_codes = set()
                elif code in {"111", "112", "113", "114", "115", "116"} and mode is not None:
                    if len(parts) < 3:
                        continue
                    lat = _safe_float(parts[1])
                    lon = _safe_float(parts[2])
                    if lat is None or lon is None:
                        continue
                    is_bezier = code in {"112", "114", "116"}
                    is_close = code in {"113", "114"}
                    is_end = code in {"115", "116"}
                    idx = 3
                    c_lon: float | None = None
                    c_lat: float | None = None
                    if is_bezier and len(parts) >= 5:
                        c_lat = _safe_float(parts[3])
                        c_lon = _safe_float(parts[4])
                        idx = 5
                    if mode == "linear" and idx < len(parts):
                        for tok in parts[idx:]:
                            active_line_codes.add(tok)
                    active_nodes.append((lon, lat, c_lon, c_lat))
                    if is_close:
                        if mode == "pavement":
                            active_loops.append(_flatten_apt_loop(active_nodes))
                            active_nodes = []
                        elif mode == "linear":
                            if active_line_codes & _HOLD_SHORT_CODES and len(active_nodes) >= 2:
                                coords = [(n[0], n[1]) for n in active_nodes]
                                coords.append(coords[0])
                                ref.hold_shorts.append(LineString(coords))
                            active_nodes = []
                            active_line_codes = set()
                    elif is_end and mode == "linear":
                        if active_line_codes & _HOLD_SHORT_CODES and len(active_nodes) >= 2:
                            ref.hold_shorts.append(LineString([(n[0], n[1]) for n in active_nodes]))
                        active_nodes = []
                        active_line_codes = set()
                elif code == "100" and len(parts) >= 22:
                    width_m = _safe_float(parts[1])
                    lat1 = _safe_float(parts[9])
                    lon1 = _safe_float(parts[10])
                    overrun1 = _safe_float(parts[12]) or 0.0
                    lat2 = _safe_float(parts[18])
                    lon2 = _safe_float(parts[19])
                    overrun2 = _safe_float(parts[21]) or 0.0
                    if None not in (width_m, lat1, lon1, lat2, lon2):
                        poly = _build_runway_polygon(
                            float(width_m),  # type: ignore[arg-type]
                            float(lat1),  # type: ignore[arg-type]
                            float(lon1),  # type: ignore[arg-type]
                            float(lat2),  # type: ignore[arg-type]
                            float(lon2),  # type: ignore[arg-type]
                            overrun1,
                            overrun2,
                        )
                        if poly is not None:
                            ref.runways.append(poly)
                elif code == "1201" and len(parts) >= 5:
                    lat = _safe_float(parts[1])
                    lon = _safe_float(parts[2])
                    node_id = parts[4]
                    if lat is not None and lon is not None:
                        taxi_nodes[node_id] = (lon, lat)
                elif code == "1202" and len(parts) >= 5:
                    edge_type = parts[4].lower()
                    if edge_type.startswith("taxiway"):
                        taxi_edges_raw.append((parts[1], parts[2]))
                elif code == "1300" and len(parts) >= 6:
                    lat = _safe_float(parts[1])
                    lon = _safe_float(parts[2])
                    heading = _safe_float(parts[3])
                    gate_ref = " ".join(parts[6:]) if len(parts) > 6 else ""
                    if lat is not None and lon is not None:
                        ref.gates.append((lon, lat, heading, gate_ref))
                elif code == "14" and len(parts) >= 4:
                    lat = _safe_float(parts[1])
                    lon = _safe_float(parts[2])
                    height_ft = _safe_float(parts[3])
                    if lat is not None and lon is not None:
                        ref.towers.append((lon, lat, height_ft))
                elif code == "19" and len(parts) >= 4:
                    lat = _safe_float(parts[1])
                    lon = _safe_float(parts[2])
                    lit = parts[3] == "1"
                    if lat is not None and lon is not None:
                        ref.windsocks.append((lon, lat, lit))
                # All other XP12 row codes (e.g. 1205, 1301, 1402, 1500, 1501, 1502) are skipped cleanly.

        finished = _finalize_airport()
        if finished is not None:
            yield finished


class JeppesenLocalAdapter(OracleAdapter):
    """Pluggable local-only adapter for user-supplied licensed GeoJSON files.

    Expects a local directory containing ``<AIRPORT_ID>.geojson`` files whose
    features carry ``properties.kind`` in
    ``{"runway", "pavement", "taxiway", "hold_short", "gate", "tower", "windsock"}``.
    No network access or proprietary binary parsing is performed.
    """

    name = "jeppesen"

    def __init__(self, oracle_dir: str | Path) -> None:
        self.oracle_dir = Path(oracle_dir)
        if not self.oracle_dir.is_dir():
            raise FileNotFoundError(f"Local Jeppesen oracle directory not found: {self.oracle_dir}")
        self._files = sorted(self.oracle_dir.glob("*.geojson"))
        if not self._files:
            raise ValueError(f"Local Jeppesen oracle directory contains no .geojson files: {self.oracle_dir}")

    def iter_airports(self, airports_filter: set[str] | None = None) -> Iterator[OracleAirportRef]:
        norm_filter = {code.upper() for code in airports_filter} if airports_filter else None
        for path in self._files:
            airport_id = path.stem.upper()
            if norm_filter is not None and airport_id not in norm_filter:
                continue
            data = json.loads(path.read_text(encoding="utf-8"))
            ref = OracleAirportRef(airport_id=airport_id)
            for feat in data.get("features", []):
                props = feat.get("properties") or {}
                kind = str(props.get("kind", "")).lower()
                geom_dict = feat.get("geometry")
                if not geom_dict or kind not in _SUPPORTED_JEPPESEN_KINDS:
                    continue
                geom = shape(geom_dict)
                if kind == "runway":
                    ref.runways.append(geom)
                elif kind == "pavement":
                    ref.pavements.append(geom)
                elif kind == "taxiway":
                    ref.taxi_edges.append(geom)
                elif kind == "hold_short":
                    ref.hold_shorts.append(geom)
                elif kind == "gate" and isinstance(geom, Point):
                    heading = _safe_float(str(props.get("heading_deg"))) if props.get("heading_deg") is not None else None
                    ref.gates.append((geom.x, geom.y, heading, str(props.get("ref", ""))))
                elif kind == "tower" and isinstance(geom, Point):
                    height_ft = _safe_float(str(props.get("height_ft"))) if props.get("height_ft") is not None else None
                    ref.towers.append((geom.x, geom.y, height_ft))
                elif kind == "windsock" and isinstance(geom, Point):
                    ref.windsocks.append((geom.x, geom.y, bool(props.get("lit", False))))
            yield ref


def _load_geojsonl_by_airport(path: Path) -> dict[str, list[dict[str, Any]]]:
    grouped: dict[str, list[dict[str, Any]]] = {}
    if not path.is_file():
        return grouped
    with path.open("r", encoding="utf-8") as fh:
        for line in fh:
            line = line.strip()
            if not line:
                continue
            feat = json.loads(line)
            props = feat.get("properties") or {}
            airport_id = str(props.get("airport_id") or props.get("icao") or props.get("ident") or "").upper()
            if not airport_id:
                continue
            grouped.setdefault(airport_id, []).append(feat)
    return grouped


def _project_geoms(geoms: Iterable[BaseGeometry], to_m: Transformer) -> list[BaseGeometry]:
    out: list[BaseGeometry] = []
    for g in geoms:
        if g.is_empty:
            continue
        pg = shapely_transform(to_m.transform, g)
        if not pg.is_valid:
            pg = pg.buffer(0)
        if not pg.is_empty:
            out.append(pg)
    return out


def _area_metrics(ours: list[BaseGeometry], oracle: list[BaseGeometry]) -> tuple[float | None, float | None, float | None]:
    """Return ``(iou, recall, precision)`` in projected meters."""
    if not oracle and not ours:
        return None, None, None
    u_oracle = unary_union(oracle) if oracle else Polygon()
    u_ours = unary_union(ours) if ours else Polygon()
    a_oracle = u_oracle.area
    a_ours = u_ours.area
    if a_oracle <= 0:
        return None, None, None
    if a_ours <= 0:
        return 0.0, 0.0, 0.0
    inter = u_ours.intersection(u_oracle).area
    union = a_ours + a_oracle - inter
    iou = inter / union if union > 0 else 0.0
    recall = inter / a_oracle
    precision = inter / a_ours
    return round(iou, 4), round(recall, 4), round(precision, 4)


def _centerline_in_oracle_b2(centerlines: list[BaseGeometry], oracle_surface: BaseGeometry) -> float | None:
    if not centerlines or oracle_surface.is_empty:
        return None
    buf = oracle_surface.buffer(2.0)
    total_len = 0.0
    inside_len = 0.0
    for line in centerlines:
        if line.length <= 0:
            continue
        total_len += line.length
        inside_len += line.intersection(buf).length
    if total_len <= 0:
        return None
    return round(inside_len / total_len, 4)


def _hold_short_median_err(ours_hs: list[BaseGeometry], oracle_hs: list[BaseGeometry]) -> float | None:
    if not ours_hs or not oracle_hs:
        return None
    oracle_union = unary_union(oracle_hs)
    dists = [g.centroid.distance(oracle_union) for g in ours_hs if not g.is_empty]
    if not dists:
        return None
    return round(float(statistics.median(dists)), 2)


def _tower_offset_m(
    ours_towers: list[Point],
    oracle_towers: list[Point],
) -> float | None:
    if not ours_towers or not oracle_towers:
        return None
    return round(min(t1.distance(t2) for t1 in ours_towers for t2 in oracle_towers), 2)


def _infer_pavement_source(
    aprons_feats: list[dict[str, Any]],
    taxiways_feats: list[dict[str, Any]],
    georef_entry: dict[str, Any] | None,
) -> str:
    sources = {str((f.get("properties") or {}).get("source", "")).upper() for f in (aprons_feats + taxiways_feats)}
    for src in ("AM", "DTPP", "OSM"):
        if src in sources:
            return src
    if georef_entry:
        return "DTPP"
    return "OSM"


def _classify_triage(
    runway_iou: float | None,
    pavement_iou: float | None,
    pavement_recall: float | None,
    pavement_precision: float | None,
    centerline_in_oracle_b2: float | None,
) -> str:
    if runway_iou is not None and runway_iou < 0.50:
        return "pavement_alignment_error"
    if pavement_iou is not None and pavement_iou < 0.50:
        if centerline_in_oracle_b2 is not None and centerline_in_oracle_b2 >= 0.80:
            return "pavement_alignment_error"
        if (
            pavement_recall is not None
            and pavement_precision is not None
            and ((pavement_precision >= 0.80 and pavement_recall < 0.50) or (pavement_recall >= 0.80 and pavement_precision < 0.50))
        ):
            return "stale_or_incomplete_surface"
        return "pavement_alignment_error"
    if centerline_in_oracle_b2 is not None and centerline_in_oracle_b2 < 0.70:
        return "osm_centerline_error"
    return "ok"


def _origin_for_airport(ref: OracleAirportRef) -> tuple[float, float] | None:
    for g in (*ref.runways, *ref.pavements, *ref.taxi_edges, *ref.hold_shorts):
        if not g.is_empty:
            c = g.centroid
            return (c.x, c.y)
    if ref.towers:
        return (ref.towers[0][0], ref.towers[0][1])
    if ref.gates:
        return (ref.gates[0][0], ref.gates[0][1])
    if ref.windsocks:
        return (ref.windsocks[0][0], ref.windsocks[0][1])
    return None


def evaluate_against_oracle(
    oracle_airports: Iterable[OracleAirportRef],
    diagrams_dir: str | Path = "data/diagrams",
    georef_path: str | Path = "data/dtpp_georef.json",
    airports_filter: set[str] | None = None,
) -> dict[str, Any]:
    """Compare built ``data/diagrams/*.geojsonl`` against oracle references.

    Returns an aggregate-only report dict containing NO raw oracle coordinates
    or geometries.
    """
    ddir = Path(diagrams_dir)
    layers = {
        name: _load_geojsonl_by_airport(ddir / f"{name}.geojsonl")
        for name in (
            "runways",
            "am_aprons",
            "am_taxiways",
            "taxiway_centerlines",
            "hold_shorts",
            "gates",
            "atc_towers",
            "windsocks",
        )
    }

    georef_data: dict[str, Any] = {}
    gpath = Path(georef_path)
    if gpath.is_file():
        loaded = json.loads(gpath.read_text(encoding="utf-8"))
        if isinstance(loaded, dict):
            georef_data = {str(k).upper(): v for k, v in loaded.items()}

    oracle_map: dict[str, OracleAirportRef] = {}
    norm_filter = {code.upper() for code in airports_filter} if airports_filter else None
    for ref in oracle_airports:
        aid = ref.airport_id.upper()
        if norm_filter is not None and aid not in norm_filter:
            continue
        oracle_map[aid] = ref

    all_ids = set(oracle_map.keys())
    if norm_filter is not None:
        all_ids |= norm_filter
    else:
        for layer_map in layers.values():
            all_ids |= set(layer_map.keys())

    results: list[dict[str, Any]] = []
    triage_counts: dict[str, int] = {}

    for aid in sorted(all_ids):
        aprons_feats = layers["am_aprons"].get(aid, [])
        taxiways_feats = layers["am_taxiways"].get(aid, [])
        pavement_source = _infer_pavement_source(aprons_feats, taxiways_feats, georef_data.get(aid))

        ref = oracle_map.get(aid)
        if ref is None:
            triage_counts["missing_in_oracle"] = triage_counts.get("missing_in_oracle", 0) + 1
            results.append(
                {
                    "airport_id": aid,
                    "pavement_source": pavement_source,
                    "runway_iou": None,
                    "pavement_iou": None,
                    "pavement_recall": None,
                    "pavement_precision": None,
                    "centerline_in_oracle_b2": None,
                    "hold_short_median_err_m": None,
                    "tower_offset_m": None,
                    "windsock_count_delta": None,
                    "gate_count_delta": None,
                    "triage": "missing_in_oracle",
                }
            )
            continue

        origin = _origin_for_airport(ref)
        if origin is None:
            triage_counts["missing_in_oracle"] = triage_counts.get("missing_in_oracle", 0) + 1
            results.append(
                {
                    "airport_id": aid,
                    "pavement_source": pavement_source,
                    "runway_iou": None,
                    "pavement_iou": None,
                    "pavement_recall": None,
                    "pavement_precision": None,
                    "centerline_in_oracle_b2": None,
                    "hold_short_median_err_m": None,
                    "tower_offset_m": None,
                    "windsock_count_delta": len(layers["windsocks"].get(aid, [])) - len(ref.windsocks),
                    "gate_count_delta": len(layers["gates"].get(aid, [])) - len(ref.gates),
                    "triage": "missing_in_oracle",
                }
            )
            continue

        to_m, _ = _make_aeqd_transformers(origin[0], origin[1])

        def _layer_geoms(layer_name: str) -> list[BaseGeometry]:
            return _project_geoms(
                (shape(f["geometry"]) for f in layers[layer_name].get(aid, []) if f.get("geometry")),
                to_m,
            )

        ours_rwy = _layer_geoms("runways")
        ours_pav = _layer_geoms("am_aprons") + _layer_geoms("am_taxiways")
        ours_cl = _layer_geoms("taxiway_centerlines")
        ours_hs = _layer_geoms("hold_shorts")
        ours_towers = [g.centroid for g in _layer_geoms("atc_towers")]

        oracle_rwy = _project_geoms(ref.runways, to_m)
        oracle_pav = _project_geoms(ref.pavements, to_m)
        oracle_hs = _project_geoms(ref.hold_shorts, to_m)
        oracle_towers = [Point(*to_m.transform(lon, lat)) for lon, lat, _ in ref.towers]

        rwy_iou, _, _ = _area_metrics(ours_rwy, oracle_rwy)
        pav_iou, pav_recall, pav_precision = _area_metrics(ours_pav, oracle_pav)
        oracle_surface = unary_union(oracle_pav + oracle_rwy) if (oracle_pav or oracle_rwy) else Polygon()
        cl_b2 = _centerline_in_oracle_b2(ours_cl, oracle_surface)
        hs_err = _hold_short_median_err(ours_hs, oracle_hs)
        twr_err = _tower_offset_m(ours_towers, oracle_towers)
        ws_delta = len(layers["windsocks"].get(aid, [])) - len(ref.windsocks)
        gate_delta = len(layers["gates"].get(aid, [])) - len(ref.gates)

        triage = _classify_triage(rwy_iou, pav_iou, pav_recall, pav_precision, cl_b2)
        triage_counts[triage] = triage_counts.get(triage, 0) + 1

        results.append(
            {
                "airport_id": aid,
                "pavement_source": pavement_source,
                "runway_iou": rwy_iou,
                "pavement_iou": pav_iou,
                "pavement_recall": pav_recall,
                "pavement_precision": pav_precision,
                "centerline_in_oracle_b2": cl_b2,
                "hold_short_median_err_m": hs_err,
                "tower_offset_m": twr_err,
                "windsock_count_delta": ws_delta,
                "gate_count_delta": gate_delta,
                "triage": triage,
            }
        )

    hard_failures = sum(triage_counts.get(k, 0) for k in ("pavement_alignment_error", "osm_centerline_error"))
    return {
        "summary": {
            "total_airports": len(results),
            "hard_failures": hard_failures,
            "triage_counts": triage_counts,
        },
        "airports": results,
    }


def _format_summary_table(report: dict[str, Any], top_n: int = 20) -> str:
    rows = report["airports"]
    severity = {
        "pavement_alignment_error": 0,
        "osm_centerline_error": 1,
        "stale_or_incomplete_surface": 2,
        "missing_in_oracle": 3,
        "ok": 4,
    }
    ordered = sorted(rows, key=lambda r: (severity.get(r["triage"], 5), r["pavement_iou"] if r["pavement_iou"] is not None else -1.0))
    lines = [f"{'AIRPORT':<8} {'SRC':<5} {'RWY_IOU':>7} {'PAV_IOU':>7} {'REC':>6} {'PREC':>6} {'CL_B2':>6} {'HS_M':>6} {'TWR_M':>6} TRIAGE"]
    for r in ordered[: max(top_n, 0)]:
        fmt = lambda v: f"{v:.3f}" if isinstance(v, float) else "  -  "  # noqa: E731
        lines.append(
            f"{r['airport_id']:<8} {r['pavement_source']:<5} "
            f"{fmt(r['runway_iou']):>7} {fmt(r['pavement_iou']):>7} "
            f"{fmt(r['pavement_recall']):>6} {fmt(r['pavement_precision']):>6} "
            f"{fmt(r['centerline_in_oracle_b2']):>6} {fmt(r['hold_short_median_err_m']):>6} "
            f"{fmt(r['tower_offset_m']):>6} {r['triage']}"
        )
    return "\n".join(lines)


def _build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(description="Local-only pluggable QA oracle evaluator (offline, read-only).")
    p.add_argument("--oracle", choices=("xplane", "jeppesen"), required=True)
    p.add_argument("--oracle-path", required=True, help="Path to local apt.dat file or Jeppesen GeoJSON directory.")
    p.add_argument("--diagrams-dir", default="data/diagrams")
    p.add_argument("--georef", default="data/dtpp_georef.json")
    p.add_argument("--airports", default=None, help="Optional comma-separated airport IDs (e.g. KOAK,KSQL).")
    p.add_argument("--out", default="data/qa_oracle_report.json")
    p.add_argument("--fail-on-error", action="store_true")
    p.add_argument("--top", type=int, default=20)
    return p


def main(argv: Sequence[str] | None = None) -> int:
    args = _build_parser().parse_args(argv)
    airports_filter = {s.strip().upper() for s in args.airports.split(",") if s.strip()} if args.airports else None
    adapter: OracleAdapter
    if args.oracle == "xplane":
        adapter = XPlaneAptDatAdapter(args.oracle_path)
    else:
        adapter = JeppesenLocalAdapter(args.oracle_path)

    report = evaluate_against_oracle(
        adapter.iter_airports(airports_filter=airports_filter),
        diagrams_dir=args.diagrams_dir,
        georef_path=args.georef,
        airports_filter=airports_filter,
    )
    out_path = Path(args.out)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(report, indent=2), encoding="utf-8")
    print(_format_summary_table(report, top_n=args.top))
    if args.fail_on_error and report["summary"]["hard_failures"] > 0:
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
