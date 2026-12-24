"""Generate a Markdown alignment & extraction report (and optional 6-panel PNG) for FAA d-TPP APDs."""

from __future__ import annotations

import argparse
import datetime
import json
import math
import re
import statistics
from collections import defaultdict
from pathlib import Path
from typing import Any

import numpy as np
import shapely
from PIL import Image, ImageDraw
from shapely import STRtree
from shapely.affinity import translate
from shapely.geometry import LineString, MultiLineString, MultiPolygon, Point, Polygon, box, shape
from shapely.geometry.base import BaseGeometry

from src.diagrams import project_from_aeqd, project_to_aeqd
from src.dtpp import (
    DTPP_CACHE_DIR,
    DTPP_GEOREF_PATH,
    DTPP_MANIFEST_NAME,
    DTPP_PDFS_DIRNAME,
    RGB_BLACK,
    RGB_PAVEMENT_GRAY,
)
from src.dtpp.georef import (
    _MAX_MEDIAN_EDGE_ERR_M,
    _MIN_RUNWAY_IOU,
    _MIN_WIDTH_NORMALIZED_IOU,
    AirportRef,
    apply_affine_geom,
    apply_affine_pt,
    load_runway_refs,
)
from src.dtpp.pdf_stream import extract_page_vectors

DEFAULT_REPORT_PATH = Path("reports/dtpp_report.md")
DEFAULT_EXAMPLES_PATH = Path("reports/dtpp_alignment_examples.png")
DEFAULT_HOTSPOTS_RAW_PATH = Path("data/dtpp_hotspots_raw.geojson")
DEFAULT_PAVEMENT_RAW_PATH = Path("data/dtpp_pavement_raw.geojson")
DEFAULT_RUNWAYS_PATH = Path("data/diagrams/runways.geojsonl")
DEFAULT_AIRPORTS_PATH = Path("data/airports.geojson")
DEFAULT_OSM_LINES_PATH = Path("data/osm_aeroways_lines_raw.geojson")
DEFAULT_OSM_POLYGONS_PATH = Path("data/osm_aeroways_polygons_raw.geojson")

UNPAVED_SURFACES = frozenset({"grass", "dirt", "gravel", "unpaved", "turf", "compacted", "ground"})
DEFECT_BUCKETS = (
    "georef_bug",
    "joint_rigid_shift",
    "parallel_taxiway_offset",
    "missing_in_dtpp",
    "edge_width_or_minor",
    "military_no_pavement",
)
ERROR_PANEL_W = 640
ERROR_PANEL_H = 480
ERROR_LEGEND_H = 22
ERROR_IMAGES_SUBDIR = "errors"
ERROR_IMAGE_BUCKETS: tuple[str, ...] = (
    "georef_bug",
    "joint_rigid_shift",
    "parallel_taxiway_offset",
)
_XMP_CREATE_DATE_RE = re.compile(rb'xmp:CreateDate>([^<]+)<|xmp:CreateDate="([^"]+)"')
_SHIFT_GRID_RANGE = range(-30, 31, 3)


def _cycle_to_iso_date(cycle: str | None) -> str:
    """Convert a 4-digit d-TPP YYCC cycle code (e.g. '2612') into a deterministic ISO date string."""
    if not cycle or len(cycle) != 4 or not cycle.isdigit():
        return "unknown"
    yy = int(cycle[:2])
    cc = int(cycle[2:])
    if cc < 1 or cc > 14:
        return "unknown"
    year = 2000 + yy
    # Anchor: 2024-01-25 is cycle 2401; every cycle is 28 days.
    anchor = datetime.date(2024, 1, 25)
    # Find the first 28-day cycle date falling in `year`.
    jan1 = datetime.date(year, 1, 1)
    delta_days = (jan1 - anchor).days
    cycles_from_anchor = math.ceil(delta_days / 28.0)
    first_in_year = anchor + datetime.timedelta(days=cycles_from_anchor * 28)
    target = first_in_year + datetime.timedelta(days=(cc - 1) * 28)
    return target.isoformat()


def _percentile(sorted_vals: list[float], pct: float) -> float:
    if not sorted_vals:
        return 0.0
    if len(sorted_vals) == 1:
        return sorted_vals[0]
    k = (len(sorted_vals) - 1) * (pct / 100.0)
    f = math.floor(k)
    c = math.ceil(k)
    if f == c:
        return sorted_vals[int(k)]
    return sorted_vals[f] * (c - k) + sorted_vals[c] * (k - f)


def _fmt_opt(val: float | int | None, fmt: str = ".4f") -> str:
    if val is None:
        return "—"
    return format(val, fmt)


def _load_json(path: Path) -> dict[str, Any]:
    if not path.exists():
        return {}
    return json.loads(path.read_text(encoding="utf-8"))


def _count_geojson_features(path: Path) -> tuple[int, int]:
    """Return (feature_count, distinct_airport_count) for a GeoJSON FeatureCollection."""
    if not path.exists():
        return 0, 0
    data = json.loads(path.read_text(encoding="utf-8"))
    feats = data.get("features") or []
    apts = {str(f.get("properties", {}).get("airport_id") or "") for f in feats if f.get("properties", {}).get("airport_id")}
    return len(feats), len(apts)


def _rgb_dist(c1: tuple[float, float, float], c2: tuple[float, float, float]) -> float:
    return math.sqrt(sum((a - b) ** 2 for a, b in zip(c1, c2, strict=True)))


def _point_in_any_box(x: float, y: float, boxes: list[tuple[float, ...]]) -> bool:
    return any(b[0] <= x <= b[2] and b[1] <= y <= b[3] for b in boxes if len(b) == 4)


def _iter_polys(geom: Any) -> list[Polygon]:
    if geom is None or geom.is_empty:
        return []
    if not geom.is_valid:
        geom = shapely.make_valid(geom)
    if isinstance(geom, Polygon):
        return [geom] if geom.area > 0.0 else []
    if isinstance(geom, MultiPolygon):
        return [p for p in geom.geoms if not p.is_empty and p.area > 0.0]
    if hasattr(geom, "geoms"):
        out: list[Polygon] = []
        for sub in geom.geoms:
            out.extend(_iter_polys(sub))
        return out
    return []


def _iter_lines(geom: Any) -> list[LineString]:
    if geom is None or geom.is_empty:
        return []
    if isinstance(geom, LineString):
        return [geom] if len(geom.coords) >= 2 and geom.length > 0.0 else []
    if isinstance(geom, MultiLineString):
        return [ln for ln in geom.geoms if len(ln.coords) >= 2 and ln.length > 0.0]
    if hasattr(geom, "geoms"):
        out: list[LineString] = []
        for sub in geom.geoms:
            out.extend(_iter_lines(sub))
        return out
    return []


def _is_unpaved_surface(props: dict[str, Any] | None) -> bool:
    if not props:
        return False
    surf = str(props.get("surface") or "").strip().lower()
    return surf in UNPAVED_SURFACES


def _read_xmp_create_date(pdf_path: Path) -> str | None:
    """Fast informational extraction of `xmp:CreateDate` (YYYY-MM-DD) from raw PDF bytes."""
    if not pdf_path.exists():
        return None
    try:
        data = pdf_path.read_bytes()
    except OSError:
        return None
    m = _XMP_CREATE_DATE_RE.search(data)
    if not m:
        return None
    raw = (m.group(1) or m.group(2)).decode("utf-8", errors="ignore").strip()
    return raw[:10] if len(raw) >= 10 else (raw or None)


def _sample_lines_xy(geom: BaseGeometry | None, step_m: float) -> list[tuple[float, float]]:
    pts: list[tuple[float, float]] = []
    if geom is None or geom.is_empty:
        return pts
    step = max(step_m, 0.5)
    for ln in _iter_lines(geom):
        n = max(2, int(math.ceil(ln.length / step)) + 1)
        for dist in np.linspace(0.0, ln.length, n):
            p = ln.interpolate(float(dist))
            pts.append((float(p.x), float(p.y)))
    return pts


def _filter_airport_osm_geometry(
    *,
    lon0: float,
    lat0: float,
    rwy_union_aeqd: BaseGeometry,
    planview_bbox_pt: list[float] | tuple[float, ...] | None,
    affine_pdf_to_aeqd: list[float] | tuple[float, ...] | None,
    own_pt_wgs: Point,
    neighbor_pts_wgs: list[Point],
    osm_taxiways: list[tuple[BaseGeometry, dict[str, Any]]],
    osm_aprons: list[tuple[BaseGeometry, dict[str, Any]]],
) -> tuple[BaseGeometry | None, BaseGeometry | None]:
    """Clip paved OSM taxiways and aprons to the airport's planview and exclude neighbor-airport bleed."""
    rx0, ry0, rx1, ry1 = rwy_union_aeqd.bounds
    clip_box: BaseGeometry = box(rx0 - 1500.0, ry0 - 1500.0, rx1 + 1500.0, ry1 + 1500.0)
    if planview_bbox_pt and len(planview_bbox_pt) == 4 and affine_pdf_to_aeqd and len(affine_pdf_to_aeqd) == 6:
        m = tuple(float(v) for v in affine_pdf_to_aeqd)
        pv_aeqd = apply_affine_geom(box(*[float(v) for v in planview_bbox_pt]), m)
        pv_inter = clip_box.intersection(pv_aeqd)
        if not pv_inter.is_empty:
            clip_box = pv_inter

    own_pt_aeqd = project_to_aeqd(own_pt_wgs, lon0, lat0)
    neighbors_aeqd = [project_to_aeqd(pt, lon0, lat0) for pt in neighbor_pts_wgs]

    def _closer_to_neighbor(pt_aeqd: Point) -> bool:
        if not neighbors_aeqd:
            return False
        d_own = own_pt_aeqd.distance(pt_aeqd)
        return any(op.distance(pt_aeqd) < d_own for op in neighbors_aeqd)

    local_tx: list[LineString] = []
    for geom_wgs, props in osm_taxiways:
        if _is_unpaved_surface(props):
            continue
        la = project_to_aeqd(geom_wgs, lon0, lat0)
        if not la.intersects(clip_box):
            continue
        for ln in _iter_lines(la.intersection(clip_box)):
            coords = list(ln.coords)
            for a, b in zip(coords, coords[1:], strict=False):
                seg = LineString([a, b])
                if seg.length <= 0.0:
                    continue
                if _closer_to_neighbor(seg.interpolate(0.5, normalized=True)):
                    continue
                local_tx.append(seg)

    local_ap: list[Polygon] = []
    for geom_wgs, props in osm_aprons:
        if _is_unpaved_surface(props):
            continue
        pa = project_to_aeqd(geom_wgs, lon0, lat0)
        if not pa.intersects(clip_box):
            continue
        for poly in _iter_polys(pa.intersection(clip_box)):
            if _closer_to_neighbor(poly.representative_point()):
                continue
            local_ap.append(poly)

    tx_union = shapely.union_all(local_tx) if local_tx else None
    ap_union = shapely.union_all(local_ap) if local_ap else None
    return tx_union, ap_union


def compute_disagreement_metrics(
    *,
    dtpp_pavement_aeqd: BaseGeometry | None,
    rwy_union_aeqd: BaseGeometry,
    tx_union_aeqd: BaseGeometry | None,
    apron_union_aeqd: BaseGeometry | None,
) -> dict[str, Any]:
    """Compute filtered containment, absent OSM apron area, d_p90_m, and joint 2D rigid-shift deltas."""
    has_dtpp = dtpp_pavement_aeqd is not None and not dtpp_pavement_aeqd.is_empty
    cov_base = shapely.union_all([dtpp_pavement_aeqd, rwy_union_aeqd]) if has_dtpp else rwy_union_aeqd
    cov2 = cov_base.buffer(2.0)
    cov45 = cov_base.buffer(4.5)

    tx_len = float(tx_union_aeqd.length) if tx_union_aeqd is not None and not tx_union_aeqd.is_empty else 0.0
    if tx_len > 0.0 and tx_union_aeqd is not None:
        in_m = float(tx_union_aeqd.intersection(cov2).length)
        frac2: float | None = in_m / tx_len
        out2_m = max(0.0, tx_len - in_m)
    else:
        frac2 = None
        out2_m = 0.0

    absent_osm_apron_m2 = 0.0
    if apron_union_aeqd is not None and not apron_union_aeqd.is_empty:
        diff = apron_union_aeqd.difference(cov45)
        absent_osm_apron_m2 = sum(p.area for p in _iter_polys(diff) if p.area >= 400.0)

    d_p90_m = 0.0
    if tx_union_aeqd is not None and out2_m > 0.0:
        uncov_tx = tx_union_aeqd.difference(cov2)
        uncov_pts = _sample_lines_xy(uncov_tx, step_m=10.0)
        if uncov_pts:
            dists = [cov_base.distance(Point(x, y)) for x, y in uncov_pts]
            d_p90_m = float(np.percentile(dists, 90))

    tx_f2_gain = 0.0
    apron_cov_delta = 0.0
    best_dx = 0
    best_dy = 0
    if has_dtpp and dtpp_pavement_aeqd is not None and tx_union_aeqd is not None and frac2 is not None and frac2 < 0.85:
        step = min(6.0, max(1.0, tx_len / 4.0))
        pts_tx = _sample_lines_xy(tx_union_aeqd, step_m=step)
        if pts_tx:
            xs = np.array([p[0] for p in pts_tx], dtype=np.float64)
            ys = np.array([p[1] for p in pts_tx], dtype=np.float64)
            dtpp2 = dtpp_pavement_aeqd.buffer(2.0)
            in_rwy = shapely.contains_xy(rwy_union_aeqd.buffer(2.0), xs, ys)
            base_f = float((shapely.contains_xy(dtpp2, xs, ys) | in_rwy).mean())
            best_f = base_f
            best_norm = 0
            for dx in _SHIFT_GRID_RANGE:
                for dy in _SHIFT_GRID_RANGE:
                    if dx == 0 and dy == 0:
                        continue
                    f = float((shapely.contains_xy(dtpp2, xs - dx, ys - dy) | in_rwy).mean())
                    norm_sq = dx * dx + dy * dy
                    if f > best_f + 1e-12 or (abs(f - best_f) <= 1e-12 and norm_sq < best_norm):
                        best_f = f
                        best_dx = dx
                        best_dy = dy
                        best_norm = norm_sq
            tx_f2_gain = max(0.0, best_f - base_f)
            if apron_union_aeqd is not None and apron_union_aeqd.area > 0.0 and (best_dx or best_dy):
                ap_area = float(apron_union_aeqd.area)
                base_ap_cov = float(apron_union_aeqd.intersection(dtpp2).area) / ap_area
                shifted_dtpp2 = translate(dtpp2, xoff=best_dx, yoff=best_dy)
                shifted_ap_cov = float(apron_union_aeqd.intersection(shifted_dtpp2).area) / ap_area
                apron_cov_delta = shifted_ap_cov - base_ap_cov

    return {
        "frac2": round(frac2, 4) if frac2 is not None else None,
        "out2_m": round(out2_m, 1),
        "tx_len_m": round(tx_len, 1),
        "tx_f2_gain": round(tx_f2_gain, 4),
        "apron_cov_delta": round(apron_cov_delta, 4),
        "best_shift_dx_m": best_dx,
        "best_shift_dy_m": best_dy,
        "absent_osm_apron_m2": round(absent_osm_apron_m2, 1),
        "d_p90_m": round(d_p90_m, 1),
    }


def classify_defect_bucket(
    rec: dict[str, Any],
    metrics: dict[str, Any],
    *,
    is_military_pdf: bool = False,
) -> str | None:
    """Classify an airport into one of the 6 triage buckets, or None if clean."""
    if not rec.get("verified"):
        if is_military_pdf and rec.get("reject_reason") == "low_centerline_containment":
            return "military_no_pavement"
        return "georef_bug"

    iou = rec.get("runway_iou")
    err = rec.get("median_edge_err_m")
    wn_iou = rec.get("width_normalized_iou")
    wn_verified = rec.get("verification_method") == "width_normalized" and (wn_iou is None or float(wn_iou) >= _MIN_WIDTH_NORMALIZED_IOU)
    if not wn_verified and (
        (iou is not None and float(iou) < _MIN_RUNWAY_IOU) or (err is not None and float(err) > _MAX_MEDIAN_EDGE_ERR_M)
    ):
        return "georef_bug"

    tx_gain = float(metrics.get("tx_f2_gain") or 0.0)
    ap_delta = float(metrics.get("apron_cov_delta") or 0.0)
    absent_m2 = float(metrics.get("absent_osm_apron_m2") or 0.0)
    d_p90 = float(metrics.get("d_p90_m") or 0.0)
    frac2 = metrics.get("frac2")
    out2_m = float(metrics.get("out2_m") or 0.0)

    if tx_gain >= 0.15 and ap_delta >= 0.02:
        return "joint_rigid_shift"
    if tx_gain >= 0.15 and ap_delta < 0.02:
        return "parallel_taxiway_offset"
    if absent_m2 >= 5000.0 and d_p90 >= 50.0 and tx_gain < 0.12:
        return "missing_in_dtpp"
    if (frac2 is not None and float(frac2) < 0.75) or out2_m >= 1500.0:
        return "edge_width_or_minor"
    return None


def _extract_military_pdf_ids(manifest: dict[str, Any]) -> set[str]:
    """Return airport IDs marked military (`'M'` or `'Y'`) in `apd_manifest.json`."""
    out: set[str] = set()
    for rec in manifest.get("records") or []:
        if str(rec.get("military") or "").strip().upper() in {"M", "Y"}:
            aid = str(rec.get("airport_id") or "").strip()
            if aid:
                out.add(aid)
    return out


def compute_all_audit_metrics(
    *,
    georef: dict[str, dict[str, Any]],
    pavement_raw_path: Path,
    runways_path: Path,
    airports_path: Path,
    osm_lines_path: Path,
    osm_polygons_path: Path,
    pdfs_dir: Path,
) -> tuple[dict[str, dict[str, Any]], dict[str, str | None]]:
    """Compute filtered OSM-vs-DTPP disagreement metrics and optional XMP CreateDates."""
    xmp_dates: dict[str, str | None] = {}
    for aid, rec in georef.items():
        pdf_name = rec.get("pdf_name") or ""
        if pdf_name and pdfs_dir.exists():
            xmp_dates[aid] = _read_xmp_create_date(pdfs_dir / pdf_name)

    if not (pavement_raw_path.exists() and runways_path.exists() and osm_lines_path.exists()):
        return {}, xmp_dates

    refs = load_runway_refs(runways_path)
    dtpp_by_id: dict[str, list[BaseGeometry]] = defaultdict(list)
    for ft in _load_json(pavement_raw_path).get("features") or []:
        aid = str((ft.get("properties") or {}).get("airport_id") or "").strip()
        gd = ft.get("geometry")
        if aid and gd:
            dtpp_by_id[aid].append(shapely.force_2d(shape(gd)))

    # Index only runway airports (`aid in refs`) so ramp-side heliports don't mask real aprons/taxiways.
    apt_pts: dict[str, Point] = {}
    if airports_path.exists():
        for ft in _load_json(airports_path).get("features") or []:
            aid = str((ft.get("properties") or {}).get("id") or "").strip()
            gd = ft.get("geometry")
            if aid and aid in refs and gd:
                g = shapely.force_2d(shape(gd))
                apt_pts[aid] = g if isinstance(g, Point) else g.centroid
    all_apt_ids = list(apt_pts.keys())
    apt_tree = STRtree([apt_pts[aid] for aid in all_apt_ids]) if all_apt_ids else None

    osm_twys: list[tuple[BaseGeometry, dict[str, Any]]] = []
    osm_twy_geoms: list[BaseGeometry] = []
    for ft in _load_json(osm_lines_path).get("features") or []:
        props = ft.get("properties") or {}
        if str(props.get("aeroway") or "").strip().lower() != "taxiway" or _is_unpaved_surface(props):
            continue
        gd = ft.get("geometry")
        if not gd:
            continue
        g = shapely.force_2d(shape(gd))
        if not g.is_empty:
            osm_twys.append((g, props))
            osm_twy_geoms.append(g)
    twy_tree = STRtree(osm_twy_geoms) if osm_twy_geoms else None

    osm_aprons: list[tuple[BaseGeometry, dict[str, Any]]] = []
    osm_apron_geoms: list[BaseGeometry] = []
    if osm_polygons_path.exists():
        for ft in _load_json(osm_polygons_path).get("features") or []:
            props = ft.get("properties") or {}
            if str(props.get("aeroway") or "").strip().lower() != "apron" or _is_unpaved_surface(props):
                continue
            gd = ft.get("geometry")
            if not gd:
                continue
            g = shapely.force_2d(shape(gd))
            if isinstance(g, (Polygon, MultiPolygon)) and not g.is_empty:
                osm_aprons.append((g, props))
                osm_apron_geoms.append(g)
    apron_tree = STRtree(osm_apron_geoms) if osm_apron_geoms else None

    metrics_by_id: dict[str, dict[str, Any]] = {}
    for aid, rec in sorted(georef.items()):
        if not rec.get("verified"):
            continue
        ref = refs.get(aid)
        if ref is None or aid not in dtpp_by_id:
            continue
        lon0, lat0 = ref.lon0, ref.lat0
        rx0, ry0, rx1, ry1 = ref.rwy_union_aeqd.bounds
        clip_box: BaseGeometry = box(rx0 - 1500.0, ry0 - 1500.0, rx1 + 1500.0, ry1 + 1500.0)
        pv_bbox = rec.get("planview_bbox_pt")
        aff = rec.get("affine_pdf_to_aeqd")
        if pv_bbox and len(pv_bbox) == 4 and aff and len(aff) == 6:
            pv_aeqd = apply_affine_geom(box(*[float(v) for v in pv_bbox]), tuple(float(v) for v in aff))
            pv_inter = clip_box.intersection(pv_aeqd)
            if not pv_inter.is_empty:
                clip_box = pv_inter
        clip_wgs = project_from_aeqd(clip_box, lon0, lat0)

        own_pt_wgs = apt_pts.get(aid, Point(lon0, lat0))
        neighbor_pts_wgs: list[Point] = []
        if apt_tree is not None:
            for idx in apt_tree.query(own_pt_wgs.buffer(0.15)):
                oid = all_apt_ids[int(idx)]
                if oid != aid:
                    neighbor_pts_wgs.append(apt_pts[oid])

        cand_twys = [osm_twys[int(i)] for i in twy_tree.query(clip_wgs, predicate="intersects")] if twy_tree is not None else []
        cand_aprons = [osm_aprons[int(i)] for i in apron_tree.query(clip_wgs, predicate="intersects")] if apron_tree is not None else []

        tx_u, ap_u = _filter_airport_osm_geometry(
            lon0=lon0,
            lat0=lat0,
            rwy_union_aeqd=ref.rwy_union_aeqd,
            planview_bbox_pt=pv_bbox,
            affine_pdf_to_aeqd=aff,
            own_pt_wgs=own_pt_wgs,
            neighbor_pts_wgs=neighbor_pts_wgs,
            osm_taxiways=cand_twys,
            osm_aprons=cand_aprons,
        )
        dtpp_polys = [p for g in dtpp_by_id[aid] for p in _iter_polys(project_to_aeqd(g, lon0, lat0))]
        dtpp_u = shapely.union_all(dtpp_polys) if dtpp_polys else None
        metrics_by_id[aid] = compute_disagreement_metrics(
            dtpp_pavement_aeqd=dtpp_u,
            rwy_union_aeqd=ref.rwy_union_aeqd,
            tx_union_aeqd=tx_u,
            apron_union_aeqd=ap_u,
        )

    return metrics_by_id, xmp_dates


def _select_example_airports(georef: dict[str, dict[str, Any]]) -> list[tuple[str, str]]:
    """Pick 6 representative (airport_id, role_label) cases for the 2×3 diagnostic PNG."""
    chosen: list[tuple[str, str]] = []
    seen: set[str] = set()

    def _add(aid: str, label: str) -> None:
        if aid in georef and aid not in seen and len(chosen) < 6:
            chosen.append((aid, label))
            seen.add(aid)

    # 1. Verified pass — prefer KWJF (recovered flipped plate) or any verified plate.
    if "KWJF" in georef and georef["KWJF"].get("verified"):
        _add("KWJF", "verified (flipped)")
    for aid, rec in sorted(georef.items()):
        if len(chosen) >= 2:
            break
        if rec.get("verified") and aid not in seen:
            _add(aid, "verified pass")

    # 2. High-IoU / width-normalized cases — prefer KILM and KACT.
    for preferred in ("KILM", "KACT"):
        if preferred in georef and georef[preferred].get("verified"):
            _add(preferred, "high-IoU verified")
    for aid, rec in sorted(georef.items(), key=lambda kv: -(kv[1].get("runway_iou") or 0.0)):
        if len(chosen) >= 4:
            break
        if rec.get("verified") and aid not in seen:
            _add(aid, "high-IoU verified")

    # 3. Top rejections.
    for aid, rec in sorted(
        georef.items(),
        key=lambda kv: (kv[1].get("verified", False), -(kv[1].get("runway_iou") or 0.0)),
    ):
        if len(chosen) >= 6:
            break
        if not rec.get("verified") and aid not in seen:
            _add(aid, f"reject: {rec.get('reject_reason') or 'unknown'}")

    return chosen


def _render_panel(
    airport_id: str,
    role_label: str,
    rec: dict[str, Any],
    pdf_path: Path,
    ref: AirportRef | None,
    panel_w: int = 440,
    panel_h: int = 340,
    *,
    osm_tx_aeqd: BaseGeometry | None = None,
    metrics: dict[str, Any] | None = None,
    tight_runway_framing: bool = False,
    include_pavement_in_bounds: bool = False,
) -> Image.Image:
    """Render a diagnostic panel: gray pavement, orange PDF black fills, cyan truth runways, optional lime OSM taxiways."""
    img = Image.new("RGB", (panel_w, panel_h), (245, 246, 248))
    draw = ImageDraw.Draw(img)

    header_h = 30 if metrics is not None else 34
    draw.rectangle([0, 0, panel_w, header_h], fill=(32, 36, 42))
    iou_s = _fmt_opt(rec.get("runway_iou"), ".3f")
    err_s = _fmt_opt(rec.get("median_edge_err_m"), ".1f" if metrics is not None else ".2f")
    if metrics is not None:
        f2_s = _fmt_opt(metrics.get("frac2"), ".2f")
        sh_s = _fmt_shift(metrics)
        if not rec.get("verified"):
            reason = str(rec.get("reject_reason") or "reject")
            title = f"{airport_id} [{reason}] IoU={iou_s} err={err_s}m"
        elif sh_s != "—":
            title = f"{airport_id} IoU={iou_s} err={err_s}m f2={f2_s} sh={sh_s}"
        else:
            title = f"{airport_id} IoU={iou_s} err={err_s}m f2={f2_s}"
        draw.text((7, 9), title[:68], fill=(240, 242, 245))
    else:
        title = f"{airport_id} [{role_label}]  IoU={iou_s}  err={err_s}m"
        draw.text((8, 10), title[:62], fill=(240, 242, 245))

    m_pdf_to_aeqd = rec.get("affine_pdf_to_aeqd")
    if ref is None and (not pdf_path.exists() or not m_pdf_to_aeqd or len(m_pdf_to_aeqd) != 6):
        msg = "No runway reference" if rec.get("reject_reason") == "no_runway_reference" else "PDF or affine unavailable"
        draw.text((16, panel_h // 2), msg, fill=(140, 40, 40))
        return img

    pavement_aeqd: list[list[tuple[float, float]]] = []
    black_aeqd: list[list[tuple[float, float]]] = []
    rwy_xs: list[float] = []
    rwy_ys: list[float] = []
    blk_xs: list[float] = []
    blk_ys: list[float] = []
    if pdf_path.exists() and m_pdf_to_aeqd and len(m_pdf_to_aeqd) == 6:
        m = tuple(float(v) for v in m_pdf_to_aeqd)
        pv = extract_page_vectors(pdf_path)
        inset_boxes = [tuple(b) for b in (rec.get("inset_boxes_pt") or [])]
        for fp in pv.fills:
            is_gray = _rgb_dist(fp.color, RGB_PAVEMENT_GRAY) < 0.04
            is_black = _rgb_dist(fp.color, RGB_BLACK) < 0.08
            if not (is_gray or is_black):
                continue
            for poly in _iter_polys(fp.geom):
                cx, cy = poly.centroid.x, poly.centroid.y
                if inset_boxes and _point_in_any_box(cx, cy, inset_boxes):
                    continue
                pts = [apply_affine_pt(m, x, y) for x, y in poly.exterior.coords]
                if len(pts) < 3:
                    continue
                if is_gray:
                    pavement_aeqd.append(pts)
                else:
                    black_aeqd.append(pts)
                    for px, py in pts:
                        blk_xs.append(px)
                        blk_ys.append(py)

    truth_aeqd: list[list[tuple[float, float]]] = []
    if ref is not None:
        for rwy in ref.runways:
            for poly in _iter_polys(rwy.poly_aeqd):
                pts = [(float(x), float(y)) for x, y in poly.exterior.coords]
                if len(pts) >= 3:
                    truth_aeqd.append(pts)
                    for px, py in pts:
                        rwy_xs.append(px)
                        rwy_ys.append(py)

    tx_lines_aeqd: list[list[tuple[float, float]]] = []
    if osm_tx_aeqd is not None and not osm_tx_aeqd.is_empty:
        for ln in _iter_lines(osm_tx_aeqd):
            coords = [(float(x), float(y)) for x, y in ln.coords]
            if len(coords) >= 2:
                tx_lines_aeqd.append(coords)

    if tight_runway_framing and ref is not None and rwy_xs and rwy_ys:
        rx0, rx1 = min(rwy_xs), max(rwy_xs)
        ry0, ry1 = min(rwy_ys), max(rwy_ys)
        rspan_x = max(rx1 - rx0, 100.0)
        rspan_y = max(ry1 - ry0, 100.0)
        rspan = max(rspan_x, rspan_y)
        pad_x = max(rspan_x * 0.12, 60.0)
        pad_y = max(rspan_y * 0.12, 60.0)
        min_x, max_x = rx0 - pad_x, rx1 + pad_x
        min_y, max_y = ry0 - pad_y, ry1 + pad_y

        if include_pavement_in_bounds:
            # Allow modest expansion for nearby DTPP pavement / OSM taxiways without letting margin icons zoom out.
            env_pad = max(rspan * 0.35, 350.0)
            env_x0, env_x1 = rx0 - env_pad, rx1 + env_pad
            env_y0, env_y1 = ry0 - env_pad, ry1 + env_pad
            for pts in pavement_aeqd:
                for px, py in pts:
                    if env_x0 <= px <= env_x1 and env_y0 <= py <= env_y1:
                        if px < min_x:
                            min_x = px
                        elif px > max_x:
                            max_x = px
                        if py < min_y:
                            min_y = py
                        elif py > max_y:
                            max_y = py
            for pts in tx_lines_aeqd:
                for px, py in pts:
                    if env_x0 <= px <= env_x1 and env_y0 <= py <= env_y1:
                        if px < min_x:
                            min_x = px
                        elif px > max_x:
                            max_x = px
                        if py < min_y:
                            min_y = py
                        elif py > max_y:
                            max_y = py
    else:
        xs = rwy_xs + blk_xs
        ys = rwy_ys + blk_ys
        if not xs or not ys:
            msg = "No runway reference" if rec.get("reject_reason") == "no_runway_reference" else "No runway geometry to plot"
            draw.text((16, panel_h // 2), msg, fill=(140, 40, 40))
            return img
        min_x, max_x = min(xs), max(xs)
        min_y, max_y = min(ys), max(ys)

    span_x = max(max_x - min_x, 100.0)
    span_y = max(max_y - min_y, 100.0)
    pad = 12 if metrics is not None else 16
    draw_w = panel_w - 2 * pad
    draw_h = panel_h - header_h - (ERROR_LEGEND_H if metrics is not None else 0) - 2 * pad - 22
    scale = min(draw_w / span_x, draw_h / span_y) * (0.96 if tight_runway_framing else 0.92)
    cx_m = 0.5 * (min_x + max_x)
    cy_m = 0.5 * (min_y + max_y)
    cx_px = panel_w * 0.5
    cy_px = header_h + (ERROR_LEGEND_H if metrics is not None else 0) + pad + draw_h * 0.5

    def to_px(xm: float, ym: float) -> tuple[float, float]:
        return (cx_px + (xm - cx_m) * scale, cy_px - (ym - cy_m) * scale)

    for pts in pavement_aeqd:
        draw.polygon([to_px(x, y) for x, y in pts], fill=(196, 203, 212))
    for pts in black_aeqd:
        draw.polygon([to_px(x, y) for x, y in pts], fill=(230, 126, 34))
    for pts in truth_aeqd:
        draw.polygon([to_px(x, y) for x, y in pts], outline=(0, 180, 220), width=2)
    for pts in tx_lines_aeqd:
        draw.line([to_px(x, y) for x, y in pts], fill=(40, 205, 65), width=1)

    if not pdf_path.exists() or not m_pdf_to_aeqd or len(m_pdf_to_aeqd) != 6:
        draw.text((10, header_h + 6), "PDF/affine missing (truth/OSM shown)", fill=(140, 40, 40))

    # Redraw header bar on top so out-of-bounds PDF fills never obscure panel titles.
    draw.rectangle([0, 0, panel_w, header_h], fill=(32, 36, 42))
    draw.text(
        (8, 9 if metrics is not None else 10),
        title[: 90 if metrics is not None else 62],
        fill=(240, 242, 245),
    )

    if metrics is not None:
        # Crisp inline legend strip directly under the header bar.
        _draw_legend_strip(draw, panel_w, header_h, ERROR_LEGEND_H)

    # Redraw clean bottom footer strip so scale bar is always legible.
    footer_h = 22
    draw.rectangle([0, panel_h - footer_h, panel_w, panel_h], fill=(245, 246, 248))

    # Scale bar (choose clean metric length ~15-35% of panel width).
    bar_m = 500
    for candidate in (100, 250, 500, 1000, 2000):
        px = candidate * scale
        if draw_w * 0.12 <= px <= draw_w * 0.36:
            bar_m = candidate
            break
    else:
        if 1000 * scale < draw_w * 0.35:
            bar_m = 1000
        elif 500 * scale > draw_w * 0.45:
            bar_m = 250
    bar_px = max(18, int(round(bar_m * scale)))
    bx0, by0 = 10, panel_h - 11
    draw.line([(bx0, by0), (bx0 + bar_px, by0)], fill=(40, 44, 52), width=2)
    draw.line([(bx0, by0 - 3), (bx0, by0 + 3)], fill=(40, 44, 52), width=2)
    draw.line([(bx0 + bar_px, by0 - 3), (bx0 + bar_px, by0 + 3)], fill=(40, 44, 52), width=2)
    draw.text((bx0 + bar_px + 6, by0 - 6), f"{bar_m} m", fill=(40, 44, 52))

    # Crisp subtle border around panel.
    draw.rectangle([0, 0, panel_w - 1, panel_h - 1], outline=(210, 214, 220), width=1)
    return img


def _draw_legend_strip(draw: ImageDraw.ImageDraw, width: int, top_y: int, height: int) -> None:
    """Draw a compact high-contrast legend strip directly below the panel header."""
    draw.rectangle([0, top_y, width, top_y + height], fill=(46, 51, 59))
    items = [
        ("fill", (196, 203, 212), "DTPP pavement (RGB 0.812)"),
        ("fill", (230, 126, 34), "PDF black fills"),
        ("outline", (0, 180, 220), "NASR/CIFP truth rwys"),
        ("line", (40, 205, 65), "OSM taxiways"),
    ]
    x = 10
    cy = top_y + height // 2
    for kind, color, label in items:
        if kind == "fill":
            draw.rectangle([x, cy - 4, x + 10, cy + 4], fill=color, outline=(140, 146, 154))
        elif kind == "outline":
            draw.rectangle([x, cy - 4, x + 10, cy + 4], outline=color, width=2)
        else:
            draw.line([(x, cy), (x + 12, cy)], fill=color, width=2)
        draw.text((x + 15, cy - 6), label, fill=(225, 228, 232))
        x += len(label) * 6 + 34


def _discover_existing_error_images(report_dir: Path) -> dict[str, str]:
    """Return `{airport_id: 'errors/<ID>.png'}` for already-rendered per-airport PNGs."""
    err_dir = report_dir / ERROR_IMAGES_SUBDIR
    if not err_dir.exists():
        return {}
    return {p.stem: f"{ERROR_IMAGES_SUBDIR}/{p.name}" for p in sorted(err_dir.glob("*.png")) if p.is_file()}


def _sort_bucket_items(bucket: str, items: list[tuple[str, dict[str, Any], dict[str, Any]]]) -> None:
    if bucket == "georef_bug":
        items.sort(key=lambda t: (bool(t[1].get("verified")), -(float(t[1].get("median_edge_err_m") or 0.0)), t[0]))
    elif bucket in ("joint_rigid_shift", "parallel_taxiway_offset"):
        items.sort(key=lambda t: (-float(t[2].get("tx_f2_gain") or 0.0), float(t[2].get("frac2") or 1.0), t[0]))
    elif bucket == "missing_in_dtpp":
        items.sort(key=lambda t: (-float(t[2].get("absent_osm_apron_m2") or 0.0), -float(t[2].get("d_p90_m") or 0.0), t[0]))
    elif bucket == "military_no_pavement":
        items.sort(key=lambda t: t[0])
    else:
        items.sort(key=lambda t: (float(t[2].get("frac2") or 1.0), -float(t[2].get("out2_m") or 0.0), t[0]))


def render_error_images(
    *,
    georef: dict[str, dict[str, Any]],
    audit_metrics: dict[str, dict[str, Any]],
    military_ids: set[str],
    pdfs_dir: Path,
    runways_path: Path,
    airports_path: Path,
    osm_lines_path: Path,
    output_dir: Path,
) -> dict[str, str]:
    """Render individual 640x480 PNGs under `<output_dir>/errors/<AIRPORT_ID>.png` for all 3 error buckets."""
    bucketed: dict[str, list[tuple[str, dict[str, Any], dict[str, Any]]]] = {b: [] for b in ERROR_IMAGE_BUCKETS}
    for aid, rec in sorted(georef.items()):
        m = audit_metrics.get(aid) or _fallback_metrics(rec)
        bkt = classify_defect_bucket(rec, m, is_military_pdf=(aid in military_ids))
        if bkt in bucketed:
            bucketed[bkt].append((aid, rec, m))

    refs = load_runway_refs(runways_path) if runways_path.exists() else {}

    apt_pts: dict[str, Point] = {}
    if airports_path.exists():
        for ft in _load_json(airports_path).get("features") or []:
            aid = str((ft.get("properties") or {}).get("id") or "").strip()
            gd = ft.get("geometry")
            if aid and aid in refs and gd:
                g = shapely.force_2d(shape(gd))
                apt_pts[aid] = g if isinstance(g, Point) else g.centroid
    all_apt_ids = list(apt_pts.keys())
    apt_tree = STRtree([apt_pts[aid] for aid in all_apt_ids]) if all_apt_ids else None

    osm_twys: list[tuple[BaseGeometry, dict[str, Any]]] = []
    osm_twy_geoms: list[BaseGeometry] = []
    if osm_lines_path.exists():
        for ft in _load_json(osm_lines_path).get("features") or []:
            props = ft.get("properties") or {}
            if str(props.get("aeroway") or "").strip().lower() != "taxiway" or _is_unpaved_surface(props):
                continue
            gd = ft.get("geometry")
            if not gd:
                continue
            g = shapely.force_2d(shape(gd))
            if not g.is_empty:
                osm_twys.append((g, props))
                osm_twy_geoms.append(g)
    twy_tree = STRtree(osm_twy_geoms) if osm_twy_geoms else None

    def _local_osm_tx(aid: str, rec: dict[str, Any], ref: AirportRef | None) -> BaseGeometry | None:
        if ref is None or twy_tree is None:
            return None
        lon0, lat0 = ref.lon0, ref.lat0
        rx0, ry0, rx1, ry1 = ref.rwy_union_aeqd.bounds
        clip_box: BaseGeometry = box(rx0 - 1500.0, ry0 - 1500.0, rx1 + 1500.0, ry1 + 1500.0)
        pv_bbox = rec.get("planview_bbox_pt")
        aff = rec.get("affine_pdf_to_aeqd")
        if pv_bbox and len(pv_bbox) == 4 and aff and len(aff) == 6:
            pv_aeqd = apply_affine_geom(box(*[float(v) for v in pv_bbox]), tuple(float(v) for v in aff))
            pv_inter = clip_box.intersection(pv_aeqd)
            if not pv_inter.is_empty:
                clip_box = pv_inter
        clip_wgs = project_from_aeqd(clip_box, lon0, lat0)
        own_pt_wgs = apt_pts.get(aid, Point(lon0, lat0))
        neighbor_pts_wgs: list[Point] = []
        if apt_tree is not None:
            for idx in apt_tree.query(own_pt_wgs.buffer(0.15)):
                oid = all_apt_ids[int(idx)]
                if oid != aid:
                    neighbor_pts_wgs.append(apt_pts[oid])
        cand_twys = [osm_twys[int(i)] for i in twy_tree.query(clip_wgs, predicate="intersects")]
        tx_u, _ = _filter_airport_osm_geometry(
            lon0=lon0,
            lat0=lat0,
            rwy_union_aeqd=ref.rwy_union_aeqd,
            planview_bbox_pt=pv_bbox,
            affine_pdf_to_aeqd=aff,
            own_pt_wgs=own_pt_wgs,
            neighbor_pts_wgs=neighbor_pts_wgs,
            osm_taxiways=cand_twys,
            osm_aprons=[],
        )
        return tx_u

    err_dir = output_dir / ERROR_IMAGES_SUBDIR
    err_dir.mkdir(parents=True, exist_ok=True)
    written: dict[str, str] = {}
    total_bytes = 0
    for bucket in ERROR_IMAGE_BUCKETS:
        items = bucketed[bucket]
        _sort_bucket_items(bucket, items)
        include_pav = bucket in ("joint_rigid_shift", "parallel_taxiway_offset")
        for aid, rec, m in items:
            ref = refs.get(aid)
            pdf_name = rec.get("pdf_name") or ""
            tx_u = _local_osm_tx(aid, rec, ref)
            panel = _render_panel(
                aid,
                bucket,
                rec,
                pdfs_dir / pdf_name,
                ref,
                panel_w=ERROR_PANEL_W,
                panel_h=ERROR_PANEL_H,
                osm_tx_aeqd=tx_u,
                metrics=m,
                tight_runway_framing=True,
                include_pavement_in_bounds=include_pav,
            )
            fname = f"{aid}.png"
            out_path = err_dir / fname
            panel.save(out_path, format="PNG", optimize=True)
            total_bytes += out_path.stat().st_size
            written[aid] = f"{ERROR_IMAGES_SUBDIR}/{fname}"

    # Remove stale PNGs for airports no longer in any error bucket.
    keep_files = {f"{aid}.png" for aid in written}
    for p in err_dir.glob("*.png"):
        if p.name not in keep_files:
            p.unlink()

    print(f"Wrote {len(written)} per-airport error PNGs to {err_dir} ({total_bytes / 1024:.1f} KB total)")
    return written


def render_alignment_examples(
    georef: dict[str, dict[str, Any]],
    pdfs_dir: Path,
    runways_path: Path,
    output_path: Path,
) -> Path:
    """Render a compact 2×3 diagnostic PNG of representative d-TPP alignments."""
    examples = _select_example_airports(georef)
    refs = load_runway_refs(runways_path) if runways_path.exists() else {}

    panel_w, panel_h = 440, 340
    cols, rows = 3, 2
    grid = Image.new("RGB", (cols * panel_w, rows * panel_h), (245, 246, 248))

    for idx, (aid, role_label) in enumerate(examples):
        r, c = divmod(idx, cols)
        rec = georef[aid]
        pdf_name = rec.get("pdf_name") or ""
        panel = _render_panel(aid, role_label, rec, pdfs_dir / pdf_name, refs.get(aid), panel_w=panel_w, panel_h=panel_h)
        grid.paste(panel, (c * panel_w, r * panel_h))

    output_path.parent.mkdir(parents=True, exist_ok=True)
    grid.save(output_path, format="PNG", optimize=True)
    return output_path


def _fallback_metrics(rec: dict[str, Any]) -> dict[str, Any]:
    return {
        "frac2": rec.get("osm_taxiway_frac2"),
        "out2_m": float(rec.get("osm_taxiway_out2_m") or 0.0),
        "tx_len_m": 0.0,
        "tx_f2_gain": 0.0,
        "apron_cov_delta": 0.0,
        "best_shift_dx_m": 0,
        "best_shift_dy_m": 0,
        "absent_osm_apron_m2": 0.0,
        "d_p90_m": 0.0,
    }


def _fmt_shift(metrics: dict[str, Any]) -> str:
    dx = int(metrics.get("best_shift_dx_m") or 0)
    dy = int(metrics.get("best_shift_dy_m") or 0)
    return f"({dx:+d}, {dy:+d})" if (dx or dy) else "—"


def generate_report_markdown(
    manifest: dict[str, Any],
    georef: dict[str, dict[str, Any]],
    pavement_counts: tuple[int, int],
    hotspot_counts: tuple[int, int],
    include_examples_image: bool = False,
    examples_rel_path: str = "dtpp_alignment_examples.png",
    error_image_rel_paths: dict[str, str] | None = None,
    audit_metrics: dict[str, dict[str, Any]] | None = None,
    military_ids: set[str] | None = None,
    xmp_dates: dict[str, str | None] | None = None,
) -> str:
    """Format the d-TPP alignment & all-defects 3-bucket triage report as Markdown."""
    cycle = str(manifest.get("cycle") or (next(iter(georef.values()), {}).get("cycle") if georef else "unknown"))
    afd_token = str(manifest.get("afd_token") or "unknown")
    gen_date = _cycle_to_iso_date(cycle)
    mil_ids = military_ids if military_ids is not None else _extract_military_pdf_ids(manifest)
    metrics_map = audit_metrics or {}
    xmp_map = xmp_dates or {}

    total_listed = manifest.get("total_apd_records")
    selected = manifest.get("selected_count") if manifest.get("selected_count") is not None else len(georef)
    verified_recs = [(aid, r) for aid, r in georef.items() if r.get("verified")]
    rejected_recs = [(aid, r) for aid, r in georef.items() if not r.get("verified")]
    n_verified = len(verified_recs)
    n_rejected = len(rejected_recs)
    n_total_georef = len(georef)
    pct_verified = (100.0 * n_verified / n_total_georef) if n_total_georef else 0.0
    pct_rejected = (100.0 * n_rejected / n_total_georef) if n_total_georef else 0.0

    ious = sorted(float(r["runway_iou"]) for _, r in verified_recs if r.get("runway_iou") is not None)
    errs = sorted(float(r["median_edge_err_m"]) for _, r in verified_recs if r.get("median_edge_err_m") is not None)
    med_iou = statistics.median(ious) if ious else 0.0
    med_err = statistics.median(errs) if errs else 0.0

    pav_feats, pav_apts = pavement_counts
    hs_feats, hs_apts = hotspot_counts

    lines: list[str] = [
        "# d-TPP Airport Diagram Alignment Report",
        "",
        f"- **Cycle:** `{cycle}`",
        f"- **AFD Token:** `{afd_token}`",
        f"- **Generated (Cycle Date):** `{gen_date}`",
        f"- **Verified Quality:** median IoU `{med_iou:.4f}`, median edge error `{med_err:.2f} m`",
        "",
        "_Auto-generated by `uv run dtpp-report` during the PMTiles build._",
        "",
        "## Selection & Alignment Funnel",
        "",
        "| Stage | Count | Share / Notes |",
        "| :--- | ---: | :--- |",
    ]
    if total_listed is not None:
        lines.append(f"| Total APD PDFs listed (`d-TPP_Metafile.xml`) | {total_listed} | — |")
    n_verified_wn = sum(1 for _, r in verified_recs if r.get("verification_method") == "width_normalized")
    wn_note = f" ({n_verified_wn} width-normalized)" if n_verified_wn else ""
    lines.extend(
        [
            f"| Selected APDs | {selected} | Civil non-`AM` + hotspot military |",
            f"| Verified alignment | {n_verified} | {pct_verified:.1f}% of selected{wn_note} |",
            f"| Rejected (OSM fallback) | {n_rejected} | {pct_rejected:.1f}% of selected |",
            f"| Pavement emitted (`dtpp_pavement_raw.geojson`) | {pav_feats} | {pav_apts} distinct airports |",
            f"| Hot spots emitted (`dtpp_hotspots_raw.geojson`) | {hs_feats} | {hs_apts} distinct airports |",
            "",
        ]
    )

    if include_examples_image:
        lines.extend(
            [
                "## Alignment Examples",
                "",
                f"![d-TPP alignment examples]({examples_rel_path})",
                "",
                "_Cyan outline: NASR/CIFP truth runways · Orange fill: PDF black fills · Gray fill: `RGB(0.812)` pavement._",
                "",
            ]
        )

    # Rejection breakdown by reason + complete list of all rejected airports.
    by_reason: dict[str, list[tuple[str, dict[str, Any]]]] = defaultdict(list)
    for aid, r in rejected_recs:
        reason = str(r.get("reject_reason") or "unknown")
        by_reason[reason].append((aid, r))

    lines.extend(
        [
            "## Rejection Breakdown",
            "",
        ]
    )
    if not by_reason:
        lines.append("_No rejected airports._")
    else:
        lines.extend(
            [
                "| Reject Reason | Count | Example Airports (`airport_id`, IoU, edge err m, `osm_taxiway_frac2`) |",
                "| :--- | ---: | :--- |",
            ]
        )
        for reason, items in sorted(by_reason.items(), key=lambda kv: (-len(kv[1]), kv[0])):
            items_sorted = sorted(items, key=lambda kv: (-(kv[1].get("runway_iou") or -1.0), kv[0]))
            examples_str = "; ".join(
                f"`{aid}` (IoU={_fmt_opt(r.get('runway_iou'), '.3f')}, "
                f"err={_fmt_opt(r.get('median_edge_err_m'), '.2f')}m, "
                f"frac2={_fmt_opt(r.get('osm_taxiway_frac2'), '.3f')})"
                for aid, r in items_sorted[:4]
            )
            lines.append(f"| `{reason}` | {len(items)} | {examples_str} |")
        lines.extend(
            [
                "",
                f"### All Rejected Airports ({len(rejected_recs)})",
                "",
                "| Airport | Bucket | Reject Reason | IoU | Edge Err (m) | Raw `frac2` | XMP CreateDate |",
                "| :--- | :--- | :--- | ---: | ---: | ---: | :--- |",
            ]
        )
        for aid, r in sorted(rejected_recs, key=lambda kv: (str(kv[1].get("reject_reason") or ""), kv[0])):
            bkt = classify_defect_bucket(r, _fallback_metrics(r), is_military_pdf=(aid in mil_ids))
            lines.append(
                f"| `{aid}` | `{bkt}` | `{r.get('reject_reason') or 'unknown'}` | "
                f"{_fmt_opt(r.get('runway_iou'), '.4f')} | {_fmt_opt(r.get('median_edge_err_m'), '.2f')} | "
                f"{_fmt_opt(r.get('osm_taxiway_frac2'), '.4f')} | `{xmp_map.get(aid) or '—'}` |"
            )
    lines.append("")

    # Classify ALL airports (no silent truncation) into the 6 triage buckets.
    bucketed: dict[str, list[tuple[str, dict[str, Any], dict[str, Any]]]] = {b: [] for b in DEFECT_BUCKETS}
    frac2_vals: list[float] = []
    clean_verified = 0
    for aid, r in sorted(georef.items()):
        m = metrics_map.get(aid) or _fallback_metrics(r)
        if r.get("verified") and m.get("frac2") is not None:
            frac2_vals.append(float(m["frac2"]))
        bkt = classify_defect_bucket(r, m, is_military_pdf=(aid in mil_ids))
        if bkt is not None:
            bucketed[bkt].append((aid, r, m))
        elif r.get("verified"):
            clean_verified += 1
    frac2_vals.sort()
    total_flagged = sum(len(v) for v in bucketed.values())

    bucket_criteria = {
        "georef_bug": (
            f"Non-military rejection, or verified without `verification_method == width_normalized` "
            f"and (`runway_iou < {_MIN_RUNWAY_IOU:.2f}` or `median_edge_err_m > {_MAX_MEDIAN_EDGE_ERR_M:.1f}`)"
        ),
        "joint_rigid_shift": "`tx_f2_gain >= +0.15` and `apron_cov_delta >= +0.02` (±30 m, step 3 m)",
        "parallel_taxiway_offset": "`tx_f2_gain >= +0.15` and `apron_cov_delta < +0.02` (±30 m, step 3 m)",
        "missing_in_dtpp": "`absent_osm_apron_m2 >= 5000`, `d_p90_m >= 50`, and `tx_f2_gain < 0.12`",
        "edge_width_or_minor": "Remaining verified with `frac2 < 0.75` or `out2_m >= 1500`",
        "military_no_pavement": "Military PDF (`manifest.military == M`) rejected for `low_centerline_containment`",
    }

    lines.extend(
        [
            "## OSM Taxiway Centerline Containment (`noOSM` Check)",
            "",
            "_Filtered to each diagram's projected `planview_bbox_pt`, excluding neighbor runway-airport bleed "
            "and unpaved OSM taxiways/aprons (`grass`, `dirt`, `gravel`, `unpaved`, `turf`, `compacted`, `ground`). "
            "XMP `CreateDate` is informational only and never used for gating._",
            "",
        ]
    )
    if not frac2_vals:
        lines.append("_No verified airports with `osm_taxiway_frac2` metrics._")
    else:
        lines.extend(
            [
                f"- **Verified airports measured:** `{len(frac2_vals)}`",
                f"- **Filtered `frac2` median:** `{_percentile(frac2_vals, 50):.4f}`",
                f"- **Filtered `frac2` p10:** `{_percentile(frac2_vals, 10):.4f}`",
                f"- **Filtered `frac2` min:** `{frac2_vals[0]:.4f}`",
                f"- **Clean verified (unflagged):** `{clean_verified}`",
                f"- **Total flagged across all buckets:** `{total_flagged}`",
                "",
            ]
        )

    lines.extend(
        [
            "### Defect Triage Summary",
            "",
            "| Bucket | Count | Classification Rule |",
            "| :--- | ---: | :--- |",
        ]
    )
    for bkt in DEFECT_BUCKETS:
        lines.append(f"| `{bkt}` | {len(bucketed[bkt])} | {bucket_criteria[bkt]} |")
    lines.extend(
        [
            f"| **Total flagged** | **{total_flagged}** | All defects/warnings listed below (no truncation) |",
            f"| Clean verified | {clean_verified} | Passed all alignment and containment checks |",
            "",
        ]
    )

    err_img_map = error_image_rel_paths or {}
    for bkt in DEFECT_BUCKETS:
        items = bucketed[bkt]
        lines.extend([f"### `{bkt}` ({len(items)})", ""])
        if not items:
            lines.extend(["_None._", ""])
            continue

        _sort_bucket_items(bkt, items)
        show_preview = bkt in ERROR_IMAGE_BUCKETS and any(aid in err_img_map for aid, _, _ in items)

        if bkt == "military_no_pavement":
            lines.extend(
                [
                    "| Airport | Reject Reason | IoU | Edge Err (m) | Raw `frac2` | XMP CreateDate |",
                    "| :--- | :--- | ---: | ---: | ---: | :--- |",
                ]
            )
            for aid, r, _m in items:
                lines.append(
                    f"| `{aid}` | `{r.get('reject_reason') or 'unknown'}` | "
                    f"{_fmt_opt(r.get('runway_iou'), '.4f')} | {_fmt_opt(r.get('median_edge_err_m'), '.2f')} | "
                    f"{_fmt_opt(r.get('osm_taxiway_frac2'), '.4f')} | `{xmp_map.get(aid) or '—'}` |"
                )
            lines.append("")
            continue

        if bkt == "georef_bug":
            hdr = (
                "| Airport | Status / Reason | IoU | Edge Err (m) | `frac2` | `out2_m` | "
                "`tx_f2_gain` | `apron_cov_delta` | `absent_osm_apron_m2` | `d_p90_m` | XMP CreateDate |"
            )
            sep = "| :--- | :--- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | :--- |"
            if show_preview:
                hdr += " Preview |"
                sep += " :--- |"
            lines.extend([hdr, sep])
            for aid, r, m in items:
                if r.get("verified"):
                    status = "verified_wn" if r.get("verification_method") == "width_normalized" else "verified_low_iou"
                else:
                    status = str(r.get("reject_reason") or "unknown")
                row = (
                    f"| `{aid}` | `{status}` | {_fmt_opt(r.get('runway_iou'), '.4f')} | "
                    f"{_fmt_opt(r.get('median_edge_err_m'), '.2f')} | {_fmt_opt(m.get('frac2'), '.4f')} | "
                    f"{_fmt_opt(m.get('out2_m'), '.1f')} | {_fmt_opt(m.get('tx_f2_gain'), '+.4f')} | "
                    f"{_fmt_opt(m.get('apron_cov_delta'), '+.4f')} | {_fmt_opt(m.get('absent_osm_apron_m2'), '.0f')} | "
                    f"{_fmt_opt(m.get('d_p90_m'), '.1f')} | `{xmp_map.get(aid) or '—'}` |"
                )
                if show_preview:
                    rel = err_img_map.get(aid)
                    row += f" [png]({rel}) |" if rel else " — |"
                lines.append(row)
            lines.append("")
            if show_preview:
                gallery_items = [(aid, err_img_map[aid]) for aid, _, _ in items if aid in err_img_map]
                lines.extend([f"<details><summary>Show all {len(gallery_items)} images</summary>", ""])
                for aid, rel in gallery_items:
                    lines.append(f"![{aid}]({rel})")
                lines.extend(["", "</details>", ""])
            continue

        hdr = (
            "| Airport | `frac2` | `out2_m` | `tx_f2_gain` | `apron_cov_delta` | "
            "Shift (dx, dy m) | `absent_osm_apron_m2` | `d_p90_m` | IoU | Edge Err (m) | XMP CreateDate |"
        )
        sep = "| :--- | ---: | ---: | ---: | ---: | :--- | ---: | ---: | ---: | ---: | :--- |"
        if show_preview:
            hdr += " Preview |"
            sep += " :--- |"
        lines.extend([hdr, sep])
        for aid, r, m in items:
            row = (
                f"| `{aid}` | {_fmt_opt(m.get('frac2'), '.4f')} | {_fmt_opt(m.get('out2_m'), '.1f')} | "
                f"{_fmt_opt(m.get('tx_f2_gain'), '+.4f')} | {_fmt_opt(m.get('apron_cov_delta'), '+.4f')} | "
                f"`{_fmt_shift(m)}` | {_fmt_opt(m.get('absent_osm_apron_m2'), '.0f')} | "
                f"{_fmt_opt(m.get('d_p90_m'), '.1f')} | {_fmt_opt(r.get('runway_iou'), '.4f')} | "
                f"{_fmt_opt(r.get('median_edge_err_m'), '.2f')} | `{xmp_map.get(aid) or '—'}` |"
            )
            if show_preview:
                rel = err_img_map.get(aid)
                row += f" [png]({rel}) |" if rel else " — |"
            lines.append(row)
        lines.append("")
        if show_preview:
            gallery_items = [(aid, err_img_map[aid]) for aid, _, _ in items if aid in err_img_map]
            lines.extend([f"<details><summary>Show all {len(gallery_items)} images</summary>", ""])
            for aid, rel in gallery_items:
                lines.append(f"![{aid}]({rel})")
            lines.extend(["", "</details>", ""])

    return "\n".join(lines).rstrip() + "\n"


def build_dtpp_report(
    cache_dir: Path | str = DTPP_CACHE_DIR,
    georef_path: Path | str = DTPP_GEOREF_PATH,
    hotspots_raw_path: Path | str = DEFAULT_HOTSPOTS_RAW_PATH,
    pavement_raw_path: Path | str = DEFAULT_PAVEMENT_RAW_PATH,
    runways_path: Path | str = DEFAULT_RUNWAYS_PATH,
    airports_path: Path | str = DEFAULT_AIRPORTS_PATH,
    osm_lines_path: Path | str = DEFAULT_OSM_LINES_PATH,
    osm_polygons_path: Path | str = DEFAULT_OSM_POLYGONS_PATH,
    report_path: Path | str = DEFAULT_REPORT_PATH,
    examples_path: Path | str = DEFAULT_EXAMPLES_PATH,
    render_examples: bool = False,
    render_errors: bool = False,
) -> Path:
    """Read d-TPP artifacts, write reports/dtpp_report.md, and optionally render diagnostic PNGs."""
    cache_p = Path(cache_dir)
    manifest = _load_json(cache_p / DTPP_MANIFEST_NAME)
    georef = _load_json(Path(georef_path))
    military_ids = _extract_military_pdf_ids(manifest)
    pavement_counts = _count_geojson_features(Path(pavement_raw_path))
    hotspot_counts = _count_geojson_features(Path(hotspots_raw_path))
    audit_metrics, xmp_dates = compute_all_audit_metrics(
        georef=georef,
        pavement_raw_path=Path(pavement_raw_path),
        runways_path=Path(runways_path),
        airports_path=Path(airports_path),
        osm_lines_path=Path(osm_lines_path),
        osm_polygons_path=Path(osm_polygons_path),
        pdfs_dir=cache_p / DTPP_PDFS_DIRNAME,
    )

    ex_p = Path(examples_path)
    if render_examples and georef:
        render_alignment_examples(georef, cache_p / DTPP_PDFS_DIRNAME, Path(runways_path), ex_p)

    rep_p = Path(report_path)
    if render_errors and georef:
        error_images = render_error_images(
            georef=georef,
            audit_metrics=audit_metrics,
            military_ids=military_ids,
            pdfs_dir=cache_p / DTPP_PDFS_DIRNAME,
            runways_path=Path(runways_path),
            airports_path=Path(airports_path),
            osm_lines_path=Path(osm_lines_path),
            output_dir=rep_p.parent,
        )
    else:
        error_images = _discover_existing_error_images(rep_p.parent)

    include_img = ex_p.exists()
    try:
        rel_img = ex_p.relative_to(rep_p.parent).as_posix()
    except ValueError:
        rel_img = ex_p.as_posix()

    md = generate_report_markdown(
        manifest=manifest,
        georef=georef,
        pavement_counts=pavement_counts,
        hotspot_counts=hotspot_counts,
        include_examples_image=include_img,
        examples_rel_path=rel_img,
        error_image_rel_paths=error_images,
        audit_metrics=audit_metrics,
        military_ids=military_ids,
        xmp_dates=xmp_dates,
    )
    rep_p.parent.mkdir(parents=True, exist_ok=True)
    rep_p.write_text(md, encoding="utf-8")
    print(f"Wrote d-TPP report to {rep_p} ({len(georef)} APDs)")
    if render_examples and ex_p.exists():
        print(f"Wrote alignment examples PNG to {ex_p} ({ex_p.stat().st_size / 1024:.1f} KB)")
    return rep_p


def main() -> None:
    parser = argparse.ArgumentParser(description="Generate d-TPP alignment report Markdown and optional diagnostic PNGs.")
    parser.add_argument("--cache-dir", default=DTPP_CACHE_DIR)
    parser.add_argument("--georef", default=DTPP_GEOREF_PATH)
    parser.add_argument("--hotspots-raw", default=str(DEFAULT_HOTSPOTS_RAW_PATH))
    parser.add_argument("--pavement-raw", default=str(DEFAULT_PAVEMENT_RAW_PATH))
    parser.add_argument("--runways", default=str(DEFAULT_RUNWAYS_PATH))
    parser.add_argument("--airports", default=str(DEFAULT_AIRPORTS_PATH))
    parser.add_argument("--osm-lines", default=str(DEFAULT_OSM_LINES_PATH))
    parser.add_argument("--osm-polygons", default=str(DEFAULT_OSM_POLYGONS_PATH))
    parser.add_argument("--output", default=str(DEFAULT_REPORT_PATH))
    parser.add_argument("--examples-output", default=str(DEFAULT_EXAMPLES_PATH))
    parser.add_argument("--render-examples", action="store_true", help="Render 6-panel PNG of representative alignments.")
    parser.add_argument(
        "--render-errors",
        action="store_true",
        help="Render individual 640x480 PNGs under reports/errors/<AIRPORT_ID>.png for all 3 alignment-error buckets.",
    )
    args = parser.parse_args()
    build_dtpp_report(
        cache_dir=args.cache_dir,
        georef_path=args.georef,
        hotspots_raw_path=args.hotspots_raw,
        pavement_raw_path=args.pavement_raw,
        runways_path=args.runways,
        airports_path=args.airports,
        osm_lines_path=args.osm_lines,
        osm_polygons_path=args.osm_polygons,
        report_path=args.output,
        examples_path=args.examples_output,
        render_examples=args.render_examples,
        render_errors=args.render_errors,
    )


if __name__ == "__main__":
    main()
