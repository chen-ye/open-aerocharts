"""Unit tests for the FAA d-TPP alignment report generator."""

from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from shapely.geometry import LineString, Point, Polygon, box

from src.diagrams import project_from_aeqd
from src.dtpp import DTPP_MANIFEST_NAME
from src.dtpp.report import (
    _cycle_to_iso_date,
    _filter_airport_osm_geometry,
    build_dtpp_report,
    classify_defect_bucket,
    compute_disagreement_metrics,
    generate_report_markdown,
)


class TestDtppReport(unittest.TestCase):
    def test_cycle_to_iso_date_is_deterministic(self) -> None:
        self.assertEqual(_cycle_to_iso_date("2401"), "2024-01-25")
        self.assertEqual(_cycle_to_iso_date("2612"), "2026-11-26")
        self.assertEqual(_cycle_to_iso_date("2613"), "2026-12-24")
        self.assertEqual(_cycle_to_iso_date(None), "unknown")

    def test_generate_report_markdown_sections_and_warnings(self) -> None:
        manifest = {
            "cycle": "2612",
            "afd_token": "29oct2026",
            "total_apd_records": 923,
            "selected_count": 3,
        }
        georef = {
            "KWJF": {
                "cycle": "2612",
                "verified": True,
                "reject_reason": None,
                "runway_iou": 0.96,
                "median_edge_err_m": 0.30,
                "osm_taxiway_frac2": 0.98,
                "osm_taxiway_out2_m": 50.0,
            },
            "KWRN": {
                "cycle": "2612",
                "verified": True,
                "reject_reason": None,
                "runway_iou": 0.91,
                "median_edge_err_m": 0.60,
                "osm_taxiway_frac2": 0.62,
                "osm_taxiway_out2_m": 1800.0,
            },
            "KBAD": {
                "cycle": "2612",
                "verified": False,
                "reject_reason": "low_runway_iou",
                "runway_iou": 0.55,
                "median_edge_err_m": 4.20,
                "osm_taxiway_frac2": 0.40,
            },
        }
        md = generate_report_markdown(
            manifest=manifest,
            georef=georef,
            pavement_counts=(2, 2),
            hotspot_counts=(5, 2),
            include_examples_image=True,
        )
        self.assertIn("2612", md)
        self.assertIn("29oct2026", md)
        self.assertIn("2026-11-26", md)
        self.assertIn("## Selection & Alignment Funnel", md)
        self.assertIn("## Rejection Breakdown", md)
        self.assertIn("`low_runway_iou`", md)
        self.assertIn("`KBAD`", md)
        self.assertIn("## OSM Taxiway Centerline Containment", md)
        self.assertIn("`KWRN`", md)
        self.assertIn("![d-TPP alignment examples](dtpp_alignment_examples.png)", md)

    def test_build_dtpp_report_handles_missing_optional_files(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            cache = root / "dtpp"
            cache.mkdir()
            (cache / DTPP_MANIFEST_NAME).write_text(json.dumps({"cycle": "2612", "selected_count": 0}), encoding="utf-8")
            georef_p = root / "dtpp_georef.json"
            georef_p.write_text("{}", encoding="utf-8")
            out_p = root / "dtpp_report.md"
            res = build_dtpp_report(
                cache_dir=cache,
                georef_path=georef_p,
                hotspots_raw_path=root / "missing_hs.geojson",
                pavement_raw_path=root / "missing_pav.geojson",
                runways_path=root / "missing_rwy.geojsonl",
                report_path=out_p,
                examples_path=root / "missing.png",
                render_examples=False,
            )
            self.assertEqual(res, out_p)
            text = out_p.read_text(encoding="utf-8")
            self.assertIn("2612", text)
            self.assertNotIn("![d-TPP alignment examples]", text)

    def test_filter_excludes_neighbor_bleed_and_unpaved_taxiways(self) -> None:
        lon0, lat0 = -106.378, 31.807
        rwy_u = box(-500.0, -20.0, 500.0, 20.0)
        own_pt = Point(lon0, lat0)
        # Neighbor runway airport 2000 m north (like KELP -> KBIF).
        neighbor_pt = project_from_aeqd(Point(0.0, 2000.0), lon0, lat0)

        own_paved = project_from_aeqd(LineString([(-300.0, 60.0), (300.0, 60.0)]), lon0, lat0)
        own_unpaved = project_from_aeqd(LineString([(-300.0, 120.0), (300.0, 120.0)]), lon0, lat0)
        neighbor_bleed = project_from_aeqd(LineString([(-300.0, 1300.0), (300.0, 1300.0)]), lon0, lat0)
        outside_pv = project_from_aeqd(LineString([(900.0, 60.0), (1200.0, 60.0)]), lon0, lat0)

        tx_u, ap_u = _filter_airport_osm_geometry(
            lon0=lon0,
            lat0=lat0,
            rwy_union_aeqd=rwy_u,
            planview_bbox_pt=[0.0, 0.0, 100.0, 200.0],
            affine_pdf_to_aeqd=[16.0, 0.0, -800.0, 0.0, 16.0, -1600.0],
            own_pt_wgs=own_pt,
            neighbor_pts_wgs=[neighbor_pt],
            osm_taxiways=[
                (own_paved, {"aeroway": "taxiway", "surface": "asphalt"}),
                (own_unpaved, {"aeroway": "taxiway", "surface": "grass"}),
                (neighbor_bleed, {"aeroway": "taxiway", "surface": "concrete"}),
                (outside_pv, {"aeroway": "taxiway", "surface": "asphalt"}),
            ],
            osm_aprons=[
                (project_from_aeqd(box(-100.0, 80.0, 100.0, 160.0), lon0, lat0), {"aeroway": "apron", "surface": "asphalt"}),
                (project_from_aeqd(box(-100.0, 200.0, 100.0, 280.0), lon0, lat0), {"aeroway": "apron", "surface": "dirt"}),
                (project_from_aeqd(box(-100.0, 1200.0, 100.0, 1400.0), lon0, lat0), {"aeroway": "apron", "surface": "concrete"}),
            ],
        )
        assert tx_u is not None and ap_u is not None
        self.assertAlmostEqual(tx_u.length, 600.0, delta=1.0)
        self.assertAlmostEqual(ap_u.area, 16000.0, delta=50.0)

    def test_three_bucket_classification_geometry_and_military(self) -> None:
        rwy_u = box(-500.0, -20.0, 500.0, 20.0)
        verified_rec = {"verified": True, "runway_iou": 0.92, "median_edge_err_m": 0.8}

        # 1. joint_rigid_shift: DTPP shifted (0, -15) relative to BOTH OSM taxiway and OSM apron.
        dtpp_shift = Polygon([(-200.0, 60.0), (200.0, 60.0), (200.0, 74.0), (-200.0, 74.0)]).union(box(200.0, 60.0, 320.0, 180.0))
        osm_tx_shift = LineString([(-200.0, 82.0), (200.0, 82.0)])
        osm_ap_shift = box(200.0, 75.0, 320.0, 195.0)
        m_joint = compute_disagreement_metrics(
            dtpp_pavement_aeqd=dtpp_shift,
            rwy_union_aeqd=rwy_u,
            tx_union_aeqd=osm_tx_shift,
            apron_union_aeqd=osm_ap_shift,
        )
        self.assertGreaterEqual(m_joint["tx_f2_gain"], 0.15)
        self.assertGreaterEqual(m_joint["apron_cov_delta"], 0.02)
        self.assertEqual(classify_defect_bucket(verified_rec, m_joint), "joint_rigid_shift")

        # 2. parallel_taxiway_offset: parallel taxiway offset 15m north, while apron is already aligned.
        dtpp_par = box(-300.0, 60.0, 300.0, 72.0).union(box(-150.0, -250.0, 150.0, -80.0))
        osm_tx_par = LineString([(-300.0, 81.0), (300.0, 81.0)])
        osm_ap_par = box(-150.0, -250.0, 150.0, -80.0)
        m_par = compute_disagreement_metrics(
            dtpp_pavement_aeqd=dtpp_par,
            rwy_union_aeqd=rwy_u,
            tx_union_aeqd=osm_tx_par,
            apron_union_aeqd=osm_ap_par,
        )
        self.assertGreaterEqual(m_par["tx_f2_gain"], 0.15)
        self.assertLess(m_par["apron_cov_delta"], 0.02)
        self.assertEqual(classify_defect_bucket(verified_rec, m_par), "parallel_taxiway_offset")

        # 3. missing_in_dtpp: large absent OSM apron (>= 5000 m2) + far uncovered taxiway (d_p90 >= 50 m).
        dtpp_miss = box(-200.0, 60.0, 200.0, 140.0)
        osm_tx_miss = LineString([(-200.0, 70.0), (200.0, 70.0)]).union(LineString([(-200.0, 320.0), (200.0, 320.0)]))
        osm_ap_miss = box(-200.0, 60.0, 200.0, 140.0).union(box(-100.0, 330.0, 100.0, 430.0))
        m_miss = compute_disagreement_metrics(
            dtpp_pavement_aeqd=dtpp_miss,
            rwy_union_aeqd=rwy_u,
            tx_union_aeqd=osm_tx_miss,
            apron_union_aeqd=osm_ap_miss,
        )
        self.assertGreaterEqual(m_miss["absent_osm_apron_m2"], 5000.0)
        self.assertGreaterEqual(m_miss["d_p90_m"], 50.0)
        self.assertLess(m_miss["tx_f2_gain"], 0.12)
        self.assertEqual(classify_defect_bucket(verified_rec, m_miss), "missing_in_dtpp")

        # 4. military_no_pavement vs georef_bug.
        mil_rej = {"verified": False, "reject_reason": "low_centerline_containment", "runway_iou": 0.99, "median_edge_err_m": 0.1}
        self.assertEqual(classify_defect_bucket(mil_rej, {}, is_military_pdf=True), "military_no_pavement")
        self.assertEqual(classify_defect_bucket(mil_rej, {}, is_military_pdf=False), "georef_bug")
        wn_bug = {"verified": True, "runway_iou": 0.62, "median_edge_err_m": 4.5}
        self.assertEqual(classify_defect_bucket(wn_bug, {}, is_military_pdf=False), "georef_bug")
        wn_raw_fail = {"verified": True, "verification_method": "raw", "runway_iou": 0.62, "median_edge_err_m": 4.5}
        self.assertEqual(classify_defect_bucket(wn_raw_fail, {}, is_military_pdf=False), "georef_bug")
        wn_low = {
            "verified": True,
            "verification_method": "width_normalized",
            "width_normalized_iou": 0.80,
            "runway_iou": 0.62,
            "median_edge_err_m": 4.5,
        }
        self.assertEqual(classify_defect_bucket(wn_low, {}, is_military_pdf=False), "georef_bug")
        # Verified width-normalized records (like KPMD/KSNA) are not georef bugs,
        # and shifted ones (like KRNM/KJAN) surface in joint_rigid_shift instead.
        wn_ok = {
            "verified": True,
            "verification_method": "width_normalized",
            "width_normalized_iou": 0.9691,
            "runway_iou": 0.2487,
            "median_edge_err_m": 52.88,
        }
        self.assertIsNone(classify_defect_bucket(wn_ok, {"frac2": 0.9156, "out2_m": 800.0}, is_military_pdf=False))
        self.assertEqual(classify_defect_bucket(wn_ok, m_joint, is_military_pdf=False), "joint_rigid_shift")

    def test_report_lists_all_warnings_without_truncation(self) -> None:
        georef = {
            f"K{i:03d}": {
                "cycle": "2612",
                "verified": True,
                "reject_reason": None,
                "runway_iou": 0.95,
                "median_edge_err_m": 0.5,
                "osm_taxiway_frac2": 0.70,
                "osm_taxiway_out2_m": 1600.0,
            }
            for i in range(30)
        }
        md = generate_report_markdown(
            manifest={"cycle": "2612", "afd_token": "29oct2026", "selected_count": 30},
            georef=georef,
            pavement_counts=(30, 30),
            hotspot_counts=(0, 0),
        )
        for i in range(30):
            self.assertIn(f"`K{i:03d}`", md)

    def test_generate_report_markdown_embeds_per_airport_error_images(self) -> None:
        georef = {
            "KBAD": {
                "cycle": "2612",
                "verified": False,
                "reject_reason": "low_runway_iou",
                "runway_iou": 0.55,
                "median_edge_err_m": 4.2,
            },
            "KSHF": {
                "cycle": "2612",
                "verified": True,
                "reject_reason": None,
                "runway_iou": 0.92,
                "median_edge_err_m": 0.8,
            },
            "KPAR": {
                "cycle": "2612",
                "verified": True,
                "reject_reason": None,
                "runway_iou": 0.93,
                "median_edge_err_m": 0.7,
            },
        }
        audit_metrics = {
            "KSHF": {
                "frac2": 0.50,
                "out2_m": 1000.0,
                "tx_f2_gain": 0.25,
                "apron_cov_delta": 0.05,
                "best_shift_dx_m": -9,
                "best_shift_dy_m": 12,
            },
            "KPAR": {
                "frac2": 0.55,
                "out2_m": 900.0,
                "tx_f2_gain": 0.22,
                "apron_cov_delta": -0.01,
                "best_shift_dx_m": 6,
                "best_shift_dy_m": -3,
            },
        }
        err_imgs = {
            "KBAD": "errors/KBAD.png",
            "KSHF": "errors/KSHF.png",
            "KPAR": "errors/KPAR.png",
        }
        md = generate_report_markdown(
            manifest={"cycle": "2612", "afd_token": "29oct2026", "selected_count": 3},
            georef=georef,
            pavement_counts=(2, 2),
            hotspot_counts=(0, 0),
            error_image_rel_paths=err_imgs,
            audit_metrics=audit_metrics,
        )
        self.assertIn("[png](errors/KBAD.png)", md)
        self.assertIn("[png](errors/KSHF.png)", md)
        self.assertIn("[png](errors/KPAR.png)", md)
        self.assertIn("<details><summary>Show all 1 images</summary>", md)
        self.assertIn("![KBAD](errors/KBAD.png)", md)
        self.assertIn("![KSHF](errors/KSHF.png)", md)
        self.assertIn("![KPAR](errors/KPAR.png)", md)
        # Ensure each gallery sits inside its matching bucket section.
        georef_pos = md.index("### `georef_bug`")
        shifts_pos = md.index("### `joint_rigid_shift`")
        par_pos = md.index("### `parallel_taxiway_offset`")
        miss_pos = md.index("### `missing_in_dtpp`")
        self.assertTrue(georef_pos < md.index("![KBAD](errors/KBAD.png)") < shifts_pos)
        self.assertTrue(shifts_pos < md.index("![KSHF](errors/KSHF.png)") < par_pos)
        self.assertTrue(par_pos < md.index("![KPAR](errors/KPAR.png)") < miss_pos)


if __name__ == "__main__":
    unittest.main()
