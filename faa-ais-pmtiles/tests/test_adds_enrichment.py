import json
import os
import tempfile
import unittest

import geopandas as gpd
import shapefile
from shapely.geometry import Polygon

from src.adds.convert import convert_airspaces, convert_boundary_airspace, convert_sua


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


if __name__ == "__main__":
    unittest.main()
