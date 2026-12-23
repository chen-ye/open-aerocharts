"""Extract non-AM civil FAA d-TPP Airport Diagram (APD) paved-surface polygons.

Reads verified georeferenced records from `data/dtpp_georef.json` for civil airports absent
from FAA `AM_Apron ∪ AM_Taxiway`, enforces fail-closed inset-warning and disconnected-inset
scale guards, extracts subpath-aware `RGB(0.812, 0.812, 0.812)` fills outside detected inset
boxes, projects to local AEQD meters, subtracts runways and stopways, cleans micro-fragments
and micro-holes, simplifies at `0.50 m`, and writes `data/dtpp_pavement_raw.geojson`.
"""

from __future__ import annotations

import argparse
import concurrent.futures
import hashlib
import json
import math
import os
import re
import time
from collections import Counter
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import shapely
from shapely.geometry import MultiPolygon, Polygon, box
from shapely.geometry.base import BaseGeometry

from src.diagrams import (
    clean_properties,
    geometry_to_rounded_geojson,
    project_from_aeqd,
    project_to_aeqd,
)
from src.dtpp import (
    DTPP_CACHE_DIR,
    DTPP_GEOREF_PATH,
    DTPP_MANIFEST_NAME,
    DTPP_PDFS_DIRNAME,
    RGB_PAVEMENT_GRAY,
)
from src.dtpp.fetch import _load_am_airports
from src.dtpp.georef import (
    AffineRow,
    BBox,
    _bbox_iou,
    _is_axis_aligned_rect_stroke,
    apply_affine_geom,
    build_inset_mask,
    decompose_affine,
    is_black_rgb,
    load_runway_refs,
)
from src.dtpp.pdf_stream import RGB, PdfPageVectors, extract_page_vectors
from src.runways.merge import load_airport_and_nasr_context, resolve_canonical_airport_id

DTPP_PAVEMENT_RAW_PATH = "data/dtpp_pavement_raw.geojson"

_GRAY_TARGET_TOL = 0.015
_GRAY_CHANNEL_DIFF_TOL = 0.005
_INSET_PAD_PT = 1.0
_RWY_CLIP_BUFFER_M = 2500.0
_DISCONNECTED_DIST_M = 400.0
_LARGE_FRAMED_INSET_AREA_M2 = 400.0
_MIN_FRAGMENT_AREA_M2 = 20.0
_MIN_HOLE_AREA_M2 = 15.0
_SIMPLIFY_TOL_M = 0.50

_UNMASKED_INSET_TEXT_RE = re.compile(r"\b(?:SEE\s+INSET|NOT\s+TO\s+SCALE)\b", re.IGNORECASE)
_INSET_FRAME_TEXT_RE = re.compile(r"\b(?:INSET|NOT\s+TO\s+SCALE)\b", re.IGNORECASE)


@dataclass(slots=True)
class _PavementTask:
    airport_id: str
    pdf_path: str
    georef: dict[str, Any]
    rwy_union_aeqd: BaseGeometry
    rwy_lon0: float
    rwy_lat0: float
    stopways_aeqd: BaseGeometry | None


def is_pavement_gray_exact(color: RGB) -> bool:
    """Match neutral FAA APD paved-surface gray `RGB(0.812, 0.812, 0.812)`."""
    r, g, b = color
    return (
        abs(r - RGB_PAVEMENT_GRAY[0]) <= _GRAY_TARGET_TOL and abs(r - g) <= _GRAY_CHANNEL_DIFF_TOL and abs(g - b) <= _GRAY_CHANNEL_DIFF_TOL
    )


def _to_valid_polygons(geom: BaseGeometry | None) -> list[Polygon]:
    if geom is None or geom.is_empty:
        return []
    if not geom.is_valid:
        geom = shapely.make_valid(geom)
    # Flatten recursively because make_valid can return a GeometryCollection wrapping a MultiPolygon.
    out: list[Polygon] = []
    stack: list[BaseGeometry] = [geom]
    while stack:
        cur = stack.pop()
        if cur is None or cur.is_empty:
            continue
        if isinstance(cur, Polygon):
            out.append(cur)
        elif hasattr(cur, "geoms"):
            stack.extend(cur.geoms)
    return out


def _is_valid_affine(raw: Any) -> AffineRow | None:
    if not isinstance(raw, (list, tuple)) or len(raw) != 6:
        return None
    vals: list[float] = []
    for v in raw:
        if not isinstance(v, (int, float)) or not math.isfinite(float(v)):
            return None
        vals.append(float(v))
    return (vals[0], vals[1], vals[2], vals[3], vals[4], vals[5])


def _normalize_inset_boxes(raw: Any) -> list[BBox]:
    if not isinstance(raw, (list, tuple)):
        return []
    boxes: list[BBox] = []
    for item in raw:
        if isinstance(item, (list, tuple)) and len(item) == 4:
            x0, y0, x1, y1 = (float(v) for v in item)
            if x1 > x0 and y1 > y0:
                boxes.append((x0, y0, x1, y1))
    return boxes


def _normalize_planview_bbox(raw: Any, pv: PdfPageVectors) -> BBox:
    if isinstance(raw, (list, tuple)) and len(raw) == 4:
        x0, y0, x1, y1 = (float(v) for v in raw)
        if x1 > x0 and y1 > y0:
            return (x0, y0, x1, y1)
    return (0.0, 0.0, pv.width_pt, pv.height_pt)


def _find_isolated_black_frames(
    pv: PdfPageVectors,
    planview_bbox_pt: BBox,
    inset_boxes_pt: list[BBox],
    gray_union_pdf: BaseGeometry,
) -> list[BBox]:
    """Find unmasked axis-aligned black stroke frames isolated from continuous main pavement."""
    nx0, ny0, nx1, ny1 = planview_bbox_pt
    nw = max(nx1 - nx0, 1.0)
    nh = max(ny1 - ny0, 1.0)
    neat_area = nw * nh
    frames: list[BBox] = []

    for st in pv.strokes:
        if not is_black_rgb(st.color) or not (0.15 <= st.line_width_pt <= 1.2):
            continue
        if not _is_axis_aligned_rect_stroke(st.geom):
            continue
        x0, y0, x1, y1 = st.geom.bounds
        w, h = x1 - x0, y1 - y0
        if not (25.0 <= w <= 320.0 and 25.0 <= h <= 340.0):
            continue
        if w * h > 0.45 * neat_area:
            continue
        if x0 < nx0 - 1.5 or y0 < ny0 - 1.5 or x1 > nx1 + 1.5 or y1 > ny1 + 1.5:
            continue
        bbox = (x0, y0, x1, y1)
        if _bbox_iou(bbox, planview_bbox_pt) > 0.85:
            continue
        if any(_bbox_iou(bbox, ib) > 0.85 for ib in inset_boxes_pt):
            continue

        # Skip source callout frames embedded inside continuous main-airport pavement.
        bgeom = box(x0, y0, x1, y1)
        if not gray_union_pdf.is_empty:
            collar = bgeom.buffer(2.0).difference(bgeom.buffer(0.2))
            if collar.area > 0.0 and gray_union_pdf.intersection(collar).area / collar.area > 0.05:
                continue
        frames.append(bbox)

    return frames


def _apply_disconnected_inset_guard(
    pv: PdfPageVectors,
    planview_bbox_pt: BBox,
    inset_boxes_pt: list[BBox],
    gray_union_pdf: BaseGeometry,
    pavement_aeqd: BaseGeometry,
    affine_pdf_to_aeqd: AffineRow,
    rwy_union_aeqd: BaseGeometry,
) -> tuple[BaseGeometry | None, str | None]:
    """Fail closed or drop disconnected pavement components framed inside unmasked scale-mismatched insets."""
    polys = _to_valid_polygons(pavement_aeqd)
    if not polys:
        return None, "no_pavement_polygons"

    far_indices = [
        idx for idx, poly in enumerate(polys) if poly.area >= _MIN_FRAGMENT_AREA_M2 and poly.distance(rwy_union_aeqd) > _DISCONNECTED_DIST_M
    ]
    if not far_indices:
        return pavement_aeqd, None

    frames_pdf = _find_isolated_black_frames(pv, planview_bbox_pt, inset_boxes_pt, gray_union_pdf)
    if not frames_pdf:
        return pavement_aeqd, None

    frames_aeqd = [(fb, apply_affine_geom(box(*fb), affine_pdf_to_aeqd)) for fb in frames_pdf]
    black_fills_pdf = [f.geom for f in pv.fills if is_black_rgb(f.color) and f.geom.area >= 12.0]
    drop_indices: set[int] = set()

    for idx in far_indices:
        poly = polys[idx]
        for fb, frame_aeqd in frames_aeqd:
            if not frame_aeqd.intersects(poly):
                continue
            if frame_aeqd.intersection(poly).area / max(poly.area, 1e-6) < 0.80:
                continue

            fx0, fy0, fx1, fy1 = fb
            fgeom_pdf = box(fx0, fy0, fx1, fy1)
            inside_text = " ".join(t.text for t in pv.text_spans if fx0 - 1.0 <= t.x <= fx1 + 1.0 and fy0 - 1.0 <= t.y <= fy1 + 1.0)
            has_inset_text = bool(_INSET_FRAME_TEXT_RE.search(inside_text))

            blk_hits = [g.intersection(fgeom_pdf) for g in black_fills_pdf if g.intersects(fgeom_pdf)]
            blk_area_pt2 = sum(g.area for g in blk_hits)
            has_mismatched_scale_bars = False
            if blk_area_pt2 >= 40.0:
                blk_aeqd = apply_affine_geom(shapely.unary_union(blk_hits), affine_pdf_to_aeqd)
                overlap_frac = blk_aeqd.intersection(rwy_union_aeqd).area / max(blk_aeqd.area, 1e-6)
                if overlap_frac < 0.50:
                    has_mismatched_scale_bars = True

            if has_inset_text or has_mismatched_scale_bars or poly.area >= _LARGE_FRAMED_INSET_AREA_M2:
                return None, "disconnected_inset_scale_mismatch"

            # Small isolated swatch inside a legend/notes frame with no inset indicators.
            drop_indices.add(idx)
            break

    if not drop_indices:
        return pavement_aeqd, None

    kept = [p for i, p in enumerate(polys) if i not in drop_indices]
    if not kept:
        return None, "no_pavement_after_swatch_filter"
    return (kept[0] if len(kept) == 1 else shapely.unary_union(kept)), None


def clean_pavement_polygons(
    geom: BaseGeometry | None,
    min_frag_area_m2: float = _MIN_FRAGMENT_AREA_M2,
    min_hole_area_m2: float = _MIN_HOLE_AREA_M2,
) -> Polygon | MultiPolygon | None:
    """Strip exterior fragments `< min_frag_area_m2` and interior micro-holes `< min_hole_area_m2`."""
    kept: list[Polygon] = []
    for poly in _to_valid_polygons(geom):
        if poly.area < min_frag_area_m2:
            continue
        kept_holes = [ring for ring in poly.interiors if Polygon(ring).area >= min_hole_area_m2]
        rebuilt = Polygon(poly.exterior, kept_holes)
        if not rebuilt.is_valid:
            for sub in _to_valid_polygons(rebuilt):
                if sub.area < min_frag_area_m2:
                    continue
                sub_holes = [ring for ring in sub.interiors if Polygon(ring).area >= min_hole_area_m2]
                sub_clean = Polygon(sub.exterior, sub_holes)
                if sub_clean.area >= min_frag_area_m2:
                    kept.append(sub_clean)
            continue
        if rebuilt.area >= min_frag_area_m2:
            kept.append(rebuilt)

    if not kept:
        return None
    merged = shapely.unary_union(kept) if len(kept) > 1 else kept[0]
    final_polys = [p for p in _to_valid_polygons(merged) if p.area >= min_frag_area_m2]
    if not final_polys:
        return None
    return final_polys[0] if len(final_polys) == 1 else MultiPolygon(final_polys)


def extract_pavement_from_vectors(
    pv: PdfPageVectors,
    affine_pdf_to_aeqd: AffineRow,
    rwy_union_aeqd: BaseGeometry,
    planview_bbox_pt: BBox | None = None,
    inset_boxes_pt: list[BBox] | None = None,
    stopways_aeqd: BaseGeometry | None = None,
    simplify_tol_m: float = _SIMPLIFY_TOL_M,
) -> tuple[Polygon | MultiPolygon | None, str | None]:
    """Extract, mask, project, guard, subtract, clean, and simplify `RGB(0.812)` APD pavement in AEQD."""
    if rwy_union_aeqd is None or rwy_union_aeqd.is_empty:
        return None, "no_runway_reference"
    decomp = decompose_affine(affine_pdf_to_aeqd)
    if decomp["det"] <= 0.0 or not math.isfinite(decomp["scale_m_per_pt"]):
        return None, "invalid_affine"

    insets = list(inset_boxes_pt or [])
    if not insets:
        joined_text = " ".join(t.text for t in pv.text_spans)
        if _UNMASKED_INSET_TEXT_RE.search(joined_text):
            return None, "unmasked_inset_text_warning"

    pv_bbox = planview_bbox_pt if planview_bbox_pt is not None else (0.0, 0.0, pv.width_pt, pv.height_pt)
    pv_box = box(*pv_bbox)
    inset_mask = build_inset_mask(insets, pad_pt=_INSET_PAD_PT)

    gray_parts: list[Polygon] = []
    for fill in pv.fills:
        if not is_pavement_gray_exact(fill.color):
            continue
        geom = fill.geom
        if not geom.intersects(pv_box):
            continue
        geom = geom.intersection(pv_box)
        if inset_mask is not None and geom.intersects(inset_mask):
            geom = geom.difference(inset_mask)
        for poly in _to_valid_polygons(geom):
            if poly.area > 0.05:
                gray_parts.append(poly)

    if not gray_parts:
        return None, "no_pavement_gray"

    gray_union_pdf = shapely.unary_union(gray_parts)
    if gray_union_pdf.is_empty:
        return None, "no_pavement_gray"

    pavement_aeqd_raw = apply_affine_geom(gray_union_pdf, affine_pdf_to_aeqd)
    if pavement_aeqd_raw.is_valid:
        pavement_aeqd = pavement_aeqd_raw
    else:
        valid_aeqd = _to_valid_polygons(pavement_aeqd_raw)
        if not valid_aeqd:
            return None, "no_pavement_polygons"
        pavement_aeqd = valid_aeqd[0] if len(valid_aeqd) == 1 else shapely.unary_union(valid_aeqd)
    guarded, guard_err = _apply_disconnected_inset_guard(
        pv=pv,
        planview_bbox_pt=pv_bbox,
        inset_boxes_pt=insets,
        gray_union_pdf=gray_union_pdf,
        pavement_aeqd=pavement_aeqd,
        affine_pdf_to_aeqd=affine_pdf_to_aeqd,
        rwy_union_aeqd=rwy_union_aeqd,
    )
    if guard_err is not None or guarded is None:
        return None, guard_err or "disconnected_inset_scale_mismatch"

    clipped = guarded.intersection(rwy_union_aeqd.buffer(_RWY_CLIP_BUFFER_M))
    if clipped.is_empty:
        return None, "clipped_empty"

    subtracted = clipped.difference(rwy_union_aeqd)
    if stopways_aeqd is not None and not stopways_aeqd.is_empty:
        subtracted = subtracted.difference(stopways_aeqd)

    cleaned = clean_pavement_polygons(subtracted)
    if cleaned is None:
        return None, "empty_after_cleanup"

    simplified = cleaned.simplify(simplify_tol_m, preserve_topology=True)
    final_geom = clean_pavement_polygons(simplified)
    if final_geom is None:
        return None, "empty_after_simplify"
    return final_geom, None


def extract_airport_pavement(
    pdf_path: str | Path,
    airport_id: str,
    georef: dict[str, Any],
    rwy_union_aeqd: BaseGeometry,
    stopways_aeqd: BaseGeometry | None = None,
) -> tuple[dict[str, Any] | None, str | None]:
    """Extract a WGS84 GeoJSON feature for one verified civil APD airport, or return a reject reason."""
    if georef.get("verified") is not True:
        return None, str(georef.get("reject_reason") or "not_verified")
    if georef.get("has_unmasked_inset_warning") is True:
        return None, "has_unmasked_inset_warning"

    affine = _is_valid_affine(georef.get("affine_pdf_to_aeqd"))
    lon0 = georef.get("lon0")
    lat0 = georef.get("lat0")
    if affine is None or not isinstance(lon0, (int, float)) or not isinstance(lat0, (int, float)):
        return None, "missing_georef_transform"
    lon0_f, lat0_f = float(lon0), float(lat0)
    if not (math.isfinite(lon0_f) and math.isfinite(lat0_f)):
        return None, "missing_georef_transform"

    pdf_p = Path(pdf_path)
    if not pdf_p.is_file():
        return None, "missing_pdf"
    pdf_bytes = pdf_p.read_bytes()
    expected_sha = georef.get("pdf_sha256")
    if expected_sha and hashlib.sha256(pdf_bytes).hexdigest() != expected_sha:
        return None, "pdf_sha256_mismatch"

    pv = extract_page_vectors(pdf_bytes, page_index=0, extract_text=True)
    pv_bbox = _normalize_planview_bbox(georef.get("planview_bbox_pt"), pv)
    inset_boxes = _normalize_inset_boxes(georef.get("inset_boxes_pt"))

    geom_aeqd, reject_reason = extract_pavement_from_vectors(
        pv=pv,
        affine_pdf_to_aeqd=affine,
        rwy_union_aeqd=rwy_union_aeqd,
        planview_bbox_pt=pv_bbox,
        inset_boxes_pt=inset_boxes,
        stopways_aeqd=stopways_aeqd,
    )
    if reject_reason is not None or geom_aeqd is None:
        return None, reject_reason or "empty_pavement"

    wgs_geom = project_from_aeqd(geom_aeqd, lon0_f, lat0_f)
    if not wgs_geom.is_valid:
        wgs_geom = shapely.make_valid(wgs_geom)
    # Snap topologically onto the 1e-6 deg GeoJSON rounding grid so rounding never introduces self-intersections.
    snapped_wgs = shapely.set_precision(wgs_geom, grid_size=1e-6)
    valid_wgs_polys = _to_valid_polygons(snapped_wgs)
    if not valid_wgs_polys:
        return None, "empty_wgs84_geometry"
    final_wgs = valid_wgs_polys[0] if len(valid_wgs_polys) == 1 else MultiPolygon(valid_wgs_polys)
    if not final_wgs.is_valid:
        final_wgs = shapely.unary_union(valid_wgs_polys, grid_size=1e-6)
    geom_dict = geometry_to_rounded_geojson(final_wgs, decimals=6)
    if geom_dict is None:
        return None, "empty_wgs84_geometry"

    props = clean_properties(
        {
            "airport_id": airport_id,
            "source": "DTPP",
            "runway_iou": georef.get("runway_iou"),
            "median_edge_err_m": georef.get("median_edge_err_m"),
        }
    )
    return {"type": "Feature", "geometry": geom_dict, "properties": props}, None


def _reproject_aeqd_if_needed(
    geom_aeqd: BaseGeometry,
    src_lon0: float,
    src_lat0: float,
    dst_lon0: float,
    dst_lat0: float,
) -> BaseGeometry:
    if abs(src_lon0 - dst_lon0) <= 1e-6 and abs(src_lat0 - dst_lat0) <= 1e-6:
        return geom_aeqd
    return project_to_aeqd(project_from_aeqd(geom_aeqd, src_lon0, src_lat0), dst_lon0, dst_lat0)


def _load_geojson_or_geojsonl_features(path: str | Path) -> list[dict[str, Any]]:
    p = Path(path)
    if not p.exists():
        return []
    if p.suffix.lower() == ".geojsonl":
        features: list[dict[str, Any]] = []
        with open(p, encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if line:
                    features.append(json.loads(line))
        return features
    with open(p, encoding="utf-8") as f:
        data = json.load(f)
    return list(data.get("features") or [])


def _load_stopways_aeqd(
    stopways_paths: list[str | Path],
    alias_to_canonical: dict[str, str],
    target_origins: dict[str, tuple[float, float]],
) -> dict[str, BaseGeometry]:
    grouped: dict[str, list[BaseGeometry]] = {}
    for sp in stopways_paths:
        for ft in _load_geojson_or_geojsonl_features(sp):
            props = ft.get("properties") or {}
            cid = str(props.get("airport_id") or "").strip().upper()
            if not cid:
                cid = resolve_canonical_airport_id(
                    props.get("ICAO_ID") or props.get("icao_id"),
                    props.get("FAA_ID") or props.get("faa_id"),
                    None,
                    alias_to_canonical,
                )
            if not cid or cid not in target_origins:
                continue
            geom_raw = ft.get("geometry")
            if not geom_raw:
                continue
            g_wgs = shapely.geometry.shape(geom_raw)
            if g_wgs.is_empty:
                continue
            lon0, lat0 = target_origins[cid]
            for poly in _to_valid_polygons(project_to_aeqd(g_wgs, lon0, lat0)):
                if poly.area > 0.1:
                    grouped.setdefault(cid, []).append(poly)
    return {cid: shapely.unary_union(polys) for cid, polys in grouped.items()}


def _build_alias_map(
    am_aprons_path: str | Path,
    am_taxiways_path: str | Path,
    manifest_records: list[dict[str, Any]],
) -> dict[str, str]:
    alias_to_canonical, _airport_info, _nasr_runways = load_airport_and_nasr_context()
    for raw_path in (am_aprons_path, am_taxiways_path):
        p = Path(raw_path)
        if not p.exists():
            continue
        with open(p, encoding="utf-8") as f:
            data = json.load(f)
        for ft in data.get("features", []):
            props = ft.get("properties") or {}
            icao = str(props.get("ICAO_ID") or "").strip().upper()
            faa = str(props.get("FAA_ID") or "").strip().upper()
            if icao and faa:
                alias_to_canonical.setdefault(faa, alias_to_canonical.get(icao, icao))
    for rec in manifest_records:
        cid = str(rec.get("airport_id") or "").strip().upper()
        if not cid:
            continue
        apt_ident = str(rec.get("apt_ident") or "").strip().upper()
        icao_ident = str(rec.get("icao_ident") or "").strip().upper()
        if apt_ident:
            alias_to_canonical.setdefault(apt_ident, cid)
        if icao_ident:
            alias_to_canonical.setdefault(icao_ident, cid)
    return alias_to_canonical


def _worker_extract(task: _PavementTask) -> tuple[str, dict[str, Any] | None, str | None]:
    try:
        lon0 = float(task.georef["lon0"])
        lat0 = float(task.georef["lat0"])
        rwy_aeqd = _reproject_aeqd_if_needed(task.rwy_union_aeqd, task.rwy_lon0, task.rwy_lat0, lon0, lat0)
        ft, reason = extract_airport_pavement(
            pdf_path=task.pdf_path,
            airport_id=task.airport_id,
            georef=task.georef,
            rwy_union_aeqd=rwy_aeqd,
            stopways_aeqd=task.stopways_aeqd,
        )
        return task.airport_id, ft, reason
    except Exception as exc:
        return task.airport_id, None, f"exception:{type(exc).__name__}:{exc}"


def run_pavement_batch(
    georef_path: str | Path = DTPP_GEOREF_PATH,
    cache_dir: str | Path = DTPP_CACHE_DIR,
    runways_path: str | Path = "data/diagrams/runways.geojsonl",
    am_aprons_path: str | Path = "data/am_aprons_raw.geojson",
    am_taxiways_path: str | Path = "data/am_taxiways_raw.geojson",
    am_stopways_path: str | Path = "data/am_stopways_raw.geojson",
    output_path: str | Path = DTPP_PAVEMENT_RAW_PATH,
    max_workers: int | None = None,
    airports: set[str] | None = None,
) -> dict[str, Any]:
    """Run parallel civil non-AM APD pavement extraction across verified `dtpp_georef.json` records."""
    t0 = time.perf_counter()
    georef_data: dict[str, dict[str, Any]] = json.loads(Path(georef_path).read_text(encoding="utf-8"))
    cache = Path(cache_dir)
    pdfs_dir = cache / DTPP_PDFS_DIRNAME
    manifest_path = cache / DTPP_MANIFEST_NAME
    manifest_records: list[dict[str, Any]] = []
    if manifest_path.exists():
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        manifest_records = list(manifest.get("records") or [])

    military_airports = {
        str(rec.get("airport_id") or "").strip().upper()
        for rec in manifest_records
        if str(rec.get("military") or "N").strip().upper() == "M"
    }
    alias_to_canonical = _build_alias_map(am_aprons_path, am_taxiways_path, manifest_records)
    am_pavement_airports = _load_am_airports(am_aprons_path, alias_to_canonical) | _load_am_airports(am_taxiways_path, alias_to_canonical)
    rwy_refs = load_runway_refs(runways_path)

    rejections: Counter[str] = Counter()
    eligible_entries: list[tuple[str, dict[str, Any]]] = []
    target_origins: dict[str, tuple[float, float]] = {}

    for raw_cid in sorted(georef_data):
        cid = raw_cid.strip().upper()
        if airports and cid not in airports:
            continue
        meta = georef_data[raw_cid]
        if cid in am_pavement_airports:
            rejections["already_in_am"] += 1
            continue
        if cid in military_airports:
            rejections["military_airport"] += 1
            continue
        if meta.get("verified") is not True:
            rejections[f"georef:{meta.get('reject_reason') or 'unverified'}"] += 1
            continue
        if meta.get("has_unmasked_inset_warning") is True:
            rejections["has_unmasked_inset_warning"] += 1
            print(f"[dtpp.pavement] rejected {cid}: has_unmasked_inset_warning")
            continue
        if cid not in rwy_refs:
            rejections["no_runway_reference"] += 1
            print(f"[dtpp.pavement] rejected {cid}: no_runway_reference")
            continue
        lon0, lat0 = meta.get("lon0"), meta.get("lat0")
        if not isinstance(lon0, (int, float)) or not isinstance(lat0, (int, float)):
            rejections["missing_georef_transform"] += 1
            continue
        eligible_entries.append((cid, meta))
        target_origins[cid] = (float(lon0), float(lat0))

    stopways_by_apt = _load_stopways_aeqd([am_stopways_path], alias_to_canonical, target_origins)

    tasks: list[_PavementTask] = []
    for cid, meta in eligible_entries:
        pdf_name = str(meta.get("pdf_name") or "").strip()
        pdf_p = pdfs_dir / pdf_name
        if not pdf_name or not pdf_p.is_file():
            rejections["missing_pdf"] += 1
            continue
        ref = rwy_refs[cid]
        tasks.append(
            _PavementTask(
                airport_id=cid,
                pdf_path=str(pdf_p),
                georef=meta,
                rwy_union_aeqd=ref.rwy_union_aeqd,
                rwy_lon0=ref.lon0,
                rwy_lat0=ref.lat0,
                stopways_aeqd=stopways_by_apt.get(cid),
            )
        )

    workers = max_workers or min(os.cpu_count() or 4, 8)
    extracted: dict[str, dict[str, Any]] = {}
    if workers <= 1 or len(tasks) <= 2:
        results = [_worker_extract(t) for t in tasks]
    else:
        with concurrent.futures.ProcessPoolExecutor(max_workers=workers) as pool:
            results = list(pool.map(_worker_extract, tasks))

    for cid, ft, reason in results:
        if ft is not None:
            extracted[cid] = ft
        else:
            code = reason or "unknown"
            rejections[code] += 1
            print(f"[dtpp.pavement] rejected {cid}: {code}")

    features = [extracted[cid] for cid in sorted(extracted)]
    fc = {"type": "FeatureCollection", "features": features}

    out_p = Path(output_path)
    out_p.parent.mkdir(parents=True, exist_ok=True)
    tmp_p = out_p.with_suffix(".geojson.tmp")
    tmp_p.write_text(json.dumps(fc, separators=(",", ":")), encoding="utf-8")
    os.replace(tmp_p, out_p)

    elapsed = time.perf_counter() - t0
    size_bytes = out_p.stat().st_size
    print(
        f"Extracted {len(features)} civil d-TPP pavement airports in {elapsed:.2f}s "
        f"({size_bytes / (1024 * 1024):.2f} MiB, {sum(rejections.values())} skipped/rejected): "
        f"{dict(rejections.most_common())}"
    )
    return {
        "extracted_count": len(features),
        "rejected": dict(rejections),
        "wall_sec": round(elapsed, 2),
        "size_bytes": size_bytes,
        "output_path": str(out_p),
    }


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description="Extract non-AM civil FAA d-TPP APD pavement polygons")
    parser.add_argument("--georef", default=DTPP_GEOREF_PATH)
    parser.add_argument("--cache-dir", default=DTPP_CACHE_DIR)
    parser.add_argument("--runways", default="data/diagrams/runways.geojsonl")
    parser.add_argument("--am-aprons", default="data/am_aprons_raw.geojson")
    parser.add_argument("--am-taxiways", default="data/am_taxiways_raw.geojson")
    parser.add_argument("--am-stopways", default="data/am_stopways_raw.geojson")
    parser.add_argument("--output", default=DTPP_PAVEMENT_RAW_PATH)
    parser.add_argument("--workers", type=int, default=0, help="Worker processes (0 = auto)")
    parser.add_argument("--airports", default="", help="Optional comma-separated airport IDs")
    args = parser.parse_args(argv)
    apt_filter = {s.strip().upper() for s in args.airports.split(",") if s.strip()} if args.airports else None
    run_pavement_batch(
        georef_path=args.georef,
        cache_dir=args.cache_dir,
        runways_path=args.runways,
        am_aprons_path=args.am_aprons,
        am_taxiways_path=args.am_taxiways,
        am_stopways_path=args.am_stopways,
        output_path=args.output,
        max_workers=args.workers or None,
        airports=apt_filter,
    )


if __name__ == "__main__":
    main()
