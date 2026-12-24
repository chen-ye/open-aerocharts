import json
import os
import tempfile
import unittest

import geopandas as gpd
import numpy as np
from shapely.geometry import Point

from src.common.utils import fgb_to_geojsonl
from src.diagrams import clean_properties, make_geojsonl_feature, write_geojsonl
from src.pmtiles.build import _fgb_layer_arg


class TestGeojsonlHelpers(unittest.TestCase):
    def test_clean_properties_coerces_numpy_and_omits_empty(self) -> None:
        cleaned = clean_properties(
            {
                "i32": np.int32(42),
                "i64": np.int64(16800),
                "u8": np.uint8(3),
                "f32": np.float32(1.5),
                "f64": np.float64(-0.0),
                "nan": np.float64(np.nan),
                "inf": np.float64(np.inf),
                "ninf": float("-inf"),
                "b_np": np.bool_(True),
                "b_py": False,
                "none": None,
                "empty": "",
                "ws": "   ",
                "text": "  KPAO  ",
            }
        )
        self.assertEqual(
            cleaned,
            {
                "i32": 42,
                "i64": 16800,
                "u8": 3,
                "f32": 1.5,
                "f64": 0.0,
                "b_np": True,
                "b_py": False,
                "text": "KPAO",
            },
        )
        self.assertIs(type(cleaned["i32"]), int)
        self.assertIs(type(cleaned["i64"]), int)
        self.assertIs(type(cleaned["u8"]), int)
        self.assertIs(type(cleaned["f32"]), float)
        self.assertIs(type(cleaned["f64"]), float)
        self.assertIs(type(cleaned["b_np"]), bool)
        self.assertIs(type(cleaned["b_py"]), bool)

    def test_make_and_write_geojsonl_preserves_native_ints_and_optional_minzoom(self) -> None:
        ft_no_mz = make_geojsonl_feature(
            Point(-118.5000004, 36.5000004),
            {"cell_id": "N36W119", "mora_ft": np.int64(16800), "empty": "", "missing": None},
        )
        assert ft_no_mz is not None
        self.assertNotIn("tippecanoe", ft_no_mz)
        self.assertEqual(ft_no_mz["geometry"]["coordinates"], [-118.5, 36.5])
        self.assertEqual(ft_no_mz["properties"], {"cell_id": "N36W119", "mora_ft": 16800})
        self.assertIs(type(ft_no_mz["properties"]["mora_ft"]), int)

        ft_with_mz = make_geojsonl_feature(Point(-122.1, 37.4), {"rank": 1}, minzoom=6)
        assert ft_with_mz is not None
        self.assertEqual(ft_with_mz["tippecanoe"], {"minzoom": 6})

        with tempfile.TemporaryDirectory() as tmpdir:
            out_path = os.path.join(tmpdir, "nested", "sample.geojsonl")
            count = write_geojsonl((f for f in [ft_no_mz, None, ft_with_mz]), out_path)
            self.assertEqual(count, 2)
            with open(out_path, encoding="utf-8") as f:
                raw_lines = [line.strip() for line in f if line.strip()]
            self.assertEqual(len(raw_lines), 2)
            self.assertIn('"mora_ft":16800', raw_lines[0])
            parsed = json.loads(raw_lines[0])
            self.assertIs(type(parsed["properties"]["mora_ft"]), int)
            self.assertNotIn("empty", parsed["properties"])
            self.assertNotIn("missing", parsed["properties"])

    def test_fgb_to_geojsonl_sorts_rank_and_omits_nulls(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            fgb_path = os.path.join(tmpdir, "sample.fgb")
            geojsonl_path = os.path.join(tmpdir, "sample.geojsonl")

            gdf = gpd.GeoDataFrame(
                {
                    "id": ["C", "A", "B"],
                    "mora_ft": np.array([3500, 16800, 0], dtype=np.int64),
                    "elev_ft": np.array([np.nan, 7096.0, 0.0], dtype=np.float64),
                    "is_high": [False, True, False],
                    "note": ["", "  high  ", "   "],
                    "rank": np.array([5, 1, 3], dtype=np.int64),
                    "geometry": [Point(-122.0, 37.0), Point(-118.5, 36.5), Point(-120.0, 38.0)],
                },
                crs="EPSG:4326",
            )
            gdf.to_file(fgb_path, driver="FlatGeobuf", engine="pyogrio", layer_options={"SPATIAL_INDEX": "NO"})

            count = fgb_to_geojsonl(fgb_path, geojsonl_path)
            self.assertEqual(count, 3)

            with open(geojsonl_path, encoding="utf-8") as f:
                rows = [json.loads(line) for line in f]

            self.assertEqual([r["properties"]["rank"] for r in rows], [1, 3, 5])
            self.assertEqual([r["properties"]["id"] for r in rows], ["A", "B", "C"])
            for r in rows:
                self.assertNotIn("tippecanoe", r)
                self.assertIs(type(r["properties"]["rank"]), int)
                self.assertIs(type(r["properties"]["mora_ft"]), int)
                self.assertIs(type(r["properties"]["is_high"]), bool)

            self.assertEqual(rows[0]["properties"]["mora_ft"], 16800)
            self.assertEqual(rows[0]["properties"]["note"], "high")
            self.assertEqual(rows[0]["properties"]["elev_ft"], 7096.0)
            self.assertNotIn("note", rows[1]["properties"])
            self.assertEqual(rows[1]["properties"]["elev_ft"], 0.0)
            self.assertNotIn("note", rows[2]["properties"])
            self.assertNotIn("elev_ft", rows[2]["properties"])

            # Empty GeoDataFrame overwrites stale geojsonl and returns 0
            empty_fgb = os.path.join(tmpdir, "empty.fgb")
            empty_gdf = gpd.GeoDataFrame({"rank": [], "geometry": []}, crs="EPSG:4326")
            empty_gdf.to_file(empty_fgb, driver="FlatGeobuf", engine="pyogrio", layer_options={"SPATIAL_INDEX": "NO"})
            self.assertEqual(fgb_to_geojsonl(empty_fgb, geojsonl_path), 0)
            with open(geojsonl_path, encoding="utf-8") as f:
                self.assertEqual(f.read(), "")

    def test_fgb_layer_arg(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            missing = os.path.join(tmpdir, "missing.fgb")
            self.assertIsNone(_fgb_layer_arg("opt", missing, required=False))
            with self.assertRaises(FileNotFoundError):
                _fgb_layer_arg("req", missing, required=True)

            empty_fgb = os.path.join(tmpdir, "empty.fgb")
            gpd.GeoDataFrame({"rank": [], "geometry": []}, crs="EPSG:4326").to_file(
                empty_fgb, driver="FlatGeobuf", engine="pyogrio", layer_options={"SPATIAL_INDEX": "NO"}
            )
            self.assertIsNone(_fgb_layer_arg("opt", empty_fgb, required=False))
            with self.assertRaises(ValueError):
                _fgb_layer_arg("req", empty_fgb, required=True)

            fgb_path = os.path.join(tmpdir, "navaids.fgb")
            gpd.GeoDataFrame({"rank": [1], "geometry": [Point(-122.0, 37.0)]}, crs="EPSG:4326").to_file(
                fgb_path, driver="FlatGeobuf", engine="pyogrio", layer_options={"SPATIAL_INDEX": "NO"}
            )
            arg = _fgb_layer_arg("navaids", fgb_path, required=True)
            self.assertEqual(arg, f"-L navaids:{os.path.join(tmpdir, 'navaids.geojsonl')}")
