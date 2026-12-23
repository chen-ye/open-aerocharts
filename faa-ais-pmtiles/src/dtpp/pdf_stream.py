"""ISO 32000-1 §8.5 PDF content-stream graphics-state & vector path walker built on pypdf.

Extracts filled polygons (with implicit subpath closure, balanced pairwise even-odd XOR for
`f*`/`B*`/`b*`, and STRtree nesting-depth nonzero winding for `f`/`F`/`B`/`b`), stroked paths
(with CTM-scaled line width and dash status), and upright positioned text spans.
"""

from __future__ import annotations

import io
import math
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Literal

import shapely
from pypdf import PageObject, PdfReader
from pypdf.generic import ContentStream, DictionaryObject, IndirectObject, NameObject
from shapely.geometry import LineString, MultiLineString, Polygon
from shapely.geometry.base import BaseGeometry
from shapely.strtree import STRtree

RGB = tuple[float, float, float]
Affine2D = tuple[float, float, float, float, float, float]  # (a, b, c, d, e, f): x'=a*x+c*y+e, y'=b*x+d*y+f
IDENTITY_MATRIX: Affine2D = (1.0, 0.0, 0.0, 1.0, 0.0, 0.0)

_MIN_SUBPATH_AREA_PT2 = 1e-4
_MAX_BEZIER_DEPTH = 12
_MAX_XOBJECT_DEPTH = 8


@dataclass(slots=True)
class FilledPath:
    geom: BaseGeometry
    color: RGB
    fill_rule: Literal["evenodd", "nonzero"]
    has_curve: bool


@dataclass(slots=True)
class StrokedPath:
    geom: BaseGeometry
    color: RGB
    line_width_pt: float
    has_curve: bool
    is_dashed: bool


@dataclass(slots=True)
class TextSpan:
    x: float
    y: float
    text: str
    angle_deg: float
    font_size: float


@dataclass(slots=True)
class PdfPageVectors:
    width_pt: float
    height_pt: float
    rotation_deg: int
    mediabox: tuple[float, float, float, float]
    fills: list[FilledPath] = field(default_factory=list)
    strokes: list[StrokedPath] = field(default_factory=list)
    text_spans: list[TextSpan] = field(default_factory=list)


@dataclass(slots=True)
class _GraphicsState:
    ctm: Affine2D = IDENTITY_MATRIX
    fill_rgb: RGB = (0.0, 0.0, 0.0)
    stroke_rgb: RGB = (0.0, 0.0, 0.0)
    fill_cs: str = "DeviceGray"
    stroke_cs: str = "DeviceGray"
    line_width: float = 1.0
    is_dashed: bool = False

    def copy(self) -> _GraphicsState:
        return _GraphicsState(
            ctm=self.ctm,
            fill_rgb=self.fill_rgb,
            stroke_rgb=self.stroke_rgb,
            fill_cs=self.fill_cs,
            stroke_cs=self.stroke_cs,
            line_width=self.line_width,
            is_dashed=self.is_dashed,
        )


def _concat_matrix(m_local: Affine2D, m_parent: Affine2D) -> Affine2D:
    """Compose `m_local` applied first, then `m_parent` (ISO 32000-1 row-vector cm semantics)."""
    a1, b1, c1, d1, e1, f1 = m_local
    a2, b2, c2, d2, e2, f2 = m_parent
    return (
        a2 * a1 + c2 * b1,
        b2 * a1 + d2 * b1,
        a2 * c1 + c2 * d1,
        b2 * c1 + d2 * d1,
        a2 * e1 + c2 * f1 + e2,
        b2 * e1 + d2 * f1 + f2,
    )


def _apply_matrix(m: Affine2D, x: float, y: float) -> tuple[float, float]:
    return (m[0] * x + m[2] * y + m[4], m[1] * x + m[3] * y + m[5])


def _matrix_scale(m: Affine2D) -> float:
    return 0.5 * (math.hypot(m[0], m[1]) + math.hypot(m[2], m[3]))


def _clamp01(val: float) -> float:
    if val <= 0.0:
        return 0.0
    if val >= 1.0:
        return 1.0
    return val


def _cmyk_to_rgb(c: float, m: float, y: float, k: float) -> RGB:
    c, m, y, k = _clamp01(c), _clamp01(m), _clamp01(y), _clamp01(k)
    return (
        _clamp01((1.0 - c) * (1.0 - k)),
        _clamp01((1.0 - m) * (1.0 - k)),
        _clamp01((1.0 - y) * (1.0 - k)),
    )


def _resolve_colorspace_name(op_val: Any, resources: DictionaryObject | None) -> str:
    if isinstance(op_val, NameObject) or isinstance(op_val, str):
        raw = str(op_val).lstrip("/")
    else:
        return "DeviceRGB"
    if raw in {"DeviceRGB", "DeviceGray", "DeviceCMYK"}:
        return raw
    if resources and "/ColorSpace" in resources:
        cs_dict = _deref(resources["/ColorSpace"])
        if isinstance(cs_dict, dict) and NameObject(f"/{raw}") in cs_dict:
            spec = _deref(cs_dict[NameObject(f"/{raw}")])
            if isinstance(spec, list) and spec:
                base = str(_deref(spec[0])).lstrip("/")
                if base == "ICCBased" and len(spec) >= 2:
                    icc = _deref(spec[1])
                    if isinstance(icc, dict):
                        n = int(icc.get("/N", 3))
                        return {1: "DeviceGray", 3: "DeviceRGB", 4: "DeviceCMYK"}.get(n, "DeviceRGB")
                return base
    return raw


def _parse_sc_color(operands: list[Any], cs_name: str, fallback: RGB) -> RGB:
    nums: list[float] = []
    for item in operands:
        if isinstance(item, (int, float)):
            nums.append(float(item))
        else:
            try:
                nums.append(float(item))
            except TypeError, ValueError:
                continue
    if not nums:
        return fallback
    if len(nums) == 1:
        g = _clamp01(nums[0])
        if cs_name == "Separation":
            # Spot ink tint: 1.0 is full ink (black default for monotone overlays), 0.0 is paper white.
            v = 1.0 - g
            return (v, v, v)
        return (g, g, g)
    if len(nums) == 3:
        return (_clamp01(nums[0]), _clamp01(nums[1]), _clamp01(nums[2]))
    if len(nums) >= 4:
        return _cmyk_to_rgb(nums[0], nums[1], nums[2], nums[3])
    return fallback


def _deref(obj: Any) -> Any:
    if isinstance(obj, IndirectObject):
        return obj.get_object()
    return obj


def _point_to_chord_dist(px: float, py: float, x0: float, y0: float, x3: float, y3: float) -> float:
    dx = x3 - x0
    dy = y3 - y0
    denom = math.hypot(dx, dy)
    if denom <= 1e-9:
        return math.hypot(px - x0, py - y0)
    return abs(dy * px - dx * py + x3 * y0 - y3 * x0) / denom


def _flatten_cubic_bezier(
    p0: tuple[float, float],
    p1: tuple[float, float],
    p2: tuple[float, float],
    p3: tuple[float, float],
    tol: float,
    out_pts: list[tuple[float, float]],
    depth: int = 0,
) -> None:
    """Adaptively flatten a cubic Bézier curve (in upright pt) with chord sagitta <= `tol`."""
    max_ctrl_dist = tol / 0.75
    d1 = _point_to_chord_dist(p1[0], p1[1], p0[0], p0[1], p3[0], p3[1])
    d2 = _point_to_chord_dist(p2[0], p2[1], p0[0], p0[1], p3[0], p3[1])
    if depth >= _MAX_BEZIER_DEPTH or (d1 <= max_ctrl_dist and d2 <= max_ctrl_dist):
        out_pts.append(p3)
        return
    p01 = (0.5 * (p0[0] + p1[0]), 0.5 * (p0[1] + p1[1]))
    p12 = (0.5 * (p1[0] + p2[0]), 0.5 * (p1[1] + p2[1]))
    p23 = (0.5 * (p2[0] + p3[0]), 0.5 * (p2[1] + p3[1]))
    p012 = (0.5 * (p01[0] + p12[0]), 0.5 * (p01[1] + p12[1]))
    p123 = (0.5 * (p12[0] + p23[0]), 0.5 * (p12[1] + p23[1]))
    p0123 = (0.5 * (p012[0] + p123[0]), 0.5 * (p012[1] + p123[1]))
    _flatten_cubic_bezier(p0, p01, p012, p0123, tol, out_pts, depth + 1)
    _flatten_cubic_bezier(p0123, p123, p23, p3, tol, out_pts, depth + 1)


def _signed_area(coords: list[tuple[float, float]]) -> float:
    area2 = 0.0
    n = len(coords)
    for i in range(n - 1):
        x0, y0 = coords[i]
        x1, y1 = coords[i + 1]
        area2 += x0 * y1 - x1 * y0
    return 0.5 * area2


def _balanced_sym_diff(geoms: list[BaseGeometry]) -> BaseGeometry:
    """Balanced binary-tree symmetric difference for fast exact even-odd `f*` hole carving."""
    cur = [g for g in geoms if g is not None and not g.is_empty]
    if not cur:
        return shapely.GeometryCollection()
    while len(cur) > 1:
        nxt: list[BaseGeometry] = []
        i = 0
        n = len(cur)
        while i + 1 < n:
            nxt.append(shapely.symmetric_difference(cur[i], cur[i + 1]))
            i += 2
        if i < n:
            nxt.append(cur[i])
        cur = nxt
    return cur[0]


def _flatten_valid_polygons(geom: BaseGeometry | None) -> list[Polygon]:
    """Recursively flatten make_valid output (Polygon/MultiPolygon/GeometryCollection) into area-filtered Polygons."""
    out: list[Polygon] = []
    stack: list[BaseGeometry] = [geom] if geom is not None else []
    while stack:
        cur = stack.pop()
        if cur is None or cur.is_empty:
            continue
        if isinstance(cur, Polygon):
            if cur.area >= _MIN_SUBPATH_AREA_PT2:
                out.append(cur)
        elif hasattr(cur, "geoms"):
            stack.extend(cur.geoms)
    return out


def _subpath_to_polygons(pts: list[tuple[float, float]]) -> tuple[list[Polygon], float]:
    """Convert an implicitly-closed subpath vertex list into valid Polygons and its raw signed area."""
    if len(pts) < 3:
        return [], 0.0
    ring = list(pts)
    if ring[0] != ring[-1]:
        ring.append(ring[0])
    if len(ring) < 4:
        return [], 0.0
    sa = _signed_area(ring)
    if abs(sa) < _MIN_SUBPATH_AREA_PT2:
        return [], 0.0
    poly = Polygon(ring)
    if not poly.is_valid:
        poly = shapely.make_valid(poly)
    polys = _flatten_valid_polygons(poly)
    if not polys:
        return [], 0.0
    return polys, sa


def _build_filled_geometry(
    subpaths: list[tuple[list[tuple[float, float]], bool]],
    fill_rule: Literal["evenodd", "nonzero"],
) -> BaseGeometry | None:
    """Build a filled Shapely geometry from raw subpaths using implicit closure (no `h` required)."""
    polys_with_sign: list[tuple[Polygon, float]] = []
    for pts, _closed in subpaths:
        polys, sa = _subpath_to_polygons(pts)
        for poly in polys:
            polys_with_sign.append((poly, sa))

    if not polys_with_sign:
        return None
    if len(polys_with_sign) == 1:
        return polys_with_sign[0][0]

    if fill_rule == "evenodd":
        result = _balanced_sym_diff([p for p, _ in polys_with_sign])
        return result if not result.is_empty and result.area >= _MIN_SUBPATH_AREA_PT2 else None

    # Nonzero winding rule using STRtree containment-depth evaluation.
    items = sorted(polys_with_sign, key=lambda pair: pair[0].area, reverse=True)
    polys = [p for p, _ in items]
    areas = [p.area for p in polys]
    signs = [1 if sa > 0.0 else -1 for _, sa in items]
    tree = STRtree(polys)

    # Track operations per nesting depth so inner islands are added after their enclosing holes are cut.
    adds_by_depth: dict[int, list[Polygon]] = {}
    cuts_by_depth: dict[int, list[Polygon]] = {}

    for i, poly in enumerate(polys):
        probe = poly.representative_point()
        candidates = tree.query(probe, predicate="within")
        parent_winding = 0
        depth = 0
        for j_raw in candidates:
            j = int(j_raw)
            if j == i:
                continue
            if areas[j] <= areas[i] and j > i:
                continue
            # Strictly containing polygon (or identical earlier duplicate with larger/equal area).
            if areas[j] > areas[i] or (areas[j] == areas[i] and j < i):
                parent_winding += signs[j]
                depth += 1
        net_winding = parent_winding + signs[i]
        if parent_winding == 0 and net_winding != 0:
            adds_by_depth.setdefault(depth, []).append(poly)
        elif parent_winding != 0 and net_winding == 0:
            cuts_by_depth.setdefault(depth, []).append(poly)

    all_depths = sorted(set(adds_by_depth) | set(cuts_by_depth))
    result: BaseGeometry | None = None
    for d in all_depths:
        adds = adds_by_depth.get(d)
        if adds:
            add_u = shapely.union_all(adds) if len(adds) > 1 else adds[0]
            result = add_u if result is None else shapely.union(result, add_u)
        cuts = cuts_by_depth.get(d)
        if cuts and result is not None and not result.is_empty:
            cut_u = shapely.union_all(cuts) if len(cuts) > 1 else cuts[0]
            result = shapely.difference(result, cut_u)

    if result is None or result.is_empty or result.area < _MIN_SUBPATH_AREA_PT2:
        return None
    return result


def _build_stroked_geometry(
    subpaths: list[tuple[list[tuple[float, float]], bool]],
    force_close: bool,
) -> BaseGeometry | None:
    lines: list[LineString] = []
    for pts, closed in subpaths:
        if len(pts) < 2:
            continue
        coords = list(pts)
        if (closed or force_close) and len(coords) >= 3 and coords[0] != coords[-1]:
            coords.append(coords[0])
        ls = LineString(coords)
        if ls.length > 1e-4:
            lines.append(ls)
    if not lines:
        return None
    return lines[0] if len(lines) == 1 else MultiLineString(lines)


def _rotation_matrix_and_size(mediabox: tuple[float, float, float, float], rotation_deg: int) -> tuple[Affine2D, float, float]:
    """Compute the initial CTM mapping raw PDF user space into upright `(0, 0, W, H)` pt."""
    x0, y0, x1, y1 = mediabox
    w = x1 - x0
    h = y1 - y0
    rot = rotation_deg % 360
    if rot == 90:
        return (0.0, -1.0, 1.0, 0.0, -y0, x1), h, w
    if rot == 180:
        return (-1.0, 0.0, 0.0, -1.0, x1, y1), w, h
    if rot == 270:
        return (0.0, 1.0, -1.0, 0.0, y1, -x0), h, w
    return (1.0, 0.0, 0.0, 1.0, -x0, -y0), w, h


def _walk_stream(
    content_obj: Any,
    resources: DictionaryObject | None,
    pdf_reader: PdfReader,
    initial_state: _GraphicsState,
    bezier_tol: float,
    fills_out: list[FilledPath],
    strokes_out: list[StrokedPath],
    visited_forms: set[int],
    xobj_depth: int,
) -> None:
    if content_obj is None:
        return
    try:
        cs = ContentStream(content_obj, pdf_reader)
    except Exception:
        return

    stack: list[_GraphicsState] = []
    state = initial_state.copy()
    subpaths: list[tuple[list[tuple[float, float]], bool]] = []
    cur_pts: list[tuple[float, float]] = []
    cur_closed = False
    cur_has_curve = False

    def _finish_subpath() -> None:
        nonlocal cur_pts, cur_closed
        if cur_pts:
            subpaths.append((cur_pts, cur_closed))
            cur_pts = []
            cur_closed = False

    def _reset_path() -> None:
        nonlocal cur_pts, cur_closed, cur_has_curve
        subpaths.clear()
        cur_pts = []
        cur_closed = False
        cur_has_curve = False

    xobjects: dict[str, Any] = {}
    if resources and "/XObject" in resources:
        xo_obj = _deref(resources["/XObject"])
        if isinstance(xo_obj, dict):
            xobjects = xo_obj

    for operands, op_raw in cs.operations:
        op = op_raw if isinstance(op_raw, bytes) else str(op_raw).encode("latin1", errors="ignore")

        if op == b"q":
            stack.append(state.copy())
        elif op == b"Q":
            if stack:
                state = stack.pop()
        elif op == b"cm":
            if len(operands) == 6:
                m_local = (
                    float(operands[0]),
                    float(operands[1]),
                    float(operands[2]),
                    float(operands[3]),
                    float(operands[4]),
                    float(operands[5]),
                )
                state.ctm = _concat_matrix(m_local, state.ctm)
        elif op == b"w":
            if operands:
                state.line_width = max(float(operands[0]), 0.0)
        elif op == b"d":
            if len(operands) >= 1 and isinstance(operands[0], list):
                state.is_dashed = len(operands[0]) > 0
        elif op == b"rg":
            if len(operands) == 3:
                state.fill_cs = "DeviceRGB"
                state.fill_rgb = (_clamp01(float(operands[0])), _clamp01(float(operands[1])), _clamp01(float(operands[2])))
        elif op == b"RG":
            if len(operands) == 3:
                state.stroke_cs = "DeviceRGB"
                state.stroke_rgb = (_clamp01(float(operands[0])), _clamp01(float(operands[1])), _clamp01(float(operands[2])))
        elif op == b"g":
            if operands:
                g = _clamp01(float(operands[0]))
                state.fill_cs = "DeviceGray"
                state.fill_rgb = (g, g, g)
        elif op == b"G":
            if operands:
                g = _clamp01(float(operands[0]))
                state.stroke_cs = "DeviceGray"
                state.stroke_rgb = (g, g, g)
        elif op == b"k":
            if len(operands) == 4:
                state.fill_cs = "DeviceCMYK"
                state.fill_rgb = _cmyk_to_rgb(float(operands[0]), float(operands[1]), float(operands[2]), float(operands[3]))
        elif op == b"K":
            if len(operands) == 4:
                state.stroke_cs = "DeviceCMYK"
                state.stroke_rgb = _cmyk_to_rgb(float(operands[0]), float(operands[1]), float(operands[2]), float(operands[3]))
        elif op == b"cs":
            if operands:
                state.fill_cs = _resolve_colorspace_name(operands[0], resources)
        elif op == b"CS":
            if operands:
                state.stroke_cs = _resolve_colorspace_name(operands[0], resources)
        elif op in (b"sc", b"scn"):
            state.fill_rgb = _parse_sc_color(operands, state.fill_cs, state.fill_rgb)
        elif op in (b"SC", b"SCN"):
            state.stroke_rgb = _parse_sc_color(operands, state.stroke_cs, state.stroke_rgb)
        elif op == b"m":
            if len(operands) == 2:
                _finish_subpath()
                pt = _apply_matrix(state.ctm, float(operands[0]), float(operands[1]))
                cur_pts = [pt]
                cur_closed = False
        elif op == b"l":
            if len(operands) == 2 and cur_pts:
                pt = _apply_matrix(state.ctm, float(operands[0]), float(operands[1]))
                if pt != cur_pts[-1]:
                    cur_pts.append(pt)
        elif op == b"c":
            if len(operands) == 6 and cur_pts:
                p0 = cur_pts[-1]
                p1 = _apply_matrix(state.ctm, float(operands[0]), float(operands[1]))
                p2 = _apply_matrix(state.ctm, float(operands[2]), float(operands[3]))
                p3 = _apply_matrix(state.ctm, float(operands[4]), float(operands[5]))
                _flatten_cubic_bezier(p0, p1, p2, p3, bezier_tol, cur_pts)
                cur_has_curve = True
        elif op == b"v":
            if len(operands) == 4 and cur_pts:
                p0 = cur_pts[-1]
                p2 = _apply_matrix(state.ctm, float(operands[0]), float(operands[1]))
                p3 = _apply_matrix(state.ctm, float(operands[2]), float(operands[3]))
                _flatten_cubic_bezier(p0, p0, p2, p3, bezier_tol, cur_pts)
                cur_has_curve = True
        elif op == b"y":
            if len(operands) == 4 and cur_pts:
                p0 = cur_pts[-1]
                p1 = _apply_matrix(state.ctm, float(operands[0]), float(operands[1]))
                p3 = _apply_matrix(state.ctm, float(operands[2]), float(operands[3]))
                _flatten_cubic_bezier(p0, p1, p3, p3, bezier_tol, cur_pts)
                cur_has_curve = True
        elif op == b"h":
            if cur_pts:
                cur_closed = True
                _finish_subpath()
        elif op == b"re":
            if len(operands) == 4:
                _finish_subpath()
                rx, ry, rw, rh = float(operands[0]), float(operands[1]), float(operands[2]), float(operands[3])
                p0 = _apply_matrix(state.ctm, rx, ry)
                p1 = _apply_matrix(state.ctm, rx + rw, ry)
                p2 = _apply_matrix(state.ctm, rx + rw, ry + rh)
                p3 = _apply_matrix(state.ctm, rx, ry + rh)
                subpaths.append(([p0, p1, p2, p3], True))
        elif op in (b"W", b"W*"):
            # Clipping operators modify the active clip path without painting (ISO 32000-1 §8.5.4).
            pass
        elif op == b"n":
            _reset_path()
        elif op in (b"S", b"s", b"f", b"F", b"f*", b"B", b"B*", b"b", b"b*"):
            _finish_subpath()
            if subpaths:
                do_fill = op in (b"f", b"F", b"f*", b"B", b"B*", b"b", b"b*")
                do_stroke = op in (b"S", b"s", b"B", b"B*", b"b", b"b*")
                force_close = op in (b"s", b"b", b"b*")
                fill_rule: Literal["evenodd", "nonzero"] = "evenodd" if op in (b"f*", b"B*", b"b*") else "nonzero"
                if do_fill:
                    fgeom = _build_filled_geometry(subpaths, fill_rule=fill_rule)
                    if fgeom is not None:
                        fills_out.append(
                            FilledPath(
                                geom=fgeom,
                                color=state.fill_rgb,
                                fill_rule=fill_rule,
                                has_curve=cur_has_curve,
                            )
                        )
                if do_stroke:
                    sgeom = _build_stroked_geometry(subpaths, force_close=force_close)
                    if sgeom is not None:
                        strokes_out.append(
                            StrokedPath(
                                geom=sgeom,
                                color=state.stroke_rgb,
                                line_width_pt=state.line_width * _matrix_scale(state.ctm),
                                has_curve=cur_has_curve,
                                is_dashed=state.is_dashed,
                            )
                        )
            _reset_path()
        elif op == b"Do":
            if operands and xobj_depth < _MAX_XOBJECT_DEPTH:
                name = operands[0]
                raw_ref = xobjects.get(name) if name in xobjects else xobjects.get(NameObject(str(name)))
                if raw_ref is None:
                    continue
                ref_key = raw_ref.idnum if isinstance(raw_ref, IndirectObject) else id(raw_ref)
                if ref_key in visited_forms:
                    continue
                form_obj = _deref(raw_ref)
                if not isinstance(form_obj, dict) or str(form_obj.get("/Subtype")) != "/Form":
                    continue
                form_state = state.copy()
                if "/Matrix" in form_obj:
                    mx = _deref(form_obj["/Matrix"])
                    if isinstance(mx, list) and len(mx) == 6:
                        m_form: Affine2D = (float(mx[0]), float(mx[1]), float(mx[2]), float(mx[3]), float(mx[4]), float(mx[5]))
                        form_state.ctm = _concat_matrix(m_form, form_state.ctm)
                form_res = _deref(form_obj.get("/Resources"))
                eff_res = form_res if isinstance(form_res, DictionaryObject) else resources
                visited_forms.add(ref_key)
                try:
                    _walk_stream(
                        form_obj,
                        eff_res,
                        pdf_reader,
                        form_state,
                        bezier_tol,
                        fills_out,
                        strokes_out,
                        visited_forms,
                        xobj_depth + 1,
                    )
                finally:
                    visited_forms.discard(ref_key)


def _extract_text_spans(page: PageObject, rot_ctm: Affine2D) -> list[TextSpan]:
    spans: list[TextSpan] = []

    def visitor(text: str, cm: list[float], tm: list[float], _font_dict: Any, font_size: float) -> None:
        if not text:
            return
        cleaned = text.replace("\x00", "").strip()
        if not cleaned:
            return
        cm_m: Affine2D = (float(cm[0]), float(cm[1]), float(cm[2]), float(cm[3]), float(cm[4]), float(cm[5]))
        tm_m: Affine2D = (float(tm[0]), float(tm[1]), float(tm[2]), float(tm[3]), float(tm[4]), float(tm[5]))
        combined = _concat_matrix(tm_m, _concat_matrix(cm_m, rot_ctm))
        x, y = combined[4], combined[5]
        if not (math.isfinite(x) and math.isfinite(y)):
            return
        angle_deg = math.degrees(math.atan2(combined[1], combined[0]))
        eff_size = abs(float(font_size or 0.0)) * max(_matrix_scale(combined), 1e-6)
        if not math.isfinite(eff_size):
            eff_size = abs(float(font_size or 0.0))
        spans.append(TextSpan(x=x, y=y, text=cleaned, angle_deg=angle_deg, font_size=eff_size))

    try:
        page.extract_text(visitor_text=visitor)
    except Exception:
        return spans
    return spans


def extract_page_vectors(
    pdf_source: str | Path | bytes,
    page_index: int = 0,
    bezier_tol: float = 0.12,
    extract_text: bool = True,
) -> PdfPageVectors:
    """Parse a PDF page into upright vector fills, stroked paths, and positioned text spans."""
    if isinstance(pdf_source, (bytes, bytearray)):
        reader = PdfReader(io.BytesIO(pdf_source))
    else:
        reader = PdfReader(str(pdf_source))
    page = reader.pages[page_index]
    mb = page.mediabox
    mediabox = (float(mb.left), float(mb.bottom), float(mb.right), float(mb.top))
    rotation_deg = int(page.rotation or 0) % 360
    rot_ctm, width_pt, height_pt = _rotation_matrix_and_size(mediabox, rotation_deg)

    fills: list[FilledPath] = []
    strokes: list[StrokedPath] = []
    contents = page.get_contents()
    resources = _deref(page.get("/Resources"))
    eff_res = resources if isinstance(resources, DictionaryObject) else None
    init_state = _GraphicsState(ctm=rot_ctm)
    _walk_stream(
        contents,
        eff_res,
        reader,
        init_state,
        bezier_tol=bezier_tol,
        fills_out=fills,
        strokes_out=strokes,
        visited_forms=set(),
        xobj_depth=0,
    )

    text_spans = _extract_text_spans(page, rot_ctm) if extract_text else []
    return PdfPageVectors(
        width_pt=width_pt,
        height_pt=height_pt,
        rotation_deg=rotation_deg,
        mediabox=mediabox,
        fills=fills,
        strokes=strokes,
        text_spans=text_spans,
    )
