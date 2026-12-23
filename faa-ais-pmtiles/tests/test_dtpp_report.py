"""Unit tests for the FAA d-TPP alignment report generator."""

from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from src.dtpp import DTPP_MANIFEST_NAME
from src.dtpp.report import _cycle_to_iso_date, build_dtpp_report, generate_report_markdown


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
        self.assertIn("![d-TPP alignment examples](reports/dtpp_alignment_examples.png)", md)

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


if __name__ == "__main__":
    unittest.main()
