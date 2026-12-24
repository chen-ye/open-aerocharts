import json
import os
import sys
import tempfile
import unittest
from typing import Any

import geojson
import pyproj
from shapely.geometry import LineString, Point, Polygon, mapping, shape
from shapely.ops import unary_union

# Allow importing `src.*` when running `python -m unittest` from `faa-ais-pmtiles/`
sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

from src.adds.convert import convert_am_runways, convert_am_taxiways
from src.common.utils import save_fgb
from src.diagrams import normalize_angle, project_from_aeqd, project_to_aeqd
from src.diagrams.build_surface import build_all_surface_layers
from src.runways.merge import merge_runways

_GEOD = pyproj.Geod(ellps="WGS84")


def _read_geojsonl(path: str) -> list[dict[str, Any]]:
    if not os.path.exists(path):
        return []
    out: list[dict[str, Any]] = []
    with open(path, encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if line:
                out.append(json.loads(line))
    return out


def _aeqd_geom_to_geojson(geom_aeqd: Any, lon0: float, lat0: float) -> dict[str, Any]:
    return mapping(project_from_aeqd(geom_aeqd, lon0, lat0))


def _write_fc(path: str, features: list[dict[str, Any]]) -> str:
    with open(path, "w", encoding="utf-8") as f:
        json.dump({"type": "FeatureCollection", "features": features}, f)
    return path


class TestDiagramsSurfaceSynthesis(unittest.TestCase):
    def _assert_no_empty_or_null_props(self, features: list[dict[str, Any]]) -> None:
        for ft in features:
            props = ft.get("properties", {})
            for k, v in props.items():
                self.assertIsNotNone(v, f"Null property {k} in {ft}")
                if isinstance(v, str):
                    self.assertNotEqual(v.strip(), "", f"Empty string property {k} in {ft}")

    def test_1_airport_id_non_empty_and_coded_status_invariant(self) -> None:
        """Verify ICAO_ID=None/'' falls back to FAA_ID ('Y37') and preserves FAA coded domains."""
        lon0, lat0 = -97.78077, 48.39408
        rwy_poly = _aeqd_geom_to_geojson(Polygon([(-450, -10), (450, -10), (450, 10), (-450, 10)]), lon0, lat0)
        twy_poly = _aeqd_geom_to_geojson(Polygon([(-100, 10), (-85, 10), (-85, 80), (-100, 80)]), lon0, lat0)
        apron_poly = _aeqd_geom_to_geojson(Polygon([(-140, 80), (-60, 80), (-60, 140), (-140, 140)]), lon0, lat0)
        stp_poly = _aeqd_geom_to_geojson(Polygon([(450, -10), (490, -10), (490, 10), (450, 10)]), lon0, lat0)
        ws_pt = _aeqd_geom_to_geojson(Point(50.0, 40.0), lon0, lat0)

        with tempfile.TemporaryDirectory() as tmpdir:
            airports_path = _write_fc(
                os.path.join(tmpdir, "airports.geojson"),
                [
                    {
                        "type": "Feature",
                        "geometry": {"type": "Point", "coordinates": [lon0, lat0]},
                        "properties": {
                            "id": "Y37",
                            "faa_id": "Y37",
                            "rank": 4,
                            "longest_runway": 3100,
                            "has_tower": False,
                            "surface": "H",
                        },
                    }
                ],
            )
            am_rwys_raw = _write_fc(
                os.path.join(tmpdir, "am_runways_raw.geojson"),
                [
                    {
                        "type": "Feature",
                        "geometry": rwy_poly,
                        "properties": {
                            "FAA_ID": "Y37",
                            "ICAO_ID": None,
                            "RWY_ID": "13/31",
                            "SURFACE": "1",
                            "RWY_OPER": "1",
                        },
                    },
                    {
                        "type": "Feature",
                        "geometry": rwy_poly,
                        "properties": {
                            "FAA_ID": "Y37",
                            "ICAO_ID": "   ",
                            "RWY_ID": "04/22",
                            "SURFACE": "2",
                            "RWY_OPER": "4",
                        },
                    },
                ],
            )
            am_twys_raw = _write_fc(
                os.path.join(tmpdir, "am_taxiways_raw.geojson"),
                [
                    {
                        "type": "Feature",
                        "geometry": twy_poly,
                        "properties": {"FAA_ID": "Y37", "ICAO_ID": None, "DESIGNATOR": "A", "SURFACE": "1", "TWY_OPER": "2"},
                    },
                    {
                        "type": "Feature",
                        "geometry": twy_poly,
                        "properties": {"FAA_ID": "Y37", "ICAO_ID": "", "DESIGNATOR": "B", "SURFACE": "1", "TWY_OPER": "5"},
                    },
                    {
                        "type": "Feature",
                        "geometry": twy_poly,
                        "properties": {"FAA_ID": "Y37", "ICAO_ID": None, "DESIGNATOR": "C", "SURFACE": "1", "TWY_OPER": "7"},
                    },
                ],
            )
            am_aprons_raw = _write_fc(
                os.path.join(tmpdir, "am_aprons_raw.geojson"),
                [
                    {
                        "type": "Feature",
                        "geometry": apron_poly,
                        "properties": {"FAA_ID": "Y37", "ICAO_ID": None, "DESIGNATOR": "MAIN", "SURFACE": "1", "APRON_OPER": "2"},
                    },
                    {
                        "type": "Feature",
                        "geometry": apron_poly,
                        "properties": {"FAA_ID": "Y37", "ICAO_ID": "", "DESIGNATOR": "OLD", "SURFACE": "1", "APRON_OPER": "7"},
                    },
                    {
                        "type": "Feature",
                        "geometry": apron_poly,
                        "properties": {"FAA_ID": "Y37", "ICAO_ID": None, "DESIGNATOR": "UNK", "SURFACE": "1", "APRON_OPER": "5"},
                    },
                ],
            )
            am_stopways_raw = _write_fc(
                os.path.join(tmpdir, "am_stopways_raw.geojson"),
                [
                    {
                        "type": "Feature",
                        "geometry": stp_poly,
                        "properties": {"FAA_ID": "Y37", "ICAO_ID": None, "STP_TYPE": "01", "SURFACE": "1", "RWY_END": "31"},
                    }
                ],
            )
            am_windsocks_raw = _write_fc(
                os.path.join(tmpdir, "am_windsocks_raw.geojson"),
                [
                    {
                        "type": "Feature",
                        "geometry": ws_pt,
                        "properties": {"FAA_ID": "Y37", "ICAO_ID": None, "WIND_TYPE": "Wind Cone", "LIGHTING": "YES"},
                    }
                ],
            )

            am_rwy_fgb = os.path.join(tmpdir, "am_runways.fgb")
            am_twy_fgb = os.path.join(tmpdir, "am_taxiways.fgb")
            convert_am_runways(raw_path=am_rwys_raw, output=am_rwy_fgb)
            convert_am_taxiways(raw_path=am_twys_raw, output=am_twy_fgb)

            diag_dir = os.path.join(tmpdir, "diagrams")
            merge_runways(
                cifp_path="",
                cifp_labels_path="",
                am_path=am_rwy_fgb,
                output_path=os.path.join(tmpdir, "runways.fgb"),
                output_labels_path=os.path.join(tmpdir, "runway_labels.fgb"),
                nasr_runways_path="",
                airports_path=airports_path,
                nasr_facilities_path="",
                diagrams_dir=diag_dir,
            )
            build_all_surface_layers(
                airports_path=airports_path,
                nasr_facilities_path="",
                nasr_runways_path="",
                runways_geojsonl_path=os.path.join(diag_dir, "runways.geojsonl"),
                runways_fgb_path="",
                am_aprons_path=am_aprons_raw,
                am_taxiways_path=am_twys_raw,
                am_stopways_path=am_stopways_raw,
                am_hotspots_path="",
                am_windsocks_path=am_windsocks_raw,
                am_beacons_path="",
                am_buildings_path="",
                dof_path="",
                dtpp_hotspots_path="",
                dtpp_pavement_path="",
                osm_polygons_path="",
                osm_lines_path="",
                osm_points_path="",
                diagrams_dir=diag_dir,
            )

            for layer in ("runways", "surface_pavement", "stopways", "windsocks"):
                fts = _read_geojsonl(os.path.join(diag_dir, f"{layer}.geojsonl"))
                self.assertGreater(len(fts), 0, f"Expected features in {layer}")
                self._assert_no_empty_or_null_props(fts)
                for ft in fts:
                    self.assertEqual(ft["properties"]["airport_id"], "Y37", f"Expected Y37 in {layer}")

            rwys = _read_geojsonl(os.path.join(diag_dir, "runways.geojsonl"))
            self.assertEqual({ft["properties"]["rwy_oper"] for ft in rwys}, {"1", "4"})

            pav = _read_geojsonl(os.path.join(diag_dir, "surface_pavement.geojsonl"))
            twys = [ft for ft in pav if ft["properties"]["kind"] == "taxiway"]
            aprons = [ft for ft in pav if ft["properties"]["kind"] == "apron"]
            self.assertEqual({ft["properties"]["source"] for ft in pav}, {"AM"})
            self.assertEqual({ft["properties"]["twy_oper"] for ft in twys}, {"2", "5", "7"})
            self.assertEqual({ft["properties"]["apron_oper"] for ft in aprons}, {"2", "5", "7"})

            ws = _read_geojsonl(os.path.join(diag_dir, "windsocks.geojsonl"))
            self.assertIs(ws[0]["properties"]["lit"], True)

    def test_2_per_airport_faa_over_osm_dedup_and_z11_z12_zoom_gating(self) -> None:
        """Verify 0 OSM aprons/taxiways emit for FAA AM airport KABQ, while rank<=3 vs rank>3 non-AM airports gate at Z11 vs Z12."""
        abq_lon, abq_lat = -106.608, 35.039
        pao_lon, pao_lat = -122.115, 37.461  # rank 3 non-AM
        minor_lon, minor_lat = -121.000, 38.000  # rank 5 non-AM

        with tempfile.TemporaryDirectory() as tmpdir:
            airports_path = _write_fc(
                os.path.join(tmpdir, "airports.geojson"),
                [
                    {
                        "type": "Feature",
                        "geometry": {"type": "Point", "coordinates": [abq_lon, abq_lat]},
                        "properties": {"id": "KABQ", "icao_id": "KABQ", "faa_id": "ABQ", "rank": 1, "longest_runway": 13793},
                    },
                    {
                        "type": "Feature",
                        "geometry": {"type": "Point", "coordinates": [pao_lon, pao_lat]},
                        "properties": {"id": "KPAO", "icao_id": "KPAO", "faa_id": "PAO", "rank": 3, "longest_runway": 2441},
                    },
                    {
                        "type": "Feature",
                        "geometry": {"type": "Point", "coordinates": [minor_lon, minor_lat]},
                        "properties": {"id": "1Q4", "faa_id": "1Q4", "rank": 5, "longest_runway": 2100},
                    },
                ],
            )

            nasr_rwys_path = os.path.join(tmpdir, "nasr_runways.json")
            with open(nasr_rwys_path, "w", encoding="utf-8") as f:
                json.dump(
                    {
                        "KPAO": {
                            "airport_id": "KPAO",
                            "faa_id": "PAO",
                            "icao_id": "KPAO",
                            "runways": {
                                "13/31": {
                                    "rwy_id": "13/31",
                                    "length_ft": 2441,
                                    "width_ft": 70,
                                    "surface_code": "ASPH",
                                    "edge_lights": "MIRL",
                                }
                            },
                            "ends": {
                                "13": {
                                    "rwy_id": "13/31",
                                    "rwy_end_id": "13",
                                    "end_lat": pao_lat + 0.003,
                                    "end_lon": pao_lon - 0.003,
                                    "thr_lat": pao_lat + 0.003,
                                    "thr_lon": pao_lon - 0.003,
                                    "true_alignment": 141.7,
                                    "marking_type": "BSC",
                                    "vgsi": "P2L",
                                    "als_type": "NONE",
                                    "has_rabbit": False,
                                    "reil": True,
                                    "centerline_lights": False,
                                    "tdz_lights": False,
                                    "displaced_thr_ft": 0,
                                },
                                "31": {
                                    "rwy_id": "13/31",
                                    "rwy_end_id": "31",
                                    "end_lat": pao_lat - 0.003,
                                    "end_lon": pao_lon + 0.003,
                                    "thr_lat": pao_lat - 0.003,
                                    "thr_lon": pao_lon + 0.003,
                                    "true_alignment": 321.7,
                                    "marking_type": "NPI",
                                    "vgsi": "P2L",
                                    "als_type": "NONE",
                                    "has_rabbit": False,
                                    "reil": True,
                                    "centerline_lights": False,
                                    "tdz_lights": False,
                                    "displaced_thr_ft": 0,
                                },
                            },
                        },
                        "1Q4": {
                            "airport_id": "1Q4",
                            "faa_id": "1Q4",
                            "runways": {
                                "09/27": {
                                    "rwy_id": "09/27",
                                    "length_ft": 2100,
                                    "width_ft": 50,
                                    "surface_code": "ASPH",
                                    "edge_lights": "none",
                                }
                            },
                            "ends": {
                                "09": {
                                    "rwy_id": "09/27",
                                    "rwy_end_id": "09",
                                    "end_lat": minor_lat,
                                    "end_lon": minor_lon - 0.003,
                                    "thr_lat": minor_lat,
                                    "thr_lon": minor_lon - 0.003,
                                    "true_alignment": 90.0,
                                    "marking_type": "BSC",
                                    "vgsi": "NONE",
                                    "als_type": "NONE",
                                    "has_rabbit": False,
                                    "reil": False,
                                    "centerline_lights": False,
                                    "tdz_lights": False,
                                    "displaced_thr_ft": 0,
                                },
                                "27": {
                                    "rwy_id": "09/27",
                                    "rwy_end_id": "27",
                                    "end_lat": minor_lat,
                                    "end_lon": minor_lon + 0.003,
                                    "thr_lat": minor_lat,
                                    "thr_lon": minor_lon + 0.003,
                                    "true_alignment": 270.0,
                                    "marking_type": "BSC",
                                    "vgsi": "NONE",
                                    "als_type": "NONE",
                                    "has_rabbit": False,
                                    "reil": False,
                                    "centerline_lights": False,
                                    "tdz_lights": False,
                                    "displaced_thr_ft": 0,
                                },
                            },
                        },
                    },
                    f,
                )

            am_rwys_raw = _write_fc(
                os.path.join(tmpdir, "am_runways_raw.geojson"),
                [
                    {
                        "type": "Feature",
                        "geometry": _aeqd_geom_to_geojson(Polygon([(-1500, -23), (1500, -23), (1500, 23), (-1500, 23)]), abq_lon, abq_lat),
                        "properties": {"FAA_ID": "ABQ", "ICAO_ID": "KABQ", "RWY_ID": "08/26", "SURFACE": "1", "RWY_OPER": "2"},
                    }
                ],
            )
            am_aprons_raw = _write_fc(
                os.path.join(tmpdir, "am_aprons_raw.geojson"),
                [
                    {
                        "type": "Feature",
                        "geometry": _aeqd_geom_to_geojson(Polygon([(-200, 80), (200, 80), (200, 250), (-200, 250)]), abq_lon, abq_lat),
                        "properties": {"FAA_ID": "ABQ", "ICAO_ID": "KABQ", "DESIGNATOR": "TERM", "SURFACE": "1", "APRON_OPER": "2"},
                    }
                ],
            )
            am_twys_raw = _write_fc(
                os.path.join(tmpdir, "am_taxiways_raw.geojson"),
                [
                    {
                        "type": "Feature",
                        "geometry": _aeqd_geom_to_geojson(Polygon([(-500, 40), (500, 40), (500, 63), (-500, 63)]), abq_lon, abq_lat),
                        "properties": {"FAA_ID": "ABQ", "ICAO_ID": "KABQ", "DESIGNATOR": "A", "SURFACE": "1", "TWY_OPER": "2"},
                    }
                ],
            )

            osm_polys_raw = _write_fc(
                os.path.join(tmpdir, "osm_polys.geojson"),
                [
                    # Duplicate OSM apron at KABQ -> MUST BE DROPPED
                    {
                        "type": "Feature",
                        "geometry": _aeqd_geom_to_geojson(Polygon([(-210, 75), (210, 75), (210, 260), (-210, 260)]), abq_lon, abq_lat),
                        "properties": {"aeroway": "apron", "name": "KABQ OSM Duplicate"},
                    },
                    # OSM apron at KPAO (rank 3 non-AM) -> KEPT at minzoom 11
                    {
                        "type": "Feature",
                        "geometry": _aeqd_geom_to_geojson(Polygon([(-100, 50), (100, 50), (100, 150), (-100, 150)]), pao_lon, pao_lat),
                        "properties": {"aeroway": "apron", "name": "Palo Alto Ramp", "surface": "asphalt"},
                    },
                    # OSM apron at 1Q4 (rank 5 non-AM) -> KEPT at minzoom 12
                    {
                        "type": "Feature",
                        "geometry": _aeqd_geom_to_geojson(Polygon([(-60, 40), (60, 40), (60, 100), (-60, 100)]), minor_lon, minor_lat),
                        "properties": {"aeroway": "apron", "name": "Minor GA Ramp"},
                    },
                ],
            )
            osm_lines_raw = _write_fc(
                os.path.join(tmpdir, "osm_lines.geojson"),
                [
                    # KABQ OSM taxiway -> 0 OSM polygons in surface_pavement, 1 centerline in taxiway_centerlines
                    {
                        "type": "Feature",
                        "geometry": _aeqd_geom_to_geojson(LineString([(-400, 51), (400, 51)]), abq_lon, abq_lat),
                        "properties": {"aeroway": "taxiway", "ref": "A"},
                    },
                    # KPAO OSM taxiway -> buffered polygon in surface_pavement (minzoom 11)
                    {
                        "type": "Feature",
                        "geometry": _aeqd_geom_to_geojson(LineString([(-150, 35), (150, 35)]), pao_lon, pao_lat),
                        "properties": {"aeroway": "taxiway", "ref": "Z", "surface": "asphalt"},
                    },
                    # 1Q4 OSM taxiway -> buffered polygon in surface_pavement (minzoom 12)
                    {
                        "type": "Feature",
                        "geometry": _aeqd_geom_to_geojson(LineString([(-120, 35), (120, 35)]), minor_lon, minor_lat),
                        "properties": {"aeroway": "taxiway", "ref": "B", "surface": "asphalt"},
                    },
                ],
            )

            am_rwy_fgb = os.path.join(tmpdir, "am_runways.fgb")
            convert_am_runways(raw_path=am_rwys_raw, output=am_rwy_fgb)
            diag_dir = os.path.join(tmpdir, "diagrams")
            merge_runways(
                cifp_path="",
                cifp_labels_path="",
                am_path=am_rwy_fgb,
                output_path=os.path.join(tmpdir, "runways.fgb"),
                output_labels_path=os.path.join(tmpdir, "runway_labels.fgb"),
                nasr_runways_path=nasr_rwys_path,
                airports_path=airports_path,
                nasr_facilities_path="",
                diagrams_dir=diag_dir,
            )
            build_all_surface_layers(
                airports_path=airports_path,
                nasr_facilities_path="",
                nasr_runways_path=nasr_rwys_path,
                runways_geojsonl_path=os.path.join(diag_dir, "runways.geojsonl"),
                runways_fgb_path="",
                am_aprons_path=am_aprons_raw,
                am_taxiways_path=am_twys_raw,
                am_stopways_path="",
                am_hotspots_path="",
                am_windsocks_path="",
                am_beacons_path="",
                am_buildings_path="",
                dof_path="",
                dtpp_hotspots_path="",
                dtpp_pavement_path="",
                osm_polygons_path=osm_polys_raw,
                osm_lines_path=osm_lines_raw,
                osm_points_path="",
                diagrams_dir=diag_dir,
            )

            pav = _read_geojsonl(os.path.join(diag_dir, "surface_pavement.geojsonl"))
            aprons = [p for p in pav if p["properties"]["kind"] == "apron"]
            abq_aprons = [a for a in aprons if a["properties"]["airport_id"] == "KABQ"]
            pao_aprons = [a for a in aprons if a["properties"]["airport_id"] == "KPAO"]
            q4_aprons = [a for a in aprons if a["properties"]["airport_id"] == "1Q4"]

            self.assertEqual(len(abq_aprons), 1)
            self.assertEqual(abq_aprons[0]["properties"]["source"], "AM")
            self.assertEqual(abq_aprons[0]["tippecanoe"]["minzoom"], 11)

            self.assertEqual(len(pao_aprons), 1)
            self.assertEqual(pao_aprons[0]["properties"]["source"], "OSM")
            self.assertEqual(pao_aprons[0]["tippecanoe"]["minzoom"], 11)

            self.assertEqual(len(q4_aprons), 1)
            self.assertEqual(q4_aprons[0]["properties"]["source"], "OSM")
            self.assertEqual(q4_aprons[0]["tippecanoe"]["minzoom"], 12)

            twys = [p for p in pav if p["properties"]["kind"] == "taxiway"]
            self.assertEqual([t["properties"]["source"] for t in twys if t["properties"]["airport_id"] == "KABQ"], ["AM"])
            pao_twy = [t for t in twys if t["properties"]["airport_id"] == "KPAO"]
            q4_twy = [t for t in twys if t["properties"]["airport_id"] == "1Q4"]
            self.assertEqual(len(pao_twy), 1)
            self.assertEqual(pao_twy[0]["properties"]["source"], "OSM")
            self.assertEqual(pao_twy[0]["tippecanoe"]["minzoom"], 11)
            self.assertEqual(len(q4_twy), 1)
            self.assertEqual(q4_twy[0]["properties"]["source"], "OSM")
            self.assertEqual(q4_twy[0]["tippecanoe"]["minzoom"], 12)

            labels = _read_geojsonl(os.path.join(diag_dir, "runway_labels.geojsonl"))
            pao_lbls = [lbl for lbl in labels if lbl["properties"]["airport_id"] == "KPAO"]
            q4_lbls = [lbl for lbl in labels if lbl["properties"]["airport_id"] == "1Q4"]
            self.assertEqual({lbl["tippecanoe"]["minzoom"] for lbl in pao_lbls}, {12})
            self.assertEqual({lbl["tippecanoe"]["minzoom"] for lbl in q4_lbls}, {13})

            cls = _read_geojsonl(os.path.join(diag_dir, "taxiway_centerlines.geojsonl"))
            self.assertEqual(len([c for c in cls if c["properties"]["airport_id"] == "KABQ"]), 1)

    def test_3_stand_gate_fusion_and_lead_in_tangent_heading(self) -> None:
        """Verify due-North 0.0° and 359.99° -> 0.0, East -> 90.0, stand/gate fusion, and isolated stand heading omission."""
        self.assertEqual(normalize_angle(0.0, 1), 0.0)
        self.assertEqual(normalize_angle(359.99, 1), 0.0)
        self.assertEqual(normalize_angle(360.0, 1), 0.0)

        lon0, lat0 = -122.375, 37.619
        with tempfile.TemporaryDirectory() as tmpdir:
            airports_path = _write_fc(
                os.path.join(tmpdir, "airports.geojson"),
                [
                    {
                        "type": "Feature",
                        "geometry": {"type": "Point", "coordinates": [lon0, lat0]},
                        "properties": {"id": "KSFO", "icao_id": "KSFO", "faa_id": "SFO", "rank": 1, "longest_runway": 11870},
                    }
                ],
            )
            osm_lines_raw = _write_fc(
                os.path.join(tmpdir, "osm_lines.geojson"),
                [
                    # Main taxiway along y = 0
                    {
                        "type": "Feature",
                        "geometry": _aeqd_geom_to_geojson(LineString([(-300, 0), (300, 0)]), lon0, lat0),
                        "properties": {"aeroway": "taxiway", "ref": "A"},
                    },
                    # Due-North lead-in spur from (0, 0) to (0, 40) -> nose heading 0.0°
                    {
                        "type": "Feature",
                        "geometry": _aeqd_geom_to_geojson(LineString([(0, 0), (0, 40)]), lon0, lat0),
                        "properties": {"aeroway": "taxilane"},
                    },
                    # Due-East trunk + spur from (100, 0) -> (100, 30) -> (135, 30) -> nose heading 90.0°
                    {
                        "type": "Feature",
                        "geometry": _aeqd_geom_to_geojson(LineString([(100, 0), (100, 30), (135, 30)]), lon0, lat0),
                        "properties": {"aeroway": "taxilane"},
                    },
                ],
            )

            stand_north_wgs = _aeqd_geom_to_geojson(Point(0.0, 40.0), lon0, lat0)
            gate_north_wgs = _aeqd_geom_to_geojson(Point(0.0, 75.0), lon0, lat0)  # 35m north inside terminal

            osm_points_raw = _write_fc(
                os.path.join(tmpdir, "osm_points.geojson"),
                [
                    # Stand A1 on due-North spur + co-located terminal gate A-1 35m away
                    {"type": "Feature", "geometry": stand_north_wgs, "properties": {"tag": "parking_position", "ref": "A1"}},
                    {"type": "Feature", "geometry": gate_north_wgs, "properties": {"tag": "gate", "ref": "A-1"}},
                    # Stand on due-East spur lacking ref + mutual-nearest gate B2 25m away
                    {
                        "type": "Feature",
                        "geometry": _aeqd_geom_to_geojson(Point(135.0, 30.0), lon0, lat0),
                        "properties": {"tag": "parking_position"},
                    },
                    {
                        "type": "Feature",
                        "geometry": _aeqd_geom_to_geojson(Point(160.0, 30.0), lon0, lat0),
                        "properties": {"tag": "gate", "ref": "B2"},
                    },
                    # Explicit direction="359.99" stand -> must wrap to 0.0 (never 360.0)
                    {
                        "type": "Feature",
                        "geometry": _aeqd_geom_to_geojson(Point(-150.0, 60.0), lon0, lat0),
                        "properties": {"tag": "parking_position", "ref": "C3", "direction": "359.99"},
                    },
                    # Isolated unoriented stand far from taxilanes/jetbridges/terminals -> omit heading
                    {
                        "type": "Feature",
                        "geometry": _aeqd_geom_to_geojson(Point(-500.0, -400.0), lon0, lat0),
                        "properties": {"tag": "parking_position", "ref": "ISO1"},
                    },
                ],
            )

            diag_dir = os.path.join(tmpdir, "diagrams")
            build_all_surface_layers(
                airports_path=airports_path,
                nasr_facilities_path="",
                nasr_runways_path="",
                runways_geojsonl_path="",
                runways_fgb_path="",
                am_aprons_path="",
                am_taxiways_path="",
                am_stopways_path="",
                am_hotspots_path="",
                am_windsocks_path="",
                am_beacons_path="",
                am_buildings_path="",
                dof_path="",
                dtpp_hotspots_path="",
                dtpp_pavement_path="",
                osm_polygons_path="",
                osm_lines_path=osm_lines_raw,
                osm_points_path=osm_points_raw,
                diagrams_dir=diag_dir,
            )

            gates = _read_geojsonl(os.path.join(diag_dir, "gates.geojsonl"))
            self._assert_no_empty_or_null_props(gates)
            by_ref = {g["properties"]["ref"]: g for g in gates}
            self.assertEqual(set(by_ref.keys()), {"A1", "B2", "C3", "ISO1"})

            # A1 fused stand keeps parking_position apron coords (not terminal gate 35m north) and heading == 0.0
            a1 = by_ref["A1"]
            self.assertEqual(a1["properties"]["kind"], "stand")
            self.assertEqual(a1["properties"]["heading"], 0.0)
            self.assertIsInstance(a1["properties"]["heading"], float)
            self.assertEqual(a1["properties"]["heading_source"], "taxilane")
            self.assertAlmostEqual(a1["geometry"]["coordinates"][0], stand_north_wgs["coordinates"][0], places=6)
            self.assertAlmostEqual(a1["geometry"]["coordinates"][1], stand_north_wgs["coordinates"][1], places=6)

            # B2 inherited ref via 55m mutual-nearest match and solved East lead-in heading == 90.0
            b2 = by_ref["B2"]
            self.assertEqual(b2["properties"]["kind"], "stand")
            self.assertEqual(b2["properties"]["heading"], 90.0)

            # C3 explicit 359.99° wraps to 0.0 (never 360.0)
            c3 = by_ref["C3"]
            self.assertEqual(c3["properties"]["heading"], 0.0)
            self.assertLess(c3["properties"]["heading"], 360.0)
            self.assertEqual(c3["properties"]["heading_source"], "tag")

            # ISO1 omits heading entirely
            iso = by_ref["ISO1"]
            self.assertNotIn("heading", iso["properties"])
            self.assertNotIn("heading_source", iso["properties"])

            # Taxilanes within 10m of parking_position classified as lead_in
            cls = _read_geojsonl(os.path.join(diag_dir, "taxiway_centerlines.geojsonl"))
            lead_ins = [c for c in cls if c["properties"]["kind"] == "lead_in"]
            self.assertEqual(len(lead_ins), 2)

    def test_4_hold_short_perpendicular_bar_synthesis(self) -> None:
        """Verify holding_position Point on E-W 18m taxiway south of Rwy 08/26 yields N-S 18m LineString with facing_deg == 0.0."""
        lon0, lat0 = -106.608, 35.039
        with tempfile.TemporaryDirectory() as tmpdir:
            airports_path = _write_fc(
                os.path.join(tmpdir, "airports.geojson"),
                [
                    {
                        "type": "Feature",
                        "geometry": {"type": "Point", "coordinates": [lon0, lat0]},
                        "properties": {"id": "KABQ", "icao_id": "KABQ", "faa_id": "ABQ", "rank": 1, "longest_runway": 13793},
                    }
                ],
            )
            # Runway 08/26 centered along y = +80 m (East-West)
            am_rwys_raw = _write_fc(
                os.path.join(tmpdir, "am_runways_raw.geojson"),
                [
                    {
                        "type": "Feature",
                        "geometry": _aeqd_geom_to_geojson(Polygon([(-1000, 57), (1000, 57), (1000, 103), (-1000, 103)]), lon0, lat0),
                        "properties": {"FAA_ID": "ABQ", "ICAO_ID": "KABQ", "RWY_ID": "08/26", "SURFACE": "1", "RWY_OPER": "2"},
                    }
                ],
            )
            # East-West 18m wide taxiway centered along y = 0 m (y in [-9, +9]), south of Runway 08/26
            am_twys_raw = _write_fc(
                os.path.join(tmpdir, "am_taxiways_raw.geojson"),
                [
                    {
                        "type": "Feature",
                        "geometry": _aeqd_geom_to_geojson(Polygon([(-500, -9), (500, -9), (500, 9), (-500, 9)]), lon0, lat0),
                        "properties": {"FAA_ID": "ABQ", "ICAO_ID": "KABQ", "DESIGNATOR": "A", "SURFACE": "1", "TWY_OPER": "2"},
                    }
                ],
            )
            osm_lines_raw = _write_fc(
                os.path.join(tmpdir, "osm_lines.geojson"),
                [
                    {
                        "type": "Feature",
                        "geometry": _aeqd_geom_to_geojson(LineString([(-500, 0), (500, 0)]), lon0, lat0),
                        "properties": {"aeroway": "taxiway", "ref": "A", "width": "18"},
                    }
                ],
            )
            osm_points_raw = _write_fc(
                os.path.join(tmpdir, "osm_points.geojson"),
                [
                    {
                        "type": "Feature",
                        "geometry": _aeqd_geom_to_geojson(Point(0.0, 0.0), lon0, lat0),
                        "properties": {"tag": "holding_position"},
                    }
                ],
            )

            am_rwy_fgb = os.path.join(tmpdir, "am_runways.fgb")
            convert_am_runways(raw_path=am_rwys_raw, output=am_rwy_fgb)
            diag_dir = os.path.join(tmpdir, "diagrams")
            merge_runways(
                cifp_path="",
                cifp_labels_path="",
                am_path=am_rwy_fgb,
                output_path=os.path.join(tmpdir, "runways.fgb"),
                output_labels_path=os.path.join(tmpdir, "runway_labels.fgb"),
                nasr_runways_path="",
                airports_path=airports_path,
                nasr_facilities_path="",
                diagrams_dir=diag_dir,
            )
            build_all_surface_layers(
                airports_path=airports_path,
                nasr_facilities_path="",
                nasr_runways_path="",
                runways_geojsonl_path=os.path.join(diag_dir, "runways.geojsonl"),
                runways_fgb_path="",
                am_aprons_path="",
                am_taxiways_path=am_twys_raw,
                am_stopways_path="",
                am_hotspots_path="",
                am_windsocks_path="",
                am_beacons_path="",
                am_buildings_path="",
                dof_path="",
                dtpp_hotspots_path="",
                dtpp_pavement_path="",
                osm_polygons_path="",
                osm_lines_path=osm_lines_raw,
                osm_points_path=osm_points_raw,
                diagrams_dir=diag_dir,
            )

            holds = _read_geojsonl(os.path.join(diag_dir, "hold_shorts.geojsonl"))
            self.assertEqual(len(holds), 1)
            hs = holds[0]
            self._assert_no_empty_or_null_props([hs])
            self.assertEqual(hs["geometry"]["type"], "LineString")
            coords = hs["geometry"]["coordinates"]
            self.assertEqual(len(coords), 2)

            props = hs["properties"]
            self.assertEqual(props["airport_id"], "KABQ")
            self.assertEqual(props["runway_id"], "08/26")
            self.assertEqual(props["taxiway"], "A")
            self.assertEqual(props["kind"], "runway")
            self.assertEqual(props["facing_deg"], 0.0)

            fwd_az, _, dist_m = _GEOD.inv(coords[0][0], coords[0][1], coords[1][0], coords[1][1])
            az_norm = normalize_angle(fwd_az, 1)
            # Must be North-South (0° or 180°) and 18.0 m long
            self.assertTrue(az_norm in {0.0, 180.0}, f"Expected N-S azimuth, got {az_norm}")
            self.assertAlmostEqual(dist_m, 18.0, delta=0.25)

    def test_5_atc_tower_multi_source_clustering_and_nasr_gating(self) -> None:
        """Verify KABQ 3m DOF+OSM fuse to 1 tower (agl_ft=207), KORD 3 towers >1500m stay 3, and NON-ATCT gates to 0."""
        abq_lon, abq_lat = -106.6063, 35.0487
        ord_lon, ord_lat = -87.9081, 41.9769
        non_lon, non_lat = -100.0000, 45.0000

        with tempfile.TemporaryDirectory() as tmpdir:
            airports_path = _write_fc(
                os.path.join(tmpdir, "airports.geojson"),
                [
                    {
                        "type": "Feature",
                        "geometry": {"type": "Point", "coordinates": [abq_lon, abq_lat]},
                        "properties": {
                            "id": "KABQ",
                            "icao_id": "KABQ",
                            "faa_id": "ABQ",
                            "rank": 1,
                            "has_tower": True,
                            "tower_type": "ATCT-TRACON",
                        },
                    },
                    {
                        "type": "Feature",
                        "geometry": {"type": "Point", "coordinates": [ord_lon, ord_lat]},
                        "properties": {
                            "id": "KORD",
                            "icao_id": "KORD",
                            "faa_id": "ORD",
                            "rank": 1,
                            "has_tower": True,
                            "tower_type": "ATCT",
                        },
                    },
                    {
                        "type": "Feature",
                        "geometry": {"type": "Point", "coordinates": [non_lon, non_lat]},
                        "properties": {
                            "id": "KCLD",
                            "icao_id": "KCLD",
                            "faa_id": "CLD",
                            "rank": 3,
                            "has_tower": False,
                            "tower_type": "NON-ATCT",
                        },
                    },
                ],
            )
            # Runways at KORD so its 2,500m runway footprint spans >2km North/South towers
            am_rwys_raw = _write_fc(
                os.path.join(tmpdir, "am_runways_raw.geojson"),
                [
                    {
                        "type": "Feature",
                        "geometry": _aeqd_geom_to_geojson(
                            Polygon([(-1800, -1600), (1800, -1600), (1800, -1550), (-1800, -1550)]), ord_lon, ord_lat
                        ),
                        "properties": {"FAA_ID": "ORD", "ICAO_ID": "KORD", "RWY_ID": "10C/28C", "SURFACE": "1", "RWY_OPER": "2"},
                    },
                    {
                        "type": "Feature",
                        "geometry": _aeqd_geom_to_geojson(
                            Polygon([(-1800, 1600), (1800, 1600), (1800, 1650), (-1800, 1650)]), ord_lon, ord_lat
                        ),
                        "properties": {"FAA_ID": "ORD", "ICAO_ID": "KORD", "RWY_ID": "09L/27R", "SURFACE": "1", "RWY_OPER": "2"},
                    },
                ],
            )

            osm_abq_twr = _aeqd_geom_to_geojson(Point(3.0, 0.0), abq_lon, abq_lat)
            dof_raw = _write_fc(
                os.path.join(tmpdir, "dof_raw.geojson"),
                [
                    # KABQ DOF CTRL TWR at (0, 0)
                    {
                        "type": "Feature",
                        "geometry": _aeqd_geom_to_geojson(Point(0.0, 0.0), abq_lon, abq_lat),
                        "properties": {"Type_Code": "CTRL TWR", "AGL": 207, "AMSL": 5533, "OAS_Number": "35-000571"},
                    },
                    # KORD 3 distinct towers > 1,500 m apart
                    {
                        "type": "Feature",
                        "geometry": _aeqd_geom_to_geojson(Point(0.0, -1700.0), ord_lon, ord_lat),
                        "properties": {"Type_Code": "CTRL TWR", "AGL": 211, "AMSL": 876, "OAS_Number": "17-049645"},
                    },
                    {
                        "type": "Feature",
                        "geometry": _aeqd_geom_to_geojson(Point(0.0, 0.0), ord_lon, ord_lat),
                        "properties": {"Type_Code": "CTRL TWR", "AGL": 259, "AMSL": 909, "OAS_Number": "17-002277"},
                    },
                    {
                        "type": "Feature",
                        "geometry": _aeqd_geom_to_geojson(Point(0.0, 1800.0), ord_lon, ord_lat),
                        "properties": {"Type_Code": "CTRL TWR", "AGL": 260, "AMSL": 914, "OAS_Number": "17-021308"},
                    },
                    # Standing DOF CTRL TWR at NON-ATCT airport -> MUST BE GATED OUT (0 emitted)
                    {
                        "type": "Feature",
                        "geometry": _aeqd_geom_to_geojson(Point(10.0, 10.0), non_lon, non_lat),
                        "properties": {"Type_Code": "CTRL TWR", "AGL": 65, "AMSL": 1265, "OAS_Number": "99-999999"},
                    },
                ],
            )
            osm_points_raw = _write_fc(
                os.path.join(tmpdir, "osm_points.geojson"),
                [
                    {
                        "type": "Feature",
                        "geometry": osm_abq_twr,
                        "properties": {"tag": "control_tower", "height": "55"},
                    }
                ],
            )

            am_rwy_fgb = os.path.join(tmpdir, "am_runways.fgb")
            convert_am_runways(raw_path=am_rwys_raw, output=am_rwy_fgb)
            diag_dir = os.path.join(tmpdir, "diagrams")
            merge_runways(
                cifp_path="",
                cifp_labels_path="",
                am_path=am_rwy_fgb,
                output_path=os.path.join(tmpdir, "runways.fgb"),
                output_labels_path=os.path.join(tmpdir, "runway_labels.fgb"),
                nasr_runways_path="",
                airports_path=airports_path,
                nasr_facilities_path="",
                diagrams_dir=diag_dir,
            )
            build_all_surface_layers(
                airports_path=airports_path,
                nasr_facilities_path="",
                nasr_runways_path="",
                runways_geojsonl_path=os.path.join(diag_dir, "runways.geojsonl"),
                runways_fgb_path="",
                am_aprons_path="",
                am_taxiways_path="",
                am_stopways_path="",
                am_hotspots_path="",
                am_windsocks_path="",
                am_beacons_path="",
                am_buildings_path="",
                dof_path=dof_raw,
                dtpp_hotspots_path="",
                dtpp_pavement_path="",
                osm_polygons_path="",
                osm_lines_path="",
                osm_points_path=osm_points_raw,
                diagrams_dir=diag_dir,
            )

            towers = _read_geojsonl(os.path.join(diag_dir, "atc_towers.geojsonl"))
            self._assert_no_empty_or_null_props(towers)

            abq_twrs = [t for t in towers if t["properties"]["airport_id"] == "KABQ"]
            ord_twrs = [t for t in towers if t["properties"]["airport_id"] == "KORD"]
            non_twrs = [t for t in towers if t["properties"]["airport_id"] == "KCLD"]

            self.assertEqual(len(abq_twrs), 1)
            self.assertEqual(abq_twrs[0]["properties"]["agl_ft"], 207)
            self.assertEqual(abq_twrs[0]["properties"]["amsl_ft"], 5533)
            self.assertEqual(abq_twrs[0]["properties"]["oas_number"], "35-000571")
            self.assertEqual(abq_twrs[0]["properties"]["tower_type"], "ATCT-TRACON")
            # OSM coord priority > DOF coord priority
            self.assertAlmostEqual(abq_twrs[0]["geometry"]["coordinates"][0], osm_abq_twr["coordinates"][0], places=5)

            self.assertEqual(len(ord_twrs), 3)
            self.assertEqual({t["properties"]["agl_ft"] for t in ord_twrs}, {211, 259, 260})

            self.assertEqual(len(non_twrs), 0)

    def test_6_runway_end1_end2_contract_and_source_priority(self) -> None:
        """Verify end1_*/end2_* contract across NASR physical ends, CIFP thresholds + localizers.fgb, and AM polygon fallback."""
        sfo_lon, sfo_lat = -122.375, 37.621
        cifp_lon, cifp_lat = -150.000, 61.200
        am_lon, am_lat = -111.500, 40.500

        with tempfile.TemporaryDirectory() as tmpdir:
            airports_path = _write_fc(
                os.path.join(tmpdir, "airports.geojson"),
                [
                    {
                        "type": "Feature",
                        "geometry": {"type": "Point", "coordinates": [sfo_lon, sfo_lat]},
                        "properties": {
                            "id": "KSFO",
                            "icao_id": "KSFO",
                            "faa_id": "SFO",
                            "rank": 1,
                            "longest_runway": 11870,
                            "mag_var_deg": 13.5,
                        },
                    },
                    {
                        "type": "Feature",
                        "geometry": {"type": "Point", "coordinates": [cifp_lon, cifp_lat]},
                        "properties": {
                            "id": "PANC",
                            "icao_id": "PANC",
                            "faa_id": "ANC",
                            "rank": 1,
                            "longest_runway": 10600,
                            "mag_var_deg": 15.0,
                        },
                    },
                    {
                        "type": "Feature",
                        "geometry": {"type": "Point", "coordinates": [am_lon, am_lat]},
                        "properties": {
                            "id": "KXAM",
                            "icao_id": "KXAM",
                            "faa_id": "XAM",
                            "rank": 2,
                            "longest_runway": 6000,
                            "mag_var_deg": 11.0,
                        },
                    },
                ],
            )

            # 1) KSFO 10L/28R: NASR physical end coords (28R has 300 ft displaced thr + ILS/DME; 10L has 0 + no ILS)
            # Also include CIFP displaced threshold coords for 28R to prove NASR end_lon/end_lat wins over CIFP thr!
            sfo_10l_end = (-122.39339186, 37.62873872)
            sfo_28r_end = (-122.35714111, 37.61353361)
            sfo_28r_thr = (-122.35805769, 37.61391813)

            nasr_rwys_path = os.path.join(tmpdir, "nasr_runways.json")
            with open(nasr_rwys_path, "w", encoding="utf-8") as f:
                json.dump(
                    {
                        "KSFO": {
                            "airport_id": "KSFO",
                            "faa_id": "SFO",
                            "icao_id": "KSFO",
                            "runways": {
                                "10L/28R": {
                                    "rwy_id": "10L/28R",
                                    "length_ft": 11870,
                                    "width_ft": 200,
                                    "surface_code": "ASPH",
                                    "edge_lights": "HIRL",
                                }
                            },
                            "ends": {
                                "10L": {
                                    "rwy_id": "10L/28R",
                                    "rwy_end_id": "10L",
                                    "end_lon": sfo_10l_end[0],
                                    "end_lat": sfo_10l_end[1],
                                    "thr_lon": sfo_10l_end[0],
                                    "thr_lat": sfo_10l_end[1],
                                    "displaced_thr_ft": 0,
                                    "marking_type": "PIR",
                                    "true_alignment": 117.79,
                                },
                                "28R": {
                                    "rwy_id": "10L/28R",
                                    "rwy_end_id": "28R",
                                    "end_lon": sfo_28r_end[0],
                                    "end_lat": sfo_28r_end[1],
                                    "thr_lon": sfo_28r_thr[0],
                                    "thr_lat": sfo_28r_thr[1],
                                    "displaced_thr_ft": 300,
                                    "ils_type": "ILS/DME",
                                    "marking_type": "PIR",
                                    "true_alignment": 297.81,
                                },
                            },
                        }
                    },
                    f,
                )

            # 2) PANC 18/36: CIFP-only runway near 360° with +15° East mag var -> Rwy 36 true ~15°, Rwy 18 true ~195°
            # Rwy 36 (South end) points 15° NNE toward Rwy 18 (North end), so end1 MUST be '36' (matching bearing_1 ~15°)!
            # Plus localizers.fgb serves RW36 at PANC without NASR ils_type -> end1_has_ils=True, end1_ils_type omitted!
            import math as _math

            az_rad = _math.radians(15.0)
            dx = 1500.0 * _math.sin(az_rad)
            dy = 1500.0 * _math.cos(az_rad)
            nx, ny = -_math.cos(az_rad) * 23.0, _math.sin(az_rad) * 23.0
            panc_poly = _aeqd_geom_to_geojson(
                Polygon(
                    [
                        (-dx + nx, -dy + ny),
                        (dx + nx, dy + ny),
                        (dx - nx, dy - ny),
                        (-dx - nx, -dy - ny),
                    ]
                ),
                cifp_lon,
                cifp_lat,
            )
            panc_36_pt = project_from_aeqd(Point(-dx, -dy), cifp_lon, cifp_lat)
            panc_18_pt = project_from_aeqd(Point(dx, dy), cifp_lon, cifp_lat)

            cifp_rwy_fgb = os.path.join(tmpdir, "cifp_runways.fgb")
            save_fgb(
                [
                    geojson.Feature(
                        geometry=panc_poly,
                        properties={
                            "airport": "PANC",
                            "runway": "18/36",
                            "length": 9843,
                            "width": 150,
                            "bearing_1": 0.0,
                            "bearing_2": 180.0,
                            "type": "runway",
                            "rank": 1,
                        },
                    )
                ],
                cifp_rwy_fgb,
            )

            cifp_lbl_fgb = os.path.join(tmpdir, "cifp_runway_labels.fgb")
            save_fgb(
                [
                    geojson.Feature(
                        geometry=geojson.Point((sfo_10l_end[0], sfo_10l_end[1])),
                        properties={"label": "10L", "runway_id": "10L/28R", "airport_id": "KSFO", "bearing": 104.3},
                    ),
                    geojson.Feature(
                        geometry=geojson.Point((sfo_28r_thr[0], sfo_28r_thr[1])),
                        properties={"label": "28R", "runway_id": "10L/28R", "airport_id": "KSFO", "bearing": 284.3},
                    ),
                    geojson.Feature(
                        geometry=geojson.Point((float(panc_36_pt.x), float(panc_36_pt.y))),
                        properties={"label": "36", "runway_id": "18/36", "airport_id": "PANC", "bearing": 0.0},
                    ),
                    geojson.Feature(
                        geometry=geojson.Point((float(panc_18_pt.x), float(panc_18_pt.y))),
                        properties={"label": "18", "runway_id": "18/36", "airport_id": "PANC", "bearing": 180.0},
                    ),
                ],
                cifp_lbl_fgb,
            )

            loc_fgb = os.path.join(tmpdir, "localizers.fgb")
            save_fgb(
                [
                    geojson.Feature(
                        geometry=geojson.Point((float(panc_18_pt.x), float(panc_18_pt.y))),
                        properties={"airport": "PANC", "runway": "RW36", "ident": "IANC", "type": "localizer", "rank": 5},
                    )
                ],
                loc_fgb,
            )

            # 3) AM_Runway polygons: KSFO 10L/28R (NASR-backed) + KXAM 04/22 (polygon-only fallback, no NASR/CIFP!)
            kxam_rad = _math.radians(51.0)
            kdx, kdy = 900.0 * _math.sin(kxam_rad), 900.0 * _math.cos(kxam_rad)
            knx, kny = -_math.cos(kxam_rad) * 15.0, _math.sin(kxam_rad) * 15.0
            am_rwys_raw = _write_fc(
                os.path.join(tmpdir, "am_runways_raw.geojson"),
                [
                    {
                        "type": "Feature",
                        "geometry": _aeqd_geom_to_geojson(
                            Polygon([(-1800, -30), (1800, -30), (1800, 30), (-1800, 30)]),
                            sfo_lon,
                            sfo_lat,
                        ),
                        "properties": {
                            "FAA_ID": "SFO",
                            "ICAO_ID": "KSFO",
                            "RWY_ID": "10L/28R",
                            "SURFACE": "1",
                            "RWY_OPER": "2",
                        },
                    },
                    {
                        "type": "Feature",
                        "geometry": _aeqd_geom_to_geojson(
                            Polygon(
                                [
                                    (-kdx + knx, -kdy + kny),
                                    (kdx + knx, kdy + kny),
                                    (kdx - knx, kdy - kny),
                                    (-kdx - knx, -kdy - kny),
                                ]
                            ),
                            am_lon,
                            am_lat,
                        ),
                        "properties": {
                            "FAA_ID": "XAM",
                            "ICAO_ID": "KXAM",
                            "RWY_ID": "04/22",
                            "SURFACE": "1",
                            "RWY_OPER": "1",
                        },
                    },
                ],
            )
            am_rwy_fgb = os.path.join(tmpdir, "am_runways.fgb")
            convert_am_runways(raw_path=am_rwys_raw, output=am_rwy_fgb)

            diag_dir = os.path.join(tmpdir, "diagrams")
            merge_runways(
                cifp_path=cifp_rwy_fgb,
                cifp_labels_path=cifp_lbl_fgb,
                am_path=am_rwy_fgb,
                output_path=os.path.join(tmpdir, "runways.fgb"),
                output_labels_path=os.path.join(tmpdir, "runway_labels.fgb"),
                nasr_runways_path=nasr_rwys_path,
                airports_path=airports_path,
                nasr_facilities_path="",
                diagrams_dir=diag_dir,
                localizers_path=loc_fgb,
            )

            rwys = _read_geojsonl(os.path.join(diag_dir, "runways.geojsonl"))
            self._assert_no_empty_or_null_props(rwys)
            by_apt = {r["properties"]["airport_id"]: r["properties"] for r in rwys}
            self.assertEqual(set(by_apt.keys()), {"KSFO", "PANC", "KXAM"})

            # Assert universal geodesic invariant across all 3 source priorities
            for apt_id, p in by_apt.items():
                fwd_12, back_12, dist_m = _GEOD.inv(p["end1_lon"], p["end1_lat"], p["end2_lon"], p["end2_lat"])
                self.assertGreater(dist_m, 100.0, f"Expected positive runway span for {apt_id}")
                self.assertAlmostEqual(normalize_angle(fwd_12, 2), p["bearing_1"], places=2)
                self.assertAlmostEqual(normalize_angle(back_12, 2), p["bearing_2"], places=2)
                self.assertLessEqual(p["bearing_1"], p["bearing_2"])
                self.assertIsInstance(p["end1_displaced_thr_ft"], int)
                self.assertIsInstance(p["end2_displaced_thr_ft"], int)
                self.assertIsInstance(p["end1_has_ils"], bool)
                self.assertIsInstance(p["end2_has_ils"], bool)
                self.assertFalse(p["end1_label"].startswith("RW"))
                self.assertFalse(p["end2_label"].startswith("RW"))

            # Priority 1 (KSFO): NASR physical end wins over CIFP displaced threshold
            sfo = by_apt["KSFO"]
            self.assertEqual(sfo["end1_label"], "10L")
            self.assertEqual(sfo["end2_label"], "28R")
            self.assertEqual(sfo["end1_lon"], round(sfo_10l_end[0], 7))
            self.assertEqual(sfo["end1_lat"], round(sfo_10l_end[1], 7))
            self.assertEqual(sfo["end2_lon"], round(sfo_28r_end[0], 7))
            self.assertEqual(sfo["end2_lat"], round(sfo_28r_end[1], 7))
            self.assertEqual(sfo["end1_displaced_thr_ft"], 0)
            self.assertEqual(sfo["end2_displaced_thr_ft"], 300)
            self.assertIs(sfo["end1_has_ils"], False)
            self.assertNotIn("end1_ils_type", sfo)
            self.assertIs(sfo["end2_has_ils"], True)
            self.assertEqual(sfo["end2_ils_type"], "ILS/DME")

            # Priority 2 (PANC 18/36): CIFP coords + localizers.fgb match; end1 is '36' (~15° true) and end2 is '18' (~195° true)
            anc = by_apt["PANC"]
            self.assertEqual(anc["end1_label"], "36")
            self.assertEqual(anc["end2_label"], "18")
            self.assertAlmostEqual(anc["bearing_1"], 15.0, delta=0.1)
            self.assertAlmostEqual(anc["bearing_2"], 195.0, delta=0.1)
            self.assertIs(anc["end1_has_ils"], True)
            self.assertNotIn("end1_ils_type", anc)
            self.assertIs(anc["end2_has_ils"], False)
            self.assertNotIn("end2_ils_type", anc)

            # Priority 3 (KXAM 04/22): AM polygon centerline extremes fallback
            xam = by_apt["KXAM"]
            self.assertEqual(xam["end1_label"], "04")
            self.assertEqual(xam["end2_label"], "22")
            self.assertAlmostEqual(xam["bearing_1"], 51.0, delta=0.2)
            self.assertAlmostEqual(xam["bearing_2"], 231.0, delta=0.2)
            self.assertEqual(xam["end1_displaced_thr_ft"], 0)
            self.assertEqual(xam["end2_displaced_thr_ft"], 0)
            self.assertIs(xam["end1_has_ils"], False)
            self.assertIs(xam["end2_has_ils"], False)
            self.assertNotIn("end1_ils_type", xam)
            self.assertNotIn("end2_ils_type", xam)

    def test_7_hold_short_clipped_inside_pavement_union(self) -> None:
        """Verify both overly-wide OSM holding_position ways and point-synthesized bars clip strictly to twy_union | apron_union."""
        lon0, lat0 = -122.375, 37.619
        with tempfile.TemporaryDirectory() as tmpdir:
            airports_path = _write_fc(
                os.path.join(tmpdir, "airports.geojson"),
                [
                    {
                        "type": "Feature",
                        "geometry": {"type": "Point", "coordinates": [lon0, lat0]},
                        "properties": {"id": "KSFO", "icao_id": "KSFO", "faa_id": "SFO", "rank": 1, "longest_runway": 11870},
                    }
                ],
            )
            am_rwys_raw = _write_fc(
                os.path.join(tmpdir, "am_runways_raw.geojson"),
                [
                    {
                        "type": "Feature",
                        "geometry": _aeqd_geom_to_geojson(Polygon([(-600, 60), (600, 60), (600, 100), (-600, 100)]), lon0, lat0),
                        "properties": {"FAA_ID": "SFO", "ICAO_ID": "KSFO", "RWY_ID": "10/28", "SURFACE": "1", "RWY_OPER": "2"},
                    }
                ],
            )
            # Taxiway covers x in [-200, 200], y in [-8, 8] (16m wide)
            twy_poly = Polygon([(-200, -8), (200, -8), (200, 8), (-200, 8)])
            # Apron attaches seamlessly along y = -8 at x in [40, 80], extending south to y = -28
            apron_poly = Polygon([(40, -28), (80, -28), (80, -8), (40, -8)])
            pavement_union = unary_union([twy_poly, apron_poly])

            am_twys_raw = _write_fc(
                os.path.join(tmpdir, "am_taxiways_raw.geojson"),
                [
                    {
                        "type": "Feature",
                        "geometry": _aeqd_geom_to_geojson(twy_poly, lon0, lat0),
                        "properties": {"FAA_ID": "SFO", "ICAO_ID": "KSFO", "DESIGNATOR": "C", "SURFACE": "1", "TWY_OPER": "2"},
                    }
                ],
            )
            am_aprons_raw = _write_fc(
                os.path.join(tmpdir, "am_aprons_raw.geojson"),
                [
                    {
                        "type": "Feature",
                        "geometry": _aeqd_geom_to_geojson(apron_poly, lon0, lat0),
                        "properties": {"FAA_ID": "SFO", "ICAO_ID": "KSFO", "DESIGNATOR": "MAIN", "SURFACE": "1", "APRON_OPER": "2"},
                    }
                ],
            )
            # Over-wide OSM centerline width="40" (wider than the 16m taxiway)
            osm_lines_raw = _write_fc(
                os.path.join(tmpdir, "osm_lines.geojson"),
                [
                    {
                        "type": "Feature",
                        "geometry": _aeqd_geom_to_geojson(LineString([(-200, 0), (200, 0)]), lon0, lat0),
                        "properties": {"aeroway": "taxiway", "ref": "C", "width": "40"},
                    },
                ],
            )
            # Overly-wide OSM holding_position ways + point-synthesized hold-short at x = 0
            # + stray hold-short 50m outside pavement (dropped!)
            osm_points_raw = _write_fc(
                os.path.join(tmpdir, "osm_points.geojson"),
                [
                    # Overly-wide OSM holding_position way at x = -50 spanning y in [-30, +30] (44m overhang!)
                    {
                        "type": "Feature",
                        "geometry": _aeqd_geom_to_geojson(LineString([(-50, -30), (-50, 30)]), lon0, lat0),
                        "properties": {"tag": "holding_position"},
                    },
                    # OSM holding_position way at x = 60 spanning y in [-40, +25] across taxiway + apron seam
                    {
                        "type": "Feature",
                        "geometry": _aeqd_geom_to_geojson(LineString([(60, -40), (60, 25)]), lon0, lat0),
                        "properties": {"tag": "holding_position"},
                    },
                    {
                        "type": "Feature",
                        "geometry": _aeqd_geom_to_geojson(Point(0.0, 0.0), lon0, lat0),
                        "properties": {"tag": "holding_position"},
                    },
                    {
                        "type": "Feature",
                        "geometry": _aeqd_geom_to_geojson(Point(0.0, -58.0), lon0, lat0),
                        "properties": {"tag": "holding_position"},
                    },
                ],
            )

            am_rwy_fgb = os.path.join(tmpdir, "am_runways.fgb")
            convert_am_runways(raw_path=am_rwys_raw, output=am_rwy_fgb)
            diag_dir = os.path.join(tmpdir, "diagrams")
            merge_runways(
                cifp_path="",
                cifp_labels_path="",
                am_path=am_rwy_fgb,
                output_path=os.path.join(tmpdir, "runways.fgb"),
                output_labels_path=os.path.join(tmpdir, "runway_labels.fgb"),
                nasr_runways_path="",
                airports_path=airports_path,
                nasr_facilities_path="",
                diagrams_dir=diag_dir,
            )
            build_all_surface_layers(
                airports_path=airports_path,
                nasr_facilities_path="",
                nasr_runways_path="",
                runways_geojsonl_path=os.path.join(diag_dir, "runways.geojsonl"),
                runways_fgb_path="",
                am_aprons_path=am_aprons_raw,
                am_taxiways_path=am_twys_raw,
                am_stopways_path="",
                am_hotspots_path="",
                am_windsocks_path="",
                am_beacons_path="",
                am_buildings_path="",
                dof_path="",
                dtpp_hotspots_path="",
                dtpp_pavement_path="",
                osm_polygons_path="",
                osm_lines_path=osm_lines_raw,
                osm_points_path=osm_points_raw,
                diagrams_dir=diag_dir,
            )

            holds = _read_geojsonl(os.path.join(diag_dir, "hold_shorts.geojsonl"))
            self._assert_no_empty_or_null_props(holds)
            # Expect exactly 3 clipped bars (way@-50, way@60, point@0); stray@-58 is dropped
            self.assertEqual(len(holds), 3)

            bars_by_x: dict[int, LineString] = {}
            for ft in holds:
                ln_aeqd = project_to_aeqd(shape(ft["geometry"]), lon0, lat0)
                self.assertIsInstance(ln_aeqd, LineString)
                # Zero overhang outside twy_union | apron_union (allow 0.05m for 7-decimal WGS84 rounding)
                outside = ln_aeqd.difference(pavement_union.buffer(0.05))
                self.assertTrue(
                    outside.is_empty,
                    f"Hold-short bar overhangs pavement union: outside={outside.wkt}, bar={ln_aeqd.wkt}",
                )
                bars_by_x[round(ln_aeqd.centroid.x)] = ln_aeqd

            self.assertEqual(set(bars_by_x.keys()), {-50, 0, 60})
            self.assertAlmostEqual(bars_by_x[-50].length, 16.0, delta=0.2)
            self.assertAlmostEqual(bars_by_x[0].length, 16.0, delta=0.2)
            # Bar at x=60 spans both taxiway [-8, 8] and apron [-28, -8] continuously => 36m
            self.assertAlmostEqual(bars_by_x[60].length, 36.0, delta=0.2)

    def test_8_single_source_pavement_precedence_hotspots_and_hold_clipping(self) -> None:
        """Verify single-source AM > DTPP > OSM surface_pavement, AM > DTPP hotspots, hold_short clipping & stopway subtraction."""
        abq_lon, abq_lat = -106.608, 35.039  # AM wins exclusively over DTPP and OSM
        trk_lon, trk_lat = -120.140, 39.320  # DTPP wins exclusively (no OSM splice) + DTPP hotspot
        haf_lon, haf_lat = -122.501, 37.513  # Tier-3 OSM fallback only (no AM, no DTPP)

        with tempfile.TemporaryDirectory() as tmpdir:
            airports_path = _write_fc(
                os.path.join(tmpdir, "airports.geojson"),
                [
                    {
                        "type": "Feature",
                        "geometry": {"type": "Point", "coordinates": [abq_lon, abq_lat]},
                        "properties": {"id": "KABQ", "icao_id": "KABQ", "faa_id": "ABQ", "rank": 1, "longest_runway": 13793},
                    },
                    {
                        "type": "Feature",
                        "geometry": {"type": "Point", "coordinates": [trk_lon, trk_lat]},
                        "properties": {"id": "KTRK", "icao_id": "KTRK", "faa_id": "TRK", "rank": 2, "longest_runway": 7001},
                    },
                    {
                        "type": "Feature",
                        "geometry": {"type": "Point", "coordinates": [haf_lon, haf_lat]},
                        "properties": {"id": "KHAF", "icao_id": "KHAF", "faa_id": "HAF", "rank": 3, "longest_runway": 5000},
                    },
                ],
            )
            # Runways at all 3 airports (E-W centered along y=80 at KTRK so south pavement is adjacent)
            am_rwys_raw = _write_fc(
                os.path.join(tmpdir, "am_runways_raw.geojson"),
                [
                    {
                        "type": "Feature",
                        "geometry": _aeqd_geom_to_geojson(Polygon([(-500, -20), (500, -20), (500, 20), (-500, 20)]), abq_lon, abq_lat),
                        "properties": {"FAA_ID": "ABQ", "ICAO_ID": "KABQ", "RWY_ID": "08/26", "SURFACE": "1", "RWY_OPER": "2"},
                    },
                    {
                        "type": "Feature",
                        "geometry": _aeqd_geom_to_geojson(Polygon([(-400, 60), (400, 60), (400, 100), (-400, 100)]), trk_lon, trk_lat),
                        "properties": {"FAA_ID": "TRK", "ICAO_ID": "KTRK", "RWY_ID": "11/29", "SURFACE": "1", "RWY_OPER": "2"},
                    },
                    {
                        "type": "Feature",
                        "geometry": _aeqd_geom_to_geojson(Polygon([(-300, -15), (300, -15), (300, 15), (-300, 15)]), haf_lon, haf_lat),
                        "properties": {"FAA_ID": "HAF", "ICAO_ID": "KHAF", "RWY_ID": "12/30", "SURFACE": "1", "RWY_OPER": "2"},
                    },
                ],
            )
            am_aprons_raw = _write_fc(
                os.path.join(tmpdir, "am_aprons_raw.geojson"),
                [
                    {
                        "type": "Feature",
                        "geometry": _aeqd_geom_to_geojson(Polygon([(-100, 40), (100, 40), (100, 140), (-100, 140)]), abq_lon, abq_lat),
                        "properties": {"FAA_ID": "ABQ", "ICAO_ID": "KABQ", "DESIGNATOR": "MAIN", "SURFACE": "1", "APRON_OPER": "2"},
                    }
                ],
            )
            am_twys_raw = _write_fc(
                os.path.join(tmpdir, "am_taxiways_raw.geojson"),
                [
                    {
                        "type": "Feature",
                        "geometry": _aeqd_geom_to_geojson(Polygon([(-200, 20), (200, 20), (200, 40), (-200, 40)]), abq_lon, abq_lat),
                        "properties": {"FAA_ID": "ABQ", "ICAO_ID": "KABQ", "DESIGNATOR": "A", "SURFACE": "1", "TWY_OPER": "2"},
                    }
                ],
            )
            am_hotspots_raw = _write_fc(
                os.path.join(tmpdir, "am_hotspots_raw.geojson"),
                [
                    {
                        "type": "Feature",
                        "geometry": _aeqd_geom_to_geojson(Polygon([(-30, 10), (30, 10), (30, 60), (-30, 60)]), abq_lon, abq_lat),
                        "properties": {"FAA_ID": "ABQ", "ICAO_ID": "KABQ", "HOT_ID": "1", "CS_TEXT": "AM authoritative HS 1"},
                    }
                ],
            )
            # DTPP hotspots: KABQ duplicate (MUST BE SUPPRESSED), KTRK HS 1 (KEPT)
            dtpp_hotspots_raw = _write_fc(
                os.path.join(tmpdir, "dtpp_hotspots_raw.geojson"),
                [
                    {
                        "type": "Feature",
                        "geometry": _aeqd_geom_to_geojson(Polygon([(-25, 15), (25, 15), (25, 55), (-25, 55)]), abq_lon, abq_lat),
                        "properties": {"airport_id": "KABQ", "hot_id": "HS 1", "description": "DTPP duplicate", "source": "DTPP"},
                    },
                    {
                        "type": "Feature",
                        "geometry": _aeqd_geom_to_geojson(Polygon([(-20, 0), (20, 0), (20, 30), (-20, 30)]), trk_lon, trk_lat),
                        "properties": {"airport_id": "KTRK", "hot_id": "HS 1", "description": "Converging twy", "source": "DTPP"},
                    },
                ],
            )
            # KTRK DTPP pavement: main ramp/twy x in [-200, 200], y in [-20, 20] + overlap onto runway (to test subtraction)
            # + overlap onto OSM stopway x in [400, 460], y in [60, 100] (to test stopway subtraction)
            trk_dtpp_main = Polygon([(-200, -20), (200, -20), (200, 20), (-200, 20)])
            trk_dtpp_on_rwy = Polygon([(-50, 60), (50, 60), (50, 100), (-50, 100)])
            trk_dtpp_on_stp = Polygon([(400, 60), (460, 60), (460, 100), (400, 100)])
            dtpp_pavement_raw = _write_fc(
                os.path.join(tmpdir, "dtpp_pavement_raw.geojson"),
                [
                    # KABQ duplicate (MUST BE SUPPRESSED)
                    {
                        "type": "Feature",
                        "geometry": _aeqd_geom_to_geojson(Polygon([(-150, 30), (150, 30), (150, 160), (-150, 160)]), abq_lon, abq_lat),
                        "properties": {"airport_id": "KABQ", "source": "DTPP"},
                    },
                    {
                        "type": "Feature",
                        "geometry": _aeqd_geom_to_geojson(unary_union([trk_dtpp_main, trk_dtpp_on_rwy, trk_dtpp_on_stp]), trk_lon, trk_lat),
                        "properties": {"airport_id": "KTRK", "source": "DTPP"},
                    },
                ],
            )
            osm_polys_raw = _write_fc(
                os.path.join(tmpdir, "osm_polys.geojson"),
                [
                    # KTRK shifted old apron (2m overhang beyond DTPP -> MUST BE DROPPED, zero sliver!)
                    {
                        "type": "Feature",
                        "geometry": _aeqd_geom_to_geojson(Polygon([(-202, -22), (202, -22), (202, 22), (-202, 22)]), trk_lon, trk_lat),
                        "properties": {"aeroway": "apron", "name": "Shifted Old Ramp"},
                    },
                    # KTRK long thin strip (2.5m past 4.5m buffer => ~500 m2, compactness ~1.23 < 2.5 -> DROPPED!)
                    {
                        "type": "Feature",
                        "geometry": _aeqd_geom_to_geojson(Polygon([(-100, 20), (100, 20), (100, 27), (-100, 27)]), trk_lon, trk_lat),
                        "properties": {"aeroway": "apron", "name": "Thin Sliver"},
                    },
                    # KTRK genuinely new ramp abutting east edge (60m x 40m = 2400 m2 -> KEPT flush to x=200!)
                    {
                        "type": "Feature",
                        "geometry": _aeqd_geom_to_geojson(Polygon([(190, -20), (260, -20), (260, 20), (190, 20)]), trk_lon, trk_lat),
                        "properties": {"aeroway": "apron", "name": "New East Ramp"},
                    },
                    # KHAF tier-3 OSM apron (KEPT intact)
                    {
                        "type": "Feature",
                        "geometry": _aeqd_geom_to_geojson(Polygon([(-80, 30), (80, 30), (80, 100), (-80, 100)]), haf_lon, haf_lat),
                        "properties": {"aeroway": "apron", "name": "HAF Ramp"},
                    },
                ],
            )
            osm_lines_raw = _write_fc(
                os.path.join(tmpdir, "osm_lines.geojson"),
                [
                    # KTRK centerline -> suppressed from surface_pavement (DTPP single-source), kept in taxiway_centerlines
                    {
                        "type": "Feature",
                        "geometry": _aeqd_geom_to_geojson(LineString([(-180, 0), (180, 0)]), trk_lon, trk_lat),
                        "properties": {"aeroway": "taxiway", "ref": "A", "width": "18"},
                    },
                    # KHAF centerline -> kept in both surface_pavement and taxiway_centerlines
                    {
                        "type": "Feature",
                        "geometry": _aeqd_geom_to_geojson(LineString([(-200, 25), (200, 25)]), haf_lon, haf_lat),
                        "properties": {"aeroway": "taxiway", "ref": "A", "width": "12"},
                    },
                ],
            )
            osm_points_raw = _write_fc(
                os.path.join(tmpdir, "osm_points.geojson"),
                [
                    # KTRK OSM stopway polygon (MUST be subtracted from DTPP pavement)
                    {
                        "type": "Feature",
                        "geometry": _aeqd_geom_to_geojson(trk_dtpp_on_stp, trk_lon, trk_lat),
                        "properties": {"tag": "stopway", "ref": "29"},
                    },
                    # KTRK overly-wide hold-short way at x = 0 spanning y in [-40, 40] -> clipped flush to DTPP [-20, 20] (40m)
                    {
                        "type": "Feature",
                        "geometry": _aeqd_geom_to_geojson(LineString([(0, -40), (0, 40)]), trk_lon, trk_lat),
                        "properties": {"tag": "holding_position"},
                    },
                ],
            )

            am_rwy_fgb = os.path.join(tmpdir, "am_runways.fgb")
            convert_am_runways(raw_path=am_rwys_raw, output=am_rwy_fgb)
            diag_dir = os.path.join(tmpdir, "diagrams")
            merge_runways(
                cifp_path="",
                cifp_labels_path="",
                am_path=am_rwy_fgb,
                output_path=os.path.join(tmpdir, "runways.fgb"),
                output_labels_path=os.path.join(tmpdir, "runway_labels.fgb"),
                nasr_runways_path="",
                airports_path=airports_path,
                nasr_facilities_path="",
                diagrams_dir=diag_dir,
            )
            build_all_surface_layers(
                airports_path=airports_path,
                nasr_facilities_path="",
                nasr_runways_path="",
                runways_geojsonl_path=os.path.join(diag_dir, "runways.geojsonl"),
                runways_fgb_path="",
                am_aprons_path=am_aprons_raw,
                am_taxiways_path=am_twys_raw,
                am_stopways_path="",
                am_hotspots_path=am_hotspots_raw,
                am_windsocks_path="",
                am_beacons_path="",
                am_buildings_path="",
                dof_path="",
                dtpp_hotspots_path=dtpp_hotspots_raw,
                dtpp_pavement_path=dtpp_pavement_raw,
                osm_polygons_path=osm_polys_raw,
                osm_lines_path=osm_lines_raw,
                osm_points_path=osm_points_raw,
                diagrams_dir=diag_dir,
            )

            pav = _read_geojsonl(os.path.join(diag_dir, "surface_pavement.geojsonl"))
            self._assert_no_empty_or_null_props(pav)
            abq_pav = [a for a in pav if a["properties"]["airport_id"] == "KABQ"]
            trk_pav = [a for a in pav if a["properties"]["airport_id"] == "KTRK"]
            haf_pav = [a for a in pav if a["properties"]["airport_id"] == "KHAF"]

            # AM wins exclusively at KABQ (apron + taxiway, zero DTPP/OSM)
            self.assertEqual({a["properties"]["source"] for a in abq_pav}, {"AM"})
            self.assertEqual({a["properties"]["kind"] for a in abq_pav}, {"apron", "taxiway"})

            # KTRK has strict single-source DTPP mixed surface (runway & OSM stopway subtracted, ZERO OSM splice!)
            self.assertEqual(len(trk_pav), 1)
            self.assertEqual(trk_pav[0]["properties"]["source"], "DTPP")
            self.assertEqual(trk_pav[0]["properties"]["kind"], "mixed")
            self.assertEqual(trk_pav[0]["tippecanoe"]["minzoom"], 11)
            trk_dtpp_aeqd = project_to_aeqd(shape(trk_pav[0]["geometry"]), trk_lon, trk_lat)
            self.assertAlmostEqual(trk_dtpp_aeqd.area, 400.0 * 40.0, delta=25.0)

            # KHAF tier-3 OSM intact with both apron & taxiway kinds
            self.assertEqual({a["properties"]["source"] for a in haf_pav}, {"OSM"})
            self.assertEqual({a["properties"]["kind"] for a in haf_pav}, {"apron", "taxiway"})

            # Centerlines preserved on ALL airports including DTPP KTRK
            cls = _read_geojsonl(os.path.join(diag_dir, "taxiway_centerlines.geojsonl"))
            self.assertEqual(len([c for c in cls if c["properties"]["airport_id"] == "KTRK"]), 1)

            # AM_Hotspot wins over DTPP at KABQ; DTPP HS 1 emitted at KTRK
            hots = _read_geojsonl(os.path.join(diag_dir, "hotspots.geojsonl"))
            self._assert_no_empty_or_null_props(hots)
            abq_hots = [h for h in hots if h["properties"]["airport_id"] == "KABQ"]
            trk_hots = [h for h in hots if h["properties"]["airport_id"] == "KTRK"]
            self.assertEqual(len(abq_hots), 1)
            self.assertEqual(abq_hots[0]["properties"]["source"], "AM")
            self.assertEqual(len(trk_hots), 1)
            self.assertEqual(trk_hots[0]["properties"]["source"], "DTPP")
            self.assertEqual(trk_hots[0]["properties"]["hot_id"], "HS 1")
            self.assertEqual(trk_hots[0]["tippecanoe"]["minzoom"], 12)

            # Hold-short bar clipped flush to KTRK DTPP pavement (40 m span y in [-20, 20])
            holds = _read_geojsonl(os.path.join(diag_dir, "hold_shorts.geojsonl"))
            self.assertEqual(len(holds), 1)
            bar_aeqd = project_to_aeqd(shape(holds[0]["geometry"]), trk_lon, trk_lat)
            self.assertAlmostEqual(bar_aeqd.length, 40.0, delta=0.3)
            self.assertTrue(bar_aeqd.difference(trk_dtpp_aeqd.buffer(0.2)).is_empty)

    def test_9_project_aeqd_to_snapped_wgs84_eliminates_rounding_invalidity(self) -> None:
        """Verify 1e-6 deg topological snapping produces valid Polygon/MultiPolygon after 6-decimal GeoJSON rounding."""
        from src.diagrams import geometry_to_rounded_geojson
        from src.diagrams.build_surface import _project_aeqd_to_snapped_wgs84

        lon0, lat0 = -104.8536, 39.5794
        # Sub-0.1m pinched neck mimics the real KAPA/KBNA rounding self-intersection mode.
        pinched = Polygon(
            [
                (-100.0, -50.0),
                (100.0, -50.0),
                (100.0, 50.0),
                (0.02, 50.0),
                (0.02, 0.01),
                (0.0, 0.01),
                (0.0, 50.0),
                (-100.0, 50.0),
            ]
        )
        snapped = _project_aeqd_to_snapped_wgs84(pinched, lon0, lat0)
        self.assertIsNotNone(snapped)
        assert snapped is not None
        self.assertTrue(snapped.is_valid)
        rounded = geometry_to_rounded_geojson(snapped, decimals=6)
        self.assertIsNotNone(rounded)
        assert rounded is not None
        self.assertTrue(shape(rounded).is_valid)

    def test_10_dtpp_surface_overrides_force_osm_without_affecting_am_or_hotspots(self) -> None:
        """Verify `force_osm_pavement` overrides DTPP pavement -> OSM without altering AM layers or DTPP hotspots."""
        import io
        from contextlib import redirect_stdout

        abq_lon, abq_lat = -106.608, 35.039
        trk_lon, trk_lat = -120.140, 39.320

        with tempfile.TemporaryDirectory() as tmpdir:
            airports_path = _write_fc(
                os.path.join(tmpdir, "airports.geojson"),
                [
                    {
                        "type": "Feature",
                        "geometry": {"type": "Point", "coordinates": [abq_lon, abq_lat]},
                        "properties": {"id": "KABQ", "icao_id": "KABQ", "faa_id": "ABQ", "rank": 1, "longest_runway": 13793},
                    },
                    {
                        "type": "Feature",
                        "geometry": {"type": "Point", "coordinates": [trk_lon, trk_lat]},
                        "properties": {"id": "KTRK", "icao_id": "KTRK", "faa_id": "TRK", "rank": 2, "longest_runway": 7001},
                    },
                ],
            )
            am_aprons_raw = _write_fc(
                os.path.join(tmpdir, "am_aprons_raw.geojson"),
                [
                    {
                        "type": "Feature",
                        "geometry": _aeqd_geom_to_geojson(Polygon([(-100, 40), (100, 40), (100, 140), (-100, 140)]), abq_lon, abq_lat),
                        "properties": {"FAA_ID": "ABQ", "ICAO_ID": "KABQ", "DESIGNATOR": "MAIN", "SURFACE": "1", "APRON_OPER": "2"},
                    }
                ],
            )
            am_hotspots_raw = _write_fc(
                os.path.join(tmpdir, "am_hotspots_raw.geojson"),
                [
                    {
                        "type": "Feature",
                        "geometry": _aeqd_geom_to_geojson(Polygon([(-30, 10), (30, 10), (30, 60), (-30, 60)]), abq_lon, abq_lat),
                        "properties": {"FAA_ID": "ABQ", "ICAO_ID": "KABQ", "HOT_ID": "1", "CS_TEXT": "AM HS 1"},
                    }
                ],
            )
            dtpp_hotspots_raw = _write_fc(
                os.path.join(tmpdir, "dtpp_hotspots_raw.geojson"),
                [
                    {
                        "type": "Feature",
                        "geometry": _aeqd_geom_to_geojson(Polygon([(-20, 0), (20, 0), (20, 30), (-20, 30)]), trk_lon, trk_lat),
                        "properties": {"airport_id": "KTRK", "hot_id": "HS 1", "description": "Keep hotspot", "source": "DTPP"},
                    }
                ],
            )
            dtpp_pavement_raw = _write_fc(
                os.path.join(tmpdir, "dtpp_pavement_raw.geojson"),
                [
                    {
                        "type": "Feature",
                        "geometry": _aeqd_geom_to_geojson(Polygon([(-200, -20), (200, -20), (200, 20), (-200, 20)]), trk_lon, trk_lat),
                        "properties": {"airport_id": "KTRK", "source": "DTPP"},
                    }
                ],
            )
            osm_polys_raw = _write_fc(
                os.path.join(tmpdir, "osm_polys.geojson"),
                [
                    {
                        "type": "Feature",
                        "geometry": _aeqd_geom_to_geojson(Polygon([(-100, -30), (100, -30), (100, 30), (-100, 30)]), trk_lon, trk_lat),
                        "properties": {"aeroway": "apron", "name": "OSM Fallback Ramp"},
                    }
                ],
            )
            osm_lines_raw = _write_fc(
                os.path.join(tmpdir, "osm_lines.geojson"),
                [
                    {
                        "type": "Feature",
                        "geometry": _aeqd_geom_to_geojson(LineString([(-180, 0), (180, 0)]), abq_lon, abq_lat),
                        "properties": {"aeroway": "taxiway", "ref": "A", "width": "18"},
                    },
                    {
                        "type": "Feature",
                        "geometry": _aeqd_geom_to_geojson(LineString([(-180, 0), (180, 0)]), trk_lon, trk_lat),
                        "properties": {"aeroway": "taxiway", "ref": "A", "width": "18"},
                    },
                ],
            )
            overrides_path = os.path.join(tmpdir, "surface_overrides.json")
            with open(overrides_path, "w", encoding="utf-8") as f:
                json.dump(
                    {
                        "force_osm_pavement": {
                            "KTRK": {"reason": "visual QA stale ramp", "added": "2026-12-23"},
                            "KABQ": {"reason": "should not affect AM", "added": "2026-12-23"},
                        }
                    },
                    f,
                )

            diag_dir = os.path.join(tmpdir, "diagrams")
            buf = io.StringIO()
            with redirect_stdout(buf):
                build_all_surface_layers(
                    airports_path=airports_path,
                    nasr_facilities_path="",
                    nasr_runways_path="",
                    runways_geojsonl_path="",
                    runways_fgb_path="",
                    am_aprons_path=am_aprons_raw,
                    am_taxiways_path="",
                    am_stopways_path="",
                    am_hotspots_path=am_hotspots_raw,
                    am_windsocks_path="",
                    am_beacons_path="",
                    am_buildings_path="",
                    dof_path="",
                    dtpp_hotspots_path=dtpp_hotspots_raw,
                    dtpp_pavement_path=dtpp_pavement_raw,
                    dtpp_overrides_path=overrides_path,
                    osm_polygons_path=osm_polys_raw,
                    osm_lines_path=osm_lines_raw,
                    osm_points_path="",
                    diagrams_dir=diag_dir,
                )

            self.assertIn("visual QA stale ramp", buf.getvalue())
            self.assertIn("KTRK", buf.getvalue())

            pav = _read_geojsonl(os.path.join(diag_dir, "surface_pavement.geojsonl"))
            trk_pav = [a for a in pav if a["properties"]["airport_id"] == "KTRK"]
            abq_pav = [a for a in pav if a["properties"]["airport_id"] == "KABQ"]
            trk_aprons = [a for a in trk_pav if a["properties"]["kind"] == "apron"]
            trk_twys = [a for a in trk_pav if a["properties"]["kind"] == "taxiway"]
            self.assertEqual({a["properties"]["source"] for a in trk_pav}, {"OSM"})
            self.assertEqual(len(trk_aprons), 1)
            self.assertEqual(trk_aprons[0]["properties"]["name"], "OSM Fallback Ramp")
            self.assertEqual(len(trk_twys), 1)
            self.assertEqual({a["properties"]["source"] for a in abq_pav}, {"AM"})
            self.assertEqual({a["properties"]["kind"] for a in abq_pav}, {"apron"})

            cls = _read_geojsonl(os.path.join(diag_dir, "taxiway_centerlines.geojsonl"))
            self.assertEqual(len([c for c in cls if c["properties"]["airport_id"] == "KABQ"]), 1)

            hots = _read_geojsonl(os.path.join(diag_dir, "hotspots.geojsonl"))
            by_apt = {h["properties"]["airport_id"]: h["properties"]["source"] for h in hots}
            self.assertEqual(by_apt, {"KABQ": "AM", "KTRK": "DTPP"})

    def test_11_aeqd_projection_roundtrip_and_geod_accuracy(self) -> None:
        """Verify parallel-curvature sign and phi-evaluated parallel radius against WGS84 Geod."""
        import math

        from pyproj import Geod

        from src.diagrams import project_array_to_aeqd

        geod = Geod(ellps="WGS84")
        lon0, lat0 = -122.375, 37.619
        for dlon, dlat in [(-0.02, -0.02), (-0.02, 0.02), (0.02, -0.02), (0.02, 0.02), (0.02, 0.0), (0.0, 0.02)]:
            lon, lat = lon0 + dlon, lat0 + dlat
            pt_wgs = Point(lon, lat)
            pt_xy = project_to_aeqd(pt_wgs, lon0, lat0)
            arr_xy = project_array_to_aeqd([pt_wgs], lon0, lat0)[0]
            self.assertAlmostEqual(pt_xy.x, arr_xy.x, places=9)
            self.assertAlmostEqual(pt_xy.y, arr_xy.y, places=9)

            az_fwd, _az_back, dist_m = geod.inv(lon0, lat0, lon, lat)
            gx = dist_m * math.sin(math.radians(az_fwd))
            gy = dist_m * math.cos(math.radians(az_fwd))
            err_m = math.hypot(pt_xy.x - gx, pt_xy.y - gy)
            self.assertLess(err_m, 0.05, f"AEQD error {err_m:.4f}m at ({dlon}, {dlat}) exceeded 0.05m")

            back = project_from_aeqd(pt_xy, lon0, lat0)
            _, _, rt_err_m = geod.inv(lon, lat, back.x, back.y)
            self.assertLess(rt_err_m, 0.005, f"AEQD round-trip error {rt_err_m:.6f}m at ({dlon}, {dlat}) exceeded 0.005m")


if __name__ == "__main__":
    unittest.main()
