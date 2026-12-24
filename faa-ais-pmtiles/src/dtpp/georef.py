"""Zero-OCR georeferencing for FAA d-TPP Airport Diagram (APD) PDFs.

Pipeline:
1. Detect outer neatline `N` and magnified `0.39 pt` inset boxes (excluding `"SEE INSET"` source
   callouts on the main diagram); mask `+1.0 pt` around each detected inset.
2. Decompose black runway fills across multiple dominant axes (`1.5°` clustering), bridging
   collinear knockout/intersection gaps `<= 50 pt` so X/A-shaped unions (`KSEE`, `KGRB`, `KMSN`)
   resolve into clean centerline ribbons.
3. Run exhaustive pairwise multi-runway 2D similarity RANSAC (`det > 0`, `1.5..25 m/pt`) against
   `data/diagrams/runways.geojsonl` in local AEQD meters, plus selectable lat/lon graticule text
   fallback (joining split `DD°` + `MM'W` baseline tokens within `14 pt`).
4. Disambiguate single-runway / near-tied 180° hypotheses via (a) selectable text, (b) north-arrow
   vector heading, (c) IAC-9 `30"`/`60"` graticule phase, and (d) OSM ramp-side correlation —
   failing closed if still ambiguous.
5. Snap IAC-9 `0.39 pt` graticule hairlines (`<= 3.0 pt`) and refine a 6-DOF affine via Huber IRLS.
6. Enforce strict self-verification (`runway_iou >= 0.75`, `median_edge_err_m <= 3.0`,
   anisotropy `<= 1.5%`, shear `<= 1.0°`, `cos(lat)` extent sanity) and emit `data/dtpp_georef.json`.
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
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import numpy as np
import shapely
from shapely.affinity import affine_transform, rotate
from shapely.geometry import LineString, MultiLineString, MultiPolygon, Point, Polygon, box
from shapely.geometry.base import BaseGeometry
from shapely.ops import nearest_points
from shapely.prepared import prep

from src.diagrams import project_from_aeqd, project_to_aeqd
from src.dtpp import (
    DTPP_CACHE_DIR,
    DTPP_GEOREF_PATH,
    DTPP_MANIFEST_NAME,
    DTPP_PDFS_DIRNAME,
    RGB_HOTSPOT_AMBER,
    RGB_PAVEMENT_GRAY,
)
from src.dtpp.pdf_stream import PdfPageVectors, TextSpan, extract_page_vectors

# Row-major 6-tuple (a11, a12, tx, a21, a22, ty): x' = a11*x + a12*y + tx, y' = a21*x + a22*y + ty.
AffineRow = tuple[float, float, float, float, float, float]
BBox = tuple[float, float, float, float]

_MIN_SCALE_M_PER_PT = 1.5
_MAX_SCALE_M_PER_PT = 40.0
_MIN_RUNWAY_IOU = 0.75
_MAX_MEDIAN_EDGE_ERR_M = 3.0
_MIN_WIDTH_NORMALIZED_IOU = 0.85
_MAX_ANISOTROPY = 0.015
_MAX_SHEAR_DEG = 1.0
_GRATICULE_SNAP_TOL_PT = 3.0
_GRATICULE_STEP_DEG = 0.5 / 60.0  # 30" (covers both 30" and 1' grids)
_INSET_PAD_PT = 1.0

_INSET_TEXT_WARNING_RE = re.compile(r"\b(?:INSET|NOT\s+TO\s+SCALE)\b", re.IGNORECASE)
_LATLON_TOKEN_RE = re.compile(
    r"(\d{1,3})\s*°\s*(\d{1,2}(?:\.\d+)?)\s*['′’](?:\s*(\d{1,2}(?:\.\d+)?)\s*[\"″”])?[ \t]?([NSEW])",
    re.IGNORECASE,
)
_RWY_END_TOKEN_RE = re.compile(r"^0?(\d{1,2})([LRCW]?)$", re.IGNORECASE)


@dataclass(slots=True)
class PdfRunwayRibbon:
    p1: tuple[float, float]
    p2: tuple[float, float]
    width_pt: float
    length_pt: float
    angle_deg: float  # [0, 180)
    edge_support_pt: float


@dataclass(slots=True)
class RefRunway:
    runway_id: str
    end1_label: str
    end2_label: str
    p1: tuple[float, float]
    p2: tuple[float, float]
    width_m: float
    length_m: float
    poly_aeqd: BaseGeometry


@dataclass(slots=True)
class AirportRef:
    airport_id: str
    lon0: float
    lat0: float
    runways: list[RefRunway]
    rwy_union_aeqd: BaseGeometry
    max_rwy_len_m: float


@dataclass(slots=True)
class GraticuleSegment:
    p1: tuple[float, float]
    p2: tuple[float, float]
    angle_deg: float  # [0, 180)
    length_pt: float


@dataclass(slots=True)
class CandidateHyp:
    affine: AffineRow
    iou: float
    source: str


def is_black_rgb(color: tuple[float, float, float], tol: float = 0.08) -> bool:
    return max(color) <= tol


def is_pavement_gray_rgb(color: tuple[float, float, float], tol: float = 0.015) -> bool:
    return (
        abs(color[0] - RGB_PAVEMENT_GRAY[0]) <= tol
        and abs(color[1] - RGB_PAVEMENT_GRAY[1]) <= tol
        and abs(color[2] - RGB_PAVEMENT_GRAY[2]) <= tol
    )


def is_hotspot_amber_rgb(color: tuple[float, float, float], tol: float = 0.025) -> bool:
    return (
        abs(color[0] - RGB_HOTSPOT_AMBER[0]) <= tol
        and abs(color[1] - RGB_HOTSPOT_AMBER[1]) <= tol
        and abs(color[2] - RGB_HOTSPOT_AMBER[2]) <= tol
    )


def apply_affine_pt(m: AffineRow, x: float, y: float) -> tuple[float, float]:
    return (m[0] * x + m[1] * y + m[2], m[3] * x + m[4] * y + m[5])


def apply_affine_geom(geom: BaseGeometry, m: AffineRow) -> BaseGeometry:
    # Shapely expects [a, b, d, e, xoff, yoff] corresponding to [a11, a12, a21, a22, tx, ty].
    return affine_transform(geom, [m[0], m[1], m[3], m[4], m[2], m[5]])


def invert_affine(m: AffineRow) -> AffineRow | None:
    a11, a12, tx, a21, a22, ty = m
    det = a11 * a22 - a12 * a21
    if not math.isfinite(det) or abs(det) < 1e-12:
        return None
    inv_d = 1.0 / det
    b11 = a22 * inv_d
    b12 = -a12 * inv_d
    b21 = -a21 * inv_d
    b22 = a11 * inv_d
    ux = -(b11 * tx + b12 * ty)
    uy = -(b21 * tx + b22 * ty)
    return (b11, b12, ux, b21, b22, uy)


def decompose_affine(m: AffineRow) -> dict[str, float]:
    a11, a12, _tx, a21, a22, _ty = m
    det = a11 * a22 - a12 * a21
    s_x = math.hypot(a11, a21)
    s_y = math.hypot(a12, a22)
    scale = math.sqrt(abs(det)) if det != 0.0 else 0.0
    anisotropy = abs(s_x / s_y - 1.0) if s_y > 1e-12 else float("inf")
    if s_x > 1e-12 and s_y > 1e-12:
        cos_ang = max(-1.0, min(1.0, (a11 * a12 + a21 * a22) / (s_x * s_y)))
        shear_deg = abs(90.0 - math.degrees(math.acos(cos_ang)))
    else:
        shear_deg = 90.0
    rot_deg = math.degrees(math.atan2(a21, a11))
    return {
        "det": det,
        "s_x": s_x,
        "s_y": s_y,
        "scale_m_per_pt": scale,
        "rotation_deg": rot_deg,
        "anisotropy": anisotropy,
        "shear_deg": shear_deg,
    }


def _similarity_from_points(
    a1: tuple[float, float],
    a2: tuple[float, float],
    b1: tuple[float, float],
    b2: tuple[float, float],
) -> AffineRow | None:
    dax, day = a2[0] - a1[0], a2[1] - a1[1]
    dbx, dby = b2[0] - b1[0], b2[1] - b1[1]
    denom = dax * dax + day * day
    if denom < 1e-6:
        return None
    # Complex division db / da gives (c, s) = (scale*cos, scale*sin), enforcing det > 0.
    c = (dbx * dax + dby * day) / denom
    s = (dby * dax - dbx * day) / denom
    tx = b1[0] - (c * a1[0] - s * a1[1])
    ty = b1[1] - (s * a1[0] + c * a1[1])
    return (c, -s, tx, s, c, ty)


def _ang_diff_180(a: float, b: float) -> float:
    d = abs((a - b) % 180.0)
    return min(d, 180.0 - d)


def _ang_diff_360(a: float, b: float) -> float:
    d = abs((a - b) % 360.0)
    return min(d, 360.0 - d)


def _iter_polygons(geom: BaseGeometry) -> list[Polygon]:
    if geom is None or geom.is_empty:
        return []
    if isinstance(geom, Polygon):
        return [geom]
    if isinstance(geom, MultiPolygon):
        return [g for g in geom.geoms if not g.is_empty]
    return [g for g in shapely.get_parts(geom) if isinstance(g, Polygon) and not g.is_empty]


def _iter_lines(geom: BaseGeometry) -> list[LineString]:
    if geom is None or geom.is_empty:
        return []
    if isinstance(geom, LineString):
        return [geom]
    if isinstance(geom, MultiLineString):
        return [g for g in geom.geoms if not g.is_empty]
    return [g for g in shapely.get_parts(geom) if isinstance(g, LineString) and not g.is_empty]


def _is_axis_aligned_rect_stroke(geom: BaseGeometry, tol_pt: float = 0.8) -> bool:
    x0, y0, x1, y1 = geom.bounds
    w, h = x1 - x0, y1 - y0
    if w < 10.0 or h < 10.0:
        return False
    expected_perim = 2.0 * (w + h)
    if geom.length < expected_perim - 2.0 or geom.length > expected_perim + 6.0:
        return False
    for ls in _iter_lines(geom):
        coords = list(ls.coords)
        for i in range(len(coords) - 1):
            px0, py0 = coords[i]
            px1, py1 = coords[i + 1]
            dx, dy = abs(px1 - px0), abs(py1 - py0)
            if dx > tol_pt and dy > tol_pt:
                return False
            # Confirm edge hugs the bounding rectangle.
            if dx <= tol_pt:
                if abs(px0 - x0) > tol_pt and abs(px0 - x1) > tol_pt:
                    return False
            elif abs(py0 - y0) > tol_pt and abs(py0 - y1) > tol_pt:
                return False
    return True


def _bbox_iou(a: BBox, b: BBox) -> float:
    ix0, iy0 = max(a[0], b[0]), max(a[1], b[1])
    ix1, iy1 = min(a[2], b[2]), min(a[3], b[3])
    if ix1 <= ix0 or iy1 <= iy0:
        return 0.0
    inter = (ix1 - ix0) * (iy1 - iy0)
    aa = (a[2] - a[0]) * (a[3] - a[1])
    ab = (b[2] - b[0]) * (b[3] - b[1])
    denom = aa + ab - inter
    return inter / denom if denom > 0.0 else 0.0


def build_inset_mask(inset_boxes_pt: list[BBox], pad_pt: float = _INSET_PAD_PT) -> BaseGeometry | None:
    if not inset_boxes_pt:
        return None
    expanded = [box(x0 - pad_pt, y0 - pad_pt, x1 + pad_pt, y1 + pad_pt) for x0, y0, x1, y1 in inset_boxes_pt]
    return shapely.union_all(expanded) if len(expanded) > 1 else expanded[0]


def detect_inset_boxes(pv: PdfPageVectors) -> tuple[BBox, list[BBox], bool]:
    """Detect outer neatline `N`, magnified `0.39 pt` inset rectangles, and unmasked inset warnings."""
    rect_candidates: list[tuple[BBox, float]] = []
    for st in pv.strokes:
        if not is_black_rgb(st.color) or not (0.15 <= st.line_width_pt <= 1.2):
            continue
        if not _is_axis_aligned_rect_stroke(st.geom):
            continue
        x0, y0, x1, y1 = st.geom.bounds
        rect_candidates.append(((x0, y0, x1, y1), st.line_width_pt))

    # Pick outer neatline `N`: largest black frame spanning most of the page.
    min_nw = 0.60 * pv.width_pt
    min_nh = 0.60 * pv.height_pt
    neat_candidates = [
        b for b, _lw in rect_candidates if (b[2] - b[0]) >= min_nw and (b[3] - b[1]) >= min_nh and (b[2] - b[0]) < pv.width_pt * 0.995
    ]
    if neat_candidates:
        neatline = max(neat_candidates, key=lambda b: (b[2] - b[0]) * (b[3] - b[1]))
    else:
        # Fallback: page bounds if outer neatline is drawn as 4 independent edges.
        neatline = _find_neatline_from_edges(pv) or (0.0, 0.0, pv.width_pt, pv.height_pt)

    nx0, ny0, nx1, ny1 = neatline
    neat_area = max((nx1 - nx0) * (ny1 - ny0), 1.0)

    gray_fills = [f.geom for f in pv.fills if is_pavement_gray_rgb(f.color) and f.geom.area > 0.1]
    gray_union = shapely.union_all(gray_fills) if gray_fills else shapely.GeometryCollection()
    black_nonglyph = [
        f.geom
        for f in pv.fills
        if is_black_rgb(f.color)
        and (f.geom.area >= 15.0 or max(f.geom.bounds[2] - f.geom.bounds[0], f.geom.bounds[3] - f.geom.bounds[1]) >= 12.0)
    ]
    amber_curves = [st.geom for st in pv.strokes if is_hotspot_amber_rgb(st.color) and st.has_curve]

    raw_insets: list[BBox] = []
    for bbox, lw in rect_candidates:
        if not (0.18 <= lw <= 0.65):
            continue
        x0, y0, x1, y1 = bbox
        w, h = x1 - x0, y1 - y0
        if not (40.0 <= w <= 280.0 and 40.0 <= h <= 320.0):
            continue
        if w * h > 0.45 * neat_area:
            continue
        if x0 < nx0 - 1.5 or y0 < ny0 - 1.5 or x1 > nx1 + 1.5 or y1 > ny1 + 1.5:
            continue
        if _bbox_iou(bbox, neatline) > 0.85:
            continue

        bgeom = box(x0, y0, x1, y1)
        # Skip main-diagram source callout frames labeled "SEE INSET" (e.g. KDEN concourses).
        inside_text = " ".join(t.text for t in pv.text_spans if x0 - 1.0 <= t.x <= x1 + 1.0 and y0 - 1.0 <= t.y <= y1 + 1.0)
        if "SEE INSET" in inside_text.upper():
            continue

        # Skip source frames embedded directly inside continuous main-airport pavement.
        if not gray_union.is_empty:
            collar = bgeom.buffer(2.0).difference(bgeom.buffer(0.2))
            if collar.area > 0.0:
                collar_gray_frac = gray_union.intersection(collar).area / collar.area
                if collar_gray_frac > 0.05:
                    continue

        gray_inside = gray_union.intersection(bgeom).area if not gray_union.is_empty else 0.0
        has_inset_content = gray_inside >= 25.0
        if not has_inset_content and black_nonglyph and amber_curves:
            blk_hits = [g.intersection(bgeom) for g in black_nonglyph if g.intersects(bgeom)]
            blk_area = sum(g.area for g in blk_hits)
            if blk_area >= 40.0:
                amber_in_box = any(c.intersects(bgeom) and any(c.intersects(bg) for bg in blk_hits) for c in amber_curves)
                if amber_in_box:
                    has_inset_content = True

        if has_inset_content:
            raw_insets.append((round(x0, 2), round(y0, 2), round(x1, 2), round(y1, 2)))

    # Deduplicate nested/coincident frames, keeping larger outer frame.
    raw_insets.sort(key=lambda b: (b[2] - b[0]) * (b[3] - b[1]), reverse=True)
    inset_boxes: list[BBox] = []
    for cand in raw_insets:
        if any(_bbox_iou(cand, kept) > 0.85 for kept in inset_boxes):
            continue
        inset_boxes.append(cand)

    joined_text = " ".join(t.text for t in pv.text_spans)
    has_warning = (len(inset_boxes) == 0) and bool(_INSET_TEXT_WARNING_RE.search(joined_text))
    return (round(nx0, 2), round(ny0, 2), round(nx1, 2), round(ny1, 2)), inset_boxes, has_warning


def _find_neatline_from_edges(pv: PdfPageVectors) -> BBox | None:
    min_h = 0.55 * pv.width_pt
    min_v = 0.55 * pv.height_pt
    xs: list[float] = []
    ys: list[float] = []
    for st in pv.strokes:
        if not is_black_rgb(st.color) or not (0.15 <= st.line_width_pt <= 1.2):
            continue
        for ls in _iter_lines(st.geom):
            coords = list(ls.coords)
            for i in range(len(coords) - 1):
                x0, y0 = coords[i]
                x1, y1 = coords[i + 1]
                if abs(y1 - y0) <= 0.6 and abs(x1 - x0) >= min_h:
                    ys.append(0.5 * (y0 + y1))
                elif abs(x1 - x0) <= 0.6 and abs(y1 - y0) >= min_v:
                    xs.append(0.5 * (x0 + x1))
    if len(xs) >= 2 and len(ys) >= 2:
        x0, x1 = min(xs), max(xs)
        y0, y1 = min(ys), max(ys)
        if x1 - x0 >= min_h and y1 - y0 >= min_v:
            return (x0, y0, x1, y1)
    return None


def _cluster_dominant_angles(segments: list[tuple[float, float]], cluster_tol_deg: float = 1.5, min_total_len: float = 20.0) -> list[float]:
    """Greedy length-weighted peak clustering of undirected edge angles mod `180°`."""
    remaining = list(segments)
    axes: list[float] = []
    for _ in range(8):
        if not remaining:
            break
        best_ang = 0.0
        best_weight = 0.0
        # Coarse 0.5° sweep over candidate centers; exact weighted doubled-angle refinement follows.
        bin_weights = np.zeros(360, dtype=np.float64)
        for ang, length in remaining:
            idx = int(round(ang * 2.0)) % 360
            bin_weights[idx] += length
        for b in range(360):
            # Sum ±1.5° (= ±3 bins).
            w = sum(float(bin_weights[(b + k) % 360]) for k in range(-3, 4))
            if w > best_weight:
                best_weight = w
                best_ang = b * 0.5
        if best_weight < min_total_len:
            break
        # Center on the highest-weight bin inside the winning window so tied windows don't pick a left edge.
        best_b = int(round(best_ang * 2.0)) % 360
        peak_b = max(((best_b + k) % 360 for k in range(-3, 4)), key=lambda idx: float(bin_weights[idx]))
        best_ang = peak_b * 0.5
        inliers = [(a, ln) for a, ln in remaining if _ang_diff_180(a, best_ang) <= cluster_tol_deg + 0.25]
        if not inliers:
            break
        sx = sum(ln * math.cos(math.radians(2.0 * a)) for a, ln in inliers)
        sy = sum(ln * math.sin(math.radians(2.0 * a)) for a, ln in inliers)
        mean_ang = (0.5 * math.degrees(math.atan2(sy, sx))) % 180.0
        # Tight ±0.6° refinement prevents short diagonal fillets from tilting long runway axes.
        tight = [(a, ln) for a, ln in inliers if _ang_diff_180(a, mean_ang) <= 0.6]
        if tight:
            sx = sum(ln * math.cos(math.radians(2.0 * a)) for a, ln in tight)
            sy = sum(ln * math.sin(math.radians(2.0 * a)) for a, ln in tight)
            mean_ang = (0.5 * math.degrees(math.atan2(sy, sx))) % 180.0
        axes.append(mean_ang)
        remaining = [(a, ln) for a, ln in remaining if _ang_diff_180(a, mean_ang) > cluster_tol_deg + 0.5]
    return axes


def _merge_1d_intervals(intervals: list[tuple[float, float]], max_gap: float) -> list[tuple[float, float]]:
    if not intervals:
        return []
    ordered = sorted(intervals)
    merged = [ordered[0]]
    for lo, hi in ordered[1:]:
        p_lo, p_hi = merged[-1]
        if lo <= p_hi + max_gap:
            merged[-1] = (p_lo, max(p_hi, hi))
        else:
            merged.append((lo, hi))
    return merged


def _cluster_y_edges(edges: list[tuple[float, float, float]], tol_y: float = 0.45) -> list[tuple[float, list[tuple[float, float]]]]:
    """Cluster horizontal edge segments `(y, x0, x1)` by `y`."""
    if not edges:
        return []
    ordered = sorted(edges, key=lambda e: e[0])
    clusters: list[tuple[float, float, list[tuple[float, float]]]] = []  # (weighted_y_sum, total_len, intervals)
    for y, x0, x1 in ordered:
        ln = x1 - x0
        if clusters:
            wy, wsum, ivs = clusters[-1]
            cur_y = wy / wsum
            if abs(y - cur_y) <= tol_y:
                ivs.append((x0, x1))
                clusters[-1] = (wy + y * ln, wsum + ln, ivs)
                continue
        clusters.append((y * ln, ln, [(x0, x1)]))
    return [(wy / wsum, ivs) for wy, wsum, ivs in clusters]


def _interval_overlap_len(a: tuple[float, float], b: tuple[float, float]) -> float:
    return max(0.0, min(a[1], b[1]) - max(a[0], b[0]))


def _intersect_interval_lists(a_list: list[tuple[float, float]], b_list: list[tuple[float, float]]) -> list[tuple[float, float]]:
    out: list[tuple[float, float]] = []
    for al, ah in a_list:
        for bl, bh in b_list:
            lo, hi = max(al, bl), min(ah, bh)
            if hi - lo > 0.5:
                out.append((lo, hi))
    return sorted(out)


def _ribbon_overlap_duplicate(a: PdfRunwayRibbon, b: PdfRunwayRibbon) -> bool:
    if _ang_diff_180(a.angle_deg, b.angle_deg) > 3.0:
        return False
    rad = math.radians(a.angle_deg)
    ux, uy = math.cos(rad), math.sin(rad)
    nx, ny = -uy, ux
    ax_mid = (0.5 * (a.p1[0] + a.p2[0]), 0.5 * (a.p1[1] + a.p2[1]))
    bx_mid = (0.5 * (b.p1[0] + b.p2[0]), 0.5 * (b.p1[1] + b.p2[1]))
    perp = abs((bx_mid[0] - ax_mid[0]) * nx + (bx_mid[1] - ax_mid[1]) * ny)
    if perp > max(a.width_pt, b.width_pt) * 0.75:
        return False
    a_s = sorted((p[0] * ux + p[1] * uy) for p in (a.p1, a.p2))
    b_s = sorted((p[0] * ux + p[1] * uy) for p in (b.p1, b.p2))
    ov = _interval_overlap_len((a_s[0], a_s[1]), (b_s[0], b_s[1]))
    return ov >= 0.4 * min(a.length_pt, b.length_pt)


def extract_pdf_runway_ribbons(
    pv: PdfPageVectors,
    planview_bbox_pt: BBox,
    inset_mask: BaseGeometry | None,
    min_width_pt: float = 1.5,
    max_width_pt: float = 22.0,
    min_aspect: float = 9.5,
    max_gap_pt: float = 50.0,
) -> tuple[list[PdfRunwayRibbon], BaseGeometry]:
    """Decompose black fills (including X/A-shaped intersecting unions) into runway centerline ribbons."""
    pv_box = box(*planview_bbox_pt)
    cand_geoms: list[BaseGeometry] = []
    for f in pv.fills:
        if not is_black_rgb(f.color) or f.geom.area < 12.0:
            continue
        x0, y0, x1, y1 = f.geom.bounds
        if max(x1 - x0, y1 - y0) < 12.0:
            continue
        if not f.geom.intersects(pv_box):
            continue
        g = f.geom.intersection(pv_box)
        if inset_mask is not None and g.intersects(inset_mask):
            g = g.difference(inset_mask)
        if not g.is_empty and g.area >= 12.0:
            cand_geoms.append(g)

    if not cand_geoms:
        return [], shapely.GeometryCollection()

    black_u = shapely.union_all(cand_geoms)
    polys = [p for p in _iter_polygons(black_u) if p.area >= 15.0 and max(p.bounds[2] - p.bounds[0], p.bounds[3] - p.bounds[1]) >= 12.0]
    if not polys:
        return [], black_u
    black_u = shapely.union_all(polys) if len(polys) > 1 else polys[0]

    # Collect long boundary edges across exteriors & interior holes to find dominant runway axes.
    angle_segs: list[tuple[float, float]] = []
    for poly in polys:
        for ring in [poly.exterior, *poly.interiors]:
            coords = list(ring.coords)
            for i in range(len(coords) - 1):
                dx = coords[i + 1][0] - coords[i][0]
                dy = coords[i + 1][1] - coords[i][1]
                ln = math.hypot(dx, dy)
                if ln >= 5.0:
                    ang = math.degrees(math.atan2(dy, dx)) % 180.0
                    angle_segs.append((ang, ln))

    axes = _cluster_dominant_angles(angle_segs, cluster_tol_deg=1.5, min_total_len=20.0)
    if not axes:
        return [], black_u

    raw_ribbons: list[PdfRunwayRibbon] = []
    for theta in axes:
        rot_u = rotate(black_u, -theta, origin=(0.0, 0.0))
        prep_rot = prep(rot_u)
        top_edges: list[tuple[float, float, float]] = []
        bot_edges: list[tuple[float, float, float]] = []
        for poly in _iter_polygons(rot_u):
            for ring in [poly.exterior, *poly.interiors]:
                coords = list(ring.coords)
                for i in range(len(coords) - 1):
                    x0, y0 = coords[i]
                    x1, y1 = coords[i + 1]
                    dx, dy = x1 - x0, y1 - y0
                    ln = math.hypot(dx, dy)
                    if ln < 4.5:
                        continue
                    if abs(dy) > ln * math.tan(math.radians(4.0)):
                        continue
                    xa, xb = (x0, x1) if x0 <= x1 else (x1, x0)
                    xm, ym = 0.5 * (xa + xb), 0.5 * (y0 + y1)
                    above = prep_rot.contains(Point(xm, ym + 0.25))
                    below = prep_rot.contains(Point(xm, ym - 0.25))
                    if below and not above:
                        top_edges.append((ym, xa, xb))
                    elif above and not below:
                        bot_edges.append((ym, xa, xb))

        top_clusters = _cluster_y_edges(top_edges, tol_y=1.0)
        bot_clusters = _cluster_y_edges(bot_edges, tol_y=1.0)
        cos_t = math.cos(math.radians(theta))
        sin_t = math.sin(math.radians(theta))

        for y_lo, bot_ivs in bot_clusters:
            bot_merged = _merge_1d_intervals(bot_ivs, max_gap=15.0)
            for y_hi, top_ivs in top_clusters:
                w = y_hi - y_lo
                if not (min_width_pt <= w <= max_width_pt):
                    continue
                top_merged = _merge_1d_intervals(top_ivs, max_gap=15.0)
                paired = _intersect_interval_lists(bot_merged, top_merged)
                if not paired:
                    continue

                # Validate individual chunks before bridging crossing-runway / numeral knockout gaps.
                valid_chunks: list[tuple[float, float]] = []
                for xa, xb in paired:
                    if xb - xa < 6.0:
                        continue
                    strip = box(xa, y_lo + 0.1 * w, xb, y_hi - 0.1 * w)
                    if rot_u.intersection(strip).area / max(strip.area, 1e-6) >= 0.48:
                        valid_chunks.append((xa, xb))
                if not valid_chunks:
                    continue

                # Bridge collinear knockout gaps <= max_gap_pt.
                bridged: list[tuple[float, float]] = [valid_chunks[0]]
                for xa, xb in valid_chunks[1:]:
                    p_lo, p_hi = bridged[-1]
                    gap = xa - p_hi
                    if gap <= max_gap_pt:
                        if gap > 25.0 and max(p_hi - p_lo, xb - xa) < max(20.0, 2.0 * w):
                            bridged.append((xa, xb))
                        else:
                            bridged[-1] = (p_lo, max(p_hi, xb))
                    else:
                        bridged.append((xa, xb))

                all_raw_edges = bot_ivs + top_ivs
                for xa, xb in bridged:
                    ln = xb - xa
                    if ln < 24.0 or (ln / w) < min_aspect:
                        continue
                    full_strip = box(xa, y_lo + 0.08 * w, xb, y_hi - 0.08 * w)
                    if rot_u.intersection(full_strip).area / max(full_strip.area, 1e-6) < 0.45:
                        continue
                    edge_sup = sum(_interval_overlap_len((xa, xb), iv) for iv in all_raw_edges)
                    if edge_sup < 0.55 * ln:
                        continue
                    ym = 0.5 * (y_lo + y_hi)
                    p1 = (xa * cos_t - ym * sin_t, xa * sin_t + ym * cos_t)
                    p2 = (xb * cos_t - ym * sin_t, xb * sin_t + ym * cos_t)
                    raw_ribbons.append(
                        PdfRunwayRibbon(
                            p1=p1,
                            p2=p2,
                            width_pt=w,
                            length_pt=ln,
                            angle_deg=theta % 180.0,
                            edge_support_pt=edge_sup,
                        )
                    )

    raw_ribbons.sort(key=lambda r: (r.edge_support_pt, r.length_pt), reverse=True)
    kept: list[PdfRunwayRibbon] = []
    for rib in raw_ribbons:
        if any(_ribbon_overlap_duplicate(rib, prev) for prev in kept):
            continue
        kept.append(rib)
    return kept, black_u


def _ribbon_to_poly(r: PdfRunwayRibbon, width_scale: float = 1.0, min_width: float = 0.0) -> Polygon:
    half_w = max(r.width_pt * width_scale, min_width) * 0.5
    return LineString([r.p1, r.p2]).buffer(half_w, cap_style="flat", join_style="mitre")


def extract_graticule_hairlines(
    pv: PdfPageVectors,
    planview_bbox_pt: BBox,
    inset_mask: BaseGeometry | None,
) -> list[GraticuleSegment]:
    """Extract black `~0.39 pt` straight segments inside/touching the neatline outside inset boxes."""
    nx0, ny0, nx1, ny1 = planview_bbox_pt
    outer_clip = box(nx0 - 1.0, ny0 - 1.0, nx1 + 1.0, ny1 + 1.0)
    segs: list[GraticuleSegment] = []
    for st in pv.strokes:
        if not is_black_rgb(st.color) or not (0.18 <= st.line_width_pt <= 0.60):
            continue
        g = st.geom
        if not g.intersects(outer_clip):
            continue
        if inset_mask is not None and g.intersects(inset_mask):
            g = g.difference(inset_mask)
        for ls in _iter_lines(g):
            coords = list(ls.coords)
            for i in range(len(coords) - 1):
                x0, y0 = coords[i]
                x1, y1 = coords[i + 1]
                ln = math.hypot(x1 - x0, y1 - y0)
                if ln < 1.5:
                    continue
                # Exclude outer neatline border edges themselves.
                if abs(y0 - y1) < 0.6 and (abs(0.5 * (y0 + y1) - ny0) < 0.7 or abs(0.5 * (y0 + y1) - ny1) < 0.7) and ln > 0.5 * (nx1 - nx0):
                    continue
                if abs(x0 - x1) < 0.6 and (abs(0.5 * (x0 + x1) - nx0) < 0.7 or abs(0.5 * (x0 + x1) - nx1) < 0.7) and ln > 0.5 * (ny1 - ny0):
                    continue
                ang = math.degrees(math.atan2(y1 - y0, x1 - x0)) % 180.0
                segs.append(GraticuleSegment(p1=(x0, y0), p2=(x1, y1), angle_deg=ang, length_pt=ln))
    return segs


def _join_baseline_spans(spans: list[TextSpan], max_gap_pt: float = 14.0) -> list[tuple[float, float, float, str]]:
    """Join adjacent selectable text spans on the same baseline within `max_gap_pt` (e.g. `'122°'` + `\"07'W\"`)."""
    if not spans:
        return []
    ordered = sorted(spans, key=lambda s: (round(s.angle_deg / 5.0), round(s.y / 2.5), s.x))
    used = [False] * len(ordered)
    groups: list[tuple[float, float, float, str]] = []
    for i, sp in enumerate(ordered):
        if used[i]:
            continue
        used[i] = True
        ang = sp.angle_deg
        rad = math.radians(ang)
        ux, uy = math.cos(rad), math.sin(rad)
        nx, ny = -uy, ux
        members = [sp]
        # Collect nearby spans along the same baseline.
        for j in range(i + 1, len(ordered)):
            if used[j]:
                continue
            cand = ordered[j]
            if _ang_diff_360(ang, cand.angle_deg) > 6.0:
                continue
            dx, dy = cand.x - sp.x, cand.y - sp.y
            perp = abs(dx * nx + dy * ny)
            if perp > 2.5:
                continue
            along = dx * ux + dy * uy
            if -max_gap_pt <= along <= 40.0:
                # Check gap to current closest member.
                if any(math.hypot(cand.x - m.x, cand.y - m.y) <= max_gap_pt + max(len(m.text) * m.font_size * 0.55, 0.0) for m in members):
                    used[j] = True
                    members.append(cand)
        members.sort(key=lambda m: m.x * ux + m.y * uy)
        joined = " ".join(m.text for m in members)
        groups.append((members[0].x, members[0].y, ang, joined))
    return groups


def extract_graticule_text_labels(
    pv: PdfPageVectors,
    hairlines: list[GraticuleSegment],
    planview_bbox_pt: BBox,
) -> tuple[list[tuple[float, float]], list[tuple[float, float]]]:
    """Return matched `(lat_deg, y_pt)` and `(lon_deg, x_pt)` pairs from selectable text + ticks."""
    joined_groups = _join_baseline_spans(pv.text_spans, max_gap_pt=14.0)
    raw_lats: list[tuple[float, float, float]] = []  # (lat_deg, x, y)
    raw_lons: list[tuple[float, float, float]] = []  # (lon_deg, x, y)
    for x, y, _ang, text in joined_groups:
        for m in _LATLON_TOKEN_RE.finditer(text):
            deg = float(m.group(1))
            mins = float(m.group(2))
            secs = float(m.group(3)) if m.group(3) else 0.0
            hemi = m.group(4).upper()
            val = deg + mins / 60.0 + secs / 3600.0
            if hemi in ("S", "W"):
                val = -val
            if hemi in ("N", "S") and -90.0 <= val <= 90.0:
                raw_lats.append((val, x, y))
            elif hemi in ("E", "W") and -180.0 <= val <= 180.0:
                raw_lons.append((val, x, y))

    h_ticks = [s for s in hairlines if _ang_diff_180(s.angle_deg, 0.0) <= 2.5]
    v_ticks = [s for s in hairlines if _ang_diff_180(s.angle_deg, 90.0) <= 2.5]

    matched_lats: list[tuple[float, float]] = []
    for lat_deg, tx, ty in raw_lats:
        best_y: float | None = None
        best_d = 7.0
        for s in h_ticks:
            sy = 0.5 * (s.p1[1] + s.p2[1])
            d = abs(sy - ty)
            sx0, sx1 = min(s.p1[0], s.p2[0]), max(s.p1[0], s.p2[0])
            if d < best_d and (sx0 - 50.0 <= tx <= sx1 + 50.0):
                best_d = d
                best_y = sy
        if best_y is not None:
            matched_lats.append((lat_deg, best_y))

    matched_lons: list[tuple[float, float]] = []
    nx0, _ny0, nx1, _ny1 = planview_bbox_pt
    for lon_deg, tx, ty in raw_lons:
        best_x: float | None = None
        best_d = 24.0
        for s in v_ticks:
            sx = 0.5 * (s.p1[0] + s.p2[0])
            d = abs(sx - tx)
            sy0, sy1 = min(s.p1[1], s.p2[1]), max(s.p1[1], s.p2[1])
            if d < best_d and (sy0 - 50.0 <= ty <= sy1 + 50.0) and (nx0 - 1.5 <= sx <= nx1 + 1.5):
                best_d = d
                best_x = sx
        if best_x is not None:
            matched_lons.append((lon_deg, best_x))

    return matched_lats, matched_lons


def _fit_affine_from_graticule_text(
    matched_lats: list[tuple[float, float]],
    matched_lons: list[tuple[float, float]],
    lon0: float,
    lat0: float,
) -> AffineRow | None:
    uniq_lats = {round(lat, 6): y for lat, y in matched_lats}
    uniq_lons = {round(lon, 6): x for lon, x in matched_lons}
    if len(uniq_lats) < 2 or len(uniq_lons) < 2:
        return None
    xs_pt, xs_m = [], []
    for lon_deg, x_pt in uniq_lons.items():
        xm = float(project_to_aeqd(Point(lon_deg, lat0), lon0, lat0).x)
        xs_pt.append(x_pt)
        xs_m.append(xm)
    ys_pt, ys_m = [], []
    for lat_deg, y_pt in uniq_lats.items():
        ym = float(project_to_aeqd(Point(lon0, lat_deg), lon0, lat0).y)
        ys_pt.append(y_pt)
        ys_m.append(ym)
    if (max(xs_pt) - min(xs_pt)) < 5.0 or (max(ys_pt) - min(ys_pt)) < 5.0:
        return None
    a11, tx = np.polyfit(xs_pt, xs_m, 1)
    a22, ty = np.polyfit(ys_pt, ys_m, 1)
    m: AffineRow = (float(a11), 0.0, float(tx), 0.0, float(a22), float(ty))
    decomp = decompose_affine(m)
    if decomp["det"] <= 0.0 or not (_MIN_SCALE_M_PER_PT <= decomp["scale_m_per_pt"] <= _MAX_SCALE_M_PER_PT):
        return None
    if decomp["anisotropy"] > 0.05:
        return None
    return m


def _extract_poly_axis_ends_aeqd(poly_aeqd: BaseGeometry) -> tuple[tuple[float, float], tuple[float, float], float, float] | None:
    mrr = poly_aeqd.minimum_rotated_rectangle
    if not isinstance(mrr, Polygon) or mrr.is_empty or len(mrr.exterior.coords) < 5:
        return None
    c = list(mrr.exterior.coords)
    d01 = math.hypot(c[1][0] - c[0][0], c[1][1] - c[0][1])
    d12 = math.hypot(c[2][0] - c[1][0], c[2][1] - c[1][1])
    if d01 >= d12:
        ma = (0.5 * (c[3][0] + c[0][0]), 0.5 * (c[3][1] + c[0][1]))
        mb = (0.5 * (c[1][0] + c[2][0]), 0.5 * (c[1][1] + c[2][1]))
        length_m, width_m = d01, d12
    else:
        ma = (0.5 * (c[0][0] + c[1][0]), 0.5 * (c[0][1] + c[1][1]))
        mb = (0.5 * (c[2][0] + c[3][0]), 0.5 * (c[2][1] + c[3][1]))
        length_m, width_m = d12, d01
    if length_m < 20.0 or width_m < 3.0:
        return None
    return ma, mb, length_m, width_m


def load_runway_refs(runways_geojsonl_path: str | Path = "data/diagrams/runways.geojsonl") -> dict[str, AirportRef]:
    """Load `data/diagrams/runways.geojsonl` into per-airport local AEQD reference structures."""
    grouped: dict[str, list[tuple[BaseGeometry, dict[str, Any]]]] = {}
    with open(runways_geojsonl_path, encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            ft = json.loads(line)
            props = ft.get("properties") or {}
            apt_id = str(props.get("airport_id") or "").strip().upper()
            geom_raw = ft.get("geometry")
            if not apt_id or not geom_raw:
                continue
            geom = shapely.geometry.shape(geom_raw)
            if geom.is_empty:
                continue
            grouped.setdefault(apt_id, []).append((geom, props))

    refs: dict[str, AirportRef] = {}
    for apt_id, items in grouped.items():
        all_wgs = shapely.union_all([g for g, _ in items])
        cent = all_wgs.centroid
        lon0, lat0 = float(cent.x), float(cent.y)
        ref_rwys: list[RefRunway] = []
        for geom, props in items:
            # Skip water seaplane lanes and soft turf/gravel/dirt runways; FAA Airport Diagrams depict hard-surface runways in solid black.
            surf = str(props.get("surface_type") or "").strip().upper()
            e1_lbl = str(props.get("end1_label") or "").strip().upper()
            e2_lbl = str(props.get("end2_label") or "").strip().upper()
            if surf in {"W", "S"} or (e1_lbl.endswith("W") and e2_lbl.endswith("W")):
                continue
            pa = project_to_aeqd(geom, lon0, lat0)
            axis = _extract_poly_axis_ends_aeqd(pa)
            if axis is None:
                continue
            ma, mb, len_m, wid_m = axis
            e1_lon, e1_lat = props.get("end1_lon"), props.get("end1_lat")
            e2_lon, e2_lat = props.get("end2_lon"), props.get("end2_lat")
            if e1_lon is not None and e1_lat is not None and e2_lon is not None and e2_lat is not None:
                pe1 = project_to_aeqd(Point(float(e1_lon), float(e1_lat)), lon0, lat0)
                pe2 = project_to_aeqd(Point(float(e2_lon), float(e2_lat)), lon0, lat0)
                # Orient ma -> end1, mb -> end2 while keeping physical polygon extremes for matching.
                if math.hypot(ma[0] - pe1.x, ma[1] - pe1.y) > math.hypot(mb[0] - pe1.x, mb[1] - pe1.y):
                    ma, mb = mb, ma
                _ = pe2
            ref_rwys.append(
                RefRunway(
                    runway_id=str(props.get("runway_id") or "").strip(),
                    end1_label=e1_lbl,
                    end2_label=e2_lbl,
                    p1=ma,
                    p2=mb,
                    width_m=wid_m,
                    length_m=len_m,
                    poly_aeqd=pa,
                )
            )
        if not ref_rwys:
            continue
        rwy_union = shapely.union_all([r.poly_aeqd for r in ref_rwys])
        refs[apt_id] = AirportRef(
            airport_id=apt_id,
            lon0=lon0,
            lat0=lat0,
            runways=ref_rwys,
            rwy_union_aeqd=rwy_union,
            max_rwy_len_m=max(r.length_m for r in ref_rwys),
        )
    return refs


def _filter_hangar_bars(ribbons: list[PdfRunwayRibbon], m: AffineRow, ref: AirportRef) -> list[PdfRunwayRibbon]:
    """Exclude short off-runway black building/hangar bars with <15% overlap with buffered ref runways."""
    if len(ribbons) <= 1 or not ref.runways:
        return ribbons
    scale = decompose_affine(m)["scale_m_per_pt"]
    min_ref_len = min(r.length_m for r in ref.runways)
    rwy_buf = ref.rwy_union_aeqd.buffer(5.0)
    kept: list[PdfRunwayRibbon] = []
    for rib in ribbons:
        len_m = rib.length_pt * scale
        if rib.length_pt < 60.0 and len_m < 0.45 * min_ref_len:
            poly = apply_affine_geom(_ribbon_to_poly(rib), m)
            if poly.area > 0.0 and poly.intersection(rwy_buf).area / poly.area < 0.15:
                continue
        kept.append(rib)
    return kept or ribbons


def _score_affine_iou(ribbons: list[PdfRunwayRibbon], m: AffineRow, rwy_union_aeqd: BaseGeometry, ref_area: float) -> float:
    if not ribbons or ref_area <= 0.0:
        return 0.0
    decomp = decompose_affine(m)
    scale = decomp["scale_m_per_pt"]
    if not (_MIN_SCALE_M_PER_PT <= scale <= _MAX_SCALE_M_PER_PT) or decomp["det"] <= 0.0:
        return 0.0
    polys = [apply_affine_geom(_ribbon_to_poly(r), m) for r in ribbons]
    pred_u = shapely.union_all(polys) if len(polys) > 1 else polys[0]
    inter = pred_u.intersection(rwy_union_aeqd).area
    union = pred_u.area + ref_area - inter
    return inter / union if union > 0.0 else 0.0


def _line_intersection(
    p1: tuple[float, float],
    p2: tuple[float, float],
    q1: tuple[float, float],
    q2: tuple[float, float],
) -> tuple[float, float] | None:
    d1x, d1y = p2[0] - p1[0], p2[1] - p1[1]
    d2x, d2y = q2[0] - q1[0], q2[1] - q1[1]
    denom = d1x * d2y - d1y * d2x
    if abs(denom) < 1e-6:
        return None
    t = ((q1[0] - p1[0]) * d2y - (q1[1] - p1[1]) * d2x) / denom
    return (p1[0] + t * d1x, p1[1] + t * d1y)


def _generate_ransac_candidates(
    ribbons: list[PdfRunwayRibbon],
    ref: AirportRef,
    grat_text_affine: AffineRow | None,
) -> list[CandidateHyp]:
    ref_area = ref.rwy_union_aeqd.area
    raw_ms: list[tuple[AffineRow, str]] = []

    if grat_text_affine is not None:
        raw_ms.append((grat_text_affine, "graticule_text"))

    # 1. Single-ribbon endpoint similarity hypotheses (exhaustive across all pairs & 180° flips).
    for rib in ribbons:
        for rr in ref.runways:
            s_est = rr.length_m / max(rib.length_pt, 1e-6)
            if not (_MIN_SCALE_M_PER_PT <= s_est <= _MAX_SCALE_M_PER_PT):
                continue
            w_ratio = (rib.width_pt * s_est) / max(rr.width_m, 10.0)
            if not (0.40 <= w_ratio <= 2.40):
                continue
            m0 = _similarity_from_points(rib.p1, rib.p2, rr.p1, rr.p2)
            m1 = _similarity_from_points(rib.p1, rib.p2, rr.p2, rr.p1)
            if m0 is not None:
                raw_ms.append((m0, "ribbon_pair"))
            if m1 is not None:
                raw_ms.append((m1, "ribbon_pair"))

    # 2. Pairwise ribbon-midpoint similarity hypotheses (immune to clipped ends / blast pads).
    top_ribs = ribbons[:10]
    if len(top_ribs) >= 2 and len(ref.runways) >= 2:
        for i in range(len(top_ribs)):
            for j in range(i + 1, len(top_ribs)):
                r1, r2 = top_ribs[i], top_ribs[j]
                ang_pdf = _ang_diff_180(r1.angle_deg, r2.angle_deg)
                mid1 = (0.5 * (r1.p1[0] + r1.p2[0]), 0.5 * (r1.p1[1] + r1.p2[1]))
                mid2 = (0.5 * (r2.p1[0] + r2.p2[0]), 0.5 * (r2.p1[1] + r2.p2[1]))
                d_mid_pdf = math.hypot(mid2[0] - mid1[0], mid2[1] - mid1[1])
                if d_mid_pdf < 8.0:
                    continue
                for a in range(len(ref.runways)):
                    for b in range(a + 1, len(ref.runways)):
                        ra, rb = ref.runways[a], ref.runways[b]
                        da = math.degrees(math.atan2(ra.p2[1] - ra.p1[1], ra.p2[0] - ra.p1[0])) % 180.0
                        db = math.degrees(math.atan2(rb.p2[1] - rb.p1[1], rb.p2[0] - rb.p1[0])) % 180.0
                        if abs(_ang_diff_180(da, db) - ang_pdf) > 3.0:
                            continue
                        for ta, tb in ((ra, rb), (rb, ra)):
                            rmid_a = (0.5 * (ta.p1[0] + ta.p2[0]), 0.5 * (ta.p1[1] + ta.p2[1]))
                            rmid_b = (0.5 * (tb.p1[0] + tb.p2[0]), 0.5 * (tb.p1[1] + tb.p2[1]))
                            d_mid_ref = math.hypot(rmid_b[0] - rmid_a[0], rmid_b[1] - rmid_a[1])
                            s_mid = d_mid_ref / d_mid_pdf
                            if not (_MIN_SCALE_M_PER_PT <= s_mid <= _MAX_SCALE_M_PER_PT):
                                continue
                            m_mid = _similarity_from_points(mid1, mid2, rmid_a, rmid_b)
                            if m_mid is not None:
                                raw_ms.append((m_mid, "ribbon_midpoint_pair"))

    # 3. Intersecting non-parallel pair hypotheses (immune to clipped runway ends & parallel spacing shifts).
    if len(ribbons) >= 2 and len(ref.runways) >= 2:
        for i in range(len(ribbons)):
            for j in range(i + 1, len(ribbons)):
                r1, r2 = ribbons[i], ribbons[j]
                ang_pdf = _ang_diff_180(r1.angle_deg, r2.angle_deg)
                if ang_pdf < 12.0:
                    continue
                ip_pdf = _line_intersection(r1.p1, r1.p2, r2.p1, r2.p2)
                if ip_pdf is None:
                    continue
                for a in range(len(ref.runways)):
                    for b in range(a + 1, len(ref.runways)):
                        ra, rb = ref.runways[a], ref.runways[b]
                        for ta, tb in ((ra, rb), (rb, ra)):
                            da = math.degrees(math.atan2(ta.p2[1] - ta.p1[1], ta.p2[0] - ta.p1[0])) % 180.0
                            db = math.degrees(math.atan2(tb.p2[1] - tb.p1[1], tb.p2[0] - tb.p1[0])) % 180.0
                            if abs(_ang_diff_180(da, db) - ang_pdf) > 3.0:
                                continue
                            ip_ref = _line_intersection(ta.p1, ta.p2, tb.p1, tb.p2)
                            if ip_ref is None:
                                continue
                            s1 = ta.length_m / max(r1.length_pt, 1e-6)
                            s2 = tb.length_m / max(r2.length_pt, 1e-6)
                            s_avg = 0.5 * (s1 + s2)
                            if not (_MIN_SCALE_M_PER_PT <= s_avg <= _MAX_SCALE_M_PER_PT):
                                continue
                            if abs(s1 / max(s2, 1e-6) - 1.0) > 0.25:
                                continue
                            # Align PDF r1 unit dir to ta unit dir (both orientations).
                            dux = (r1.p2[0] - r1.p1[0]) / max(r1.length_pt, 1e-6)
                            duy = (r1.p2[1] - r1.p1[1]) / max(r1.length_pt, 1e-6)
                            tvx = (ta.p2[0] - ta.p1[0]) / max(ta.length_m, 1e-6)
                            tvy = (ta.p2[1] - ta.p1[1]) / max(ta.length_m, 1e-6)
                            for sign in (1.0, -1.0):
                                c = s_avg * (tvx * sign * dux + tvy * sign * duy)
                                s = s_avg * (tvy * sign * dux - tvx * sign * duy)
                                tx = ip_ref[0] - (c * ip_pdf[0] - s * ip_pdf[1])
                                ty = ip_ref[1] - (s * ip_pdf[0] + c * ip_pdf[1])
                                raw_ms.append(((c, -s, tx, s, c, ty), "multi_axis_intersect"))

    scored: list[CandidateHyp] = []
    for m, src in raw_ms:
        iou = _score_affine_iou(ribbons, m, ref.rwy_union_aeqd, ref_area)
        if iou > 0.05 or src == "graticule_text":
            scored.append(CandidateHyp(affine=m, iou=iou, source=src))

    scored.sort(key=lambda h: h.iou, reverse=True)
    # Deduplicate near-identical hypotheses (rotation within 5°, origin shift within 35 m).
    dedup: list[CandidateHyp] = []
    for h in scored:
        d = decompose_affine(h.affine)
        same = False
        for k in dedup:
            dk = decompose_affine(k.affine)
            if _ang_diff_360(d["rotation_deg"], dk["rotation_deg"]) <= 5.0:
                if math.hypot(h.affine[2] - k.affine[2], h.affine[5] - k.affine[5]) <= 35.0:
                    same = True
                    break
        if not same:
            dedup.append(h)
        if len(dedup) >= 12:
            break
    return dedup


def _normalize_rwy_end_label(tok: str) -> str:
    m = _RWY_END_TOKEN_RE.match(tok.strip())
    if not m:
        return tok.strip().upper()
    return f"{int(m.group(1)):02d}{m.group(2).upper()}"


def _score_selectable_rwy_text(pv: PdfPageVectors, m: AffineRow, ref: AirportRef) -> float:
    inv = invert_affine(m)
    if inv is None:
        return 0.0
    score = 0.0
    for rr in ref.runways:
        e1_norm = _normalize_rwy_end_label(rr.end1_label)
        e2_norm = _normalize_rwy_end_label(rr.end2_label)
        if not e1_norm or not e2_norm:
            continue
        pe1 = apply_affine_pt(inv, rr.p1[0], rr.p1[1])
        pe2 = apply_affine_pt(inv, rr.p2[0], rr.p2[1])
        for sp in pv.text_spans:
            clean = sp.text.strip().upper().replace("RWY", "").strip()
            if not _RWY_END_TOKEN_RE.match(clean):
                continue
            sp_norm = _normalize_rwy_end_label(clean)
            d1 = math.hypot(sp.x - pe1[0], sp.y - pe1[1])
            d2 = math.hypot(sp.x - pe2[0], sp.y - pe2[1])
            if sp_norm == e1_norm and d1 <= 65.0 and d1 + 10.0 < d2:
                score += 1.0
            elif sp_norm == e2_norm and d2 <= 65.0 and d2 + 10.0 < d1:
                score += 1.0
    return score


def _score_graticule_text_err(
    matched_lats: list[tuple[float, float]],
    matched_lons: list[tuple[float, float]],
    m: AffineRow,
    planview_bbox_pt: BBox,
    lon0: float,
    lat0: float,
) -> float | None:
    if not matched_lats and not matched_lons:
        return None
    # Horizontal/vertical PDF tick labels correspond to lat/lon directly only when the
    # plate axes are roughly north-up or 180°-rotated (|a11| >= |a21|).
    if abs(m[0]) < abs(m[3]):
        return None
    cx = 0.5 * (planview_bbox_pt[0] + planview_bbox_pt[2])
    cy = 0.5 * (planview_bbox_pt[1] + planview_bbox_pt[3])
    errs: list[float] = []
    for lat_deg, y_pt in matched_lats:
        target_y = float(project_to_aeqd(Point(lon0, lat_deg), lon0, lat0).y)
        pred_y = apply_affine_pt(m, cx, y_pt)[1]
        errs.append(abs(pred_y - target_y))
    for lon_deg, x_pt in matched_lons:
        target_x = float(project_to_aeqd(Point(lon_deg, lat0), lon0, lat0).x)
        pred_x = apply_affine_pt(m, x_pt, cy)[0]
        errs.append(abs(pred_x - target_x))
    return float(np.median(errs)) if errs else None


def _detect_north_arrow_vec(pv: PdfPageVectors, planview_bbox_pt: BBox, inset_mask: BaseGeometry | None) -> tuple[float, float] | None:
    """Detect a thin black north-arrow stem capped by a small triangular filled arrowhead."""
    pv_box = box(*planview_bbox_pt)
    arrowheads: list[tuple[tuple[float, float], float]] = []
    for f in pv.fills:
        if not is_black_rgb(f.color) or not (3.0 <= f.geom.area <= 120.0):
            continue
        if not f.geom.intersects(pv_box):
            continue
        if inset_mask is not None and f.geom.intersects(inset_mask):
            continue
        x0, y0, x1, y1 = f.geom.bounds
        w, h = x1 - x0, y1 - y0
        if max(w, h) < 4.0 or max(w, h) > 25.0:
            continue
        polys = _iter_polygons(f.geom)
        if not polys:
            continue
        simp = polys[0].simplify(0.4, preserve_topology=True)
        n_verts = len(simp.exterior.coords) - 1
        if 3 <= n_verts <= 5:
            c = polys[0].centroid
            arrowheads.append(((float(c.x), float(c.y)), float(polys[0].area)))
    if not arrowheads:
        return None

    best_vec: tuple[float, float] | None = None
    best_len = 0.0
    for st in pv.strokes:
        if not is_black_rgb(st.color) or not (0.20 <= st.line_width_pt <= 1.2):
            continue
        for ls in _iter_lines(st.geom):
            coords = list(ls.coords)
            if len(coords) != 2:
                continue
            p0, p1 = coords[0], coords[1]
            ln = math.hypot(p1[0] - p0[0], p1[1] - p0[1])
            if not (14.0 <= ln <= 95.0):
                continue
            if inset_mask is not None and ls.intersects(inset_mask):
                continue
            for head_c, _area in arrowheads:
                d0 = math.hypot(p0[0] - head_c[0], p0[1] - head_c[1])
                d1 = math.hypot(p1[0] - head_c[0], p1[1] - head_c[1])
                if d1 <= 6.0 and d0 >= ln * 0.7:
                    vec = ((p1[0] - p0[0]) / ln, (p1[1] - p0[1]) / ln)
                    if ln > best_len:
                        best_len = ln
                        best_vec = vec
                elif d0 <= 6.0 and d1 >= ln * 0.7:
                    vec = ((p0[0] - p1[0]) / ln, (p0[1] - p1[1]) / ln)
                    if ln > best_len:
                        best_len = ln
                        best_vec = vec
    return best_vec


def _snap_graticule_hairlines(
    hairlines: list[GraticuleSegment],
    m: AffineRow,
    planview_bbox_pt: BBox,
    lon0: float,
    lat0: float,
    tol_pt: float = _GRATICULE_SNAP_TOL_PT,
    rwy_count: int = 0,
    init_weak: bool = False,
) -> tuple[int, list[tuple[tuple[float, float], tuple[float, float], float, float]]]:
    """Snap projected `30"`/`60"` meridians and parallels to `0.39 pt` hairlines.

    Returns `(distinct_snapped_gridline_count, constraints)` where each constraint is
    `(pdf_pt, aeqd_normal_xy, aeqd_rhs_offset, weight)` enforcing `nx*x_m + ny*y_m = rhs`.
    """
    inv = invert_affine(m)
    if inv is None or not hairlines:
        return 0, []

    px0, py0, px1, py1 = planview_bbox_pt
    corners_aeqd = [apply_affine_pt(m, x, y) for x, y in ((px0, py0), (px1, py0), (px1, py1), (px0, py1))]
    corners_wgs = [project_from_aeqd(Point(x, y), lon0, lat0) for x, y in corners_aeqd]
    min_lon = min(p.x for p in corners_wgs) - 0.005
    max_lon = max(p.x for p in corners_wgs) + 0.005
    min_lat = min(p.y for p in corners_wgs) - 0.005
    max_lat = max(p.y for p in corners_wgs) + 0.005

    lon_start = math.floor(min_lon / _GRATICULE_STEP_DEG)
    lon_end = math.ceil(max_lon / _GRATICULE_STEP_DEG)
    lat_start = math.floor(min_lat / _GRATICULE_STEP_DEG)
    lat_end = math.ceil(max_lat / _GRATICULE_STEP_DEG)
    if (lon_end - lon_start) > 40 or (lat_end - lat_start) > 40:
        return 0, []

    # Per-line matched constraints and pre-snap signed residuals for consistency gating.
    line_records: list[tuple[str, float, float, list[tuple[tuple[float, float], tuple[float, float], float, float]]]] = []

    def _collect_axis_matches(
        axis: str,
        indices: range,
        is_meridian: bool,
    ) -> None:
        for idx in indices:
            coord_g = idx * _GRATICULE_STEP_DEG
            if is_meridian:
                p_a = project_to_aeqd(Point(coord_g, min_lat), lon0, lat0)
                p_b = project_to_aeqd(Point(coord_g, max_lat), lon0, lat0)
            else:
                p_a = project_to_aeqd(Point(min_lon, coord_g), lon0, lat0)
                p_b = project_to_aeqd(Point(max_lon, coord_g), lon0, lat0)
            a_pdf = apply_affine_pt(inv, float(p_a.x), float(p_a.y))
            b_pdf = apply_affine_pt(inv, float(p_b.x), float(p_b.y))
            dx, dy = b_pdf[0] - a_pdf[0], b_pdf[1] - a_pdf[1]
            seg_len = math.hypot(dx, dy)
            if seg_len < 1e-6:
                continue
            ux_p, uy_p = dx / seg_len, dy / seg_len
            ang = math.degrees(math.atan2(dy, dx)) % 180.0
            nx_p, ny_p = -uy_p, ux_p

            matched_segs: list[GraticuleSegment] = []
            for h in hairlines:
                if _ang_diff_180(h.angle_deg, ang) > 2.5:
                    continue
                d1 = abs((h.p1[0] - a_pdf[0]) * nx_p + (h.p1[1] - a_pdf[1]) * ny_p)
                d2 = abs((h.p2[0] - a_pdf[0]) * nx_p + (h.p2[1] - a_pdf[1]) * ny_p)
                if max(d1, d2) <= tol_pt:
                    matched_segs.append(h)

            if not matched_segs:
                continue

            # Reject short isolated 30" tick dashes / crosshairs; keep only full-length or clustered collinear lines.
            max_len_pt = max(h.length_pt for h in matched_segs)
            s_vals = [(pt[0] - a_pdf[0]) * ux_p + (pt[1] - a_pdf[1]) * uy_p for h in matched_segs for pt in (h.p1, h.p2)]
            span_pt = max(s_vals) - min(s_vals)
            if max_len_pt < 15.0 and span_pt < 40.0:
                continue

            total_len_pt = sum(h.length_pt for h in matched_segs)
            if rwy_count >= 2:
                # Cap individual weight at <= 0.75 and normalize across dashed segments of the same line.
                seg_w = min(0.75, (0.75 * min(1.0, total_len_pt / 60.0)) / max(1, len(matched_segs)))
            else:
                seg_w = 3.0

            line_constraints: list[tuple[tuple[float, float], tuple[float, float], float, float]] = []
            line_res_m: list[float] = []
            line_pos_m: list[float] = []
            for h in matched_segs:
                for pt_pdf in (h.p1, h.p2):
                    aeqd_est = apply_affine_pt(m, pt_pdf[0], pt_pdf[1])
                    wgs_est = project_from_aeqd(Point(aeqd_est[0], aeqd_est[1]), lon0, lat0)
                    if is_meridian:
                        true_pt = project_to_aeqd(Point(coord_g, float(wgs_est.y)), lon0, lat0)
                        t_step = project_to_aeqd(Point(coord_g, float(wgs_est.y) + 0.001), lon0, lat0)
                        tx, ty = float(t_step.x - true_pt.x), float(t_step.y - true_pt.y)
                        tn = math.hypot(tx, ty)
                        if tn < 1e-6:
                            continue
                        enx, eny = ty / tn, -tx / tn
                    else:
                        true_pt = project_to_aeqd(Point(float(wgs_est.x), coord_g), lon0, lat0)
                        t_step = project_to_aeqd(Point(float(wgs_est.x) + 0.001, coord_g), lon0, lat0)
                        tx, ty = float(t_step.x - true_pt.x), float(t_step.y - true_pt.y)
                        tn = math.hypot(tx, ty)
                        if tn < 1e-6:
                            continue
                        enx, eny = -ty / tn, tx / tn
                    rhs = enx * float(true_pt.x) + eny * float(true_pt.y)
                    line_res_m.append((enx * aeqd_est[0] + eny * aeqd_est[1]) - rhs)
                    line_pos_m.append(rhs)
                    line_constraints.append((pt_pdf, (enx, eny), rhs, seg_w))

            if line_constraints:
                line_records.append((axis, float(np.median(line_pos_m)), float(np.median(line_res_m)), line_constraints))

    _collect_axis_matches("lon", range(lon_start, lon_end + 1), is_meridian=True)
    _collect_axis_matches("lat", range(lat_start, lat_end + 1), is_meridian=False)

    if not line_records:
        return 0, []

    if not init_weak:
        for axis in ("lon", "lat"):
            axis_recs = [r for r in line_records if r[0] == axis]
            if not axis_recs:
                continue
            med_shift = float(np.median([r[2] for r in axis_recs]))
            if abs(med_shift) > 2.5:
                return 0, []
            if len(axis_recs) >= 2:
                pos = np.asarray([r[1] for r in axis_recs], dtype=np.float64)
                res = np.asarray([r[2] for r in axis_recs], dtype=np.float64)
                pos_span = float(pos.max() - pos.min())
                if pos_span >= 50.0:
                    pos_c = pos - float(pos.mean())
                    denom = float(np.dot(pos_c, pos_c))
                    if denom > 1e-6:
                        scale_err = float(np.dot(pos_c, res - float(res.mean())) / denom)
                        if abs(scale_err) > 0.0025:
                            return 0, []

    constraints: list[tuple[tuple[float, float], tuple[float, float], float, float]] = []
    for _axis, _pos, _res, l_cons in line_records:
        constraints.extend(l_cons)

    return len(line_records), constraints


def _load_osm_ramp_centroids(
    osm_polygons_path: str | Path = "data/osm_aeroways_polygons_raw.geojson",
    osm_lines_path: str | Path = "data/osm_aeroways_lines_raw.geojson",
) -> list[tuple[float, float, float]]:
    """Load OSM apron/taxiway representative `(lon, lat, weight)` points for optional 180° disambiguation."""
    pts: list[tuple[float, float, float]] = []
    p_poly = Path(osm_polygons_path)
    if p_poly.exists():
        with open(p_poly, encoding="utf-8") as f:
            fc = json.load(f)
        for ft in fc.get("features", []):
            props = ft.get("properties") or {}
            aw = str(props.get("aeroway") or "").lower()
            if aw not in {"apron", "taxiway"}:
                continue
            geom_raw = ft.get("geometry")
            if not geom_raw:
                continue
            g = shapely.geometry.shape(geom_raw)
            if g.is_empty:
                continue
            c = g.centroid
            w = max(float(g.area) * 1e9, 1.0)
            pts.append((float(c.x), float(c.y), w))
    if not pts:
        p_ln = Path(osm_lines_path)
        if p_ln.exists():
            with open(p_ln, encoding="utf-8") as f:
                fc = json.load(f)
            for ft in fc.get("features", []):
                props = ft.get("properties") or {}
                if str(props.get("aeroway") or "").lower() != "taxiway":
                    continue
                geom_raw = ft.get("geometry")
                if not geom_raw:
                    continue
                g = shapely.geometry.shape(geom_raw)
                if g.is_empty:
                    continue
                c = g.centroid
                pts.append((float(c.x), float(c.y), max(float(g.length) * 1e5, 1.0)))
    return pts


def _load_osm_taxiway_lines(
    osm_lines_path: str | Path = "data/osm_aeroways_lines_raw.geojson",
) -> list[tuple[float, float, LineString]]:
    """Load OSM `aeroway=taxiway` centerlines as `(centroid_lon, centroid_lat, LineString)` tuples."""
    out: list[tuple[float, float, LineString]] = []
    p_ln = Path(osm_lines_path)
    if not p_ln.exists():
        return out
    with open(p_ln, encoding="utf-8") as f:
        fc = json.load(f)
    for ft in fc.get("features", []):
        props = ft.get("properties") or {}
        if str(props.get("aeroway") or "").lower() != "taxiway":
            continue
        geom_raw = ft.get("geometry")
        if not geom_raw:
            continue
        g = shapely.geometry.shape(geom_raw)
        if g.is_empty:
            continue
        for ls in _iter_lines(g):
            if ls.length <= 0.0:
                continue
            c = ls.centroid
            out.append((float(c.x), float(c.y), ls))
    return out


def _filter_osm_lines_near(
    osm_lines: list[tuple[float, float, LineString]],
    lon0: float,
    lat0: float,
    radius_deg: float = 0.04,
) -> list[LineString]:
    return [ls for lon, lat, ls in osm_lines if abs(lon - lon0) <= radius_deg and abs(lat - lat0) <= radius_deg]


def _score_osm_taxiway_containment(
    pv: PdfPageVectors,
    planview_bbox_pt: BBox,
    inset_mask: BaseGeometry | None,
    m: AffineRow,
    ref: AirportRef,
    osm_lines_wgs: list[LineString] | None,
) -> tuple[float, float, float, float]:
    """Compute `(frac2, out2_m, total_m, frac2_flip180)` for OSM taxiway centerlines vs DTPP pavement + runways.

    Returns `(0.0, 0.0, 0.0, 0.0)` when no local OSM taxiway lines exist.
    """
    if not osm_lines_wgs or not ref.runways:
        return 0.0, 0.0, 0.0, 0.0
    pv_box = box(*planview_bbox_pt)
    gray_aeqd: list[BaseGeometry] = []
    for f in pv.fills:
        if not is_pavement_gray_rgb(f.color) or f.geom.area < 2.0:
            continue
        if not f.geom.intersects(pv_box):
            continue
        g = f.geom.intersection(pv_box)
        if inset_mask is not None and g.intersects(inset_mask):
            g = g.difference(inset_mask)
        if not g.is_empty and g.area >= 2.0:
            gray_aeqd.append(apply_affine_geom(g, m))
    pave_u = shapely.union_all(gray_aeqd) if gray_aeqd else shapely.GeometryCollection()
    rwy_u = ref.rwy_union_aeqd

    # Project local OSM taxiways to AEQD meters and clip to airport vicinity.
    rx0, ry0, rx1, ry1 = rwy_u.bounds
    clip_box = box(rx0 - 1500.0, ry0 - 1500.0, rx1 + 1500.0, ry1 + 1500.0)
    local_lines: list[BaseGeometry] = []
    total_m = 0.0
    for ls in osm_lines_wgs:
        la = project_to_aeqd(ls, ref.lon0, ref.lat0)
        if not la.intersects(clip_box):
            continue
        clipped = la.intersection(clip_box)
        if not clipped.is_empty and clipped.length > 0.0:
            local_lines.append(clipped)
            total_m += float(clipped.length)
    if total_m <= 0.0:
        return 0.0, 0.0, 0.0, 0.0

    lines_u = shapely.union_all(local_lines)
    cov = shapely.union_all([pave_u, rwy_u]).buffer(2.0) if not pave_u.is_empty else rwy_u.buffer(2.0)
    in_m = float(lines_u.intersection(cov).length)
    frac2 = in_m / total_m
    out2_m = max(0.0, total_m - in_m)

    if pave_u.is_empty:
        return frac2, out2_m, total_m, frac2
    rc = rwy_u.centroid
    pave_flip = rotate(pave_u, 180.0, origin=(float(rc.x), float(rc.y)))
    cov_flip = shapely.union_all([pave_flip, rwy_u]).buffer(2.0)
    in_flip_m = float(lines_u.intersection(cov_flip).length)
    frac2_flip = in_flip_m / total_m
    return frac2, out2_m, total_m, frac2_flip


def _osm_ramp_side_sign(
    ref: AirportRef,
    osm_pts: list[tuple[float, float, float]],
) -> float | None:
    if not osm_pts or not ref.runways:
        return None
    primary = max(ref.runways, key=lambda r: r.length_m)
    dx, dy = primary.p2[0] - primary.p1[0], primary.p2[1] - primary.p1[1]
    ln = math.hypot(dx, dy)
    if ln < 20.0:
        return None
    nx, ny = -dy / ln, dx / ln
    cx, cy = 0.5 * (primary.p1[0] + primary.p2[0]), 0.5 * (primary.p1[1] + primary.p2[1])
    num, den = 0.0, 0.0
    for lon, lat, w in osm_pts:
        if abs(lon - ref.lon0) > 0.03 or abs(lat - ref.lat0) > 0.03:
            continue
        pa = project_to_aeqd(Point(lon, lat), ref.lon0, ref.lat0)
        if math.hypot(pa.x - cx, pa.y - cy) <= 1500.0:
            side = (pa.x - cx) * nx + (pa.y - cy) * ny
            num += w * side
            den += w
    if den <= 0.0:
        return None
    avg_side = num / den
    return avg_side if abs(avg_side) >= 25.0 else None


def _pdf_ramp_side_sign(
    pv: PdfPageVectors,
    planview_bbox_pt: BBox,
    inset_mask: BaseGeometry | None,
    m: AffineRow,
    ref: AirportRef,
) -> float | None:
    primary = max(ref.runways, key=lambda r: r.length_m)
    dx, dy = primary.p2[0] - primary.p1[0], primary.p2[1] - primary.p1[1]
    ln = math.hypot(dx, dy)
    if ln < 20.0:
        return None
    nx, ny = -dy / ln, dx / ln
    cx, cy = 0.5 * (primary.p1[0] + primary.p2[0]), 0.5 * (primary.p1[1] + primary.p2[1])
    pv_box = box(*planview_bbox_pt)
    num, den = 0.0, 0.0
    for f in pv.fills:
        if not is_pavement_gray_rgb(f.color) or f.geom.area < 5.0:
            continue
        if not f.geom.intersects(pv_box):
            continue
        g = f.geom.intersection(pv_box)
        if inset_mask is not None and g.intersects(inset_mask):
            g = g.difference(inset_mask)
        if g.is_empty or g.area < 5.0:
            continue
        c = g.centroid
        mx, my = apply_affine_pt(m, float(c.x), float(c.y))
        if math.hypot(mx - cx, my - cy) <= 1500.0:
            side = (mx - cx) * nx + (my - cy) * ny
            num += g.area * side
            den += g.area
    if den <= 0.0:
        return None
    avg_side = num / den
    return avg_side if abs(avg_side) >= 25.0 else None


def _disambiguate_180(
    candidates: list[CandidateHyp],
    pv: PdfPageVectors,
    ref: AirportRef,
    planview_bbox_pt: BBox,
    inset_mask: BaseGeometry | None,
    hairlines: list[GraticuleSegment],
    matched_lats: list[tuple[float, float]],
    matched_lons: list[tuple[float, float]],
    osm_pts: list[tuple[float, float, float]] | None,
    osm_lines_wgs: list[LineString] | None = None,
) -> tuple[CandidateHyp, str | None]:
    """Return `(chosen, reject_reason)`. Fails closed if two ~180° hypotheses remain indistinguishable."""
    h0 = candidates[0]
    rot0 = decompose_affine(h0.affine)["rotation_deg"]
    rival: CandidateHyp | None = None
    for cand in candidates[1:]:
        rot_c = decompose_affine(cand.affine)["rotation_deg"]
        if 155.0 <= _ang_diff_360(rot0, rot_c) <= 205.0 and cand.iou >= h0.iou - 0.25:
            rival = cand
            break
    if rival is None:
        return h0, None

    # (a1) Selectable lat/lon graticule text residuals.
    err0 = _score_graticule_text_err(matched_lats, matched_lons, h0.affine, planview_bbox_pt, ref.lon0, ref.lat0)
    err1 = _score_graticule_text_err(matched_lats, matched_lons, rival.affine, planview_bbox_pt, ref.lon0, ref.lat0)
    if err0 is not None and err1 is not None and abs(err0 - err1) >= 40.0:
        return (h0 if err0 < err1 else rival), None

    # (a2) Selectable runway end designators near projected thresholds.
    t0 = _score_selectable_rwy_text(pv, h0.affine, ref)
    t1 = _score_selectable_rwy_text(pv, rival.affine, ref)
    if abs(t0 - t1) >= 1.0:
        return (h0 if t0 > t1 else rival), None

    # (b) North-arrow vector heading mapped to AEQD true north (+Y = 90°).
    na = _detect_north_arrow_vec(pv, planview_bbox_pt, inset_mask)
    if na is not None:
        v0x = h0.affine[0] * na[0] + h0.affine[1] * na[1]
        v0y = h0.affine[3] * na[0] + h0.affine[4] * na[1]
        v1x = rival.affine[0] * na[0] + rival.affine[1] * na[1]
        v1y = rival.affine[3] * na[0] + rival.affine[4] * na[1]
        a0 = _ang_diff_360(math.degrees(math.atan2(v0y, v0x)), 90.0)
        a1 = _ang_diff_360(math.degrees(math.atan2(v1y, v1x)), 90.0)
        if a0 <= 30.0 and a1 >= 150.0:
            return h0, None
        if a1 <= 30.0 and a0 >= 150.0:
            return rival, None

    # (c) OSM taxiway centerline containment (preferred over single noisy graticule hairlines).
    if osm_lines_wgs:
        f0, _o0, tot0, _ff0 = _score_osm_taxiway_containment(pv, planview_bbox_pt, inset_mask, h0.affine, ref, osm_lines_wgs)
        f1, _o1, tot1, _ff1 = _score_osm_taxiway_containment(pv, planview_bbox_pt, inset_mask, rival.affine, ref, osm_lines_wgs)
        if tot0 >= 1000.0 and tot1 >= 1000.0 and abs(f0 - f1) >= 0.10:
            return (h0 if f0 > f1 else rival), None

    # (d) IAC-9 30"/60" graticule hairline phase (require >= 3 line difference to avoid noise).
    c0, _ = _snap_graticule_hairlines(hairlines, h0.affine, planview_bbox_pt, ref.lon0, ref.lat0)
    c1, _ = _snap_graticule_hairlines(hairlines, rival.affine, planview_bbox_pt, ref.lon0, ref.lat0)
    if abs(c0 - c1) >= 3:
        return (h0 if c0 > c1 else rival), None

    # (e) OSM ramp-side correlation fallback.
    if osm_pts is None:
        osm_pts = _load_osm_ramp_centroids()
    osm_side = _osm_ramp_side_sign(ref, osm_pts)
    if osm_side is not None:
        s0 = _pdf_ramp_side_sign(pv, planview_bbox_pt, inset_mask, h0.affine, ref)
        s1 = _pdf_ramp_side_sign(pv, planview_bbox_pt, inset_mask, rival.affine, ref)
        if s0 is not None and s1 is not None:
            match0 = (s0 * osm_side) > 0.0
            match1 = (s1 * osm_side) > 0.0
            if match0 != match1:
                return (h0 if match0 else rival), None

    return h0, "ambiguous_180_symmetry"


def _refine_4dof_similarity_huber(
    m_init: AffineRow,
    rows_a: list[list[float]],
    rows_b: list[float],
    base_w: list[float],
    iterations: int = 8,
    huber_delta: float = 1.5,
) -> AffineRow:
    """Conformal 4-DOF Huber IRLS `[c, -s, tx; s, c, ty]` (zero shear, isotropic scale)."""
    if len(rows_a) < 4:
        return m_init
    # Map 6-DOF row [c0, c1, c2, c3, c4, c5] onto [c, s, tx, ty] via:
    # a11=c, a12=-s, tx=tx, a21=s, a22=c, ty=ty.
    mat6 = np.asarray(rows_a, dtype=np.float64)
    mat4 = np.column_stack((mat6[:, 0] + mat6[:, 4], -mat6[:, 1] + mat6[:, 3], mat6[:, 2], mat6[:, 5]))
    vec_b = np.asarray(rows_b, dtype=np.float64)
    w_base = np.asarray(base_w, dtype=np.float64)
    params = np.array([0.5 * (m_init[0] + m_init[4]), 0.5 * (m_init[3] - m_init[1]), m_init[2], m_init[5]], dtype=np.float64)
    for _ in range(iterations):
        resid = mat4 @ params - vec_b
        abs_r = np.abs(resid)
        huber = np.where(abs_r <= huber_delta, 1.0, huber_delta / np.maximum(abs_r, 1e-9))
        sw = np.sqrt(w_base * huber)
        sol, _res, rank, _s = np.linalg.lstsq(mat4 * sw[:, None], vec_b * sw, rcond=None)
        if rank < 4 or not np.all(np.isfinite(sol)):
            return m_init
        if np.max(np.abs(sol - params)) < 1e-6:
            params = sol
            break
        params = sol
    c, s, tx, ty = (float(v) for v in params)
    cand: AffineRow = (c, -s, tx, s, c, ty)
    decomp = decompose_affine(cand)
    if decomp["det"] <= 0.0 or not (_MIN_SCALE_M_PER_PT <= decomp["scale_m_per_pt"] <= _MAX_SCALE_M_PER_PT):
        return m_init
    return cand


def _refine_6dof_huber(
    m_init: AffineRow,
    ribbons: list[PdfRunwayRibbon],
    ref: AirportRef,
    grat_constraints: list[tuple[tuple[float, float], tuple[float, float], float, float]],
    iterations: int = 8,
    huber_delta: float = 1.5,
) -> AffineRow:
    """Jointly refine `[a11, a12, tx, a21, a22, ty]` via Huber IRLS, keeping conformal 4-DOF if 6-DOF overfits."""
    rows_a: list[list[float]] = []
    rows_b: list[float] = []
    base_w: list[float] = []

    # 1. Runway ribbon constraints: use centerline midlines when PDF runway width deviates >5% from NASR
    # on multi-runway plates so widened PDF runways cannot shrink the airport during refinement.
    ref_boundary = ref.rwy_union_aeqd.boundary
    scale_init = decompose_affine(m_init)["scale_m_per_pt"]
    multi_rwy = len(ribbons) >= 2
    matched_ref_for_rib: list[RefRunway | None] = []
    for rib in ribbons:
        ap1 = apply_affine_pt(m_init, rib.p1[0], rib.p1[1])
        ap2 = apply_affine_pt(m_init, rib.p2[0], rib.p2[1])
        best_rr: RefRunway | None = None
        best_d = float("inf")
        for rr in ref.runways:
            d_dir = math.hypot(ap1[0] - rr.p1[0], ap1[1] - rr.p1[1]) + math.hypot(ap2[0] - rr.p2[0], ap2[1] - rr.p2[1])
            d_rev = math.hypot(ap1[0] - rr.p2[0], ap1[1] - rr.p2[1]) + math.hypot(ap2[0] - rr.p1[0], ap2[1] - rr.p1[1])
            d_avg = min(d_dir, d_rev) * 0.5
            if d_avg <= 35.0 and d_avg < best_d:
                best_d = d_avg
                best_rr = rr
        matched_ref_for_rib.append(best_rr)

    for rib, rr_match in zip(ribbons, matched_ref_for_rib, strict=True):
        rad = math.radians(rib.angle_deg)
        ux, uy = math.cos(rad), math.sin(rad)
        nx_p, ny_p = -uy, ux
        hw = 0.5 * rib.width_pt
        steps = max(3, min(18, int(math.ceil(rib.length_pt / 10.0))))

        use_centerline = False
        if multi_rwy and rr_match is not None and rr_match.width_m > 0.0:
            pdf_width_m = rib.width_pt * scale_init
            if abs(pdf_width_m - rr_match.width_m) / rr_match.width_m > 0.05:
                use_centerline = True

        if use_centerline and rr_match is not None:
            anx = m_init[0] * nx_p + m_init[1] * ny_p
            any_ = m_init[3] * nx_p + m_init[4] * ny_p
            an = math.hypot(anx, any_)
            if an >= 1e-6:
                enx, eny = anx / an, any_ / an
                rhs = enx * (0.5 * (rr_match.p1[0] + rr_match.p2[0])) + eny * (0.5 * (rr_match.p1[1] + rr_match.p2[1]))
                for k in range(steps):
                    t = 0.1 + 0.8 * (k / max(steps - 1, 1))
                    px = rib.p1[0] + t * (rib.p2[0] - rib.p1[0])
                    py = rib.p1[1] + t * (rib.p2[1] - rib.p1[1])
                    rows_a.append([enx * px, enx * py, enx, eny * px, eny * py, eny])
                    rows_b.append(rhs)
                    base_w.append(2.0)
            continue

        # Sample along both long parallel edges (skip the outermost 10% near thresholds).
        for side in (-1.0, 1.0):
            for k in range(steps):
                t = 0.1 + 0.8 * (k / max(steps - 1, 1))
                px = rib.p1[0] + t * (rib.p2[0] - rib.p1[0]) + side * hw * nx_p
                py = rib.p1[1] + t * (rib.p2[1] - rib.p1[1]) + side * hw * ny_p
                mx, my = apply_affine_pt(m_init, px, py)
                p_est = Point(mx, my)
                dist = ref_boundary.distance(p_est)
                if dist > 35.0:
                    continue
                nearest = nearest_points(ref_boundary, p_est)[0]
                vx, vy = float(nearest.x - mx), float(nearest.y - my)
                # Transform PDF normal to AEQD to constrain only perpendicular runway alignment.
                anx = m_init[0] * nx_p + m_init[1] * ny_p
                any_ = m_init[3] * nx_p + m_init[4] * ny_p
                an = math.hypot(anx, any_)
                if an < 1e-6:
                    continue
                enx, eny = anx / an, any_ / an
                if dist > 0.2 and abs(vx * enx + vy * eny) / max(dist, 1e-6) < 0.7:
                    continue
                rhs = enx * float(nearest.x) + eny * float(nearest.y)
                rows_a.append([enx * px, enx * py, enx, eny * px, eny * py, eny])
                rows_b.append(rhs)
                base_w.append(1.0)

    # 2. Matched runway centerline endpoint pairs.
    end_w = 1.5 if (len(ribbons) == 1 and not grat_constraints) else (0.5 if multi_rwy else 0.15)
    for rib in ribbons:
        ap1 = apply_affine_pt(m_init, rib.p1[0], rib.p1[1])
        ap2 = apply_affine_pt(m_init, rib.p2[0], rib.p2[1])
        for rr in ref.runways:
            d_dir = math.hypot(ap1[0] - rr.p1[0], ap1[1] - rr.p1[1]) + math.hypot(ap2[0] - rr.p2[0], ap2[1] - rr.p2[1])
            d_rev = math.hypot(ap1[0] - rr.p2[0], ap1[1] - rr.p2[1]) + math.hypot(ap2[0] - rr.p1[0], ap2[1] - rr.p1[1])
            tp1, tp2 = (rr.p1, rr.p2) if d_dir <= d_rev else (rr.p2, rr.p1)
            best_d = min(d_dir, d_rev) * 0.5
            if best_d <= 35.0:
                for p_pdf, p_ref in ((rib.p1, tp1), (rib.p2, tp2)):
                    rows_a.append([p_pdf[0], p_pdf[1], 1.0, 0.0, 0.0, 0.0])
                    rows_b.append(p_ref[0])
                    base_w.append(end_w)
                    rows_a.append([0.0, 0.0, 0.0, p_pdf[0], p_pdf[1], 1.0])
                    rows_b.append(p_ref[1])
                    base_w.append(end_w)

    # 3. Snapped IAC-9 graticule hairline normal constraints.
    for (px, py), (nx, ny), rhs, w in grat_constraints:
        rows_a.append([nx * px, nx * py, nx, ny * px, ny * py, ny])
        rows_b.append(rhs)
        base_w.append(w)

    if len(rows_a) < 4:
        return m_init

    # Always compute conformal 4-DOF similarity first as a shear-free baseline.
    m_sim = _refine_4dof_similarity_huber(m_init, rows_a, rows_b, base_w, iterations=iterations, huber_delta=huber_delta)
    if len(rows_a) < 6 or len(ribbons) < 2 and len(grat_constraints) < 4:
        return m_sim

    # Require dual-axis normal diversity before upgrading from 4-DOF similarity to 6-DOF affine.
    has_x_grat = any(abs(nx) >= 0.7 for _pt, (nx, _ny), _rhs, _w in grat_constraints)
    has_y_grat = any(abs(ny) >= 0.7 for _pt, (_nx, ny), _rhs, _w in grat_constraints)
    rwy_angles = [r.angle_deg for r in ribbons]
    multi_axis_rwy = any(_ang_diff_180(a, b) >= 15.0 for i, a in enumerate(rwy_angles) for b in rwy_angles[i + 1 :])
    if not ((has_x_grat and has_y_grat) or multi_axis_rwy):
        return m_sim

    mat_a = np.asarray(rows_a, dtype=np.float64)
    vec_b = np.asarray(rows_b, dtype=np.float64)
    w_base = np.asarray(base_w, dtype=np.float64)
    params = np.asarray(m_sim, dtype=np.float64)

    for _ in range(iterations):
        resid = mat_a @ params - vec_b
        abs_r = np.abs(resid)
        huber = np.where(abs_r <= huber_delta, 1.0, huber_delta / np.maximum(abs_r, 1e-9))
        sw = np.sqrt(w_base * huber)
        sol, _res, rank, _s = np.linalg.lstsq(mat_a * sw[:, None], vec_b * sw, rcond=None)
        if rank < 6 or not np.all(np.isfinite(sol)):
            return m_sim
        if np.max(np.abs(sol - params)) < 1e-6:
            params = sol
            break
        params = sol

    cand: AffineRow = tuple(float(v) for v in params)  # type: ignore[assignment]
    decomp = decompose_affine(cand)
    if decomp["det"] <= 0.0 or not (_MIN_SCALE_M_PER_PT <= decomp["scale_m_per_pt"] <= _MAX_SCALE_M_PER_PT):
        return m_sim
    # Fall back to conformal 4-DOF similarity if unconstrained 6-DOF introduces excess anisotropy or shear.
    if decomp["anisotropy"] > _MAX_ANISOTROPY or decomp["shear_deg"] > _MAX_SHEAR_DEG:
        return m_sim
    return cand


def _compute_median_edge_err_m(ribbons: list[PdfRunwayRibbon], m: AffineRow, rwy_union_aeqd: BaseGeometry, step_m: float = 20.0) -> float:
    if not ribbons or rwy_union_aeqd.is_empty:
        return float("inf")
    pred_polys = [apply_affine_geom(_ribbon_to_poly(r), m) for r in ribbons]
    pred_u = shapely.union_all(pred_polys) if len(pred_polys) > 1 else pred_polys[0]
    pred_b = pred_u.boundary
    ref_b = rwy_union_aeqd.boundary
    dists: list[float] = []
    for ls in _iter_lines(ref_b):
        ln = ls.length
        n = max(2, min(80, int(math.ceil(ln / step_m))))
        for i in range(n):
            pt = ls.interpolate((i / max(n - 1, 1)) * ln)
            dists.append(float(pred_b.distance(pt)))
    if not dists:
        return float("inf")
    return float(np.median(dists))


def _check_extent_sanity(planview_bbox_pt: BBox, m: AffineRow, ref: AirportRef) -> bool:
    px0, py0, px1, py1 = planview_bbox_pt
    pw, ph = px1 - px0, py1 - py0
    if pw <= 0.0 or ph <= 0.0:
        return False
    corners_aeqd = [apply_affine_pt(m, x, y) for x, y in ((px0, py0), (px1, py0), (px1, py1), (px0, py1))]
    xs = [p[0] for p in corners_aeqd]
    ys = [p[1] for p in corners_aeqd]
    span_x = max(xs) - min(xs)
    span_y = max(ys) - min(ys)
    max_span = math.hypot(span_x, span_y)
    if not (300.0 <= max_span <= 30_000.0):
        return False
    if max_span < 1.02 * ref.max_rwy_len_m:
        return False
    # cos(lat)-adjusted degree span vs PDF aspect ratio sanity.
    wgs_pts = [project_from_aeqd(Point(x, y), ref.lon0, ref.lat0) for x, y in corners_aeqd]
    dlon_m = (max(p.x for p in wgs_pts) - min(p.x for p in wgs_pts)) * math.cos(math.radians(ref.lat0))
    dlat_m = max(p.y for p in wgs_pts) - min(p.y for p in wgs_pts)
    if dlon_m <= 1e-6 or dlat_m <= 1e-6:
        return False
    decomp = decompose_affine(m)
    # Only enforce axis-aligned aspect ratio check when plate is near north-up/90°-multiple.
    rot_mod90 = abs(((decomp["rotation_deg"] + 45.0) % 90.0) - 45.0)
    if rot_mod90 <= 5.0:
        wgs_aspect = dlon_m / dlat_m
        rot_90_swap = abs((abs(decomp["rotation_deg"]) % 180.0) - 90.0) <= 5.0
        pdf_aspect = (ph / pw) if rot_90_swap else (pw / ph)
        if abs(wgs_aspect / max(pdf_aspect, 1e-6) - 1.0) > 0.08:
            return False
    return True


def _check_width_normalized_pass(
    ribbons: list[PdfRunwayRibbon],
    m: AffineRow,
    ref: AirportRef,
) -> tuple[bool, float]:
    """Strict centerline-accuracy fallback when raw PDF fill width differs cartographically from NASR width.

    Requires:
    - 100% of hard-surface ref runways matched (0 unmatched refs)
    - Every matched centerline has endpoint perp error <= 3.0 m and angle error <= 0.5 deg
    - Width-normalized IoU (PDF ribbon width rescaled to ref width) >= 0.85
    """
    if not ribbons or not ref.runways:
        return False, 0.0
    scale = decompose_affine(m)["scale_m_per_pt"]
    if scale <= 0.0:
        return False, 0.0
    norm_polys: list[BaseGeometry] = []
    for rr in ref.runways:
        rdx, rdy = rr.p2[0] - rr.p1[0], rr.p2[1] - rr.p1[1]
        rlen = math.hypot(rdx, rdy)
        if rlen < 1.0:
            return False, 0.0
        rux, ruy = rdx / rlen, rdy / rlen
        rnx, rny = -ruy, rux
        rang = math.degrees(math.atan2(rdy, rdx)) % 180.0
        best_rib: PdfRunwayRibbon | None = None
        best_err = float("inf")
        for rib in ribbons:
            ap1 = apply_affine_pt(m, rib.p1[0], rib.p1[1])
            ap2 = apply_affine_pt(m, rib.p2[0], rib.p2[1])
            aang = math.degrees(math.atan2(ap2[1] - ap1[1], ap2[0] - ap1[0])) % 180.0
            if _ang_diff_180(aang, rang) > 0.5:
                continue
            perp1 = abs((ap1[0] - rr.p1[0]) * rnx + (ap1[1] - rr.p1[1]) * rny)
            perp2 = abs((ap2[0] - rr.p1[0]) * rnx + (ap2[1] - rr.p1[1]) * rny)
            max_perp = max(perp1, perp2)
            if max_perp <= 3.0 and max_perp < best_err:
                best_err = max_perp
                best_rib = rib
        if best_rib is None:
            return False, 0.0
        ap1 = apply_affine_pt(m, best_rib.p1[0], best_rib.p1[1])
        ap2 = apply_affine_pt(m, best_rib.p2[0], best_rib.p2[1])
        norm_polys.append(LineString([ap1, ap2]).buffer(rr.width_m * 0.5, cap_style="flat", join_style="mitre"))
    pred_u = shapely.union_all(norm_polys) if len(norm_polys) > 1 else norm_polys[0]
    ref_area = ref.rwy_union_aeqd.area
    inter = pred_u.intersection(ref.rwy_union_aeqd).area
    union = pred_u.area + ref_area - inter
    norm_iou = inter / union if union > 0.0 else 0.0
    return (norm_iou >= _MIN_WIDTH_NORMALIZED_IOU), norm_iou


def georeference_apd(
    pdf_path: str | Path,
    airport_id: str,
    cycle: str,
    ref: AirportRef | None,
    osm_pts: list[tuple[float, float, float]] | None = None,
    osm_lines_wgs: list[LineString] | None = None,
) -> dict[str, Any]:
    """Georeference a single FAA d-TPP APD PDF and return the verified/rejected metadata dict."""
    pdf_p = Path(pdf_path)
    pdf_bytes = pdf_p.read_bytes()
    pdf_sha256 = hashlib.sha256(pdf_bytes).hexdigest()
    pv = extract_page_vectors(pdf_bytes, page_index=0, extract_text=True)

    planview_bbox, inset_boxes, has_inset_warn = detect_inset_boxes(pv)
    base: dict[str, Any] = {
        "cycle": cycle,
        "pdf_name": pdf_p.name,
        "pdf_sha256": pdf_sha256,
        "page_mediabox": [round(v, 3) for v in pv.mediabox],
        "planview_bbox_pt": [round(v, 2) for v in planview_bbox],
        "inset_boxes_pt": [[round(v, 2) for v in b] for b in inset_boxes],
        "lon0": round(ref.lon0, 7) if ref else None,
        "lat0": round(ref.lat0, 7) if ref else None,
        "affine_pdf_to_aeqd": None,
        "affine_aeqd_to_pdf": None,
        "scale_m_per_pt": None,
        "rotation_deg": None,
        "runway_iou": 0.0,
        "median_edge_err_m": None,
        "graticule_snapped_count": 0,
        "osm_taxiway_frac2": None,
        "osm_taxiway_out2_m": None,
        "verified": False,
        "verification_method": None,
        "width_normalized_iou": None,
        "reject_reason": None,
        "has_unmasked_inset_warning": has_inset_warn,
    }
    if ref is None or not ref.runways:
        base["reject_reason"] = "no_runway_reference"
        return base

    inset_mask = build_inset_mask(inset_boxes, pad_pt=_INSET_PAD_PT)
    ribbons, _black_u = extract_pdf_runway_ribbons(pv, planview_bbox, inset_mask)
    if not ribbons:
        ribbons, _black_u = extract_pdf_runway_ribbons(pv, planview_bbox, inset_mask, min_aspect=6.0)
    hairlines = extract_graticule_hairlines(pv, planview_bbox, inset_mask)
    matched_lats, matched_lons = extract_graticule_text_labels(pv, hairlines, planview_bbox)
    grat_text_affine = _fit_affine_from_graticule_text(matched_lats, matched_lons, ref.lon0, ref.lat0)

    if not ribbons and grat_text_affine is None:
        base["reject_reason"] = "no_pdf_runways"
        return base

    candidates = _generate_ransac_candidates(ribbons, ref, grat_text_affine)
    if not candidates:
        base["reject_reason"] = "unmatched_runway_geometry"
        return base

    chosen, disambig_err = _disambiguate_180(
        candidates,
        pv,
        ref,
        planview_bbox,
        inset_mask,
        hairlines,
        matched_lats,
        matched_lons,
        osm_pts=osm_pts,
        osm_lines_wgs=osm_lines_wgs,
    )
    m_init = chosen.affine
    eval_ribbons = _filter_hangar_bars(ribbons, m_init, ref)
    init_iou = _score_affine_iou(eval_ribbons, m_init, ref.rwy_union_aeqd, ref.rwy_union_aeqd.area)
    init_err = _compute_median_edge_err_m(eval_ribbons, m_init, ref.rwy_union_aeqd)

    # Two-pass refinement: pass 1 removes initial tilt/scale drift using runway edges + graticules;
    # pass 2 re-snaps IAC-9 0.39 pt hairlines at tighter tolerance only if pass 1 did not roll back.
    init_weak = init_iou < 0.90 or not math.isfinite(init_err) or init_err > 1.0
    grat_count, grat_constraints = _snap_graticule_hairlines(
        hairlines, m_init, planview_bbox, ref.lon0, ref.lat0, rwy_count=len(eval_ribbons), init_weak=init_weak
    )
    m_pass1 = _refine_6dof_huber(m_init, eval_ribbons, ref, grat_constraints)
    p1_iou = _score_affine_iou(eval_ribbons, m_pass1, ref.rwy_union_aeqd, ref.rwy_union_aeqd.area)
    p1_err = _compute_median_edge_err_m(eval_ribbons, m_pass1, ref.rwy_union_aeqd)
    if p1_iou < init_iou - 0.005 or (math.isfinite(init_err) and p1_err > init_err + 0.5):
        m_pass1 = m_init
        p1_iou = init_iou
        p1_err = init_err
        m_final = m_pass1
    else:
        grat_count_2, grat_constraints_2 = _snap_graticule_hairlines(
            hairlines, m_pass1, planview_bbox, ref.lon0, ref.lat0, tol_pt=1.5, rwy_count=len(eval_ribbons), init_weak=init_weak
        )
        if grat_constraints_2 and grat_count_2 >= grat_count:
            m_final = _refine_6dof_huber(m_pass1, eval_ribbons, ref, grat_constraints_2)
            grat_count = grat_count_2
        else:
            m_final = m_pass1
    eval_ribbons = _filter_hangar_bars(ribbons, m_final, ref)
    refined_iou = _score_affine_iou(eval_ribbons, m_final, ref.rwy_union_aeqd, ref.rwy_union_aeqd.area)
    edge_err = _compute_median_edge_err_m(eval_ribbons, m_final, ref.rwy_union_aeqd)
    if refined_iou < p1_iou - 0.005 or (math.isfinite(p1_err) and edge_err > p1_err + 0.5):
        m_final = m_pass1
        eval_ribbons = _filter_hangar_bars(ribbons, m_final, ref)
        refined_iou = _score_affine_iou(eval_ribbons, m_final, ref.rwy_union_aeqd, ref.rwy_union_aeqd.area)
        edge_err = _compute_median_edge_err_m(eval_ribbons, m_final, ref.rwy_union_aeqd)
    if refined_iou < init_iou - 0.005 or (math.isfinite(init_err) and edge_err > init_err + 0.5):
        m_final = m_init
        eval_ribbons = _filter_hangar_bars(ribbons, m_final, ref)
        refined_iou = _score_affine_iou(eval_ribbons, m_final, ref.rwy_union_aeqd, ref.rwy_union_aeqd.area)
        edge_err = _compute_median_edge_err_m(eval_ribbons, m_final, ref.rwy_union_aeqd)

    inv_final = invert_affine(m_final)
    decomp = decompose_affine(m_final)

    frac2, out2_m, total_osm_m, frac2_flip = _score_osm_taxiway_containment(pv, planview_bbox, inset_mask, m_final, ref, osm_lines_wgs)
    if total_osm_m > 0.0:
        base["osm_taxiway_frac2"] = round(frac2, 4)
        base["osm_taxiway_out2_m"] = round(out2_m, 1)

    base.update(
        {
            "affine_pdf_to_aeqd": [round(v, 7) for v in m_final],
            "affine_aeqd_to_pdf": [round(v, 7) for v in inv_final] if inv_final else None,
            "scale_m_per_pt": round(decomp["scale_m_per_pt"], 5),
            "rotation_deg": round(decomp["rotation_deg"], 3),
            "runway_iou": round(refined_iou, 4),
            "median_edge_err_m": round(edge_err, 3) if math.isfinite(edge_err) else None,
            "graticule_snapped_count": grat_count,
        }
    )

    if disambig_err is not None:
        base["reject_reason"] = disambig_err
    elif decomp["det"] <= 0.0 or inv_final is None:
        base["reject_reason"] = "invalid_determinant"
    elif not (_MIN_SCALE_M_PER_PT <= decomp["scale_m_per_pt"] <= _MAX_SCALE_M_PER_PT):
        base["reject_reason"] = "scale_out_of_range"
    elif decomp["anisotropy"] > _MAX_ANISOTROPY:
        base["reject_reason"] = "anisotropy_exceeded"
    elif decomp["shear_deg"] > _MAX_SHEAR_DEG:
        base["reject_reason"] = "shear_exceeded"
    elif not _check_extent_sanity(planview_bbox, m_final, ref):
        base["reject_reason"] = "extent_sanity_failed"
    elif not ribbons:
        base["reject_reason"] = "no_pdf_runways"
    elif total_osm_m >= 1000.0 and (frac2_flip - frac2) >= 0.20:
        base["reject_reason"] = "centerline_flip_failed"
    elif total_osm_m >= 1000.0 and frac2 < 0.20 and out2_m >= 1000.0:
        base["reject_reason"] = "low_centerline_containment"
    elif refined_iou >= _MIN_RUNWAY_IOU and math.isfinite(edge_err) and edge_err <= _MAX_MEDIAN_EDGE_ERR_M:
        base["verified"] = True
        base["verification_method"] = "raw"
    else:
        wn_ok, wn_iou = _check_width_normalized_pass(eval_ribbons, m_final, ref)
        if wn_iou > 0.0:
            base["width_normalized_iou"] = round(wn_iou, 4)
        if wn_ok:
            base["verified"] = True
            base["verification_method"] = "width_normalized"
        elif refined_iou < _MIN_RUNWAY_IOU:
            base["reject_reason"] = "low_runway_iou"
        else:
            base["reject_reason"] = "high_edge_error"
    return base


def _worker_georef(
    args: tuple[str, str, str, AirportRef | None, list[tuple[float, float, float]], list[LineString]],
) -> tuple[str, dict[str, Any]]:
    pdf_path, airport_id, cycle, ref, osm_pts, osm_lines = args
    try:
        res = georeference_apd(pdf_path, airport_id, cycle, ref, osm_pts=osm_pts, osm_lines_wgs=osm_lines)
    except Exception as exc:
        res = {
            "cycle": cycle,
            "pdf_name": Path(pdf_path).name,
            "pdf_sha256": None,
            "verified": False,
            "reject_reason": f"exception:{type(exc).__name__}:{exc}",
        }
    return airport_id, res


def _filter_osm_near(osm_pts: list[tuple[float, float, float]], lon0: float, lat0: float) -> list[tuple[float, float, float]]:
    return [p for p in osm_pts if abs(p[0] - lon0) <= 0.03 and abs(p[1] - lat0) <= 0.03]


def run_georef_batch(
    cache_dir: str | Path = DTPP_CACHE_DIR,
    runways_path: str | Path = "data/diagrams/runways.geojsonl",
    output_path: str | Path = DTPP_GEOREF_PATH,
    max_workers: int | None = None,
    airports: set[str] | None = None,
) -> dict[str, dict[str, Any]]:
    t0 = time.perf_counter()
    cache = Path(cache_dir)
    manifest = json.loads((cache / DTPP_MANIFEST_NAME).read_text(encoding="utf-8"))
    cycle = str(manifest["cycle"])
    pdfs_dir = cache / DTPP_PDFS_DIRNAME
    refs = load_runway_refs(runways_path)
    all_osm_pts = _load_osm_ramp_centroids()
    all_osm_lines = _load_osm_taxiway_lines()

    tasks: list[tuple[str, str, str, AirportRef | None, list[tuple[float, float, float]], list[LineString]]] = []
    for rec in manifest["records"]:
        aid = str(rec["airport_id"]).upper()
        if airports and aid not in airports and str(rec.get("apt_ident", "")).upper() not in airports:
            continue
        pdf_name = str(rec.get("pdf_name") or "").strip()
        pdf_p = pdfs_dir / pdf_name
        if not pdf_name or not pdf_p.is_file():
            continue
        ref = refs.get(aid)
        local_osm = _filter_osm_near(all_osm_pts, ref.lon0, ref.lat0) if ref else []
        local_lines = _filter_osm_lines_near(all_osm_lines, ref.lon0, ref.lat0) if ref else []
        tasks.append((str(pdf_p), aid, cycle, ref, local_osm, local_lines))

    workers = max_workers or min(os.cpu_count() or 4, 8)
    results: dict[str, dict[str, Any]] = {}
    if workers <= 1 or len(tasks) <= 2:
        for t in tasks:
            aid, res = _worker_georef(t)
            results[aid] = res
    else:
        with concurrent.futures.ProcessPoolExecutor(max_workers=workers) as pool:
            for aid, res in pool.map(_worker_georef, tasks):
                results[aid] = res

    ordered = {k: results[k] for k in sorted(results)}
    out_p = Path(output_path)
    out_p.parent.mkdir(parents=True, exist_ok=True)
    tmp = out_p.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(ordered, indent=2), encoding="utf-8")
    os.replace(tmp, out_p)

    verified = [v for v in ordered.values() if v.get("verified")]
    rejected = [v for v in ordered.values() if not v.get("verified")]
    med_iou = float(np.median([v["runway_iou"] for v in verified])) if verified else 0.0
    med_err = float(np.median([v["median_edge_err_m"] for v in verified if v.get("median_edge_err_m") is not None])) if verified else 0.0
    elapsed = time.perf_counter() - t0
    print(
        f"Georeferenced {len(ordered)} APDs in {elapsed:.2f}s: "
        f"{len(verified)} verified, {len(rejected)} rejected "
        f"(median IoU={med_iou:.4f}, median edge err={med_err:.2f}m)"
    )
    return ordered


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description="Zero-OCR georeferencer for cached FAA d-TPP APD PDFs")
    parser.add_argument("--cache-dir", default=DTPP_CACHE_DIR)
    parser.add_argument("--runways", default="data/diagrams/runways.geojsonl")
    parser.add_argument("--output", default=DTPP_GEOREF_PATH)
    parser.add_argument("--workers", type=int, default=0, help="Worker processes (0 = auto)")
    parser.add_argument("--airports", default="", help="Optional comma-separated airport IDs")
    args = parser.parse_args(argv)
    apt_filter = {s.strip().upper() for s in args.airports.split(",") if s.strip()} if args.airports else None
    run_georef_batch(
        cache_dir=args.cache_dir,
        runways_path=args.runways,
        output_path=args.output,
        max_workers=args.workers or None,
        airports=apt_filter,
    )


if __name__ == "__main__":
    main()
