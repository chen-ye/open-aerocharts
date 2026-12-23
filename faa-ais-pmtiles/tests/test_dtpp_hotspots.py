"""Unit tests for FAA d-TPP Hot Spot extraction (`src/dtpp/hotspots.py`)."""

from __future__ import annotations

import io
import math
import tempfile
import unittest
from pathlib import Path

import numpy as np
from pypdf import PdfWriter
from pypdf.generic import DecodedStreamObject, DictionaryObject, NameObject
from shapely.affinity import rotate, translate
from shapely.geometry import LineString, MultiPolygon, Polygon, box

from src.dtpp import RGB_HOTSPOT_AMBER
from src.dtpp.hotspots import (
    CalloutBox,
    HotspotPrimitives,
    _decode_glyphs_in_box,
    _is_stroked_callout_box,
    associate_hotspots,
    decode_callout_label,
    ellipse_to_polygon,
    extract_hotspot_primitives,
    extract_hotspots_for_airport,
    fit_ellipse_fitzgibbon,
    normalize_hot_id,
    parse_all_hotspot_pdf,
    reassemble_gapped_arcs,
)
from src.dtpp.pdf_stream import FilledPath, PdfPageVectors, StrokedPath, TextSpan


def _make_text_pdf(pages_ops: list[str], width: float = 405.0, height: float = 612.0) -> bytes:
    """Create a multi-page synthetic PDF with Helvetica text placed via `Tm` operators."""
    writer = PdfWriter()
    font_dict = DictionaryObject(
        {
            NameObject("/Type"): NameObject("/Font"),
            NameObject("/Subtype"): NameObject("/Type1"),
            NameObject("/BaseFont"): NameObject("/Helvetica"),
        }
    )
    font_ref = writer._add_object(font_dict)
    resources = DictionaryObject({NameObject("/Font"): DictionaryObject({NameObject("/F1"): font_ref})})
    for ops in pages_ops:
        page = writer.add_blank_page(width=width, height=height)
        page[NameObject("/Resources")] = resources
        cs = DecodedStreamObject()
        cs.set_data(ops.encode("latin1"))
        page[NameObject("/Contents")] = writer._add_object(cs)
    buf = io.BytesIO()
    writer.write(buf)
    return buf.getvalue()


def _bt_line(x: float, y: float, text: str, size: float = 7.0) -> str:
    esc = text.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")
    return f"BT /F1 {size:.1f} Tf 1 0 0 1 {x:.1f} {y:.1f} Tm ({esc}) Tj ET"


def _arc_linestring(
    cx: float,
    cy: float,
    rx: float,
    ry: float,
    theta_deg: float,
    start_deg: float,
    end_deg: float,
    n: int = 24,
) -> LineString:
    th = math.radians(theta_deg)
    ct, st = math.cos(th), math.sin(th)
    pts: list[tuple[float, float]] = []
    for a_deg in np.linspace(start_deg, end_deg, n):
        a = math.radians(float(a_deg))
        ex = rx * math.cos(a)
        ey = ry * math.sin(a)
        pts.append((cx + ct * ex - st * ey, cy + st * ex + ct * ey))
    return LineString(pts)


def _digit_poly(digit: str) -> Polygon:
    """Build crisp geometric vector glyph polygons (with true interior holes for 0/4/6/8/9) at ~3.0x4.8 pt."""
    if digit == "0":
        return Polygon([(0.0, 0.0), (3.0, 0.0), (3.0, 4.8), (0.0, 4.8)], [[(0.75, 0.8), (2.25, 0.8), (2.25, 4.0), (0.75, 4.0)]])
    if digit == "1":
        return Polygon([(0.9, 0.0), (2.0, 0.0), (2.0, 4.8), (1.1, 4.8), (0.4, 4.0), (0.4, 3.3), (0.9, 3.6)])
    if digit == "2":
        return Polygon(
            [
                (0.0, 0.0),
                (3.0, 0.0),
                (3.0, 0.8),
                (1.1, 0.8),
                (3.0, 2.9),
                (3.0, 4.8),
                (0.0, 4.8),
                (0.0, 3.9),
                (2.1, 3.9),
                (2.1, 3.0),
                (0.0, 0.8),
            ]
        )
    if digit == "3":
        return Polygon(
            [
                (0.0, 0.0),
                (3.0, 0.0),
                (3.0, 4.8),
                (0.0, 4.8),
                (0.0, 3.9),
                (2.1, 3.9),
                (2.1, 2.8),
                (0.7, 2.8),
                (0.7, 2.0),
                (2.1, 2.0),
                (2.1, 0.8),
                (0.0, 0.8),
            ]
        )
    if digit == "4":
        return Polygon(
            [
                (2.0, 0.0),
                (2.8, 0.0),
                (2.8, 1.0),
                (3.3, 1.0),
                (3.3, 1.8),
                (2.8, 1.8),
                (2.8, 4.8),
                (1.9, 4.8),
                (0.0, 1.8),
                (0.0, 1.0),
                (2.0, 1.0),
            ],
            [[(0.9, 1.8), (2.0, 1.8), (2.0, 3.5)]],
        )
    if digit == "5":
        return Polygon(
            [
                (0.0, 0.0),
                (3.0, 0.0),
                (3.0, 2.9),
                (0.9, 2.9),
                (0.9, 3.9),
                (3.0, 3.9),
                (3.0, 4.8),
                (0.0, 4.8),
                (0.0, 2.0),
                (2.1, 2.0),
                (2.1, 0.8),
                (0.0, 0.8),
            ]
        )
    if digit == "6":
        return Polygon(
            [(0.0, 0.0), (3.0, 0.0), (3.0, 2.7), (0.8, 2.7), (0.8, 4.0), (2.8, 4.0), (2.8, 4.8), (0.0, 4.8)],
            [[(0.8, 0.8), (2.2, 0.8), (2.2, 1.9), (0.8, 1.9)]],
        )
    if digit == "7":
        return Polygon([(0.7, 0.0), (1.7, 0.0), (3.0, 4.0), (3.0, 4.8), (0.0, 4.8), (0.0, 3.9), (2.0, 3.9)])
    if digit == "8":
        return Polygon(
            [(0.0, 0.0), (3.0, 0.0), (3.0, 4.8), (0.0, 4.8)],
            [
                [(0.8, 0.7), (2.2, 0.7), (2.2, 2.0), (0.8, 2.0)],
                [(0.8, 2.8), (2.2, 2.8), (2.2, 4.1), (0.8, 4.1)],
            ],
        )
    if digit == "9":
        return Polygon(
            [(0.2, 0.0), (3.0, 0.0), (3.0, 4.8), (0.0, 4.8), (0.0, 2.1), (2.2, 2.1), (2.2, 0.8), (0.2, 0.8)],
            [[(0.8, 2.9), (2.2, 2.9), (2.2, 4.0), (0.8, 4.0)]],
        )
    raise ValueError(f"Unsupported digit: {digit}")


def _make_callout_glyphs(box_bbox: tuple[float, float, float, float], digit: str, rotated_90: bool = False) -> list[Polygon]:
    """Place `H`, `S`, and `digit` vector polygons inside a callout box."""
    # Scale H/S slightly larger than chunky test digits so H -> S -> digit preserves FAA area ordering.
    h_poly = box(0.0, 0.0, 3.6, 4.8).difference(box(1.1, 0.0, 2.5, 1.9)).difference(box(1.1, 2.9, 2.5, 4.8))
    s_poly = box(0.0, 0.0, 3.1, 4.8).difference(box(0.8, 2.9, 3.1, 3.9)).difference(box(0.0, 0.9, 2.3, 1.9))
    d_poly = _digit_poly(digit)
    x0, y0, x1, y1 = box_bbox
    cx, cy = 0.5 * (x0 + x1), 0.5 * (y0 + y1)
    if not rotated_90:
        return [
            translate(h_poly, xoff=x0 + 4.0, yoff=y0 + 3.6),
            translate(s_poly, xoff=x0 + 8.1, yoff=y0 + 3.6),
            translate(d_poly, xoff=x0 + 12.6, yoff=y0 + 3.6),
        ]
    # Rotate 90° CCW around center so reading order is bottom-to-top (H -> S -> digit).
    raw_h = translate(h_poly, xoff=cx - 6.0, yoff=cy - 2.3)
    raw_s = translate(s_poly, xoff=cx - 1.9, yoff=cy - 2.4)
    raw_d = translate(d_poly, xoff=cx + 2.6, yoff=cy - 2.4)
    return [rotate(g, 90.0, origin=(cx, cy)) for g in (raw_h, raw_s, raw_d)]


class TestParseAllHotspotPdf(unittest.TestCase):
    def test_normalize_hot_id(self) -> None:
        self.assertEqual(normalize_hot_id("HS 1"), "HS 1")
        self.assertEqual(normalize_hot_id("HS01"), "HS 1")
        self.assertEqual(normalize_hot_id("hs-2"), "HS 2")
        self.assertEqual(normalize_hot_id("HS 3a"), "HS 3A")
        self.assertIsNone(normalize_hot_id("RWY 28R"))

    def test_multipage_wrapped_entries_and_header_stripping(self) -> None:
        page1 = "\n".join(
            [
                _bt_line(33.1, 582.3, "492 AIRPORT DIAGRAMS"),
                _bt_line(181.5, 566.1, "HOT SPOTS"),
                _bt_line(33.1, 540.0, "Intro prose mentioning HS 1 should be ignored."),
                _bt_line(79.6, 475.8, "CITY/AIRPORT HOT SPOT DESCRIPTION"),
                _bt_line(189.8, 464.8, "ILLINOIS"),
                _bt_line(42.1, 445.8, "ST LOUIS RGNL (ALN) HS 1 Short distance"),
                _bt_line(222.1, 438.8, "from ramp to Rwy."),
                # Wrapped 2-line airport name where HS 1 sits on line 1 and `(BMI)` sits on line 2.
                _bt_line(42.1, 420.0, "CENTRAL IL"),
                _bt_line(185.5, 420.0, "HS 1 Complex intersection at"),
                _bt_line(48.1, 413.0, "RGNL/BLOOMINGTON-NORMAL (BMI)"),
                _bt_line(222.1, 413.0, "Rwy 11-29 and Twy G."),
                # Double-parenthesis airport name.
                _bt_line(42.1, 390.0, "MC GUIRE FLD (JOINT BASE)"),
                _bt_line(185.5, 390.0, "HS 1 Hold short of apch zone"),
                _bt_line(48.1, 383.0, "LAKEHURST (WRI)"),
                _bt_line(222.1, 383.0, "prior to Rwy 36."),
                # Separate x-columns (`<210`, `210..262`, `>=262`) continuing onto page 2.
                _bt_line(42.1, 355.0, "OAKLAND INTL (OAK)"),
                _bt_line(215.0, 355.0, "HS 2"),
                _bt_line(268.0, 355.0, "Twy A and Twy B"),
                _bt_line(170.0, 23.6, "EC, 29 OCT 2026 to 24 DEC 2026"),
            ]
        )
        page2 = "\n".join(
            [
                _bt_line(172.5, 582.3, "AIRPORT DIAGRAMS 645"),
                _bt_line(200.0, 565.0, "645"),
                _bt_line(268.0, 468.0, "cross Rwy 28R."),
                # State header must terminate previous entry without leaking into OAK HS 2.
                _bt_line(187.3, 455.0, "NORTH CAROLINA"),
                # Entry near bottom margin above footer (`y=31.8`, like `ILM`).
                _bt_line(42.1, 31.8, "WILMINGTON INTL (ILM) HS 1 Confusing intersection."),
                _bt_line(170.4, 23.6, "SE, 29 OCT 2026 to 24 DEC 2026"),
            ]
        )
        pdf_bytes = _make_text_pdf([page1, page2])
        aliases = {"ALN": "KALN", "BMI": "KBMI", "WRI": "KWRI", "OAK": "KOAK", "ILM": "KILM"}
        with tempfile.TemporaryDirectory() as tmpdir:
            p = Path(tmpdir) / "all_hotspot.pdf"
            p.write_bytes(pdf_bytes)
            parsed = parse_all_hotspot_pdf(p, alias_to_canonical=aliases)

        self.assertEqual(parsed[("KALN", "HS 1")], "Short distance from ramp to Rwy.")
        self.assertEqual(parsed[("KBMI", "HS 1")], "Complex intersection at Rwy 11-29 and Twy G.")
        self.assertEqual(parsed[("KWRI", "HS 1")], "Hold short of apch zone prior to Rwy 36.")
        self.assertEqual(parsed[("KOAK", "HS 2")], "Twy A and Twy B cross Rwy 28R.")
        self.assertEqual(parsed[("KILM", "HS 1")], "Confusing intersection.")
        self.assertNotIn("NORTH CAROLINA", parsed[("KOAK", "HS 2")])
        self.assertNotIn("645", parsed[("KOAK", "HS 2")])


class TestEllipseReassembly(unittest.TestCase):
    def test_fit_and_merge_gapped_two_arc_ellipse(self) -> None:
        true_cx, true_cy, true_rx, true_ry, true_th = 210.0, 370.0, 22.0, 12.0, 32.0
        arc1 = _arc_linestring(true_cx, true_cy, true_rx, true_ry, true_th, 15.0, 160.0)
        arc2 = _arc_linestring(true_cx, true_cy, true_rx, true_ry, true_th, 195.0, 345.0)
        pts = np.vstack((np.asarray(arc1.coords), np.asarray(arc2.coords)))
        fit = fit_ellipse_fitzgibbon(pts)
        self.assertIsNotNone(fit)
        assert fit is not None
        cx, cy, rx, ry, _theta = fit
        self.assertAlmostEqual(cx, true_cx, delta=0.2)
        self.assertAlmostEqual(cy, true_cy, delta=0.2)
        self.assertAlmostEqual(rx, true_rx, delta=0.2)
        self.assertAlmostEqual(ry, true_ry, delta=0.2)

        polys = reassemble_gapped_arcs([arc1, arc2])
        self.assertEqual(len(polys), 1)
        poly = polys[0]
        self.assertEqual(len(poly.exterior.coords) - 1, 48)
        true_area = math.pi * true_rx * true_ry
        self.assertAlmostEqual(poly.area, true_area, delta=true_area * 0.025)
        self.assertAlmostEqual(poly.centroid.x, true_cx, delta=0.3)
        self.assertAlmostEqual(poly.centroid.y, true_cy, delta=0.3)

    def test_merge_three_arc_ellipse_and_reject_unrelated_pair(self) -> None:
        a1 = _arc_linestring(120.0, 200.0, 18.0, 18.0, 0.0, 0.0, 95.0)
        a2 = _arc_linestring(120.0, 200.0, 18.0, 18.0, 0.0, 120.0, 225.0)
        a3 = _arc_linestring(120.0, 200.0, 18.0, 18.0, 0.0, 250.0, 340.0)
        far = _arc_linestring(320.0, 420.0, 10.0, 10.0, 0.0, 0.0, 100.0)
        polys = reassemble_gapped_arcs([a1, a2, a3, far])
        self.assertEqual(len(polys), 1)
        self.assertAlmostEqual(polys[0].centroid.x, 120.0, delta=0.3)
        self.assertAlmostEqual(polys[0].centroid.y, 200.0, delta=0.3)


class TestVectorGlyphDecoding(unittest.TestCase):
    def test_digits_0_through_9_horizontal_and_rotated_90(self) -> None:
        h_bbox = (100.0, 200.0, 120.4, 212.0)
        v_bbox = (100.0, 200.0, 112.0, 220.4)
        h_cb = CalloutBox(bbox=h_bbox, poly=box(*h_bbox), orientation="h")
        v_cb = CalloutBox(bbox=v_bbox, poly=box(*v_bbox), orientation="v")
        for d in "0123456789":
            with self.subTest(digit=d, orientation="0deg"):
                glyphs_h = _make_callout_glyphs(h_bbox, d, rotated_90=False)
                self.assertEqual(_decode_glyphs_in_box(h_cb, glyphs_h), f"HS {d}")
            with self.subTest(digit=d, orientation="90deg"):
                glyphs_v = _make_callout_glyphs(v_bbox, d, rotated_90=True)
                self.assertEqual(_decode_glyphs_in_box(v_cb, glyphs_v), f"HS {d}")

    def test_selectable_text_precedence_and_hyphen_normalization(self) -> None:
        bbox = (100.0, 200.0, 120.4, 212.0)
        cb = CalloutBox(bbox=bbox, poly=box(*bbox), orientation="h")
        glyphs = _make_callout_glyphs(bbox, "2", rotated_90=False)
        lbl, src = decode_callout_label(cb, [TextSpan(x=105.0, y=205.0, text="HS-3", angle_deg=0.0, font_size=6.0)], glyphs)
        self.assertEqual((lbl, src), ("HS 3", "text"))


class TestLeaderAssociationAndInsetExclusion(unittest.TestCase):
    def test_multi_ring_grouping_kinked_leader_shortcut_and_unlabeled(self) -> None:
        cb1 = CalloutBox(bbox=(100.0, 150.0, 112.0, 170.4), poly=box(100.0, 150.0, 112.0, 170.4), orientation="v")
        r1 = ellipse_to_polygon(140.0, 150.0, 6.0, 6.0, 0.0, num_verts=32)
        r2 = ellipse_to_polygon(140.0, 170.0, 6.0, 6.0, 0.0, num_verts=32)
        r3 = ellipse_to_polygon(140.0, 190.0, 6.0, 6.0, 0.0, num_verts=32)
        # 3 separate leaders from cb1 to r1, r2, r3.
        l1 = LineString([(112.0, 154.0), (134.0, 150.0)])
        l2 = LineString([(112.0, 160.0), (134.0, 170.0)])
        l3 = LineString([(112.0, 166.0), (134.0, 190.0)])

        # Kinked 2-segment leader chain for HS 2.
        cb2 = CalloutBox(bbox=(220.0, 220.0, 240.4, 232.0), poly=box(220.0, 220.0, 240.4, 232.0), orientation="h")
        r4 = ellipse_to_polygon(270.0, 250.0, 8.0, 8.0, 0.0, num_verts=32)
        l4a = LineString([(240.4, 226.0), (255.0, 226.0)])
        l4b = LineString([(255.0, 226.0), (263.0, 246.0)])

        # Orphan caution ring with no callout box or leader.
        r_orphan = ellipse_to_polygon(50.0, 350.0, 7.0, 7.0, 0.0, num_verts=32)

        prims = HotspotPrimitives(
            callout_boxes=[cb1, cb2],
            closed_rings=[r1, r2, r3, r4, r_orphan],
            leaders=[l1, l2, l3, l4a, l4b],
        )
        spans = [
            TextSpan(x=106.0, y=160.0, text="HS 1", angle_deg=90.0, font_size=6.0),
            TextSpan(x=226.0, y=225.0, text="HS 2", angle_deg=0.0, font_size=6.0),
        ]
        assoc = associate_hotspots(prims, spans, expected_hot_ids=["HS 1", "HS 2"])
        by_id = {a.hot_id: a for a in assoc}
        self.assertIn("HS 1", by_id)
        self.assertIsInstance(by_id["HS 1"].geom, MultiPolygon)
        self.assertEqual(by_id["HS 1"].ring_count, 3)
        self.assertIn("HS 2", by_id)
        self.assertEqual(by_id["HS 2"].ring_count, 1)
        self.assertIn(None, by_id)
        self.assertEqual(by_id[None].label_source, "unlabeled")

        # Single-hotspot certainty shortcut when 1 expected entry and 1 unlabeled ring.
        single_prims = HotspotPrimitives(closed_rings=[r_orphan])
        single_assoc = associate_hotspots(single_prims, [], expected_hot_ids=["HS 1"])
        self.assertEqual(len(single_assoc), 1)
        self.assertEqual((single_assoc[0].hot_id, single_assoc[0].label_source), ("HS 1", "single_shortcut"))

    def test_inset_box_exclusion_and_stroked_box(self) -> None:
        inset = (20.0, 60.0, 90.0, 200.0)
        # Main box + leader + ring (kept); FAA filled callout boxes are hollow frames (~110 pt²).
        main_box_poly = box(100.0, 150.0, 120.4, 162.0).difference(box(102.0, 152.0, 118.4, 160.0))
        main_ring = LineString(ellipse_to_polygon(145.0, 156.0, 8.0, 8.0, 0.0, num_verts=32).exterior.coords)
        main_leader = LineString([(120.4, 156.0), (137.0, 156.0)])
        # Inset magnified ring + inset box + leader crossing into inset (discarded)
        inset_box_poly = box(40.0, 80.0, 60.4, 92.0).difference(box(42.0, 82.0, 58.4, 90.0))
        inset_ring = LineString(ellipse_to_polygon(55.0, 140.0, 16.0, 16.0, 0.0, num_verts=32).exterior.coords)
        crossing_leader = LineString([(100.0, 156.0), (70.0, 145.0)])
        # Stroked callout box helper check (`KSPS`-style)
        stroked_rect = LineString([(200.0, 200.0), (217.5, 200.0), (217.5, 207.2), (200.0, 207.2), (200.0, 200.0)])
        self.assertTrue(_is_stroked_callout_box(stroked_rect, 1.44))

        pv = PdfPageVectors(
            width_pt=387.36,
            height_pt=594.0,
            rotation_deg=0,
            mediabox=(0.0, 0.0, 387.36, 594.0),
            fills=[
                FilledPath(geom=main_box_poly, color=RGB_HOTSPOT_AMBER, fill_rule="evenodd", has_curve=False),
                FilledPath(geom=inset_box_poly, color=RGB_HOTSPOT_AMBER, fill_rule="evenodd", has_curve=False),
            ],
            strokes=[
                StrokedPath(geom=main_ring, color=RGB_HOTSPOT_AMBER, line_width_pt=0.78, has_curve=True, is_dashed=False),
                StrokedPath(geom=main_leader, color=RGB_HOTSPOT_AMBER, line_width_pt=0.78, has_curve=False, is_dashed=False),
                StrokedPath(geom=inset_ring, color=RGB_HOTSPOT_AMBER, line_width_pt=0.78, has_curve=True, is_dashed=False),
                StrokedPath(geom=crossing_leader, color=RGB_HOTSPOT_AMBER, line_width_pt=0.78, has_curve=False, is_dashed=False),
                StrokedPath(geom=stroked_rect, color=RGB_HOTSPOT_AMBER, line_width_pt=1.44, has_curve=False, is_dashed=False),
            ],
        )
        prims = extract_hotspot_primitives(pv, inset_boxes_pt=[inset])
        self.assertEqual(len(prims.callout_boxes), 2)
        self.assertEqual(len(prims.closed_rings), 1)
        self.assertEqual(len(prims.leaders), 1)
        self.assertAlmostEqual(prims.closed_rings[0].centroid.x, 145.0, delta=0.1)

    def test_unlabeled_feature_omits_hot_id_in_geojson(self) -> None:
        # Build a minimal single-page PDF containing one unlabeled orphan amber ring.
        ring = ellipse_to_polygon(150.0, 200.0, 10.0, 10.0, 0.0, num_verts=24)
        coords = list(ring.exterior.coords)
        path_ops = [f"0.584 0.318 0.004 RG 0.78 w {coords[0][0]:.2f} {coords[0][1]:.2f} m"]
        for x, y in coords[1:]:
            path_ops.append(f"{x:.2f} {y:.2f} l")
        path_ops.append("S")
        pdf_bytes = _make_text_pdf(["\n".join(path_ops)], width=387.36, height=594.0)
        georef_entry = {
            "verified": True,
            "lon0": -122.22,
            "lat0": 37.72,
            "affine_pdf_to_aeqd": [10.0, 0.0, -1500.0, 0.0, 10.0, -2000.0],
            "inset_boxes_pt": [],
        }
        with tempfile.TemporaryDirectory() as tmpdir:
            p = Path(tmpdir) / "orphan.pdf"
            p.write_bytes(pdf_bytes)
            feats, stats = extract_hotspots_for_airport(p, "KTEST", georef_entry, descriptions={"HS 1": "A", "HS 2": "B"})
        self.assertEqual(len(feats), 1)
        self.assertEqual(stats["unlabeled"], 1)
        self.assertNotIn("hot_id", feats[0]["properties"])
        self.assertEqual(feats[0]["properties"]["source"], "DTPP")
        self.assertEqual(feats[0]["properties"]["airport_id"], "KTEST")

    def test_leader_bfs_blocks_on_second_endpoint_or_body(self) -> None:
        # cb1 connects via l1 -> l2 to ring2, but l2's SECOND endpoint touches cb2 -> must NOT traverse into ring2.
        cb1 = CalloutBox(bbox=(10.0, 10.0, 30.4, 22.0), poly=box(10.0, 10.0, 30.4, 22.0), orientation="h")
        cb2 = CalloutBox(bbox=(60.0, 10.0, 80.4, 22.0), poly=box(60.0, 10.0, 80.4, 22.0), orientation="h")
        l1 = LineString([(30.4, 16.0), (45.0, 16.0)])
        # First endpoint is far from cb2 (at x=45); midpoint passes right through cb2 (at x=70) toward ring2 (at x=95).
        l2 = LineString([(45.0, 16.0), (95.0, 16.0)])
        ring2 = ellipse_to_polygon(103.0, 16.0, 8.0, 8.0, 0.0, num_verts=24)
        prims = HotspotPrimitives(callout_boxes=[cb1, cb2], closed_rings=[ring2], leaders=[l1, l2])
        spans = [
            TextSpan(x=15.0, y=15.0, text="HS 1", angle_deg=0.0, font_size=6.0),
            TextSpan(x=65.0, y=15.0, text="HS 2", angle_deg=0.0, font_size=6.0),
        ]
        assoc = associate_hotspots(prims, spans, expected_hot_ids=["HS 1", "HS 2"])
        by_id = {a.hot_id: a for a in assoc}
        self.assertNotIn("HS 1", by_id)
        self.assertIn(None, by_id)

    def test_sha256_mismatch_planview_bbox_and_worker_exception(self) -> None:
        from src.dtpp.hotspots import _worker_extract_hotspots

        ring_in = ellipse_to_polygon(150.0, 200.0, 10.0, 10.0, 0.0, num_verts=24)
        ring_out = ellipse_to_polygon(30.0, 30.0, 8.0, 8.0, 0.0, num_verts=24)
        ops = []
        for ring in (ring_in, ring_out):
            coords = list(ring.exterior.coords)
            ops.append(f"0.584 0.318 0.004 RG 0.78 w {coords[0][0]:.2f} {coords[0][1]:.2f} m")
            for x, y in coords[1:]:
                ops.append(f"{x:.2f} {y:.2f} l")
            ops.append("S")
        pdf_bytes = _make_text_pdf(["\n".join(ops)], width=387.36, height=594.0)
        import hashlib

        good_sha = hashlib.sha256(pdf_bytes).hexdigest()
        base_georef = {
            "verified": True,
            "lon0": -122.22,
            "lat0": 37.72,
            "affine_pdf_to_aeqd": [10.0, 0.0, -1500.0, 0.0, 10.0, -2000.0],
            "inset_boxes_pt": [],
            "planview_bbox_pt": [80.0, 80.0, 360.0, 520.0],
        }
        with tempfile.TemporaryDirectory() as tmpdir:
            p = Path(tmpdir) / "pv.pdf"
            p.write_bytes(pdf_bytes)
            # Hash mismatch skips cleanly.
            feats_bad, stats_bad = extract_hotspots_for_airport(p, "KTEST", {**base_georef, "pdf_sha256": "0" * 64})
            self.assertEqual((feats_bad, stats_bad["features"]), ([], 0))
            # Valid hash filters out ring_out outside planview_bbox_pt.
            feats_ok, stats_ok = extract_hotspots_for_airport(p, "KTEST", {**base_georef, "pdf_sha256": good_sha})
            self.assertEqual((len(feats_ok), stats_ok["features"]), (1, 1))
            # Corrupt PDF in worker catches exception and returns empty stats.
            bad_p = Path(tmpdir) / "corrupt.pdf"
            bad_p.write_bytes(b"not a pdf")
            aid, wf, ws = _worker_extract_hotspots((str(bad_p), "KBAD", base_georef, {}))
            self.assertEqual((aid, wf, ws["features"]), ("KBAD", [], 0))

    def test_project_ring_snaps_to_1e6_grid(self) -> None:
        from src.dtpp.hotspots import _project_ring_to_wgs84

        poly = Polygon([(0.0, 0.0), (100.0, 0.0), (100.0, 0.05), (0.05, 0.05), (0.05, 100.0), (0.0, 100.0)])
        wgs = _project_ring_to_wgs84(poly, (1.0, 0.0, 0.0, 0.0, 1.0, 0.0), -122.22, 37.72, simplify_m=0.0)
        self.assertIsNotNone(wgs)
        assert wgs is not None
        self.assertTrue(wgs.is_valid)
        for x, y in wgs.exterior.coords if wgs.geom_type == "Polygon" else wgs.geoms[0].exterior.coords:
            self.assertAlmostEqual(x, round(x, 6), places=12)
            self.assertAlmostEqual(y, round(y, 6), places=12)


if __name__ == "__main__":
    unittest.main()
