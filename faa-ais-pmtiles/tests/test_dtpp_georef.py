"""Unit tests for FAA d-TPP cycle math, metafile parsing, PDF stream walker, and zero-OCR georeferencer."""

from __future__ import annotations

import datetime
import hashlib
import io
import math
import tempfile
import unittest
from pathlib import Path

from pypdf import PdfWriter
from pypdf.generic import ArrayObject, DecodedStreamObject, DictionaryObject, FloatObject, NameObject
from shapely.geometry import LineString, MultiPolygon, Polygon

from src.dtpp.fetch import (
    date_to_afd_token,
    date_to_dtpp_cycle,
    get_afd_candidate_dates,
    get_dtpp_cycle_candidates,
    parse_apd_metafile,
    select_apd_records,
)
from src.dtpp.georef import (
    AirportRef,
    RefRunway,
    apply_affine_pt,
    detect_inset_boxes,
    extract_graticule_text_labels,
    georeference_apd,
)
from src.dtpp.pdf_stream import FilledPath, PdfPageVectors, StrokedPath, TextSpan, extract_page_vectors


def _make_pdf_bytes(
    content_stream: str,
    width: float = 387.36,
    height: float = 594.0,
    rotation: int = 0,
    form_xobjects: dict[str, tuple[str, list[float] | None]] | None = None,
) -> bytes:
    writer = PdfWriter()
    page = writer.add_blank_page(width=width, height=height)
    if rotation:
        page.rotate(rotation)
    cs = DecodedStreamObject()
    cs.set_data(content_stream.encode("latin1"))
    page[NameObject("/Contents")] = writer._add_object(cs)
    if form_xobjects:
        xo_dict = DictionaryObject()
        for name, (form_data, matrix) in form_xobjects.items():
            fo = DecodedStreamObject()
            fo.set_data(form_data.encode("latin1"))
            fo[NameObject("/Type")] = NameObject("/XObject")
            fo[NameObject("/Subtype")] = NameObject("/Form")
            fo[NameObject("/BBox")] = ArrayObject([FloatObject(0), FloatObject(0), FloatObject(width), FloatObject(height)])
            if matrix is not None:
                fo[NameObject("/Matrix")] = ArrayObject([FloatObject(v) for v in matrix])
            xo_dict[NameObject(f"/{name}")] = writer._add_object(fo)
        res = DictionaryObject()
        res[NameObject("/XObject")] = xo_dict
        page[NameObject("/Resources")] = res
    buf = io.BytesIO()
    writer.write(buf)
    return buf.getvalue()


def _rect_path_ops(x0: float, y0: float, x1: float, y1: float) -> str:
    return f"{x0:.3f} {y0:.3f} m {x1:.3f} {y0:.3f} l {x1:.3f} {y1:.3f} l {x0:.3f} {y1:.3f} l h"


def _poly_fill_ops(poly: Polygon, op: str = "f*") -> str:
    parts: list[str] = []
    for ring in [poly.exterior, *poly.interiors]:
        coords = list(ring.coords)[:-1]
        if len(coords) < 3:
            continue
        parts.append(f"{coords[0][0]:.3f} {coords[0][1]:.3f} m")
        for x, y in coords[1:]:
            parts.append(f"{x:.3f} {y:.3f} l")
    parts.append(op)
    return " ".join(parts)


def _build_synthetic_airport_pdf(
    runway_polys_aeqd: list[Polygon],
    scale_m_per_pt: float,
    origin_pdf: tuple[float, float] = (193.0, 297.0),
    neatline: tuple[float, float, float, float] = (18.0, 44.7, 369.3, 549.1),
    extra_ops: str = "",
    rot_deg: float = 0.0,
    anisotropy_x: float = 1.0,
) -> bytes:
    rad = math.radians(-rot_deg)
    cos_r, sin_r = math.cos(rad), math.sin(rad)

    def to_pdf(x_m: float, y_m: float) -> tuple[float, float]:
        ux = x_m / (scale_m_per_pt * anisotropy_x)
        uy = y_m / scale_m_per_pt
        return (origin_pdf[0] + cos_r * ux - sin_r * uy, origin_pdf[1] + sin_r * ux + cos_r * uy)

    ops = [
        "0 0 0 RG 0.39 w",
        _rect_path_ops(*neatline) + " S",
        "0 0 0 rg",
    ]
    for poly_m in runway_polys_aeqd:
        pts_pdf = [to_pdf(x, y) for x, y in poly_m.exterior.coords]
        ops.append(_poly_fill_ops(Polygon(pts_pdf), op="f*"))
    if extra_ops:
        ops.append(extra_ops)
    return _make_pdf_bytes("\n".join(ops))


def _make_airport_ref(
    airport_id: str, rwys: list[tuple[str, str, str, Polygon, tuple[float, float], tuple[float, float], float, float]]
) -> AirportRef:
    import shapely

    ref_rwys = [
        RefRunway(
            runway_id=rid,
            end1_label=e1,
            end2_label=e2,
            p1=p1,
            p2=p2,
            width_m=w,
            length_m=ln,
            poly_aeqd=poly,
        )
        for rid, e1, e2, poly, p1, p2, w, ln in rwys
    ]
    return AirportRef(
        airport_id=airport_id,
        lon0=-122.0,
        lat0=37.5,
        runways=ref_rwys,
        rwy_union_aeqd=shapely.union_all([r.poly_aeqd for r in ref_rwys]),
        max_rwy_len_m=max(r.length_m for r in ref_rwys),
    )


class TestDtppCycleAndMetafile(unittest.TestCase):
    def test_dtpp_cycle_codes_and_candidates(self) -> None:
        self.assertEqual(date_to_dtpp_cycle(datetime.date(2024, 1, 25)), "2401")
        self.assertEqual(date_to_dtpp_cycle(datetime.date(2024, 3, 21)), "2403")
        self.assertEqual(date_to_dtpp_cycle(datetime.date(2024, 12, 26)), "2413")
        self.assertEqual(date_to_dtpp_cycle(datetime.date(2026, 1, 22)), "2601")
        self.assertEqual(date_to_dtpp_cycle(datetime.date(2026, 11, 26)), "2612")
        self.assertEqual(date_to_dtpp_cycle(datetime.date(2026, 12, 24)), "2613")
        self.assertEqual(date_to_dtpp_cycle(datetime.date(2020, 12, 31)), "2014")

        cands_23 = get_dtpp_cycle_candidates(datetime.date(2026, 12, 23))
        self.assertEqual(cands_23, [("2612", datetime.date(2026, 11, 26)), ("2611", datetime.date(2026, 10, 29))])
        cands_24 = get_dtpp_cycle_candidates(datetime.date(2026, 12, 24))
        self.assertEqual(cands_24, [("2613", datetime.date(2026, 12, 24)), ("2612", datetime.date(2026, 11, 26))])

    def test_afd_odd_28day_cycle_fallback_order(self) -> None:
        # 2026-11-26 (2612) sits between 56-day Chart Supplements (29oct2026 and 24dec2026).
        order = [tok for tok, _d in get_afd_candidate_dates(datetime.date(2026, 11, 26))]
        self.assertEqual(order, ["26nov2026", "29oct2026", "24dec2026", "01oct2026"])
        self.assertEqual(date_to_afd_token(datetime.date(2026, 12, 24)), "24dec2026")

    def test_parse_metafile_filters_delete_this_and_selects_primary_diagram(self) -> None:
        xml = b"""<?xml version="1.0" encoding="utf-8"?>
<digital_tpp cycle="2612">
  <state_code ID="CA" state_fullname="CALIFORNIA">
    <city_name ID="OAKLAND">
      <airport_name ID="OAKLAND INTL" military="N" apt_ident="OAK" icao_ident="KOAK" alnum="00294">
        <record>
          <chart_code>APD</chart_code><chart_name>AIRPORT DIAGRAM</chart_name>
          <pdf_name>00294AD.PDF</pdf_name><useraction></useraction>
        </record>
        <record>
          <chart_code>APD</chart_code><chart_name>BAD</chart_name>
          <pdf_name>DELETE_THIS.PDF</pdf_name><useraction></useraction>
        </record>
        <record>
          <chart_code>IAP</chart_code><chart_name>ILS 30</chart_name>
          <pdf_name>00294I30.PDF</pdf_name><useraction></useraction>
        </record>
      </airport_name>
      <airport_name ID="EDWARDS" military="M" apt_ident="EDW" icao_ident="KEDW" alnum="00500">
        <record>
          <chart_code>APD</chart_code><chart_name>AIRPORT DIAGRAM (ROGERS LAKEBED)</chart_name>
          <pdf_name>00500ADROGERS.PDF</pdf_name><useraction></useraction>
        </record>
        <record>
          <chart_code>APD</chart_code><chart_name>AIRPORT DIAGRAM</chart_name>
          <pdf_name>00500AD.PDF</pdf_name><useraction></useraction>
        </record>
      </airport_name>
      <airport_name ID="GHOST" military="N" apt_ident="GHO" icao_ident="KGHO" alnum="99999">
        <record>
          <chart_code>APD</chart_code><chart_name>AIRPORT DIAGRAM</chart_name>
          <pdf_name>99999AD.PDF</pdf_name><useraction>D</useraction>
        </record>
      </airport_name>
    </city_name>
  </state_code>
</digital_tpp>"""
        cycle, recs = parse_apd_metafile(xml, alias_to_canonical={"OAK": "KOAK", "EDW": "KEDW"})
        self.assertEqual(cycle, "2612")
        self.assertEqual([r["airport_id"] for r in recs], ["KEDW", "KOAK"])
        self.assertEqual(recs[0]["pdf_name"], "00500AD.PDF")
        self.assertEqual(recs[1]["pdf_name"], "00294AD.PDF")

    def test_selective_union_filters_am_hubs_and_non_hotspot_military(self) -> None:
        recs = [
            {"airport_id": "KOAK", "icao_ident": "KOAK", "apt_ident": "OAK", "military": "N", "pdf_name": "00294AD.PDF"},
            {"airport_id": "KLAX", "icao_ident": "KLAX", "apt_ident": "LAX", "military": "N", "pdf_name": "00237AD.PDF"},
            {"airport_id": "KDEN", "icao_ident": "KDEN", "apt_ident": "DEN", "military": "N", "pdf_name": "09077AD.PDF"},
            {"airport_id": "KEDW", "icao_ident": "KEDW", "apt_ident": "EDW", "military": "M", "pdf_name": "00500AD.PDF"},
            {"airport_id": "KNUQ", "icao_ident": "KNUQ", "apt_ident": "NUQ", "military": "M", "pdf_name": "00410AD.PDF"},
        ]
        sel = select_apd_records(
            recs,
            am_pavement_airports={"KLAX", "KDEN"},
            am_hotspot_airports={"KLAX"},
            hotspot_airports={"KOAK", "KLAX", "KDEN", "KEDW"},
        )
        self.assertEqual([r["airport_id"] for r in sel], ["KOAK", "KDEN", "KEDW"])
        sel_all_civil = select_apd_records(
            recs,
            am_pavement_airports={"KLAX", "KDEN"},
            am_hotspot_airports={"KLAX"},
            hotspot_airports={"KOAK", "KLAX", "KDEN", "KEDW"},
            include_all_civil=True,
        )
        self.assertEqual([r["airport_id"] for r in sel_all_civil], ["KOAK", "KLAX", "KDEN", "KEDW"])


class TestPdfStreamWalker(unittest.TestCase):
    def test_evenodd_hole_carving_without_h_operator(self) -> None:
        # Outer 100x100 square and inner 40x40 hole, both closed implicitly by `f*` with NO `h`.
        ops = "0.812 0.812 0.812 rg 10 10 m 110 10 l 110 110 l 10 110 l 40 40 m 80 40 l 80 80 l 40 80 l f*"
        pv = extract_page_vectors(_make_pdf_bytes(ops))
        self.assertEqual(len(pv.fills), 1)
        poly = pv.fills[0].geom
        self.assertIsInstance(poly, Polygon)
        self.assertEqual(len(poly.interiors), 1)
        self.assertAlmostEqual(poly.area, 10000.0 - 1600.0, places=2)
        self.assertEqual(pv.fills[0].fill_rule, "evenodd")

    def test_nonzero_winding_respects_orientation(self) -> None:
        # Outer CCW (+), hole CW (-) -> carved; inner CCW (+) same as outer -> stays filled!
        ops = (
            "0.5 g "
            "0 0 m 100 0 l 100 100 l 0 100 l "  # outer CCW (+10000)
            "10 10 m 10 40 l 40 40 l 40 10 l "  # CW hole (-900)
            "60 60 m 80 60 l 80 80 l 60 80 l "  # CCW double-wound (+400, NOT carved)
            "f"
        )
        pv = extract_page_vectors(_make_pdf_bytes(ops))
        self.assertEqual(len(pv.fills), 1)
        poly = pv.fills[0].geom
        self.assertAlmostEqual(poly.area, 10000.0 - 900.0, places=2)

    def test_form_xobject_matrix_bezier_and_colorspaces(self) -> None:
        # Form XObject with translation (20, 30), CMYK color (0, 1, 1, 0 -> pure red), and cubic Bézier arc.
        form = "0 1 1 0 K 2 w 0 0 m 0 20 20 20 20 0 c S"
        main = "q 1 0 0 1 5 5 cm /Fm0 Do Q"
        pdf_bytes = _make_pdf_bytes(main, form_xobjects={"Fm0": (form, [1, 0, 0, 1, 20, 30])})
        pv = extract_page_vectors(pdf_bytes)
        self.assertEqual(len(pv.strokes), 1)
        st = pv.strokes[0]
        self.assertTrue(st.has_curve)
        self.assertAlmostEqual(st.color[0], 1.0, places=3)
        self.assertAlmostEqual(st.color[1], 0.0, places=3)
        self.assertAlmostEqual(st.color[2], 0.0, places=3)
        x0, y0, x1, y1 = st.geom.bounds
        self.assertAlmostEqual(x0, 25.0, places=2)
        self.assertAlmostEqual(y0, 35.0, places=2)
        self.assertAlmostEqual(x1, 45.0, places=2)
        self.assertGreater(y1, 49.5)  # peak of cubic Bézier at t=0.5 is y=35+15=50.0


class TestInsetMaskAndGeoref(unittest.TestCase):
    def test_detect_inset_boxes_separates_real_inset_from_see_inset_and_legend(self) -> None:
        pv = PdfPageVectors(width_pt=387.36, height_pt=594.0, rotation_deg=0, mediabox=(0.0, 0.0, 387.36, 594.0))
        # Outer neatline
        pv.strokes.append(
            StrokedPath(LineString([(18, 44.7), (369.3, 44.7), (369.3, 549.1), (18, 549.1), (18, 44.7)]), (0, 0, 0), 0.39, False, False)
        )
        # Real magnified inset containing gray pavement
        pv.strokes.append(
            StrokedPath(LineString([(220, 400), (350, 400), (350, 530), (220, 530), (220, 400)]), (0, 0, 0), 0.39, False, False)
        )
        pv.fills.append(FilledPath(Polygon([(240, 420), (300, 420), (300, 470), (240, 470)]), (0.812, 0.812, 0.812), "evenodd", False))
        # Source "SEE INSET" callout box on main diagram (must NOT be masked!)
        pv.strokes.append(
            StrokedPath(LineString([(150, 200), (210, 200), (210, 260), (150, 260), (150, 200)]), (0, 0, 0), 0.39, False, False)
        )
        pv.fills.append(FilledPath(Polygon([(160, 210), (200, 210), (200, 250), (160, 250)]), (0.812, 0.812, 0.812), "evenodd", False))
        pv.text_spans.append(TextSpan(180, 230, "SEE INSET", 0.0, 6.0))
        # Legend box (no gray fill, no amber curve)
        pv.strokes.append(StrokedPath(LineString([(25, 60), (100, 60), (100, 140), (25, 140), (25, 60)]), (0, 0, 0), 0.39, False, False))
        pv.text_spans.append(TextSpan(50, 100, "LEGEND", 0.0, 6.0))

        neat, insets, warn = detect_inset_boxes(pv)
        self.assertEqual(neat, (18.0, 44.7, 369.3, 549.1))
        self.assertEqual(insets, [(220.0, 400.0, 350.0, 530.0)])
        self.assertFalse(warn)

        # Warning triggers if text mentions "NOT TO SCALE" with 0 detected insets.
        pv_warn = PdfPageVectors(width_pt=387.36, height_pt=594.0, rotation_deg=0, mediabox=(0.0, 0.0, 387.36, 594.0))
        pv_warn.strokes.append(pv.strokes[0])
        pv_warn.text_spans.append(TextSpan(100, 100, "NOT TO SCALE", 0.0, 8.0))
        _neat2, insets2, warn2 = detect_inset_boxes(pv_warn)
        self.assertEqual(insets2, [])
        self.assertTrue(warn2)

    def test_split_graticule_text_tokens_join_within_14pt(self) -> None:
        pv = PdfPageVectors(width_pt=387.36, height_pt=594.0, rotation_deg=0, mediabox=(0.0, 0.0, 387.36, 594.0))
        pv.text_spans.extend(
            [
                TextSpan(112.0, 53.6, "122°", 0.0, 6.0),
                TextSpan(123.5, 53.6, "07'W", 0.0, 6.0),
                TextSpan(320.5, 245.5, "37°27.5'N", 0.0, 6.0),
            ]
        )
        from src.dtpp.georef import GraticuleSegment

        hairlines = [
            GraticuleSegment((126.9, 44.7), (126.9, 55.0), 90.0, 10.3),
            GraticuleSegment((340.0, 247.8), (369.3, 247.8), 0.0, 29.3),
        ]
        lats, lons = extract_graticule_text_labels(pv, hairlines, (18.0, 44.7, 369.3, 549.1))
        self.assertEqual(len(lats), 1)
        self.assertAlmostEqual(lats[0][0], 37.0 + 27.5 / 60.0, places=5)
        self.assertAlmostEqual(lats[0][1], 247.8, places=2)
        self.assertEqual(len(lons), 1)
        self.assertAlmostEqual(lons[0][0], -(122.0 + 7.0 / 60.0), places=5)
        self.assertAlmostEqual(lons[0][1], 126.9, places=2)

    def test_intersecting_x_runway_with_knockout_gap_georefs_and_schema(self) -> None:
        # KSEE/KGRB/KMSN-style asymmetric intersecting X-shaped runway union with a 30 pt collinear knockout gap.
        r1 = LineString([(-900.0, -300.0), (900.0, 300.0)]).buffer(22.5, cap_style="flat", join_style="mitre")
        r2 = LineString([(-650.0, 250.0), (200.0, -650.0)]).buffer(18.0, cap_style="flat", join_style="mitre")
        ref = _make_airport_ref(
            "KXXX",
            [
                ("07/25", "07", "25", r1, (-900.0, -300.0), (900.0, 300.0), 45.0, 1897.4),
                ("13/31", "13", "31", r2, (-650.0, 250.0), (200.0, -650.0), 36.0, 1237.9),
            ],
        )
        # Union X-shape + punch a 240 m (= 30 pt at 8 m/pt) knockout gap along runway 07/25 east of the crossing.
        gap_box = Polygon([(260, -20), (500, -20), (500, 280), (260, 280)])
        r1_gapped = r1.difference(gap_box)
        merged = r1_gapped.union(r2)
        assert isinstance(merged, (Polygon, MultiPolygon))
        polys_to_draw = [merged] if isinstance(merged, Polygon) else list(merged.geoms)
        pdf_bytes = _build_synthetic_airport_pdf(polys_to_draw, scale_m_per_pt=8.0, rot_deg=0.0)

        with tempfile.TemporaryDirectory() as td:
            pdf_p = Path(td) / "99999AD.PDF"
            pdf_p.write_bytes(pdf_bytes)
            res = georeference_apd(pdf_p, "KXXX", "2612", ref, osm_pts=[])

        self.assertTrue(res["verified"], res["reject_reason"])
        self.assertEqual(res["verification_method"], "raw")
        self.assertIsNone(res["width_normalized_iou"])
        self.assertIsNone(res["reject_reason"])
        self.assertGreaterEqual(res["runway_iou"], 0.90)
        self.assertLessEqual(res["median_edge_err_m"], 1.5)
        self.assertAlmostEqual(res["scale_m_per_pt"], 8.0, delta=0.1)
        self.assertEqual(res["pdf_sha256"], hashlib.sha256(pdf_bytes).hexdigest())
        for key in (
            "cycle",
            "pdf_name",
            "pdf_sha256",
            "page_mediabox",
            "planview_bbox_pt",
            "inset_boxes_pt",
            "lon0",
            "lat0",
            "affine_pdf_to_aeqd",
            "affine_aeqd_to_pdf",
            "scale_m_per_pt",
            "rotation_deg",
            "runway_iou",
            "median_edge_err_m",
            "graticule_snapped_count",
            "verified",
            "verification_method",
            "width_normalized_iou",
            "reject_reason",
            "has_unmasked_inset_warning",
        ):
            self.assertIn(key, res)
        # Round-trip inverse check.
        m = tuple(res["affine_pdf_to_aeqd"])
        inv = tuple(res["affine_aeqd_to_pdf"])
        ax, ay = apply_affine_pt(m, 150.0, 260.0)
        bx, by = apply_affine_pt(inv, ax, ay)
        self.assertAlmostEqual(bx, 150.0, places=3)
        self.assertAlmostEqual(by, 260.0, places=3)

    def test_single_runway_180_symmetry_fails_closed_and_breaks_with_north_arrow(self) -> None:
        r1 = LineString([(-450.0, -200.0), (450.0, 200.0)]).buffer(15.0, cap_style="flat", join_style="mitre")
        ref = _make_airport_ref(
            "KONE",
            [("06/24", "06", "24", r1, (-450.0, -200.0), (450.0, 200.0), 30.0, 984.9)],
        )
        # Bare single runway with zero text, no north arrow, no graticules, no ramp -> MUST FAIL CLOSED!
        bare_pdf = _build_synthetic_airport_pdf([r1], scale_m_per_pt=5.0, rot_deg=0.0)
        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / "00001AD.PDF"
            p.write_bytes(bare_pdf)
            res_ambig = georeference_apd(p, "KONE", "2612", ref, osm_pts=[])
        self.assertFalse(res_ambig["verified"])
        self.assertEqual(res_ambig["reject_reason"], "ambiguous_180_symmetry")

        # Adding a north arrow pointing up (+Y) resolves 180° symmetry!
        arrow_ops = "0 0 0 RG 0.5 w 60 400 m 60 440 l S 0 0 0 rg 57 438 m 63 438 l 60 448 l f"
        na_pdf = _build_synthetic_airport_pdf([r1], scale_m_per_pt=5.0, rot_deg=0.0, extra_ops=arrow_ops)
        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / "00002AD.PDF"
            p.write_bytes(na_pdf)
            res_na = georeference_apd(p, "KONE", "2612", ref, osm_pts=[])
        self.assertTrue(res_na["verified"], res_na["reject_reason"])
        self.assertAlmostEqual(res_na["rotation_deg"], 0.0, delta=0.5)

    def test_distorted_non_scale_sketch_is_rejected(self) -> None:
        r1 = LineString([(-800.0, 0.0), (800.0, 0.0)]).buffer(22.5, cap_style="flat", join_style="mitre")
        r2 = LineString([(-350.0, -300.0), (-350.0, 900.0)]).buffer(22.5, cap_style="flat", join_style="mitre")
        ref = _make_airport_ref(
            "KSKT",
            [
                ("09/27", "09", "27", r1, (-800.0, 0.0), (800.0, 0.0), 45.0, 1600.0),
                ("18/36", "18", "36", r2, (-350.0, -300.0), (-350.0, 900.0), 45.0, 1200.0),
            ],
        )
        # 40% anisotropic distortion simulates a non-to-scale sketch.
        arrow_ops = "0 0 0 RG 0.5 w 60 400 m 60 440 l S 0 0 0 rg 57 438 m 63 438 l 60 448 l f"
        bad_pdf = _build_synthetic_airport_pdf([r1, r2], scale_m_per_pt=8.0, anisotropy_x=1.40, extra_ops=arrow_ops)
        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / "00003AD.PDF"
            p.write_bytes(bad_pdf)
            res = georeference_apd(p, "KSKT", "2612", ref, osm_pts=[])
        self.assertFalse(res["verified"])
        self.assertIn(res["reject_reason"], {"anisotropy_exceeded", "low_runway_iou", "high_edge_error", "unmatched_runway_geometry"})

    def test_metafile_rejects_bad_pdf_names_and_dtd_entities(self) -> None:
        xml_bad_names = b"""<digital_tpp cycle="2612">
          <state_code ID="CA"><city_name ID="OAK">
            <airport_name ID="METRO OAKLAND" military="N" apt_ident="OAK" icao_ident="KOAK">
              <record><chart_code>APD</chart_code><chart_name>AIRPORT DIAGRAM</chart_name><pdf_name>../evil.pdf</pdf_name></record>
              <record><chart_code>APD</chart_code><chart_name>AIRPORT DIAGRAM</chart_name><pdf_name>sub/001.pdf</pdf_name></record>
              <record><chart_code>APD</chart_code><chart_name>AIRPORT DIAGRAM</chart_name><pdf_name>001..AD.PDF</pdf_name></record>
              <record><chart_code>APD</chart_code><chart_name>AIRPORT DIAGRAM</chart_name><pdf_name>bad name.pdf</pdf_name></record>
              <record><chart_code>APD</chart_code><chart_name>AIRPORT DIAGRAM</chart_name><pdf_name>00001AD.PDF</pdf_name></record>
            </airport_name>
          </city_name></state_code>
        </digital_tpp>"""
        cycle, recs = parse_apd_metafile(xml_bad_names)
        self.assertEqual(cycle, "2612")
        self.assertEqual([r["pdf_name"] for r in recs], ["00001AD.PDF"])

        xml_entity = b'<!DOCTYPE x [<!ENTITY foo "bar">]><digital_tpp cycle="2612"></digital_tpp>'
        with self.assertRaises(ValueError):
            parse_apd_metafile(xml_entity)

    def test_bowtie_subpath_keeps_all_valid_parts(self) -> None:
        from src.dtpp.pdf_stream import _build_filled_geometry

        # Asymmetric self-intersecting bowtie: crossing at (10, 20/3), left lobe = 50, right lobe = 200, net signed area != 0.
        bowtie = [(0.0, 0.0), (30.0, 20.0), (30.0, 0.0), (0.0, 10.0)]
        geom = _build_filled_geometry([(bowtie, True)], fill_rule="evenodd")
        self.assertIsNotNone(geom)
        self.assertIsInstance(geom, MultiPolygon)
        self.assertEqual(len(geom.geoms), 2)
        self.assertAlmostEqual(geom.area, 250.0, places=3)

        geom_nz = _build_filled_geometry([(bowtie, True)], fill_rule="nonzero")
        self.assertIsNotNone(geom_nz)
        self.assertIsInstance(geom_nz, MultiPolygon)
        self.assertEqual(len(geom_nz.geoms), 2)
        self.assertAlmostEqual(geom_nz.area, 250.0, places=3)

    def test_georef_batch_skips_empty_pdf_name(self) -> None:
        import json

        from src.dtpp import DTPP_MANIFEST_NAME
        from src.dtpp.georef import run_georef_batch

        with tempfile.TemporaryDirectory() as td:
            cache = Path(td)
            (cache / "pdfs").mkdir()
            (cache / DTPP_MANIFEST_NAME).write_text(
                json.dumps({"cycle": "2612", "records": [{"airport_id": "KZZZ", "pdf_name": ""}]}),
                encoding="utf-8",
            )
            rwy_p = cache / "runways.geojsonl"
            rwy_p.write_text("", encoding="utf-8")
            out_p = cache / "dtpp_georef.json"
            res = run_georef_batch(cache_dir=cache, runways_path=rwy_p, output_path=out_p, max_workers=1)
        self.assertEqual(res, {})

    def test_wave1_regex_rotated_extent_and_width_normalized_pass(self) -> None:
        from src.dtpp.georef import (
            _LATLON_TOKEN_RE,
            _check_extent_sanity,
            _check_width_normalized_pass,
            _score_graticule_text_err,
            load_runway_refs,
        )

        # PGUM-style coordinate string: trailing hemisphere letter must not steal next token's E.
        matches = list(_LATLON_TOKEN_RE.finditer("N 13°29'38.1\"  E 144°48'32.3\""))
        self.assertEqual(len(matches), 0)  # leading N/E format does not steal 'E'
        matches_std = list(_LATLON_TOKEN_RE.finditer("37°27'30\"N  122°07'00\"W"))
        self.assertEqual([(m.group(4)) for m in matches_std], ["N", "W"])

        # Rotated landscape plate (rot = 90°): _score_graticule_text_err returns None instead of wrong axis.
        m_rot90 = (0.0, -5.0, 0.0, 5.0, 0.0, 0.0)
        self.assertIsNone(_score_graticule_text_err([(37.5, 100.0)], [(-122.0, 200.0)], m_rot90, (0, 0, 300, 400), -122.0, 37.5))

        # Diagonal extent sanity (KSUN-style): span_x = span_y = 2000 m, diag = 2828 m > 1.02 * 2500 m.
        r_diag = LineString([(-1000.0, -750.0), (1000.0, 750.0)]).buffer(15.0, cap_style="flat", join_style="mitre")
        ref_diag = _make_airport_ref("KDIAG", [("05/23", "05", "23", r_diag, (-1000.0, -750.0), (1000.0, 750.0), 30.0, 2500.0)])
        m_id = (10.0, 0.0, -1000.0, 0.0, 10.0, -1000.0)
        self.assertTrue(_check_extent_sanity((0.0, 0.0, 200.0, 200.0), m_id, ref_diag))

        # Soft 'S' runway exclusion in load_runway_refs.
        import json

        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / "runways.geojsonl"
            ft = {
                "type": "Feature",
                "properties": {
                    "airport_id": "PALH",
                    "runway_id": "14/32",
                    "surface_type": "S",
                    "end1_label": "14",
                    "end2_label": "32",
                },
                "geometry": {
                    "type": "Polygon",
                    "coordinates": [[[-149.99, 61.18], [-149.98, 61.18], [-149.98, 61.181], [-149.99, 61.181], [-149.99, 61.18]]],
                },
            }
            p.write_text(json.dumps(ft) + "\n", encoding="utf-8")
            self.assertEqual(load_runway_refs(p), {})

        # Width-normalized pass accepts exact centerline with cartographically widened ribbon, rejects shifted one.
        from src.dtpp.georef import PdfRunwayRibbon

        r_wn = LineString([(-500.0, 0.0), (500.0, 0.0)]).buffer(15.0, cap_style="flat", join_style="mitre")
        ref_wn = _make_airport_ref("KWN", [("09/27", "09", "27", r_wn, (-500.0, 0.0), (500.0, 0.0), 30.0, 1000.0)])
        good_rib = PdfRunwayRibbon(p1=(-100.0, 0.0), p2=(100.0, 0.0), width_pt=12.0, length_pt=200.0, angle_deg=0.0, edge_support_pt=400.0)
        bad_rib = PdfRunwayRibbon(p1=(-100.0, 5.0), p2=(100.0, 5.0), width_pt=12.0, length_pt=200.0, angle_deg=0.0, edge_support_pt=400.0)
        ok, wn_iou = _check_width_normalized_pass([good_rib], (5.0, 0.0, 0.0, 0.0, 5.0, 0.0), ref_wn)
        self.assertTrue(ok)
        self.assertGreaterEqual(wn_iou, 0.99)
        bad_ok, _bad_iou = _check_width_normalized_pass([bad_rib], (5.0, 0.0, 0.0, 0.0, 5.0, 0.0), ref_wn)
        self.assertFalse(bad_ok)


if __name__ == "__main__":
    unittest.main()
