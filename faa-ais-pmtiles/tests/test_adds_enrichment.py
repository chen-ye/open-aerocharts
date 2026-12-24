import json
import os
import tempfile
import unittest
from unittest import mock

import geopandas as gpd
import shapefile
from shapely.geometry import Polygon

from src.adds import fetch as adds_fetch
from src.adds.airspaces_3d import BIT_TRSA, classify_3d_bit
from src.adds.convert import (
    build_deduped_boundary_lines,
    convert_airspaces,
    convert_boundary_airspace,
    convert_sua,
)
from src.osm import fetch as osm_fetch
from src.vfr import fetch as vfr_fetch


class TestAddsSuaMetadataEnrichment(unittest.TestCase):
    def test_convert_sua_strips_and_preserves_all_metadata_fields(self) -> None:
        sua_geojson = {
            "type": "FeatureCollection",
            "features": [
                {
                    "type": "Feature",
                    "geometry": {
                        "type": "Polygon",
                        "coordinates": [[[-121.5, 36.5], [-121.0, 36.5], [-121.0, 37.0], [-121.5, 36.5]]],
                    },
                    "properties": {
                        "NAME": " R-2508 ",
                        "TYPE_CODE": "R",
                        "UPPER_VAL": "200",
                        "UPPER_UOM": "FL",
                        "UPPER_CODE": "STD",
                        "LOWER_VAL": "500",
                        "LOWER_UOM": "FT",
                        "LOWER_CODE": "SFC",
                        "TIMESOFUSE": " 0600 - 2200, MON - FRI ",
                        "GMTOFFSET": " -8 ",
                        "DST_CODE": " 1 ",
                        "CONT_AGENT": " FAA, LOS ANGELES ARTCC ",
                        "COMM_NAME": " JOSHUA CONTROL ",
                        "SECTOR": " SECTOR A ",
                        "EXCLUSION": " 1 ",
                        "REMARKS": " EXCLUDES CLASS D AIRSPACE ",
                    },
                },
                {
                    "type": "Feature",
                    "geometry": {
                        "type": "Polygon",
                        "coordinates": [[[-120.5, 36.5], [-120.0, 36.5], [-120.0, 37.0], [-120.5, 36.5]]],
                    },
                    "properties": {
                        "NAME": "MOA TEST",
                        "TYPE_CODE": "MOA",
                        "UPPER_VAL": "18000",
                        "UPPER_UOM": "FT",
                        "UPPER_CODE": "MSL",
                        "LOWER_VAL": "1000",
                        "LOWER_UOM": "FT",
                        "LOWER_CODE": "MSL",
                        "TIMESOFUSE": None,
                        "GMTOFFSET": 0,
                        "DST_CODE": None,
                        "CONT_AGENT": None,
                        "COMM_NAME": None,
                        "SECTOR": None,
                        "EXCLUSION": 0,
                        "REMARKS": None,
                    },
                },
            ],
        }

        with tempfile.TemporaryDirectory() as tmpdir:
            sua_path = os.path.join(tmpdir, "sua_raw.geojson")
            with open(sua_path, "w") as f:
                json.dump(sua_geojson, f)

            feats = convert_sua(sua_path=sua_path)
            self.assertEqual(len(feats), 2)

            p0 = feats[0]["properties"]
            self.assertEqual(p0["times_of_use"], "0600 - 2200, MON - FRI")
            self.assertEqual(p0["gmt_offset"], "-8")
            self.assertEqual(p0["dst_code"], "1")
            self.assertEqual(p0["controlling_agency"], "FAA, LOS ANGELES ARTCC")
            self.assertEqual(p0["comm_name"], "JOSHUA CONTROL")
            self.assertEqual(p0["sector"], "SECTOR A")
            self.assertEqual(p0["exclusion"], "1")
            self.assertEqual(p0["remarks"], "EXCLUDES CLASS D AIRSPACE")

            p1 = feats[1]["properties"]
            self.assertEqual(p1["gmt_offset"], "0")
            self.assertEqual(p1["exclusion"], "0")
            for field in (
                "times_of_use",
                "dst_code",
                "controlling_agency",
                "comm_name",
                "sector",
                "remarks",
            ):
                self.assertEqual(p1[field], "")

    def test_convert_airspaces_retains_sua_metadata_and_dissolves_controlled_cleanly(self) -> None:
        sua_geojson = {
            "type": "FeatureCollection",
            "features": [
                {
                    "type": "Feature",
                    "geometry": {
                        "type": "Polygon",
                        "coordinates": [[[-121.0, 36.0], [-120.5, 36.0], [-120.5, 36.5], [-121.0, 36.5], [-121.0, 36.0]]],
                    },
                    "properties": {
                        "NAME": "R-2508",
                        "TYPE_CODE": "R",
                        "UPPER_VAL": "180",
                        "UPPER_UOM": "FL",
                        "UPPER_CODE": "STD",
                        "LOWER_VAL": "0",
                        "LOWER_UOM": "FT",
                        "LOWER_CODE": "SFC",
                        "TIMESOFUSE": " CONT ",
                        "GMTOFFSET": "-8",
                        "DST_CODE": "1",
                        "CONT_AGENT": "FAA, OAKLAND ARTCC",
                        "COMM_NAME": "OAKLAND CENTER",
                        "SECTOR": "NORTH",
                        "EXCLUSION": "0",
                        "REMARKS": "ACTIVE BY NOTAM",
                    },
                },
                {
                    "type": "Feature",
                    "geometry": {
                        "type": "Polygon",
                        "coordinates": [[[-120.5, 36.0], [-120.0, 36.0], [-120.0, 36.5], [-120.5, 36.5], [-120.5, 36.0]]],
                    },
                    "properties": {
                        "NAME": "R-2508",
                        "TYPE_CODE": "R",
                        "UPPER_VAL": "180",
                        "UPPER_UOM": "FL",
                        "UPPER_CODE": "STD",
                        "LOWER_VAL": "0",
                        "LOWER_UOM": "FT",
                        "LOWER_CODE": "SFC",
                        "TIMESOFUSE": "CONT",
                        "GMTOFFSET": "-8",
                        "DST_CODE": "1",
                        "CONT_AGENT": "FAA, OAKLAND ARTCC",
                        "COMM_NAME": "OAKLAND CENTER",
                        "SECTOR": "NORTH",
                        "EXCLUSION": "0",
                        "REMARKS": "ACTIVE BY NOTAM",
                    },
                },
                {
                    "type": "Feature",
                    "geometry": {
                        "type": "Polygon",
                        "coordinates": [[[-120.5, 36.0], [-120.0, 36.0], [-120.0, 36.5], [-120.5, 36.5], [-120.5, 36.0]]],
                    },
                    "properties": {
                        "NAME": "R-2508",
                        "TYPE_CODE": "R",
                        "UPPER_VAL": "180",
                        "UPPER_UOM": "FL",
                        "UPPER_CODE": "STD",
                        "LOWER_VAL": "0",
                        "LOWER_UOM": "FT",
                        "LOWER_CODE": "SFC",
                        "TIMESOFUSE": "0800 - 1700",
                        "GMTOFFSET": "-8",
                        "DST_CODE": "1",
                        "CONT_AGENT": "FAA, OAKLAND ARTCC",
                        "COMM_NAME": "OAKLAND CENTER",
                        "SECTOR": "SOUTH",
                        "EXCLUSION": "1",
                        "REMARKS": "EXCLUDES AIRPORT",
                    },
                },
            ],
        }

        mode_c_geojson = {
            "type": "FeatureCollection",
            "features": [
                {
                    "type": "Feature",
                    "geometry": {
                        "type": "Polygon",
                        "coordinates": [[[-122.5, 37.5], [-122.0, 37.5], [-122.0, 38.0], [-122.5, 38.0], [-122.5, 37.5]]],
                    },
                    "properties": {
                        "IDENT": "SFO",
                        "NAME": "SAN FRANCISCO INTL MODE C",
                        "LOCAL_TYPE": "MODE C",
                        "UPPER_VAL": 10000,
                        "UPPER_UOM": "FT",
                        "UPPER_CODE": "MSL",
                        "LOWER_VAL": 0,
                        "LOWER_UOM": "FT",
                        "LOWER_CODE": "SFC",
                    },
                },
                {
                    "type": "Feature",
                    "geometry": {
                        "type": "Polygon",
                        "coordinates": [[[-122.0, 37.5], [-121.5, 37.5], [-121.5, 38.0], [-122.0, 38.0], [-122.0, 37.5]]],
                    },
                    "properties": {
                        "IDENT": "SFO",
                        "NAME": "SAN FRANCISCO INTL MODE C",
                        "LOCAL_TYPE": "MODE C",
                        "UPPER_VAL": 10000,
                        "UPPER_UOM": "FT",
                        "UPPER_CODE": "MSL",
                        "LOWER_VAL": 0,
                        "LOWER_UOM": "FT",
                        "LOWER_CODE": "SFC",
                    },
                },
            ],
        }

        with tempfile.TemporaryDirectory() as tmpdir:
            shp_dir = os.path.join(tmpdir, "shapefiles")
            os.makedirs(shp_dir)
            shp_path = os.path.join(shp_dir, "Class_Airspace")
            with shapefile.Writer(shp_path) as w:
                w.field("CLASS", "C")
                w.field("LOCAL_TYPE", "C")
                w.field("NAME", "C")
                w.field("UPPER_VAL", "C")
                w.field("LOWER_VAL", "C")
                w.field("UPPER_CODE", "C")
                w.field("LOWER_CODE", "C")
                w.poly([[[-122.4, 37.6], [-122.4, 37.7], [-122.3, 37.7], [-122.3, 37.6], [-122.4, 37.6]]])
                w.record("B", "CLASS_B", "SFO CLASS B", "10000", "SFC", "MSL", "SFC")
                w.poly([[[-122.3, 37.6], [-122.3, 37.7], [-122.2, 37.7], [-122.2, 37.6], [-122.3, 37.6]]])
                w.record("B", "CLASS_B", "SFO CLASS B", "10000", "SFC", "MSL", "SFC")

            sua_path = os.path.join(tmpdir, "sua_raw.geojson")
            mode_c_path = os.path.join(tmpdir, "mode_c_raw.geojson")
            out_critical = os.path.join(tmpdir, "airspaces.fgb")
            out_e = os.path.join(tmpdir, "airspaces_e.fgb")
            with open(sua_path, "w") as f:
                json.dump(sua_geojson, f)
            with open(mode_c_path, "w") as f:
                json.dump(mode_c_geojson, f)

            convert_airspaces(
                output_critical=out_critical,
                output_e=out_e,
                shp_dir=shp_dir,
                sua_path=sua_path,
                mode_c_path=mode_c_path,
                boundary_path=os.path.join(tmpdir, "missing_boundary.geojson"),
            )

            gdf = gpd.read_file(out_critical, engine="pyogrio")
            # 2 identical SUA polygons dissolve to 1; 1 distinct-metadata SUA stays separate -> 2 SUA rows
            # 2 identical Mode C polygons dissolve to 1; 2 identical Class B polygons dissolve to 1 -> 4 rows total
            self.assertEqual(len(gdf), 4)

            sua_rows = gdf[gdf["is_sua"]].sort_values("sector").reset_index(drop=True)
            self.assertEqual(len(sua_rows), 2)

            north = sua_rows.iloc[0]
            self.assertEqual(north["times_of_use"], "CONT")
            self.assertEqual(north["gmt_offset"], "-8")
            self.assertEqual(north["dst_code"], "1")
            self.assertEqual(north["controlling_agency"], "FAA, OAKLAND ARTCC")
            self.assertEqual(north["comm_name"], "OAKLAND CENTER")
            self.assertEqual(north["sector"], "NORTH")
            self.assertEqual(north["exclusion"], "0")
            self.assertEqual(north["remarks"], "ACTIVE BY NOTAM")

            south = sua_rows.iloc[1]
            self.assertEqual(south["times_of_use"], "0800 - 1700")
            self.assertEqual(south["sector"], "SOUTH")
            self.assertEqual(south["exclusion"], "1")
            self.assertEqual(south["remarks"], "EXCLUDES AIRPORT")

            non_sua_rows = gdf[~gdf["is_sua"]]
            self.assertEqual(len(non_sua_rows), 2)
            for _, row in non_sua_rows.iterrows():
                for field in (
                    "times_of_use",
                    "gmt_offset",
                    "dst_code",
                    "controlling_agency",
                    "comm_name",
                    "sector",
                    "exclusion",
                    "remarks",
                ):
                    self.assertEqual(row[field], "")


class TestBoundaryAirspaceBufferCleanup(unittest.TestCase):
    def test_convert_boundary_airspace_repairs_invalid_sliver_polygon_via_buffer_zero(self) -> None:
        # Bowtie / self-touching ring with a degenerate sliver (invalid polygon)
        invalid_coords = [
            [179.0, 50.0],
            [180.0, 50.0],
            [180.0, 51.0],
            [179.5, 50.5],
            [180.0, 50.0],
            [179.0, 51.0],
            [179.0, 50.0],
        ]
        self.assertFalse(Polygon(invalid_coords).is_valid)

        # Purely collinear degenerate ring collapses to empty under buffer(0) and should be dropped
        degenerate_coords = [
            [179.0, 40.0],
            [180.0, 40.0],
            [179.5, 40.0],
            [179.0, 40.0],
        ]

        raw_geojson = {
            "type": "FeatureCollection",
            "features": [
                {
                    "type": "Feature",
                    "geometry": {
                        "type": "Polygon",
                        "coordinates": [invalid_coords],
                    },
                    "properties": {
                        "NAME": "ANCHORAGE OCEANIC FIR",
                        "IDENT": "PAZA",
                        "TYPE_CODE": "FIR",
                        "LOCAL_TYPE": "FIR",
                        "SECTOR": "OCEANIC",
                        "UPPER_VAL": -9998,
                        "UPPER_UOM": None,
                        "UPPER_CODE": "UNLTD",
                        "LOWER_VAL": 0,
                        "LOWER_UOM": "FT",
                        "LOWER_CODE": "SFC",
                    },
                },
                {
                    "type": "Feature",
                    "geometry": {
                        "type": "Polygon",
                        "coordinates": [degenerate_coords],
                    },
                    "properties": {
                        "NAME": "DEGENERATE SLIVER",
                        "IDENT": "SLV",
                        "TYPE_CODE": "FIR",
                        "LOCAL_TYPE": "FIR",
                    },
                },
            ],
        }

        with tempfile.TemporaryDirectory() as tmpdir:
            raw_path = os.path.join(tmpdir, "boundary_raw.geojson")
            out_path = os.path.join(tmpdir, "boundary.fgb")
            with open(raw_path, "w") as f:
                json.dump(raw_geojson, f)

            convert_boundary_airspace(raw_path=raw_path, output=out_path)
            self.assertTrue(os.path.exists(out_path))

            gdf = gpd.read_file(out_path, engine="pyogrio")
            self.assertEqual(len(gdf), 1)
            row = gdf.iloc[0]
            self.assertEqual(row["name"], "ANCHORAGE OCEANIC FIR")
            self.assertFalse(row.geometry.is_empty)
            self.assertTrue(row.geometry.is_valid)

    def test_trsa_routes_to_airspaces_and_excluded_from_boundary(self) -> None:
        raw_geojson = {
            "type": "FeatureCollection",
            "features": [
                {
                    "type": "Feature",
                    "geometry": {
                        "type": "Polygon",
                        "coordinates": [[[-116.6, 33.7], [-116.3, 33.7], [-116.3, 33.9], [-116.6, 33.9], [-116.6, 33.7]]],
                    },
                    "properties": {
                        "NAME": "PALM SPRINGS TRSA",
                        "IDENT": "KPSP",
                        "TYPE_CODE": "TRSA",
                        "LOCAL_TYPE": "TRSA",
                        "SECTOR": " AREA A ",
                        "UPPER_VAL": 10000,
                        "UPPER_UOM": "FT",
                        "UPPER_CODE": "MSL",
                        "LOWER_VAL": 0,
                        "LOWER_UOM": "FT",
                        "LOWER_CODE": "SFC",
                    },
                },
                {
                    "type": "Feature",
                    "geometry": {
                        "type": "Polygon",
                        "coordinates": [[[-122.0, 37.0], [-121.0, 37.0], [-121.0, 38.0], [-122.0, 38.0], [-122.0, 37.0]]],
                    },
                    "properties": {
                        "NAME": "OAKLAND ARTCC",
                        "IDENT": "ZOA",
                        "TYPE_CODE": "ARTCC",
                        "LOCAL_TYPE": "ARTCC",
                        "UPPER_VAL": -9998,
                        "UPPER_UOM": None,
                        "UPPER_CODE": "UNLTD",
                        "LOWER_VAL": 0,
                        "LOWER_UOM": "FT",
                        "LOWER_CODE": "SFC",
                    },
                },
            ],
        }

        with tempfile.TemporaryDirectory() as tmpdir:
            raw_path = os.path.join(tmpdir, "boundary_raw.geojson")
            out_boundary = os.path.join(tmpdir, "boundary.fgb")
            out_critical = os.path.join(tmpdir, "airspaces.fgb")
            out_e = os.path.join(tmpdir, "airspaces_e.fgb")
            with open(raw_path, "w") as f:
                json.dump(raw_geojson, f)

            convert_airspaces(
                output_critical=out_critical,
                output_e=out_e,
                shp_dir=os.path.join(tmpdir, "missing_shp"),
                sua_path=os.path.join(tmpdir, "missing_sua.geojson"),
                mode_c_path=os.path.join(tmpdir, "missing_mode_c.geojson"),
                boundary_path=raw_path,
            )
            convert_boundary_airspace(raw_path=raw_path, output=out_boundary)

            gdf_air = gpd.read_file(out_critical, engine="pyogrio")
            self.assertEqual(len(gdf_air), 1)
            trsa = gdf_air.iloc[0]
            self.assertEqual(trsa["name"], "PALM SPRINGS TRSA")
            self.assertEqual(trsa["type"], "TRSA")
            self.assertEqual(trsa["airspace_class"], "TRSA")
            self.assertEqual(trsa["local_type"], "TRSA")
            self.assertFalse(bool(trsa["is_sua"]))
            self.assertEqual(trsa["lower_limit"], "SFC")
            self.assertEqual(trsa["upper_limit"], "10000")
            self.assertAlmostEqual(float(trsa["lower_m"]), 0.0)
            self.assertAlmostEqual(float(trsa["upper_m"]), 10000.0 * 0.3048)
            self.assertTrue(bool(trsa["lower_is_agl"]))
            self.assertFalse(bool(trsa["upper_is_agl"]))
            self.assertEqual(trsa["sector"], "AREA A")
            self.assertEqual(classify_3d_bit(trsa["is_sua"], trsa["airspace_class"]), BIT_TRSA)

            gdf_bnd = gpd.read_file(out_boundary, engine="pyogrio")
            self.assertEqual(len(gdf_bnd), 1)
            self.assertEqual(gdf_bnd.iloc[0]["type"], "ARTCC")
            self.assertEqual(len(gdf_bnd[gdf_bnd["type"] == "TRSA"]), 0)

    def test_build_deduped_boundary_lines_collapses_shared_artcc_edges_and_excludes_artcc_h(self) -> None:
        # Two adjacent ARTCCs sharing an L-shaped border (one vertical + one oblique segment),
        # plus an ARTCC_H copy that must be excluded and a coinciding FIR along the northern edge.
        seattle_coords = [
            [-120.0, 44.0],
            [-118.0, 44.0],
            [-118.0, 45.0],
            [-117.0, 46.0],
            [-120.0, 46.0],
            [-120.0, 44.0],
        ]
        # Give Salt Lake City an intermediate vertex along the vertical edge and a geodesic midpoint on the oblique edge
        slc_coords = [
            [-118.0, 44.0],
            [-115.0, 44.0],
            [-115.0, 46.0],
            [-117.0, 46.0],
            [-117.5, 45.502],
            [-118.0, 45.0],
            [-118.0, 44.5],
            [-118.0, 44.0],
        ]
        vancouver_fir_coords = [
            [-120.0, 46.0],
            [-117.0, 46.0],
            [-117.0, 48.0],
            [-120.0, 48.0],
            [-120.0, 46.0],
        ]
        raw_geojson = {
            "type": "FeatureCollection",
            "features": [
                {
                    "type": "Feature",
                    "geometry": {"type": "Polygon", "coordinates": [seattle_coords]},
                    "properties": {
                        "NAME": "SEATTLE",
                        "IDENT": "ZSE",
                        "TYPE_CODE": "ARTCC",
                        "LOCAL_TYPE": "ARTCC_L",
                    },
                },
                {
                    "type": "Feature",
                    "geometry": {"type": "Polygon", "coordinates": [seattle_coords]},
                    "properties": {
                        "NAME": "SEATTLE HIGH",
                        "IDENT": "ZSE",
                        "TYPE_CODE": "ARTCC",
                        "LOCAL_TYPE": "ARTCC_H",
                    },
                },
                {
                    "type": "Feature",
                    "geometry": {"type": "Polygon", "coordinates": [slc_coords]},
                    "properties": {
                        "NAME": "SALT LAKE CITY",
                        "IDENT": "ZLC",
                        "TYPE_CODE": "ARTCC",
                        "LOCAL_TYPE": "ARTCC_L",
                    },
                },
                {
                    "type": "Feature",
                    "geometry": {"type": "Polygon", "coordinates": [vancouver_fir_coords]},
                    "properties": {
                        "NAME": "VANCOUVER FIR",
                        "IDENT": "CZVR",
                        "TYPE_CODE": "FIR",
                        "LOCAL_TYPE": "FIR",
                    },
                },
            ],
        }

        with tempfile.TemporaryDirectory() as tmpdir:
            raw_path = os.path.join(tmpdir, "boundary_raw.geojson")
            out_poly = os.path.join(tmpdir, "boundary_airspace.fgb")
            out_lines = os.path.join(tmpdir, "boundary_lines.fgb")
            with open(raw_path, "w") as f:
                json.dump(raw_geojson, f)

            convert_boundary_airspace(raw_path=raw_path, output=out_poly, lines_output=out_lines)
            self.assertTrue(os.path.exists(out_lines))

            lines = gpd.read_file(out_lines, engine="pyogrio")
            # ARTCC_H must never appear on either side
            self.assertFalse((lines["left_name"] == "SEATTLE HIGH").any())
            self.assertFalse((lines["right_name"] == "SEATTLE HIGH").any())

            # Shared SEATTLE / SALT LAKE CITY border must collapse into exactly 1 continuous artcc chain
            zse_zlc = lines[(lines["tier"] == "artcc") & (lines["left_name"] == "SALT LAKE CITY") & (lines["right_name"] == "SEATTLE")]
            self.assertEqual(len(zse_zlc), 1)
            self.assertTrue(bool(zse_zlc.iloc[0]["shared"]))

            # Verify geographic orientation: left normal points into SALT LAKE CITY (East), right into SEATTLE (West)
            coords = list(zse_zlc.iloc[0].geometry.coords)
            dy = coords[-1][1] - coords[0][1]
            left_normal_x = -dy
            self.assertGreater(left_normal_x, 0.0, "Left normal must point East into SALT LAKE CITY")

            # Coinciding VANCOUVER FIR edge along SEATTLE's northern border is suppressed from fir tier
            # and credited to the opposite side of the artcc chain.
            zse_yvr = lines[(lines["tier"] == "artcc") & (lines["left_name"] == "SEATTLE") & (lines["right_name"] == "VANCOUVER FIR")]
            self.assertEqual(len(zse_yvr), 1)
            self.assertTrue(bool(zse_yvr.iloc[0]["shared"]))
            fir_on_46n = lines[(lines["tier"] == "fir") & lines.geometry.apply(lambda g: all(abs(y - 46.0) < 1e-4 for _, y in g.coords))]
            self.assertEqual(len(fir_on_46n), 0)

    def test_build_deduped_boundary_lines_collapses_stacked_same_side_polygons(self) -> None:
        poly = Polygon([(-130.0, 35.0), (-125.0, 35.0), (-125.0, 40.0), (-130.0, 40.0), (-130.0, 35.0)])
        gdf = gpd.GeoDataFrame(
            [
                {"name": "OAKLAND OCEANIC FIR", "ident": "KZAK", "type": "FIR", "local_type": "FIR", "geometry": poly},
                {"name": "OAKLAND OCEANIC CTA", "ident": "KZAK", "type": "CTA", "local_type": "CTA", "geometry": poly},
            ],
            crs="EPSG:4326",
        )
        lines = build_deduped_boundary_lines(gdf)
        self.assertEqual(len(lines), 1)
        row = lines.iloc[0]
        self.assertEqual(row["tier"], "fir")
        self.assertEqual(row["left_name"], "OAKLAND OCEANIC FIR")
        self.assertEqual(row["right_name"], "")
        self.assertFalse(bool(row["shared"]))


class TestAddsFetcherMigration(unittest.TestCase):
    def test_adds_datasets_have_no_hub_v3_urls_or_item_ids(self) -> None:
        self.assertFalse(hasattr(adds_fetch, "ADDS_BASE"))
        expected_keys = {
            "sua",
            "boundary",
            "holding",
            "dof",
            "runways",
            "taxiways",
            "am_aprons",
            "am_stopways",
            "am_hotspots",
            "am_windsocks",
            "am_beacons",
            "am_buildings",
            "mode_c",
            "mtr",
        }
        self.assertEqual(set(adds_fetch.ADDS_DATASETS.keys()), expected_keys)
        self.assertIn("/HoldingPattern/FeatureServer/0/query", adds_fetch.ADDS_DATASETS["holding"]["query_url"])

        for key, info in adds_fetch.ADDS_DATASETS.items():
            self.assertNotIn("item_id", info, f"{key} should not retain Hub v3 item_id")
            url = info.get("query_url") or info.get("url") or ""
            self.assertIn("services6.arcgis.com/ssFJjBXIUyZDrSYZ", url, f"{key} URL must target services6")
            self.assertNotIn("adds-faa.opendata.arcgis.com", url, f"{key} still uses Hub v3 cached download host")

        for key in ("runways", "taxiways", "am_aprons", "am_stopways", "am_hotspots", "am_windsocks", "am_beacons", "am_buildings"):
            self.assertEqual(adds_fetch.ADDS_DATASETS[key].get("geometry_precision"), 7)
            self.assertTrue(adds_fetch.ADDS_DATASETS[key]["output"].startswith("data/am_"))

    def test_paged_fetch_retries_http_429_with_65s_sleep(self) -> None:
        resp_429 = mock.Mock(status_code=429)
        resp_ok = mock.Mock(status_code=200)
        resp_ok.json.return_value = {
            "type": "FeatureCollection",
            "features": [{"type": "Feature", "geometry": None, "properties": {"OBJECTID": 1}}],
            "properties": {"exceededTransferLimit": False},
        }
        with (
            mock.patch.object(adds_fetch.requests, "get", side_effect=[resp_429, resp_ok]) as mock_get,
            mock.patch.object(adds_fetch.time, "sleep") as mock_sleep,
        ):
            data = adds_fetch._fetch_arcgis_geojson_paged(
                "https://example.invalid/FeatureServer/0/query",
                extra_params={"geometryPrecision": 7},
            )

        self.assertEqual(len(data["features"]), 1)
        self.assertEqual(mock_get.call_count, 2)
        mock_sleep.assert_called_once_with(65.0)
        self.assertEqual(mock_get.call_args.kwargs["params"]["geometryPrecision"], 7)

    def test_paged_fetch_retries_json_error_429_and_exhausts_retries(self) -> None:
        resp_json_429 = mock.Mock(status_code=200)
        resp_json_429.json.return_value = {"error": {"code": 429, "message": "Rate limit exceeded"}}
        resp_ok = mock.Mock(status_code=200)
        resp_ok.json.return_value = {
            "type": "FeatureCollection",
            "features": [{"type": "Feature", "geometry": None, "properties": {"OBJECTID": 10}}],
            "properties": {"exceededTransferLimit": False},
        }

        with (
            mock.patch.object(adds_fetch.requests, "get", side_effect=[resp_json_429, resp_ok]),
            mock.patch.object(adds_fetch.time, "sleep") as mock_sleep,
        ):
            data = adds_fetch._fetch_arcgis_geojson_paged("https://example.invalid/FeatureServer/0/query")

        self.assertEqual(len(data["features"]), 1)
        mock_sleep.assert_called_once_with(65.0)

        with (
            mock.patch.object(adds_fetch.requests, "get", return_value=resp_json_429) as mock_get,
            mock.patch.object(adds_fetch.time, "sleep") as mock_sleep_exhaust,
        ):
            with self.assertRaises(RuntimeError):
                adds_fetch._fetch_arcgis_geojson_paged("https://example.invalid/FeatureServer/0/query")

        self.assertEqual(mock_get.call_count, 4)
        self.assertEqual(mock_sleep_exhaust.call_args_list, [mock.call(65.0), mock.call(65.0), mock.call(65.0)])

    def test_fetch_adds_dataset_forwards_geometry_precision_and_page_size(self) -> None:
        sample = {"type": "FeatureCollection", "features": []}
        with tempfile.TemporaryDirectory() as tmpdir:
            out_path = os.path.join(tmpdir, "am_aprons_raw.geojson")
            info = {
                "query_url": "https://example.invalid/AM_Apron/FeatureServer/0/query",
                "where": "1=1",
                "outFields": "OBJECTID,FAA_ID",
                "oid_field": "OBJECTID",
                "page_size": 1500,
                "geometry_precision": 7,
                "output": out_path,
                "label": "Test Aprons",
            }
            with mock.patch.object(adds_fetch, "_fetch_arcgis_geojson_paged", return_value=sample) as mock_paged:
                adds_fetch.fetch_adds_dataset("am_aprons", info, "2026-11-26")

            mock_paged.assert_called_once_with(
                "https://example.invalid/AM_Apron/FeatureServer/0/query",
                where="1=1",
                out_fields="OBJECTID,FAA_ID",
                oid_field="OBJECTID",
                page_size=1500,
                timeout=120,
                retries=4,
                extra_params={"geometryPrecision": 7},
            )
            self.assertTrue(os.path.exists(f"{out_path}.cycle"))


class TestOsmAndVfrQueries(unittest.TestCase):
    def test_qlever_passes_query_uses_sf_intersects(self) -> None:
        q = vfr_fetch.QLEVER_PASSES_QUERY
        self.assertIn("PREFIX geof: <http://www.opengis.net/def/function/geosparql/>", q)
        self.assertIn("osmrel:148838 geo:hasGeometry/geo:asWKT ?us_wkt", q)
        self.assertIn("FILTER(geof:sfIntersects(?us_wkt, ?g))", q)
        self.assertNotIn("ogc:sfContains", q)

    def test_osm_bindings_to_features_preserves_holes_and_flattens_3d(self) -> None:
        mp_wkt = (
            "MULTIPOLYGON Z (((-122.4 37.6 10, -122.3 37.6 10, -122.3 37.7 10, -122.4 37.7 10, -122.4 37.6 10), "
            "(-122.38 37.62 10, -122.32 37.62 10, -122.32 37.68 10, -122.38 37.68 10, -122.38 37.62 10)))"
        )
        bindings = [
            {
                "item": {"value": "https://www.openstreetmap.org/relation/1"},
                "aeroway": {"value": "apron"},
                "name": {"value": " North Apron "},
                "surface": {"value": "   "},
                "geom": {"value": mp_wkt},
            },
            {
                "item": {"value": "https://www.openstreetmap.org/way/2"},
                "aeroway": {"value": "helipad"},
                "geom": {"value": "NOT VALID WKT"},
            },
            {
                "item": {"value": "https://www.openstreetmap.org/node/3"},
                "aeroway": {"value": "helipad"},
                "geom": {"value": "POINT EMPTY"},
            },
        ]
        features = osm_fetch._bindings_to_features(
            bindings,
            prop_keys=("aeroway", "name", "surface"),
            min_features=1,
            label="Test Polygons",
        )
        self.assertEqual(len(features), 1)
        ft = features[0]
        self.assertEqual(ft["geometry"]["type"], "MultiPolygon")
        poly_coords = ft["geometry"]["coordinates"][0]
        self.assertEqual(len(poly_coords), 2)
        for ring in poly_coords:
            for coord in ring:
                self.assertEqual(len(coord), 2)
        self.assertEqual(ft["properties"]["name"], "North Apron")
        self.assertEqual(ft["properties"]["aeroway"], "apron")
        self.assertEqual(ft["properties"]["osm_id"], "https://www.openstreetmap.org/relation/1")
        self.assertNotIn("surface", ft["properties"])

    def test_osm_bindings_to_features_enforces_min_threshold(self) -> None:
        bindings = [
            {
                "item": {"value": "https://www.openstreetmap.org/node/1"},
                "tag": {"value": "gate"},
                "geom": {"value": "POINT(-122.37 37.62)"},
            }
        ]
        with self.assertRaisesRegex(RuntimeError, "expected at least 5"):
            osm_fetch._bindings_to_features(bindings, prop_keys=("tag",), min_features=5, label="Test Points")


if __name__ == "__main__":
    unittest.main()
