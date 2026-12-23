"""Unit tests for FAA d-TPP non-AM civil APD pavement extraction."""

from __future__ import annotations

import hashlib
import io
import tempfile
import unittest
from pathlib import Path

from pypdf import PdfWriter
from pypdf.generic import DecodedStreamObject, NameObject
from shapely.geometry import LineString, MultiPolygon, Polygon, box

from src.dtpp.pavement import (
    clean_pavement_polygons,
    extract_airport_pavement,
    extract_pavement_from_vectors,
    is_pavement_gray_exact,
)
from src.dtpp.pdf_stream import FilledPath, PdfPageVectors, StrokedPath, TextSpan, extract_page_vectors


def _make_pdf_bytes(content_stream: str, width: float = 387.36, height: float = 594.0) -> bytes:
    writer = PdfWriter()
    page = writer.add_blank_page(width=width, height=height)
    cs = DecodedStreamObject()
    cs.set_data(content_stream.encode("latin1"))
    page[NameObject("/Contents")] = writer._add_object(cs)
    buf = io.BytesIO()
    writer.write(buf)
    return buf.getvalue()


def _subpath_no_h(coords: list[tuple[float, float]]) -> str:
    parts = [f"{coords[0][0]:.3f} {coords[0][1]:.3f} m"]
    for x, y in coords[1:]:
        parts.append(f"{x:.3f} {y:.3f} l")
    return " ".join(parts)


class TestDtppPavement(unittest.TestCase):
    def test_exact_neutral_pavement_gray_predicate(self) -> None:
        self.assertTrue(is_pavement_gray_exact((0.812, 0.812, 0.812)))
        self.assertTrue(is_pavement_gray_exact((0.800, 0.802, 0.804)))
        # Reject out-of-range gray and tinted off-neutral colors.
        self.assertFalse(is_pavement_gray_exact((0.790, 0.790, 0.790)))
        self.assertFalse(is_pavement_gray_exact((0.812, 0.820, 0.812)))
        self.assertFalse(is_pavement_gray_exact((0.812, 0.812, 0.820)))

    def test_rgb_0812_extraction_preserves_f_star_holes_and_filters_tint(self) -> None:
        outer = [(100.0, 200.0), (200.0, 200.0), (200.0, 260.0), (100.0, 260.0)]
        hole = [(130.0, 215.0), (170.0, 215.0), (170.0, 245.0), (130.0, 245.0)]
        tinted = [(220.0, 200.0), (260.0, 200.0), (260.0, 240.0), (220.0, 240.0)]
        # f* even-odd without explicit `h` closepath must still carve the grass island hole.
        ops = "\n".join(
            [
                "0.812 0.812 0.812 rg",
                _subpath_no_h(outer) + " " + _subpath_no_h(hole) + " f*",
                "0.812 0.825 0.812 rg",
                _subpath_no_h(tinted) + " f",
            ]
        )
        pv = extract_page_vectors(_make_pdf_bytes(ops), extract_text=False)
        rwy = box(-50.0, -50.0, 50.0, -40.0)
        geom, reason = extract_pavement_from_vectors(
            pv=pv,
            affine_pdf_to_aeqd=(2.0, 0.0, -300.0, 0.0, 2.0, -400.0),
            rwy_union_aeqd=rwy,
            planview_bbox_pt=(18.0, 44.0, 369.0, 549.0),
        )
        self.assertIsNone(reason)
        assert geom is not None
        self.assertIsInstance(geom, Polygon)
        self.assertEqual(len(geom.interiors), 1)
        # Outer: 200x120 = 24000 m^2, hole: 80x60 = 4800 m^2 => 19200 m^2 (tinted rect excluded).
        self.assertAlmostEqual(geom.area, 19200.0, places=1)

    def test_inset_box_subtraction_with_padding(self) -> None:
        pv = PdfPageVectors(
            width_pt=387.36,
            height_pt=594.0,
            rotation_deg=0,
            mediabox=(0.0, 0.0, 387.36, 594.0),
            fills=[
                FilledPath(geom=box(100.0, 200.0, 140.0, 240.0), color=(0.812, 0.812, 0.812), fill_rule="evenodd", has_curve=False),
                # Extends 0.5 pt past the raw inset box edge on left/right -> removed by +1.0 pt padding.
                FilledPath(geom=box(247.5, 400.0, 312.5, 460.0), color=(0.812, 0.812, 0.812), fill_rule="evenodd", has_curve=False),
            ],
        )
        rwy = box(-200.0, -20.0, 200.0, 20.0)
        geom, reason = extract_pavement_from_vectors(
            pv=pv,
            affine_pdf_to_aeqd=(2.0, 0.0, -200.0, 0.0, 2.0, -400.0),
            rwy_union_aeqd=rwy,
            planview_bbox_pt=(18.0, 44.0, 369.0, 549.0),
            inset_boxes_pt=[(248.0, 398.0, 312.0, 462.0)],
        )
        self.assertIsNone(reason)
        assert geom is not None
        # Main apron maps to [0..80, 0..80] (6400 m^2) minus runway overlap [0..80, 0..20] (1600 m^2) = 4800 m^2.
        self.assertAlmostEqual(geom.area, 4800.0, places=1)

    def test_fail_closed_unmasked_inset_warning_and_text(self) -> None:
        pdf_bytes = _make_pdf_bytes("0.812 0.812 0.812 rg 100 200 40 40 re f")
        sha = hashlib.sha256(pdf_bytes).hexdigest()
        rwy = box(-100.0, -20.0, 100.0, 20.0)

        with tempfile.TemporaryDirectory() as tmp:
            pdf_p = Path(tmp) / "test.pdf"
            pdf_p.write_bytes(pdf_bytes)
            georef = {
                "verified": True,
                "has_unmasked_inset_warning": True,
                "pdf_sha256": sha,
                "lon0": -122.0,
                "lat0": 37.5,
                "affine_pdf_to_aeqd": [2.0, 0.0, -200.0, 0.0, 2.0, -400.0],
                "planview_bbox_pt": [18.0, 44.0, 369.0, 549.0],
                "inset_boxes_pt": [],
            }
            ft, reason = extract_airport_pavement(pdf_p, "KLNK", georef, rwy)
            self.assertIsNone(ft)
            self.assertEqual(reason, "has_unmasked_inset_warning")

        # Also fail closed when text mentions "NOT TO SCALE" or "SEE INSET" with 0 inset boxes.
        for warn_text in ("SEE INSET", "NOT TO SCALE"):
            pv = PdfPageVectors(
                width_pt=387.36,
                height_pt=594.0,
                rotation_deg=0,
                mediabox=(0.0, 0.0, 387.36, 594.0),
                fills=[FilledPath(geom=box(100.0, 200.0, 140.0, 240.0), color=(0.812, 0.812, 0.812), fill_rule="evenodd", has_curve=False)],
                text_spans=[TextSpan(x=50.0, y=50.0, text=warn_text, angle_deg=0.0, font_size=6.0)],
            )
            geom, reason = extract_pavement_from_vectors(
                pv=pv,
                affine_pdf_to_aeqd=(2.0, 0.0, -200.0, 0.0, 2.0, -400.0),
                rwy_union_aeqd=rwy,
                planview_bbox_pt=(18.0, 44.0, 369.0, 549.0),
                inset_boxes_pt=[],
            )
            self.assertIsNone(geom)
            self.assertEqual(reason, "unmasked_inset_text_warning")

    def test_disconnected_inset_scale_guard_rejects_framed_far_component(self) -> None:
        # Scale 5 m/pt; main apron near origin, disconnected inset at y=400 pt -> y=600 m (> 400 m from runway).
        frame_line = LineString([(200.0, 380.0), (260.0, 380.0), (260.0, 440.0), (200.0, 440.0), (200.0, 380.0)])
        pv = PdfPageVectors(
            width_pt=387.36,
            height_pt=594.0,
            rotation_deg=0,
            mediabox=(0.0, 0.0, 387.36, 594.0),
            fills=[
                FilledPath(geom=box(100.0, 260.0, 130.0, 280.0), color=(0.812, 0.812, 0.812), fill_rule="evenodd", has_curve=False),
                FilledPath(geom=box(210.0, 390.0, 250.0, 420.0), color=(0.812, 0.812, 0.812), fill_rule="evenodd", has_curve=False),
                FilledPath(geom=box(205.0, 425.0, 255.0, 433.0), color=(0.0, 0.0, 0.0), fill_rule="nonzero", has_curve=False),
            ],
            strokes=[StrokedPath(geom=frame_line, color=(0.0, 0.0, 0.0), line_width_pt=0.39, has_curve=False, is_dashed=False)],
        )
        rwy = box(-150.0, -20.0, 150.0, 20.0)
        geom, reason = extract_pavement_from_vectors(
            pv=pv,
            affine_pdf_to_aeqd=(5.0, 0.0, -600.0, 0.0, 5.0, -1400.0),
            rwy_union_aeqd=rwy,
            planview_bbox_pt=(18.0, 44.0, 369.0, 549.0),
            inset_boxes_pt=[],
        )
        self.assertIsNone(geom)
        self.assertEqual(reason, "disconnected_inset_scale_mismatch")

    def test_runway_stopway_subtraction_cleanup_and_simplification_validity(self) -> None:
        # Apron covers x=[0, 100], y=[0, 100] with:
        # - micro-hole 3x3 (9 m^2 < 15 m^2 -> filled)
        # - real island hole 6x6 (36 m^2 >= 15 m^2 -> kept)
        # - tiny stray fragment 4x4 (16 m^2 < 20 m^2 -> dropped)
        # - jagged edge vertices (~0.2 m jitter) simplified at 0.50 m
        jagged_apron = Polygon(
            [
                (0.0, 0.0),
                (25.0, 0.2),
                (50.0, -0.15),
                (75.0, 0.18),
                (100.0, 0.0),
                (100.0, 100.0),
                (0.0, 100.0),
                (0.0, 0.0),
            ],
            holes=[
                [(10.0, 10.0), (13.0, 10.0), (13.0, 13.0), (10.0, 13.0), (10.0, 10.0)],
                [(60.0, 60.0), (66.0, 60.0), (66.0, 66.0), (60.0, 66.0), (60.0, 60.0)],
            ],
        )
        tiny_frag = box(120.0, 0.0, 124.0, 4.0)  # 16 m^2 < 20 m^2
        # Direct cleanup check
        cleaned = clean_pavement_polygons(MultiPolygon([jagged_apron, tiny_frag]))
        assert isinstance(cleaned, Polygon)
        self.assertEqual(len(cleaned.interiors), 1)
        self.assertAlmostEqual(Polygon(cleaned.interiors[0]).area, 36.0, places=2)

        # Full pipeline check with runway & stopway subtraction + 0.50 m simplification + 2500 m clip
        far_swatch = box(3000.0, 0.0, 3020.0, 20.0)
        pv = PdfPageVectors(
            width_pt=4000.0,
            height_pt=1000.0,
            rotation_deg=0,
            mediabox=(0.0, 0.0, 4000.0, 1000.0),
            fills=[
                FilledPath(geom=jagged_apron, color=(0.812, 0.812, 0.812), fill_rule="evenodd", has_curve=False),
                FilledPath(geom=tiny_frag, color=(0.812, 0.812, 0.812), fill_rule="evenodd", has_curve=False),
                FilledPath(geom=far_swatch, color=(0.812, 0.812, 0.812), fill_rule="evenodd", has_curve=False),
            ],
        )
        rwy = box(-100.0, 80.0, 100.0, 120.0)  # overlaps top 20 m strip of apron
        stopway = box(0.0, 70.0, 20.0, 80.0)  # overlaps 20x10 = 200 m^2 corner
        geom, reason = extract_pavement_from_vectors(
            pv=pv,
            affine_pdf_to_aeqd=(1.0, 0.0, 0.0, 0.0, 1.0, 0.0),
            rwy_union_aeqd=rwy,
            planview_bbox_pt=(-200.0, -200.0, 3500.0, 500.0),
            stopways_aeqd=stopway,
            simplify_tol_m=0.50,
        )
        self.assertIsNone(reason)
        assert isinstance(geom, Polygon)
        self.assertTrue(geom.is_valid)
        # Expected area: 100*80 - 200 (stopway) - 36 (kept hole; 9 m^2 hole filled) = 7764 m^2.
        self.assertAlmostEqual(geom.area, 7764.0, delta=30.0)
        self.assertEqual(len(geom.interiors), 1)
        # Simplification collapses the 0.2 m jitter vertices along the bottom edge.
        self.assertLessEqual(len(geom.exterior.coords), 7)

    def test_clean_pavement_flattens_nested_geometry_collections(self) -> None:
        from shapely.geometry import GeometryCollection

        nested = GeometryCollection([MultiPolygon([box(0.0, 0.0, 10.0, 10.0)]), LineString([(0.0, 0.0), (5.0, 5.0)])])
        cleaned = clean_pavement_polygons(nested)
        assert isinstance(cleaned, Polygon)
        self.assertAlmostEqual(cleaned.area, 100.0, places=2)


if __name__ == "__main__":
    unittest.main()
