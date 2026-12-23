"""Extract FAA d-TPP Airport Diagram Hot Spot polygons and Chart Supplement descriptions.

Pipeline:
1. Parse Chart Supplement `all_hotspot.pdf` into `(airport_id, hot_id) -> description` via
   column-aware `(x, y, text)` spans (handling wrapped 2-line airport headers, page headers/footers,
   and multi-page description continuations), with an overlap cross-check helper against FAA
   `AM_Hotspot.CS_TEXT`.
2. Extract `RGB(0.584, 0.318, 0.004)` (`±0.025`) amber vector primitives outside `inset_boxes_pt`:
   filled/stroked `HS N` callout boxes, outlined glyph polygons, straight/kinked leader lines, and
   curved hazard arcs/rings.
3. Merge co-elliptical gapped arc pairs/triples (e.g., `KOAK` `HS 1`–`HS 3` interrupted by taxiway
   labels) via numerically stable Halíř–Flusser / Fitzgibbon direct least-squares ellipse fitting
   into smooth 48-vertex closed polygons; polygonize single closed rings directly.
4. Associate `callout_box <-> leader_line <-> ring` (`<= 2.5 pt` endpoint tolerance), grouping
   multi-ring callouts (e.g., `KLAX` `HS 1`) into a single `MultiPolygon`. Decode `HS N` from
   selectable text first, falling back to deterministic `16×24` Pillow raster-mask IoU templates
   (`'0'`–`'9'`) for outlined-text plates (`KPVD`, `KPDK`, etc.), with single-hotspot certainty
   shortcut (`KTRK`) and graceful unlabeled caution rings (`hot_id` omitted) when ambiguous.
5. Project verified rings to WGS84 via `affine_pdf_to_aeqd` + `0.35 m` AEQD simplification +
   `project_from_aeqd`, writing `data/dtpp_hotspots_raw.geojson` for canonical airports absent
   from FAA `AM_Hotspot`.
"""

from __future__ import annotations

import argparse
import concurrent.futures
import hashlib
import json
import logging
import math
import os
import re
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import numpy as np
import shapely
from PIL import Image, ImageDraw, ImageFont
from pypdf import PdfReader
from shapely.affinity import rotate
from shapely.geometry import LineString, MultiPolygon, Point, Polygon, box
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
    DTPP_HOTSPOT_PDF_NAME,
    DTPP_MANIFEST_NAME,
    DTPP_PDFS_DIRNAME,
)
from src.dtpp.georef import (
    AffineRow,
    BBox,
    apply_affine_geom,
    build_inset_mask,
    is_hotspot_amber_rgb,
)
from src.dtpp.pdf_stream import PdfPageVectors, TextSpan, extract_page_vectors
from src.runways.merge import load_airport_and_nasr_context, resolve_canonical_airport_id

DTPP_HOTSPOTS_OUTPUT_PATH = "data/dtpp_hotspots_raw.geojson"

_HS_EXACT_RE = re.compile(r"^HS[\s\-]*(\d+[A-Z]?)$", re.IGNORECASE)
_HS_SPLIT_RE = re.compile(r"\b(HS[\s\-]*\d+[A-Z]?)\b", re.IGNORECASE)
_IDENT_PAREN_RE = re.compile(r"\(([A-Z0-9]{3,4})\)")
_PAGE_HEADER_RE = re.compile(
    r"^(?:\d+\s+AIRPORT\s+DIAGRAMS|AIRPORT\s+DIAGRAMS\s+\d+|\d{1,4}|"
    r"CITY/AIRPORT\s+HOT\s+SPOT\s+DESCRIPTION|HOT\s+SPOTS|Airport\s+Hot\s+Spots|"
    r"[A-Z]{2},\s+\d{1,2}\s+[A-Z]{3}\s+\d{4}\s+to\s+.*)$",
    re.IGNORECASE,
)
_FALSE_IDENTS = frozenset({"CITY", "HOT", "RWY", "TWY", "ILS", "RNAV", "VFR", "IFR", "ATC", "FAA"})

_MIN_GLYPH_AREA_PT2 = 0.5
_MAX_GLYPH_AREA_PT2 = 16.0
_MIN_RING_AREA_PT2 = 4.0
_RING_CLOSE_TOL_PT = 1.5
_LEADER_SNAP_TOL_PT = 2.8
_SIMPLIFY_TOL_M = 0.35
_ELLIPSE_VERTS = 48

_GLYPH_W = 16
_GLYPH_H = 24
_GLYPH_PAD = 1

# Candidate sans-serif fonts for deterministic raster-mask digit templates (checked in order).
_TEMPLATE_FONT_CANDIDATES = (
    "/usr/share/fonts/opentype/urw-base35/NimbusSans-Bold.otf",
    "/usr/share/fonts/opentype/urw-base35/NimbusSans-Regular.otf",
    "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
    "/usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf",
)

# Pure-Python 16x24 fallback templates (used only if no TrueType/OpenType font exists in the environment).
_FALLBACK_BITMASK_ROWS: dict[str, tuple[str, ...]] = {
    "0": (
        "................",
        "....########....",
        "..############..",
        "..####....####..",
        ".####......####.",
        ".###........###.",
        ".###........###.",
        ".###........###.",
        ".###........###.",
        ".###........###.",
        ".###........###.",
        ".###........###.",
        ".###........###.",
        ".###........###.",
        ".###........###.",
        ".###........###.",
        ".###........###.",
        ".###........###.",
        ".###........###.",
        ".####......####.",
        "..####....####..",
        "..############..",
        "....########....",
        "................",
    ),
    "1": (
        "................",
        "......#####.....",
        "....#######.....",
        "..#########.....",
        "..##..#####.....",
        "......#####.....",
        "......#####.....",
        "......#####.....",
        "......#####.....",
        "......#####.....",
        "......#####.....",
        "......#####.....",
        "......#####.....",
        "......#####.....",
        "......#####.....",
        "......#####.....",
        "......#####.....",
        "......#####.....",
        "......#####.....",
        "......#####.....",
        "......#####.....",
        "......#####.....",
        "......#####.....",
        "................",
    ),
    "2": (
        "................",
        "...#########....",
        "..###########...",
        ".####.....####..",
        ".###.......###..",
        ".###.......###..",
        "...........###..",
        "...........###..",
        "..........####..",
        ".........####...",
        "........####....",
        ".......####.....",
        "......####......",
        ".....####.......",
        "....####........",
        "...####.........",
        "..####..........",
        "..###...........",
        ".###............",
        ".###............",
        ".##############.",
        ".##############.",
        ".##############.",
        "................",
    ),
    "3": (
        "................",
        "...#########....",
        "..###########...",
        ".####.....####..",
        ".###.......###..",
        "...........###..",
        "...........###..",
        "..........####..",
        "........#####...",
        "......######....",
        "......######....",
        "........#####...",
        "..........####..",
        "...........###..",
        "...........###..",
        "...........###..",
        "...........###..",
        ".###.......###..",
        ".###.......###..",
        ".####.....####..",
        "..###########...",
        "...#########....",
        "................",
        "................",
    ),
    "4": (
        "................",
        "..........###...",
        ".........####...",
        "........#####...",
        ".......######...",
        "......###.###...",
        ".....###..###...",
        "....###...###...",
        "...###....###...",
        "...###....###...",
        "..###.....###...",
        "..###.....###...",
        ".###......###...",
        ".###......###...",
        ".###......###...",
        ".###......###...",
        ".##############.",
        ".##############.",
        ".##############.",
        "..........###...",
        "..........###...",
        "..........###...",
        "..........###...",
        "................",
    ),
    "5": (
        "................",
        "..############..",
        "..############..",
        "..####..........",
        "..###...........",
        "..###...........",
        "..###...........",
        "..###.######....",
        "..###########...",
        "..####...#####..",
        "..##.......###..",
        "...........###..",
        "...........###..",
        "...........###..",
        "...........###..",
        "...........###..",
        ".###.......###..",
        ".###.......###..",
        ".####.....####..",
        "..###########...",
        "...#########....",
        "................",
        "................",
        "................",
    ),
    "6": (
        "................",
        "....########....",
        "...##########...",
        "..####....###...",
        "..###...........",
        ".###............",
        ".###............",
        ".###.######.....",
        ".############...",
        ".####....#####..",
        ".###.......###..",
        ".###.......###..",
        ".###.......###..",
        ".###.......###..",
        ".###.......###..",
        ".###.......###..",
        ".###.......###..",
        ".####.....####..",
        "..####...####...",
        "..###########...",
        "...#########....",
        "................",
        "................",
        "................",
    ),
    "7": (
        "................",
        ".##############.",
        ".##############.",
        ".##############.",
        "...........###..",
        "..........####..",
        "..........###...",
        ".........####...",
        ".........###....",
        "........####....",
        "........###.....",
        ".......####.....",
        ".......###......",
        "......####......",
        "......###.......",
        ".....####.......",
        ".....###........",
        "....####........",
        "....###.........",
        "....###.........",
        "...####.........",
        "...###..........",
        "...###..........",
        "................",
    ),
    "8": (
        "................",
        "...#########....",
        "..###########...",
        ".####.....####..",
        ".###.......###..",
        ".###.......###..",
        ".###.......###..",
        ".####.....####..",
        "..###########...",
        "...#########....",
        "..###########...",
        ".####.....####..",
        ".###.......###..",
        ".###.......###..",
        ".###.......###..",
        ".###.......###..",
        ".###.......###..",
        ".####.....####..",
        "..###########...",
        "...#########....",
        "................",
        "................",
        "................",
        "................",
    ),
    "9": (
        "................",
        "...#########....",
        "..###########...",
        ".####.....####..",
        ".###.......###..",
        ".###.......###..",
        ".###.......###..",
        ".###.......###..",
        ".###.......###..",
        ".####.....####..",
        "..############..",
        "...#######.###..",
        "...........###..",
        "...........###..",
        "...........###..",
        "..........####..",
        "..........###...",
        "...###...####...",
        "..####...###....",
        "...#########....",
        "....#######.....",
        "................",
        "................",
        "................",
    ),
}

_DIGIT_TEMPLATES_CACHE: list[dict[str, np.ndarray]] | None = None


@dataclass(slots=True)
class CalloutBox:
    bbox: BBox
    poly: Polygon
    orientation: str  # "h" (width >= height) or "v" (height > width)
    is_stroked: bool = False


@dataclass(slots=True)
class HotspotPrimitives:
    callout_boxes: list[CalloutBox] = field(default_factory=list)
    glyph_polys: list[Polygon] = field(default_factory=list)
    closed_rings: list[Polygon] = field(default_factory=list)
    open_arcs: list[LineString] = field(default_factory=list)
    leaders: list[LineString] = field(default_factory=list)


@dataclass(slots=True)
class AssociatedHotspot:
    hot_id: str | None
    geom: BaseGeometry
    ring_count: int
    label_source: str  # "text" | "glyph" | "single_shortcut" | "unlabeled"


def normalize_hot_id(raw: str) -> str | None:
    """Normalize `HS 1`, `HS01`, `HS 1a`, etc. into canonical `'HS 1'` / `'HS 1A'`."""
    m = _HS_EXACT_RE.match(raw.strip())
    if not m:
        return None
    suffix = m.group(1).upper()
    num_m = re.match(r"^(\d+)([A-Z]?)$", suffix)
    if not num_m:
        return f"HS {suffix}"
    num = int(num_m.group(1))
    letter = num_m.group(2)
    return f"HS {num}{letter}"


def _resolve_ident(raw_ident: str, alias_to_canonical: dict[str, str] | None) -> str:
    ident = raw_ident.strip().upper()
    if alias_to_canonical:
        if ident in alias_to_canonical:
            return alias_to_canonical[ident]
        # FAA Chart Supplement prints 3-letter FAA IDs (`OAK`, `TRK`, `ABQ`); try ICAO `K` prefix fallback if present.
        if len(ident) == 3 and f"K{ident}" in alias_to_canonical:
            return alias_to_canonical[f"K{ident}"]
    return resolve_canonical_airport_id(None, ident, None, alias_to_canonical)


def _extract_last_airport_ident(text: str) -> str | None:
    matches = [m for m in _IDENT_PAREN_RE.findall(text.upper()) if m not in _FALSE_IDENTS]
    return matches[-1] if matches else None


def _clean_desc(text: str) -> str:
    return re.sub(r"\s+", " ", text).strip()


def _is_page_header_or_footer(text: str, x: float, y: float, page_h: float) -> bool:
    t = text.strip()
    if not t:
        return True
    if _PAGE_HEADER_RE.match(t):
        return True
    # Standard 405x612 Chart Supplement sheet margins (footer sits around y=23.6, last rows around y=31.8).
    if page_h >= 500.0 and (y > page_h - 40.0 or y < 28.0):
        return True
    return False


def parse_all_hotspot_pdf(
    pdf_path: str | Path,
    alias_to_canonical: dict[str, str] | None = None,
) -> dict[tuple[str, str], str]:
    """Parse Chart Supplement `all_hotspot.pdf` into `{(canonical_airport_id, hot_id): description}`.

    Handles:
    - Stripping Chart Supplement page headers (`AIRPORT DIAGRAMS 445`, bare page numbers) and footers.
    - Combined spans (`"ELMENDORF AFB (EDF) HS 1 ..."`) AND separate columns (`<210`, `210..262`, `>=262`).
    - Wrapped 2-line airport names where `HS 1` aligns with line 1 and `(IDENT)` sits on line 2.
    - Multi-line and cross-page wrapped description continuations.
    """
    reader = PdfReader(str(pdf_path))
    entries: dict[tuple[str, str], list[str]] = {}
    current_airport_id: str | None = None
    current_hot_id: str | None = None
    # Pending HS entries begun on line 1 of a wrapped airport header before `(IDENT)` appears on line 2.
    pending_entries: list[tuple[str, list[str]]] = []

    def _commit_pending(airport_id: str) -> None:
        nonlocal current_airport_id, current_hot_id
        current_airport_id = airport_id
        for hid, parts in pending_entries:
            key = (airport_id, hid)
            if key in entries:
                entries[key].extend(parts)
            else:
                entries[key] = list(parts)
            current_hot_id = hid
        pending_entries.clear()

    def _start_hs(airport_id: str | None, hot_id: str, initial_text: str) -> None:
        nonlocal current_airport_id, current_hot_id
        chunks = [initial_text.strip()] if initial_text.strip() else []
        if airport_id is not None:
            current_airport_id = airport_id
            key = (airport_id, hot_id)
            entries[key] = chunks
            current_hot_id = hot_id
        else:
            pending_entries.append((hot_id, chunks))
            current_hot_id = hot_id

    def _append_desc(text: str) -> None:
        chunk = text.strip()
        if not chunk:
            return
        if pending_entries:
            pending_entries[-1][1].append(chunk)
        elif current_airport_id is not None and current_hot_id is not None:
            entries.setdefault((current_airport_id, current_hot_id), []).append(chunk)

    for page in reader.pages:
        page_h = float(page.mediabox.top - page.mediabox.bottom)
        raw_spans: list[tuple[float, float, str]] = []

        def visitor(text: str, cm: list[float], tm: list[float], _font_dict: Any, _font_size: float) -> None:
            cleaned = text.replace("\x00", "").strip()
            if not cleaned:
                return
            x = float(tm[4] * cm[0] + tm[5] * cm[2] + cm[4])
            y = float(tm[4] * cm[1] + tm[5] * cm[3] + cm[5])
            if math.isfinite(x) and math.isfinite(y):
                raw_spans.append((x, y, cleaned))

        try:
            page.extract_text(visitor_text=visitor)
        except Exception:
            continue

        # Locate the table header row (`CITY/AIRPORT HOT SPOT DESCRIPTION`) so intro prose is skipped.
        table_header_y: float | None = None
        for _x, y, text in raw_spans:
            if "CITY/AIRPORT" in text.upper() and "DESCRIPTION" in text.upper():
                table_header_y = y if table_header_y is None else min(table_header_y, y)

        body_spans: list[tuple[float, float, str]] = []
        for x, y, text in raw_spans:
            if table_header_y is not None and y >= table_header_y - 1.0:
                continue
            if _is_page_header_or_footer(text, x, y, page_h):
                continue
            body_spans.append((x, y, text))

        if not body_spans:
            continue

        # Group spans into horizontal visual rows (top-to-bottom descending Y).
        body_spans.sort(key=lambda s: (-s[1], s[0]))
        rows: list[list[tuple[float, float, str]]] = []
        for sp in body_spans:
            if rows and abs(rows[-1][0][1] - sp[1]) <= 2.5:
                rows[-1].append(sp)
            else:
                rows.append([sp])

        for row in rows:
            row.sort(key=lambda s: s[0])
            row_started_hs = False
            row_has_ident = False
            row_pending_wrap_name = False
            row_desc_parts: list[str] = []

            for x, _y, text in row:
                if x < 210.0:
                    hs_match = _HS_SPLIT_RE.search(text)
                    if hs_match:
                        prefix = text[: hs_match.start()].strip()
                        hs_tok = normalize_hot_id(hs_match.group(1))
                        suffix = text[hs_match.end() :].strip()
                        if prefix:
                            ident = _extract_last_airport_ident(prefix)
                            if ident:
                                cid = _resolve_ident(ident, alias_to_canonical)
                                pending_entries.clear()
                                current_airport_id = cid
                                row_has_ident = True
                            else:
                                # First line of a wrapped airport name sharing the row with `HS 1`.
                                pending_entries.clear()
                                current_airport_id = None
                                row_pending_wrap_name = True
                        elif row_pending_wrap_name and not row_has_ident:
                            # Earlier span on this row started a wrapped airport name without `(IDENT)`.
                            pending_entries.clear()
                            current_airport_id = None
                        if hs_tok:
                            _start_hs(current_airport_id, hs_tok, suffix)
                            row_started_hs = True
                    else:
                        ident = _extract_last_airport_ident(text)
                        if ident:
                            cid = _resolve_ident(ident, alias_to_canonical)
                            if pending_entries:
                                _commit_pending(cid)
                            else:
                                current_airport_id = cid
                                current_hot_id = None
                            row_has_ident = True
                        elif not row_started_hs:
                            # City name, state heading, or airport header line without HS/ident yet.
                            # Keep checking remaining spans on this same row in case `HS 1` is a separate span.
                            row_pending_wrap_name = True
                elif x < 262.0 and normalize_hot_id(text) is not None:
                    hs_tok = normalize_hot_id(text)
                    assert hs_tok is not None
                    if row_pending_wrap_name and not row_has_ident and not pending_entries:
                        current_airport_id = None
                    _start_hs(current_airport_id, hs_tok, "")
                    row_started_hs = True
                else:
                    row_desc_parts.append(text)

            if row_desc_parts:
                if row_started_hs or (
                    current_hot_id is not None and not (row_pending_wrap_name and not row_has_ident and not pending_entries)
                ):
                    _append_desc(" ".join(row_desc_parts))
            elif row_pending_wrap_name and not row_started_hs and not row_has_ident:
                # Standalone state heading (e.g. `COLORADO`) or city name (e.g. `OAKLAND`) terminates prior entry.
                if not pending_entries:
                    current_hot_id = None

    return {k: _clean_desc(" ".join(v)) for k, v in entries.items() if _clean_desc(" ".join(v))}


def _norm_compare_text(text: str) -> str:
    t = text.lower().replace("–", "-").replace("—", "-").replace("’", "'")
    t = re.sub(r"[^a-z0-9]+", " ", t)
    return re.sub(r"\s+", " ", t).strip()


def cross_check_against_am_hotspots(
    parsed: dict[tuple[str, str], str],
    am_hotspots_path: str | Path = "data/am_hotspots_raw.geojson",
    alias_to_canonical: dict[str, str] | None = None,
) -> dict[str, Any]:
    """Compare `all_hotspot.pdf` parsed descriptions against FAA `AM_Hotspot.CS_TEXT`."""
    p = Path(am_hotspots_path)
    if not p.exists():
        return {"am_entries": 0, "matched_keys": 0, "exact_matches": 0, "high_jaccard_matches": 0, "missing_keys": []}

    data = json.loads(p.read_text(encoding="utf-8"))
    am_entries: dict[tuple[str, str], str] = {}
    for ft in data.get("features", []):
        props = ft.get("properties") or {}
        cid = resolve_canonical_airport_id(props.get("ICAO_ID"), props.get("FAA_ID"), None, alias_to_canonical)
        raw_hot = props.get("HOT_ID")
        if not cid or raw_hot is None:
            continue
        hot_str = str(raw_hot).strip().upper()
        hid = normalize_hot_id(hot_str if hot_str.startswith("HS") else f"HS {hot_str}")
        if not hid:
            continue
        desc = _clean_desc(str(props.get("CS_TEXT") or ""))
        am_entries[(cid, hid)] = desc

    matched_keys = 0
    exact_matches = 0
    high_jaccard = 0
    missing_keys: list[str] = []
    diffs: list[dict[str, str]] = []
    for key, am_desc in sorted(am_entries.items()):
        if key not in parsed:
            missing_keys.append(f"{key[0]} {key[1]}")
            continue
        matched_keys += 1
        p_desc = parsed[key]
        na, np_ = _norm_compare_text(am_desc), _norm_compare_text(p_desc)
        if na == np_:
            exact_matches += 1
            high_jaccard += 1
        else:
            ta, tp = set(na.split()), set(np_.split())
            jacc = (len(ta & tp) / len(ta | tp)) if (ta | tp) else 1.0
            if jacc >= 0.85:
                high_jaccard += 1
            elif len(diffs) < 10:
                diffs.append({"key": f"{key[0]} {key[1]}", "am": am_desc[:120], "pdf": p_desc[:120], "jaccard": f"{jacc:.2f}"})

    am_airports = {k[0] for k in am_entries}
    parsed_airports = {k[0] for k in parsed}
    return {
        "parsed_airports": len(parsed_airports),
        "parsed_entries": len(parsed),
        "am_airports": len(am_airports),
        "overlap_airports": len(am_airports & parsed_airports),
        "am_entries": len(am_entries),
        "matched_keys": matched_keys,
        "exact_matches": exact_matches,
        "high_jaccard_matches": high_jaccard,
        "missing_keys": missing_keys[:20],
        "missing_count": len(missing_keys),
        "sample_diffs": diffs,
    }


_logger = logging.getLogger(__name__)


def _empty_hotspot_stats() -> dict[str, int]:
    return {"features": 0, "labeled_text": 0, "labeled_glyph": 0, "labeled_shortcut": 0, "unlabeled": 0}


def _iter_polys(geom: BaseGeometry) -> list[Polygon]:
    if geom is None or geom.is_empty:
        return []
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


def _iter_lines(geom: BaseGeometry) -> list[LineString]:
    if geom is None or geom.is_empty:
        return []
    if isinstance(geom, LineString):
        return [geom]
    return [g for g in shapely.get_parts(geom) if isinstance(g, LineString) and not g.is_empty]


def _is_filled_callout_box(poly: Polygon) -> bool:
    area = poly.area
    if not (55.0 <= area <= 220.0):
        return False
    x0, y0, x1, y1 = poly.bounds
    w, h = x1 - x0, y1 - y0
    if w <= 0.0 or h <= 0.0:
        return False
    hi, lo = max(w, h), min(w, h)
    if not (14.5 <= hi <= 26.0 and 7.5 <= lo <= 16.0):
        return False
    aspect = hi / lo
    return 1.25 <= aspect <= 2.35


def _is_stroked_callout_box(ls: LineString, lw: float) -> bool:
    if not (0.40 <= lw <= 2.2):
        return False
    coords = list(ls.coords)
    if len(coords) < 4:
        return False
    if math.hypot(coords[0][0] - coords[-1][0], coords[0][1] - coords[-1][1]) > 1.5:
        return False
    x0, y0, x1, y1 = ls.bounds
    w, h = x1 - x0, y1 - y0
    if w <= 0.0 or h <= 0.0:
        return False
    hi, lo = max(w, h), min(w, h)
    if not (13.0 <= hi <= 26.0 and 5.5 <= lo <= 16.0):
        return False
    aspect = hi / lo
    if not (1.25 <= aspect <= 2.75):
        return False
    perim = 2.0 * (w + h)
    return 0.78 * perim <= ls.length <= 1.22 * perim


def _is_closed_loop_coords(coords: list[tuple[float, float]], tol_pt: float = _RING_CLOSE_TOL_PT) -> bool:
    return len(coords) >= 4 and math.hypot(coords[0][0] - coords[-1][0], coords[0][1] - coords[-1][1]) <= tol_pt


def _coords_to_valid_ring_poly(coords: list[tuple[float, float]]) -> Polygon | None:
    ring = list(coords)
    if ring[0] != ring[-1]:
        ring.append(ring[0])
    if len(ring) < 4:
        return None
    poly = Polygon(ring)
    if not poly.is_valid:
        poly = shapely.make_valid(poly)
        parts = _iter_polys(poly)
        if not parts:
            return None
        poly = max(parts, key=lambda p: p.area)
    if poly.is_empty or poly.area < _MIN_RING_AREA_PT2:
        return None
    return poly


def extract_hotspot_primitives(
    pv: PdfPageVectors,
    inset_boxes_pt: list[BBox] | None = None,
    color_tol: float = 0.025,
    planview_bbox_pt: BBox | None = None,
) -> HotspotPrimitives:
    """Separate amber `RGB(0.584, 0.318, 0.004)` primitives inside `planview_bbox_pt` and outside `inset_boxes_pt`."""
    inset_mask = build_inset_mask(inset_boxes_pt or [], pad_pt=1.0)
    pv_box = box(*planview_bbox_pt) if planview_bbox_pt is not None else None
    prims = HotspotPrimitives()

    # 1. Amber fills -> callout boxes (`~20.4 x 12.0` / `12.0 x 20.4` pt) and glyph polygons.
    raw_glyphs: list[Polygon] = []
    for fp in pv.fills:
        if not is_hotspot_amber_rgb(fp.color, tol=color_tol):
            continue
        for poly in _iter_polys(fp.geom):
            if pv_box is not None and not pv_box.intersects(poly):
                continue
            if inset_mask is not None and inset_mask.contains(poly.centroid):
                continue
            if _is_filled_callout_box(poly):
                x0, y0, x1, y1 = poly.bounds
                orient = "h" if (x1 - x0) >= (y1 - y0) else "v"
                prims.callout_boxes.append(CalloutBox(bbox=(x0, y0, x1, y1), poly=box(x0, y0, x1, y1), orientation=orient))
            elif _MIN_GLYPH_AREA_PT2 <= poly.area <= _MAX_GLYPH_AREA_PT2:
                x0, y0, x1, y1 = poly.bounds
                if 0.8 <= max(x1 - x0, y1 - y0) <= 9.5:
                    raw_glyphs.append(poly)

    # 2. Amber strokes -> stroked callout boxes (e.g. `KSPS`), curved rings/arcs, and leader lines.
    for st in pv.strokes:
        if not is_hotspot_amber_rgb(st.color, tol=color_tol) or st.is_dashed:
            continue
        if not (0.35 <= st.line_width_pt <= 2.2):
            continue
        if pv_box is not None and not st.geom.intersects(pv_box):
            continue
        if inset_mask is not None and st.geom.intersects(inset_mask):
            continue
        for ls in _iter_lines(st.geom):
            if ls.length < 1.5:
                continue
            if not st.has_curve and _is_stroked_callout_box(ls, st.line_width_pt):
                x0, y0, x1, y1 = ls.bounds
                bpoly = box(x0, y0, x1, y1)
                if not any(bpoly.intersection(cb.poly).area > 0.5 * bpoly.area for cb in prims.callout_boxes):
                    orient = "h" if (x1 - x0) >= (y1 - y0) else "v"
                    prims.callout_boxes.append(CalloutBox(bbox=(x0, y0, x1, y1), poly=bpoly, orientation=orient, is_stroked=True))
                continue
            if st.line_width_pt > 1.6:
                continue
            coords = [(float(x), float(y)) for x, y in ls.coords]
            is_curve = st.has_curve or (_is_closed_loop_coords(coords) and len(coords) >= 12 and ls.length >= 16.0)
            if is_curve:
                if _is_closed_loop_coords(coords):
                    poly = _coords_to_valid_ring_poly(coords)
                    if poly is not None:
                        prims.closed_rings.append(poly)
                else:
                    prims.open_arcs.append(ls)
            else:
                prims.leaders.append(ls)

    # Retain only glyphs whose centroids lie inside a detected callout box.
    for gp in raw_glyphs:
        c = gp.centroid
        if any(cb.poly.buffer(0.5).contains(c) for cb in prims.callout_boxes):
            prims.glyph_polys.append(gp)

    return prims


def fit_ellipse_fitzgibbon(points: np.ndarray) -> tuple[float, float, float, float, float] | None:
    """Fit an ellipse using the numerically stable Halíř–Flusser (1998) form of Fitzgibbon's method.

    Returns `(cx, cy, rx, ry, theta_rad)` with `rx >= ry > 0`, or `None` if degenerate.
    """
    pts = np.asarray(points, dtype=np.float64)
    if pts.ndim != 2 or pts.shape[1] != 2 or len(pts) < 6:
        return None

    mx, my = float(np.mean(pts[:, 0])), float(np.mean(pts[:, 1]))
    dx = pts[:, 0] - mx
    dy = pts[:, 1] - my
    scale = float(max(np.std(dx), np.std(dy), 1e-6))
    x = dx / scale
    y = dy / scale

    d1 = np.column_stack((x * x, x * y, y * y))
    d2 = np.column_stack((x, y, np.ones_like(x)))
    s1 = d1.T @ d1
    s2 = d1.T @ d2
    s3 = d2.T @ d2
    try:
        t_mat = -np.linalg.pinv(s3) @ s2.T
    except np.linalg.LinAlgError:
        return None
    m_mat = s1 + s2 @ t_mat
    # Multiply by C1^-1 = [[0, 0, 0.5], [0, -1, 0], [0.5, 0, 0]]
    m_red = np.vstack((0.5 * m_mat[2, :], -m_mat[1, :], 0.5 * m_mat[0, :]))
    try:
        _eigvals, eigvecs = np.linalg.eig(m_red)
    except np.linalg.LinAlgError:
        return None

    cond = 4.0 * eigvecs[0, :].real * eigvecs[2, :].real - eigvecs[1, :].real ** 2
    valid = np.where((cond > 1e-12) & (np.abs(eigvecs[0, :].imag) < 1e-9))[0]
    if len(valid) == 0:
        return None
    # Pick the positive-constraint real eigenvector minimizing algebraic error.
    best_a: np.ndarray | None = None
    best_err = float("inf")
    for idx in valid:
        a1 = eigvecs[:, idx].real
        a2 = t_mat @ a1
        a = np.concatenate((a1, a2))
        d_all = np.hstack((d1, d2))
        err = float(np.sum((d_all @ a) ** 2))
        if err < best_err:
            best_err = err
            best_a = a
    if best_a is None:
        return None

    a_c, b_c, c_c, d_c, e_c, f_c = (float(v) for v in best_a)
    denom = b_c * b_c - 4.0 * a_c * c_c
    if denom >= -1e-12:
        return None

    # Normalized center.
    cx_n = (2.0 * c_c * d_c - b_c * e_c) / denom
    cy_n = (2.0 * a_c * e_c - b_c * d_c) / denom
    # Translate constant term to ellipse center.
    num = 2.0 * (a_c * cx_n * cx_n + b_c * cx_n * cy_n + c_c * cy_n * cy_n - f_c)
    if num <= 1e-12:
        num = -num
        a_c, b_c, c_c = -a_c, -b_c, -c_c
    # Ensure quadratic form is positive-definite.
    if (a_c + c_c) < 0.0:
        a_c, b_c, c_c, f_c = -a_c, -b_c, -c_c, -f_c
        num = 2.0 * (a_c * cx_n * cx_n + b_c * cx_n * cy_n + c_c * cy_n * cy_n - f_c)
    if num <= 1e-12:
        return None

    root = math.sqrt((a_c - c_c) ** 2 + b_c * b_c)
    lam1 = a_c + c_c - root
    lam2 = a_c + c_c + root
    if lam1 <= 1e-12 or lam2 <= 1e-12:
        return None
    # Semi-axes in normalized units (semi-major rx >= semi-minor ry).
    rx = math.sqrt(num / lam1) * scale
    ry = math.sqrt(num / lam2) * scale
    # Angle of semi-major axis (eigenvector of smaller eigenvalue lam1).
    theta = 0.5 * math.atan2(b_c, a_c - c_c) + 0.5 * math.pi
    if abs(b_c) <= 1e-12 and a_c < c_c:
        theta = 0.0
    elif abs(b_c) <= 1e-12 and a_c >= c_c:
        theta = 0.5 * math.pi
    # Verify semi-major direction matches lam1 cleanly via eigh on [[a, b/2], [b/2, c]].
    q_mat = np.array([[a_c, 0.5 * b_c], [0.5 * b_c, c_c]], dtype=np.float64)
    q_vals, q_vecs = np.linalg.eigh(q_mat)
    # q_vals[0] <= q_vals[1]; smaller eigenvalue gives semi-major axis.
    if q_vals[0] <= 1e-12 or q_vals[1] <= 1e-12:
        return None
    rx = math.sqrt(abs(num * 0.5) / q_vals[0]) * scale
    ry = math.sqrt(abs(num * 0.5) / q_vals[1]) * scale
    theta = math.atan2(float(q_vecs[1, 0]), float(q_vecs[0, 0]))
    cx = cx_n * scale + mx
    cy = cy_n * scale + my
    if not all(math.isfinite(v) for v in (cx, cy, rx, ry, theta)):
        return None
    return (cx, cy, rx, ry, theta)


def ellipse_to_polygon(cx: float, cy: float, rx: float, ry: float, theta_rad: float, num_verts: int = _ELLIPSE_VERTS) -> Polygon:
    """Sample a parametric ellipse into a closed counter-clockwise Shapely Polygon."""
    angles = np.linspace(0.0, 2.0 * math.pi, num_verts, endpoint=False)
    cos_t = math.cos(theta_rad)
    sin_t = math.sin(theta_rad)
    ex = rx * np.cos(angles)
    ey = ry * np.sin(angles)
    xs = cx + cos_t * ex - sin_t * ey
    ys = cy + sin_t * ex + cos_t * ey
    ring = [(float(x), float(y)) for x, y in zip(xs, ys)]
    ring.append(ring[0])
    return Polygon(ring)


def _angular_span_deg(pts: np.ndarray, cx: float, cy: float) -> float:
    """Return total covered angular span (360° minus largest empty angular gap)."""
    angs = np.sort(np.degrees(np.arctan2(pts[:, 1] - cy, pts[:, 0] - cx)) % 360.0)
    if len(angs) < 2:
        return 0.0
    gaps = np.diff(angs)
    wrap_gap = (angs[0] + 360.0) - angs[-1]
    max_gap = float(max(float(np.max(gaps)), float(wrap_gap)))
    return max(0.0, 360.0 - max_gap)


def _resample_arc_points(ls: LineString, step_pt: float = 1.0) -> np.ndarray:
    ln = ls.length
    n = max(4, min(64, int(math.ceil(ln / step_pt)) + 1))
    pts = [ls.interpolate((i / (n - 1)) * ln) for i in range(n)]
    return np.array([(float(p.x), float(p.y)) for p in pts], dtype=np.float64)


def _eval_ellipse_fit(
    pts: np.ndarray,
    fit: tuple[float, float, float, float, float],
    max_mean_err: float = 0.85,
    max_pt_err: float = 1.85,
    min_span_deg: float = 135.0,
) -> tuple[bool, float, Polygon | None]:
    cx, cy, rx, ry, theta = fit
    if rx > 120.0 or ry < 2.0 or (rx / max(ry, 1e-6)) > 5.0:
        return False, float("inf"), None
    minx, miny = float(np.min(pts[:, 0])), float(np.min(pts[:, 1]))
    maxx, maxy = float(np.max(pts[:, 0])), float(np.max(pts[:, 1]))
    pair_diag = math.hypot(maxx - minx, maxy - miny)
    if pair_diag <= 1e-6 or (2.0 * rx) > 1.75 * pair_diag:
        return False, float("inf"), None
    span = _angular_span_deg(pts, cx, cy)
    if span < min_span_deg:
        return False, float("inf"), None
    poly = ellipse_to_polygon(cx, cy, rx, ry, theta, num_verts=_ELLIPSE_VERTS)
    boundary = poly.boundary
    dists = np.array([float(boundary.distance(Point(float(x), float(y)))) for x, y in pts], dtype=np.float64)
    mean_err = float(np.mean(dists))
    max_err = float(np.max(dists))
    if mean_err > max_mean_err or max_err > max_pt_err:
        return False, mean_err, None
    return True, mean_err, poly


def reassemble_gapped_arcs(open_arcs: list[LineString]) -> list[Polygon]:
    """Merge co-elliptical gapped arc pairs/triples into smooth 48-vertex closed polygons."""
    if not open_arcs:
        return []
    sampled = [_resample_arc_points(arc) for arc in open_arcs]
    used = [False] * len(open_arcs)
    polygons: list[Polygon] = []

    # First pass: greedy best-fitting co-elliptical arc pairs (+ absorb any 3rd matching arc).
    candidates: list[tuple[float, int, int, tuple[float, float, float, float, float], Polygon]] = []
    n = len(open_arcs)
    for i in range(n):
        for j in range(i + 1, n):
            bi, bj = open_arcs[i].bounds, open_arcs[j].bounds
            ci = (0.5 * (bi[0] + bi[2]), 0.5 * (bi[1] + bi[3]))
            cj = (0.5 * (bj[0] + bj[2]), 0.5 * (bj[1] + bj[3]))
            if math.hypot(ci[0] - cj[0], ci[1] - cj[1]) > 110.0:
                continue
            pts = np.vstack((sampled[i], sampled[j]))
            fit = fit_ellipse_fitzgibbon(pts)
            if fit is None:
                continue
            ok, err, poly = _eval_ellipse_fit(pts, fit)
            if ok and poly is not None:
                candidates.append((err, i, j, fit, poly))

    candidates.sort(key=lambda item: item[0])
    for _err, i, j, _fit, _poly in candidates:
        if used[i] or used[j]:
            continue
        group = [i, j]
        used[i] = True
        used[j] = True
        cur_pts = np.vstack([sampled[k] for k in group])
        cur_fit = fit_ellipse_fitzgibbon(cur_pts)
        cur_poly = ellipse_to_polygon(*cur_fit) if cur_fit else _poly
        # Absorb any additional arc(s) interrupted by a second taxiway designator gap.
        for k in range(n):
            if used[k]:
                continue
            b_dist = cur_poly.boundary
            k_dists = [float(b_dist.distance(Point(float(x), float(y)))) for x, y in sampled[k]]
            if max(k_dists) <= 1.25 and (sum(k_dists) / len(k_dists)) <= 0.65:
                cand_pts = np.vstack((cur_pts, sampled[k]))
                cand_fit = fit_ellipse_fitzgibbon(cand_pts)
                if cand_fit is not None:
                    ok3, _err3, poly3 = _eval_ellipse_fit(cand_pts, cand_fit)
                    if ok3 and poly3 is not None:
                        used[k] = True
                        group.append(k)
                        cur_pts = cand_pts
                        cur_poly = poly3
        if cur_poly.area >= _MIN_RING_AREA_PT2:
            polygons.append(cur_poly)

    # Second pass: solitary open arc with >= 210° coverage (or nearly closed chord gap <= 6 pt).
    for i, arc in enumerate(open_arcs):
        if used[i]:
            continue
        pts = sampled[i]
        fit = fit_ellipse_fitzgibbon(pts)
        if fit is not None:
            ok, _err, poly = _eval_ellipse_fit(pts, fit, max_mean_err=0.65, max_pt_err=1.4, min_span_deg=210.0)
            if ok and poly is not None and poly.area >= _MIN_RING_AREA_PT2:
                used[i] = True
                polygons.append(poly)
                continue
        coords = [(float(x), float(y)) for x, y in arc.coords]
        gap = math.hypot(coords[0][0] - coords[-1][0], coords[0][1] - coords[-1][1])
        if gap <= 6.0:
            poly = _coords_to_valid_ring_poly(coords)
            if poly is not None:
                used[i] = True
                polygons.append(poly)

    return polygons


def rasterize_glyph_mask(poly: Polygon, width: int = _GLYPH_W, height: int = _GLYPH_H, pad: int = _GLYPH_PAD) -> np.ndarray:
    """Rasterize a Shapely glyph Polygon (exterior minus interior holes) into a `16×24` binary mask."""
    x0, y0, x1, y1 = poly.bounds
    pw = max(x1 - x0, 1e-6)
    ph = max(y1 - y0, 1e-6)
    scale = min((width - 2 * pad) / pw, (height - 2 * pad) / ph)
    ox = (width - pw * scale) * 0.5
    oy = (height - ph * scale) * 0.5

    def _to_px(coords: Any) -> list[tuple[float, float]]:
        return [(ox + (float(x) - x0) * scale, height - (oy + (float(y) - y0) * scale)) for x, y in coords]

    img = Image.new("L", (width, height), 0)
    draw = ImageDraw.Draw(img)
    draw.polygon(_to_px(poly.exterior.coords), fill=255)
    for interior in poly.interiors:
        draw.polygon(_to_px(interior.coords), fill=0)
    return np.asarray(img) > 127


def _rasterize_font_digit(font_path: str, ch: str, width: int = _GLYPH_W, height: int = _GLYPH_H, pad: int = _GLYPH_PAD) -> np.ndarray:
    font = ImageFont.truetype(font_path, 48)
    tmp = Image.new("L", (80, 80), 0)
    ImageDraw.Draw(tmp).text((10, 10), ch, fill=255, font=font)
    arr = np.asarray(tmp)
    ys, xs = np.where(arr > 127)
    if len(xs) == 0:
        return np.zeros((height, width), dtype=bool)
    crop = tmp.crop((int(xs.min()), int(ys.min()), int(xs.max()) + 1, int(ys.max()) + 1))
    cw, ch_ = crop.size
    scale = min((width - 2 * pad) / max(cw, 1), (height - 2 * pad) / max(ch_, 1))
    nw, nh = max(1, int(round(cw * scale))), max(1, int(round(ch_ * scale)))
    resized = crop.resize((nw, nh), Image.Resampling.BILINEAR)
    canvas = Image.new("L", (width, height), 0)
    canvas.paste(resized, ((width - nw) // 2, (height - nh) // 2))
    return np.asarray(canvas) > 127


def _get_digit_templates() -> list[dict[str, np.ndarray]]:
    global _DIGIT_TEMPLATES_CACHE
    if _DIGIT_TEMPLATES_CACHE is not None:
        return _DIGIT_TEMPLATES_CACHE
    banks: list[dict[str, np.ndarray]] = []
    for fpath in _TEMPLATE_FONT_CANDIDATES:
        if Path(fpath).exists():
            try:
                bank = {ch: _rasterize_font_digit(fpath, ch) for ch in "0123456789"}
                banks.append(bank)
            except OSError:
                continue
    fallback_bank = {ch: np.array([[c == "#" for c in row] for row in rows], dtype=bool) for ch, rows in _FALLBACK_BITMASK_ROWS.items()}
    banks.append(fallback_bank)
    _DIGIT_TEMPLATES_CACHE = banks
    return banks


def _mask_iou(a: np.ndarray, b: np.ndarray) -> float:
    inter = int(np.logical_and(a, b).sum())
    union = int(np.logical_or(a, b).sum())
    return (inter / union) if union > 0 else 0.0


def _soft_iou(a: np.ndarray, b: np.ndarray) -> float:
    """Slightly dilated IoU to tolerate 1-px stroke-thickness/alignment differences across typefaces."""

    def _dilate1(m: np.ndarray) -> np.ndarray:
        out = m.copy()
        out[1:, :] |= m[:-1, :]
        out[:-1, :] |= m[1:, :]
        out[:, 1:] |= m[:, :-1]
        out[:, :-1] |= m[:, 1:]
        return out

    # Symmetric Chamfer-like overlap: fraction of each mask inside the 1-px dilation of the other.
    da = _dilate1(a)
    db = _dilate1(b)
    sa = float(np.logical_and(a, db).sum()) / max(int(a.sum()), 1)
    sb = float(np.logical_and(b, da).sum()) / max(int(b.sum()), 1)
    return 0.5 * (sa + sb)


def _hole_compatible_digits(n_holes: int) -> set[str]:
    if n_holes >= 2:
        return {"8"}
    if n_holes == 1:
        return {"0", "4", "6", "9"}
    return {"1", "2", "3", "5", "7"}


def _decode_single_digit_poly(poly: Polygon, rot_deg_to_upright: float) -> tuple[str | None, float]:
    """Decode an upright-rotated digit polygon to `'0'`–`'9'` via hole topology + `16×24` IoU."""
    upright = rotate(poly, rot_deg_to_upright, origin="centroid")
    x0, y0, x1, y1 = upright.bounds
    pw = max(x1 - x0, 1e-6)
    ph = max(y1 - y0, 1e-6)
    aspect = ph / pw
    n_holes = len(upright.interiors)

    # Tall narrow zero-hole stem is unambiguously '1' (width ~1.3 pt, height ~4.6 pt on FAA APDs).
    if n_holes == 0 and aspect >= 2.25:
        return "1", 0.95

    mask = rasterize_glyph_mask(upright)
    allowed = _hole_compatible_digits(n_holes)
    banks = _get_digit_templates()

    best_ch: str | None = None
    best_score = -1.0
    for ch in "0123456789":
        # Prefer topologically matching digits, applying only a small penalty if vector path merged/dropped a tiny hole.
        topo_bonus = 0.22 if ch in allowed else 0.0
        max_tmpl_score = 0.0
        for bank in banks:
            tmpl = bank[ch]
            raw = _mask_iou(mask, tmpl)
            soft = _soft_iou(mask, tmpl)
            score = 0.55 * raw + 0.45 * soft
            if score > max_tmpl_score:
                max_tmpl_score = score
        # Discriminate '4' (low horizontal crossbar + bottom open right stem) from '0'/'6'/'9' when 1-hole.
        if n_holes == 1 and ch in {"0", "4", "6", "9"}:
            hole_cy = float(upright.interiors[0].centroid.y)
            rel_y = (hole_cy - y0) / ph  # 0=bottom, 1=top
            if ch == "6" and rel_y < 0.47:
                max_tmpl_score += 0.12
            elif ch == "9" and rel_y > 0.53:
                max_tmpl_score += 0.12
            elif ch == "0" and 0.42 <= rel_y <= 0.58:
                max_tmpl_score += 0.08
            elif ch == "4" and rel_y < 0.50:
                # Bottom 20% of '4' has only the narrow right stem, unlike rounded bottom of '6'/'0'.
                bot_band = mask[20:23, :]
                bot_cols = np.where(bot_band.any(axis=0))[0]
                if len(bot_cols) > 0 and (int(bot_cols.max()) - int(bot_cols.min()) + 1) <= 6 and int(bot_cols.min()) >= 6:
                    max_tmpl_score += 0.22
        total = max_tmpl_score + topo_bonus
        if total > best_score:
            best_score = total
            best_ch = ch

    if best_ch is None or best_score < 0.45:
        return None, 0.0
    return best_ch, best_score


def _decode_glyphs_in_box(cb: CalloutBox, glyph_polys: list[Polygon]) -> str | None:
    """Decode `HS N` from outlined amber glyph polygons inside `cb` (supports 0°/90°/180°/270°)."""
    inside = [gp for gp in glyph_polys if cb.poly.buffer(0.5).contains(gp.centroid)]
    if len(inside) < 3:
        return None

    if cb.orientation == "h":
        ordered = sorted(inside, key=lambda g: g.centroid.x)
        # Normal left-to-right reading puts H (largest, ~6.56 pt²) first and S second; reversed is 180°.
        if ordered[0].area >= ordered[-1].area:
            digits = ordered[2:]
            rot_deg = 0.0
        else:
            digits = list(reversed(ordered[:-2]))
            rot_deg = 180.0
    else:
        ordered = sorted(inside, key=lambda g: g.centroid.y)
        # Standard rotated-90° CCW FAA callout reads bottom-to-top (`H` at lowest y, digit at highest y).
        if ordered[0].area >= ordered[-1].area:
            digits = ordered[2:]
            rot_deg = -90.0
        else:
            digits = list(reversed(ordered[:-2]))
            rot_deg = 90.0

    if not digits:
        return None
    chars: list[str] = []
    for dg in digits:
        ch, _score = _decode_single_digit_poly(dg, rot_deg)
        if ch is None:
            return None
        chars.append(ch)
    return normalize_hot_id(f"HS {''.join(chars)}")


def decode_callout_label(
    cb: CalloutBox,
    text_spans: list[TextSpan],
    glyph_polys: list[Polygon],
) -> tuple[str | None, str]:
    """Return `(hot_id, label_source)` using selectable text first, then outlined glyph IoU."""
    expanded = cb.poly.buffer(2.5)
    for sp in text_spans:
        if expanded.contains(Point(sp.x, sp.y)):
            norm = normalize_hot_id(sp.text)
            if norm is not None:
                return norm, "text"
    # Fallback: check concatenated single-char spans inside the callout box (e.g. 'H','S','1').
    near_tokens = [sp for sp in text_spans if expanded.contains(Point(sp.x, sp.y)) and len(sp.text) <= 4]
    if near_tokens:
        ordered = sorted(near_tokens, key=lambda s: (s.x, s.y) if cb.orientation == "h" else (s.y, s.x))
        joined = "".join(s.text for s in ordered)
        norm = normalize_hot_id(joined)
        if norm is not None:
            return norm, "text"

    glyph_lbl = _decode_glyphs_in_box(cb, glyph_polys)
    if glyph_lbl is not None:
        return glyph_lbl, "glyph"
    return None, "unlabeled"


def _line_endpoints(ls: LineString) -> tuple[Point, Point]:
    c = ls.coords
    return Point(c[0][0], c[0][1]), Point(c[-1][0], c[-1][1])


def associate_hotspots(
    prims: HotspotPrimitives,
    text_spans: list[TextSpan],
    expected_hot_ids: list[str] | None = None,
    snap_tol_pt: float = _LEADER_SNAP_TOL_PT,
) -> list[AssociatedHotspot]:
    """Associate `callout_box <-> leader_line <-> ring`, grouping multi-ring callouts into `MultiPolygon`."""
    rings = list(prims.closed_rings) + reassemble_gapped_arcs(prims.open_arcs)
    if not rings:
        return []

    boxes = prims.callout_boxes
    leaders = prims.leaders

    # Build box -> reachable rings via leader-line chain BFS (or direct box-ring touch).
    box_to_rings: dict[int, set[int]] = {bi: set() for bi in range(len(boxes))}
    ring_to_boxes: dict[int, set[int]] = {ri: set() for ri in range(len(rings))}

    # Adjacency between leaders whose endpoints touch within snap_tol_pt.
    leader_eps = [_line_endpoints(ld) for ld in leaders]
    leader_adj: list[list[int]] = [[] for _ in range(len(leaders))]
    for i in range(len(leaders)):
        for j in range(i + 1, len(leaders)):
            if any(pi.distance(pj) <= snap_tol_pt for pi in leader_eps[i] for pj in leader_eps[j]):
                leader_adj[i].append(j)
                leader_adj[j].append(i)

    ring_boundaries = [r.boundary for r in rings]
    for bi, cb in enumerate(boxes):
        # Direct ring touch (no leader line needed).
        for ri, rb in enumerate(ring_boundaries):
            if cb.poly.distance(rb) <= snap_tol_pt:
                box_to_rings[bi].add(ri)
                ring_to_boxes[ri].add(bi)

        # BFS through leader lines touching this callout box.
        seed_leaders = [li for li, eps in enumerate(leader_eps) if any(cb.poly.distance(ep) <= snap_tol_pt for ep in eps)]
        visited_leaders = set(seed_leaders)
        queue = list(seed_leaders)
        while queue:
            li = queue.pop()
            eps = leader_eps[li]
            # Check rings touched by either endpoint of this leader (preferring endpoints, or full stroke fallback).
            hit_any = False
            for ri, rb in enumerate(ring_boundaries):
                if any(ep.distance(rb) <= snap_tol_pt for ep in eps):
                    box_to_rings[bi].add(ri)
                    ring_to_boxes[ri].add(bi)
                    hit_any = True
            if not hit_any:
                ld = leaders[li]
                for ri, rb in enumerate(ring_boundaries):
                    if ld.distance(rb) <= snap_tol_pt * 0.5:
                        box_to_rings[bi].add(ri)
                        ring_to_boxes[ri].add(bi)
            for nxt in leader_adj[li]:
                if nxt not in visited_leaders:
                    # Do not walk through another callout box into a different hotspot's leaders.
                    if any(other_bi != bi and boxes[other_bi].poly.distance(leaders[nxt]) <= snap_tol_pt for other_bi in range(len(boxes))):
                        continue
                    visited_leaders.add(nxt)
                    queue.append(nxt)

    # Resolve rings claimed by multiple boxes by keeping the shortest total leader/box distance.
    for ri, claimants in list(ring_to_boxes.items()):
        if len(claimants) <= 1:
            continue
        best_bi = min(claimants, key=lambda bi: boxes[bi].poly.distance(rings[ri].centroid))
        for bi in list(claimants):
            if bi != best_bi:
                box_to_rings[bi].discard(ri)
                claimants.discard(bi)

    # Single-hotspot certainty shortcut (e.g. `KTRK` has 1 entry in `all_hotspot.pdf` and 1 ring).
    unique_expected = sorted(set(expected_hot_ids)) if expected_hot_ids else []
    results: list[AssociatedHotspot] = []
    assigned_rings: set[int] = set()

    for bi, cb in enumerate(boxes):
        r_idxs = sorted(box_to_rings[bi])
        if not r_idxs:
            continue
        assigned_rings.update(r_idxs)
        hot_id, lbl_src = decode_callout_label(cb, text_spans, prims.glyph_polys)
        if hot_id is None and len(unique_expected) == 1 and len(rings) == 1:
            hot_id, lbl_src = unique_expected[0], "single_shortcut"
        group_polys = [rings[ri] for ri in r_idxs]
        geom: BaseGeometry = group_polys[0] if len(group_polys) == 1 else MultiPolygon(group_polys)
        results.append(AssociatedHotspot(hot_id=hot_id, geom=geom, ring_count=len(group_polys), label_source=lbl_src))

    # Any unassigned rings remain visible as unlabeled caution rings (or apply single-hotspot shortcut if 1 ring total).
    for ri, ring_poly in enumerate(rings):
        if ri in assigned_rings:
            continue
        if len(unique_expected) == 1 and len(rings) == 1:
            results.append(AssociatedHotspot(hot_id=unique_expected[0], geom=ring_poly, ring_count=1, label_source="single_shortcut"))
        else:
            results.append(AssociatedHotspot(hot_id=None, geom=ring_poly, ring_count=1, label_source="unlabeled"))

    # If multiple boxes decoded to the same hot_id, keep the label on both? Merge into one MultiPolygon!
    merged_by_id: dict[str, list[AssociatedHotspot]] = {}
    unlabeled_items: list[AssociatedHotspot] = []
    for item in results:
        if item.hot_id is None:
            unlabeled_items.append(item)
        else:
            merged_by_id.setdefault(item.hot_id, []).append(item)

    final_items: list[AssociatedHotspot] = []
    for hid in sorted(merged_by_id):
        grp = merged_by_id[hid]
        if len(grp) == 1:
            final_items.append(grp[0])
        else:
            all_polys = [p for it in grp for p in _iter_polys(it.geom)]
            geom = all_polys[0] if len(all_polys) == 1 else MultiPolygon(all_polys)
            final_items.append(AssociatedHotspot(hot_id=hid, geom=geom, ring_count=len(all_polys), label_source=grp[0].label_source))
    final_items.extend(unlabeled_items)
    return final_items


def _project_ring_to_wgs84(
    geom_pdf: BaseGeometry,
    affine_pdf_to_aeqd: AffineRow,
    lon0: float,
    lat0: float,
    simplify_m: float = _SIMPLIFY_TOL_M,
) -> BaseGeometry | None:
    geom_aeqd = apply_affine_geom(geom_pdf, affine_pdf_to_aeqd)
    if not geom_aeqd.is_valid:
        geom_aeqd = shapely.make_valid(geom_aeqd)
    geom_aeqd = geom_aeqd.simplify(simplify_m, preserve_topology=True)
    if not geom_aeqd.is_valid:
        geom_aeqd = shapely.make_valid(geom_aeqd)
    polys = [p for p in _iter_polys(geom_aeqd) if p.area >= 1.0]
    if not polys:
        return None
    clean_aeqd: BaseGeometry = polys[0] if len(polys) == 1 else MultiPolygon(polys)
    wgs = project_from_aeqd(clean_aeqd, lon0, lat0)
    if not wgs.is_valid:
        wgs = shapely.make_valid(wgs)
    # Snap topologically onto the 1e-6 deg GeoJSON rounding grid so rounding never introduces self-intersections.
    snapped_wgs = shapely.set_precision(wgs, grid_size=1e-6)
    if not snapped_wgs.is_valid:
        snapped_wgs = shapely.make_valid(snapped_wgs)
    wgs_polys = [p for p in _iter_polys(snapped_wgs) if not p.is_empty and p.area > 0.0]
    if not wgs_polys:
        return None
    final_wgs: BaseGeometry = wgs_polys[0] if len(wgs_polys) == 1 else MultiPolygon(wgs_polys)
    if not final_wgs.is_valid:
        final_wgs = shapely.unary_union(wgs_polys, grid_size=1e-6)
        final_polys = [p for p in _iter_polys(final_wgs) if not p.is_empty and p.area > 0.0]
        if not final_polys:
            return None
        final_wgs = final_polys[0] if len(final_polys) == 1 else MultiPolygon(final_polys)
    return final_wgs


def _normalize_planview_bbox(raw: Any) -> BBox | None:
    if isinstance(raw, (list, tuple)) and len(raw) == 4:
        x0, y0, x1, y1 = (float(v) for v in raw)
        if math.isfinite(x0) and math.isfinite(y0) and math.isfinite(x1) and math.isfinite(y1) and x1 > x0 and y1 > y0:
            return (x0, y0, x1, y1)
    return None


def extract_hotspots_for_airport(
    pdf_path: str | Path,
    airport_id: str,
    georef_entry: dict[str, Any],
    descriptions: dict[str, str] | None = None,
) -> tuple[list[dict[str, Any]], dict[str, int]]:
    """Extract WGS84 GeoJSON hotspot features for a single verified APD PDF."""
    stats = _empty_hotspot_stats()
    raw_aff = georef_entry.get("affine_pdf_to_aeqd")
    lon0 = georef_entry.get("lon0")
    lat0 = georef_entry.get("lat0")
    if not georef_entry.get("verified") or not raw_aff or len(raw_aff) != 6 or lon0 is None or lat0 is None:
        return [], stats

    pdf_p = Path(pdf_path)
    if not pdf_p.is_file():
        _logger.warning("Skipping %s: missing PDF %s", airport_id, pdf_path)
        return [], stats
    pdf_bytes = pdf_p.read_bytes()
    expected_sha = georef_entry.get("pdf_sha256")
    if expected_sha and hashlib.sha256(pdf_bytes).hexdigest() != expected_sha:
        _logger.warning("Skipping %s: pdf_sha256 mismatch for %s", airport_id, pdf_path)
        return [], stats

    affine: AffineRow = tuple(float(v) for v in raw_aff)  # type: ignore[assignment]
    inset_boxes = [tuple(float(c) for c in b) for b in (georef_entry.get("inset_boxes_pt") or [])]
    pv_bbox = _normalize_planview_bbox(georef_entry.get("planview_bbox_pt"))
    pv = extract_page_vectors(pdf_bytes, page_index=0, extract_text=True)
    prims = extract_hotspot_primitives(pv, inset_boxes_pt=inset_boxes, planview_bbox_pt=pv_bbox)  # type: ignore[arg-type]
    expected_ids = sorted(descriptions.keys()) if descriptions else None
    assoc = associate_hotspots(prims, pv.text_spans, expected_hot_ids=expected_ids)

    features: list[dict[str, Any]] = []
    for item in assoc:
        wgs = _project_ring_to_wgs84(item.geom, affine, float(lon0), float(lat0), simplify_m=_SIMPLIFY_TOL_M)
        geom_dict = geometry_to_rounded_geojson(wgs, decimals=6) if wgs is not None else None
        if geom_dict is None:
            continue
        desc = descriptions.get(item.hot_id) if (descriptions and item.hot_id) else None
        props = clean_properties(
            {
                "airport_id": airport_id,
                "hot_id": item.hot_id,
                "description": desc,
                "source": "DTPP",
            }
        )
        features.append({"type": "Feature", "geometry": geom_dict, "properties": props})
        stats["features"] += 1
        if item.label_source == "text":
            stats["labeled_text"] += 1
        elif item.label_source == "glyph":
            stats["labeled_glyph"] += 1
        elif item.label_source == "single_shortcut":
            stats["labeled_shortcut"] += 1
        else:
            stats["unlabeled"] += 1

    return features, stats


def _worker_extract_hotspots(
    args: tuple[str, str, dict[str, Any], dict[str, str]],
) -> tuple[str, list[dict[str, Any]], dict[str, int]]:
    pdf_path, airport_id, georef_entry, descs = args
    try:
        feats, stats = extract_hotspots_for_airport(pdf_path, airport_id, georef_entry, descriptions=descs)
        return airport_id, feats, stats
    except Exception as exc:
        _logger.warning("Hotspot extraction failed for %s (%s): %s: %s", airport_id, pdf_path, type(exc).__name__, exc)
        return airport_id, [], _empty_hotspot_stats()


def _load_am_hotspot_airports(am_hotspots_path: str | Path, alias_to_canonical: dict[str, str]) -> set[str]:
    p = Path(am_hotspots_path)
    if not p.exists():
        return set()
    data = json.loads(p.read_text(encoding="utf-8"))
    out: set[str] = set()
    for ft in data.get("features", []):
        props = ft.get("properties") or {}
        cid = resolve_canonical_airport_id(props.get("ICAO_ID"), props.get("FAA_ID"), None, alias_to_canonical)
        if cid:
            out.add(cid)
    return out


def build_dtpp_hotspots(
    cache_dir: str | Path = DTPP_CACHE_DIR,
    georef_path: str | Path = DTPP_GEOREF_PATH,
    am_hotspots_path: str | Path = "data/am_hotspots_raw.geojson",
    output_path: str | Path = DTPP_HOTSPOTS_OUTPUT_PATH,
    include_am: bool = False,
    max_workers: int | None = None,
) -> dict[str, Any]:
    """Run full Option 1 FAA d-TPP Hot Spot extraction and emit `data/dtpp_hotspots_raw.geojson`."""
    t0 = time.perf_counter()
    cache = Path(cache_dir)
    hotspot_pdf = cache / DTPP_HOTSPOT_PDF_NAME
    pdfs_dir = cache / DTPP_PDFS_DIRNAME
    manifest_path = cache / DTPP_MANIFEST_NAME

    alias_to_canonical, _apt_info, _nasr_rwys = load_airport_and_nasr_context()
    # Augment alias map from manifest records & raw AM file for non-CIFP airports.
    if manifest_path.exists():
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        for rec in manifest.get("records", []):
            cid = str(rec.get("airport_id") or "").strip().upper()
            if not cid:
                continue
            for k in ("icao_ident", "apt_ident"):
                v = str(rec.get(k) or "").strip().upper()
                if v:
                    alias_to_canonical.setdefault(v, cid)
    am_path = Path(am_hotspots_path)
    if am_path.exists():
        am_data = json.loads(am_path.read_text(encoding="utf-8"))
        for ft in am_data.get("features", []):
            props = ft.get("properties") or {}
            icao = str(props.get("ICAO_ID") or "").strip().upper()
            faa = str(props.get("FAA_ID") or "").strip().upper()
            if icao and faa:
                alias_to_canonical.setdefault(faa, alias_to_canonical.get(icao, icao))

    parsed_descs = parse_all_hotspot_pdf(hotspot_pdf, alias_to_canonical=alias_to_canonical) if hotspot_pdf.exists() else {}
    overlap_check = cross_check_against_am_hotspots(parsed_descs, am_hotspots_path=am_hotspots_path, alias_to_canonical=alias_to_canonical)

    desc_by_apt: dict[str, dict[str, str]] = {}
    for (aid, hid), desc in parsed_descs.items():
        desc_by_apt.setdefault(aid, {})[hid] = desc

    am_hotspot_airports = _load_am_hotspot_airports(am_hotspots_path, alias_to_canonical)
    georef: dict[str, dict[str, Any]] = json.loads(Path(georef_path).read_text(encoding="utf-8"))

    tasks: list[tuple[str, str, dict[str, Any], dict[str, str]]] = []
    for aid, entry in sorted(georef.items()):
        if not entry.get("verified"):
            continue
        if not include_am and aid in am_hotspot_airports:
            continue
        pdf_name = str(entry.get("pdf_name") or "").strip()
        pdf_p = pdfs_dir / pdf_name
        if not pdf_name or not pdf_p.is_file():
            continue
        tasks.append((str(pdf_p), aid, entry, desc_by_apt.get(aid, {})))

    workers = max_workers or min(os.cpu_count() or 4, 8)
    all_features: list[dict[str, Any]] = []
    totals = _empty_hotspot_stats()
    airports_with_hotspots: set[str] = set()

    if workers <= 1 or len(tasks) <= 2:
        results = [_worker_extract_hotspots(t) for t in tasks]
    else:
        with concurrent.futures.ProcessPoolExecutor(max_workers=workers) as pool:
            results = list(pool.map(_worker_extract_hotspots, tasks))

    for aid, feats, st in results:
        if feats:
            airports_with_hotspots.add(aid)
            all_features.extend(feats)
        for k in totals:
            totals[k] += st[k]

    out_p = Path(output_path)
    out_p.parent.mkdir(parents=True, exist_ok=True)
    tmp = out_p.with_suffix(".geojson.tmp")
    fc = {"type": "FeatureCollection", "features": all_features}
    tmp.write_text(json.dumps(fc, separators=(",", ":")), encoding="utf-8")
    os.replace(tmp, out_p)

    elapsed = time.perf_counter() - t0
    summary = {
        "cycle_tasks": len(tasks),
        "unique_airports": len(airports_with_hotspots),
        **totals,
        "overlap_check": overlap_check,
        "wall_sec": round(elapsed, 2),
        "output_path": str(out_p),
    }
    print(
        f"Extracted {totals['features']} DTPP hotspot features across {len(airports_with_hotspots)} airports "
        f"(text={totals['labeled_text']}, glyph={totals['labeled_glyph']}, "
        f"shortcut={totals['labeled_shortcut']}, unlabeled={totals['unlabeled']}) in {elapsed:.2f}s"
    )
    print(
        f"all_hotspot.pdf: {overlap_check.get('parsed_entries', 0)} entries across {overlap_check.get('parsed_airports', 0)} airports; "
        f"AM_Hotspot overlap: {overlap_check.get('matched_keys', 0)}/{overlap_check.get('am_entries', 0)} keys, "
        f"exact={overlap_check.get('exact_matches', 0)}, jaccard>=0.85={overlap_check.get('high_jaccard_matches', 0)}"
    )
    return summary


def benchmark_against_am(
    pdf_path: str | Path,
    airport_id: str,
    hotspot_pdf_path: str | Path = Path(DTPP_CACHE_DIR) / DTPP_HOTSPOT_PDF_NAME,
    am_hotspots_path: str | Path = "data/am_hotspots_raw.geojson",
    runways_path: str | Path = "data/diagrams/runways.geojsonl",
) -> list[dict[str, Any]]:
    """Benchmark a single APD PDF (e.g. `KABQ`) against FAA `AM_Hotspot` polygons (IoU & centroid error)."""
    from src.dtpp.georef import georeference_apd, load_runway_refs

    alias_to_canonical, _apt_info, _nasr_rwys = load_airport_and_nasr_context()
    refs = load_runway_refs(runways_path)
    aid = alias_to_canonical.get(airport_id.upper(), airport_id.upper())
    ref = refs.get(aid)
    georef_entry = georeference_apd(pdf_path, aid, cycle="bench", ref=ref)
    if not georef_entry.get("verified"):
        return [{"airport_id": aid, "error": f"georef_rejected:{georef_entry.get('reject_reason')}"}]

    parsed = parse_all_hotspot_pdf(hotspot_pdf_path, alias_to_canonical=alias_to_canonical)
    descs = {hid: d for (a, hid), d in parsed.items() if a == aid}
    feats, _stats = extract_hotspots_for_airport(pdf_path, aid, georef_entry, descriptions=descs)

    am_data = json.loads(Path(am_hotspots_path).read_text(encoding="utf-8"))
    am_by_hid: dict[str, BaseGeometry] = {}
    for ft in am_data.get("features", []):
        props = ft.get("properties") or {}
        cid = resolve_canonical_airport_id(props.get("ICAO_ID"), props.get("FAA_ID"), None, alias_to_canonical)
        if cid != aid:
            continue
        raw_hot = str(props.get("HOT_ID") or "").strip().upper()
        hid = normalize_hot_id(raw_hot if raw_hot.startswith("HS") else f"HS {raw_hot}")
        if hid:
            am_by_hid[hid] = shapely.geometry.shape(ft["geometry"])

    lon0, lat0 = float(georef_entry["lon0"]), float(georef_entry["lat0"])
    rows: list[dict[str, Any]] = []
    for ft in feats:
        hid = ft["properties"].get("hot_id")
        dtpp_poly = project_to_aeqd(shapely.geometry.shape(ft["geometry"]), lon0, lat0)
        am_poly = project_to_aeqd(am_by_hid[hid], lon0, lat0) if (hid and hid in am_by_hid) else None
        if am_poly is None:
            rows.append({"airport_id": aid, "hot_id": hid, "iou": None, "centroid_err_m": None})
            continue
        inter = dtpp_poly.intersection(am_poly).area
        union = dtpp_poly.area + am_poly.area - inter
        iou = inter / union if union > 0.0 else 0.0
        cent_err = float(dtpp_poly.centroid.distance(am_poly.centroid))
        rows.append(
            {
                "airport_id": aid,
                "hot_id": hid,
                "iou": round(iou, 4),
                "centroid_err_m": round(cent_err, 2),
                "dtpp_area_m2": round(dtpp_poly.area, 1),
                "am_area_m2": round(am_poly.area, 1),
            }
        )
    return rows


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description="Extract FAA d-TPP Hot Spot polygons and Chart Supplement descriptions")
    parser.add_argument("--cache-dir", default=DTPP_CACHE_DIR)
    parser.add_argument("--georef", default=DTPP_GEOREF_PATH)
    parser.add_argument("--am-hotspots", default="data/am_hotspots_raw.geojson")
    parser.add_argument("--output", default=DTPP_HOTSPOTS_OUTPUT_PATH)
    parser.add_argument("--include-am", action="store_true", help="Also extract airports already in AM_Hotspot (for benchmarking)")
    parser.add_argument("--workers", type=int, default=0, help="Worker processes (0 = auto)")
    args = parser.parse_args(argv)
    build_dtpp_hotspots(
        cache_dir=args.cache_dir,
        georef_path=args.georef,
        am_hotspots_path=args.am_hotspots,
        output_path=args.output,
        include_am=args.include_am,
        max_workers=args.workers or None,
    )


if __name__ == "__main__":
    main()
