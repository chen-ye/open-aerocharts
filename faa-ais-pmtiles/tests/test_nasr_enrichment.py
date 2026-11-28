import io
import os
import sys
import tempfile
import unittest
import zipfile
from unittest.mock import MagicMock, patch

import geopandas as gpd

# Allow importing `src.*` when running `python -m unittest` from `faa-ais-pmtiles/`
sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

from src.cifp.convert import build_airport_features, build_pmtiles_fgb
from src.nasr import fetch as nasr_fetch
from src.nasr.enrichment import (
    parse_nasr_airway_mcas_csv,
    parse_nasr_fix_charts_csvs,
    parse_nasr_frequencies,
    parse_nasr_navaids_csvs,
)


class _DummyPrimary:
    def __init__(self, primary: dict) -> None:
        self._primary = primary

    def to_dict(self) -> dict:
        return self._primary


class _DummyCifpRecord:
    def __init__(self, primary: dict | None, has_primary_flag: bool = True) -> None:
        self._primary = primary
        self._has_primary = has_primary_flag
        self.primary = _DummyPrimary(primary) if (has_primary_flag and primary is not None) else None

    def has_primary(self) -> bool:
        return self._has_primary

    def to_dict(self) -> dict:
        return {"primary": self._primary}


class TestNasrEnrichmentParsers(unittest.TestCase):
    def test_parse_nasr_frequencies_filters_parses_khz_flags_remarks_and_dedups(self) -> None:
        frq_csv = "\n".join(
            [
                "FACILITY,FACILITY_TYPE,SERVICED_FACILITY,SERVICED_SITE_TYPE,FREQ,FREQ_USE,SECTORIZATION,REMARK",
                "SJC,ATIS,SJC,AIRPORT,126.95,ATIS,,",
                "SJC,ATCT,SJC,AIRPORT,124.0,TWR,RWY 30L/R,0600-2300",
                "SJC,ATCT,SJC,AIRPORT,124.0,TWR,RWY 30L/R,0600-2300",
                "SJC,ATCT,,AIRPORT,121.7,GND,,WEST SIDE",
                "SJC,UNICOM,SJC,AIRPORT,122950,UNICOM,,",
                "SJC,ATCT,SJC,AIRPORT,121.5R (EMERG),EMERG,,GUARD",
                "SJC,ATCT,SJC,AIRPORT,122.8X,CTAF,,NIGHTS",
                "SJC,VOR,SJC,NAVAID,114.1,VOR,,SKIP NAVAID FAC TYPE",
                "SJC,VOR,SJC,AIRPORT,114.1,NAVAID,,COLOCATED VOR COMMENT",
                "OAK,RCO,E16,RCO,122.45,RCO,,OAKLAND RADIO",
                "PAO,AWOS,PAO,AWOS-3,135.275,AWOS-3,,",
                "H1,HELIPORT,JRA,HELIPORT,123.075,CTAF,,",
                "ZOA,ARTCC,ZOA,ARTCC,132.15,CENTER,,SKIP SITE TYPE",
                "SJC,ATCT,SJC,AIRPORT,INVALID,TWR,,SKIP BAD FREQ",
                "SJC,ATCT,SJC,AIRPORT,0,TWR,,SKIP ZERO FREQ",
                "SJC,ATCT,SJC,AIRPORT,119.3,,,SKIP EMPTY USE",
            ]
        )

        # Verify NAVAID facility type is skipped even when SERVICED_SITE_TYPE is AIRPORT
        frq_csv_with_navaid = frq_csv + "\nSJC,NAVAID,SJC,AIRPORT,114.1,TWR,,SKIP NAVAID\n"
        parsed = parse_nasr_frequencies(io.StringIO(frq_csv_with_navaid))

        self.assertIn("SJC", parsed)
        self.assertEqual(
            parsed["SJC"],
            [
                {"freq": 126.95, "use": "ATIS"},
                {"freq": 124.0, "use": "TWR", "sector": "RWY 30L/R", "remark": "0600-2300"},
                {"freq": 121.7, "use": "GND", "remark": "WEST SIDE"},
                {"freq": 122.95, "use": "UNICOM"},
                {"freq": 121.5, "use": "EMERG", "receive_only": True, "remark": "(EMERG); GUARD"},
                {"freq": 122.8, "use": "CTAF", "on_request": True, "remark": "NIGHTS"},
                {"freq": 114.1, "use": "NAVAID", "remark": "COLOCATED VOR COMMENT"},
            ],
        )
        self.assertEqual(parsed["E16"], [{"freq": 122.45, "use": "RCO", "remark": "OAKLAND RADIO"}])
        self.assertEqual(parsed["PAO"], [{"freq": 135.275, "use": "AWOS-3"}])
        self.assertEqual(parsed["JRA"], [{"freq": 123.075, "use": "CTAF"}])
        self.assertNotIn("ZOA", parsed)

    def test_parse_nasr_navaids_csvs_joins_remarks_and_checkpoints_by_5tuple(self) -> None:
        nav_base_csv = "\n".join(
            [
                "NAV_ID,NAV_TYPE,STATE_CODE,CITY,COUNTRY_CODE,NAV_STATUS,LAT_DECIMAL,LONG_DECIMAL",
                "SJC,VOR/DME,CA,SAN JOSE,US,OPERATIONAL,37.3747,-121.9447",
                "SJC,NDB,TX,SAN JUAN,US,OPERATIONAL,26.1000,-98.1000",
                "OAK,VORTAC,CA,OAKLAND,US,OPERATIONAL,37.7259,-122.2236",
                "OLD,VOR,CA,OLD TOWN,US,SHUTDOWN,37.0000,-122.0000",
                "MSP,VOT,MN,MINNEAPOLIS,US,OPERATIONAL,44.8900,-93.2200",
                "EWR,FAN MARKER,NJ,NEWARK,US,OPERATIONAL,40.7000,-74.1800",
                "BARE,VOR,CA,EMPTY,US,OPERATIONAL,37.5000,-122.5000",
            ]
        )
        nav_rmk_csv = "\n".join(
            [
                "NAV_ID,NAV_TYPE,STATE_CODE,CITY,COUNTRY_CODE,REF_COL_NAME,REMARK",
                "SJC,VOR/DME,CA,SAN JOSE,US,GENERAL,UNUSABLE 090-120 BELOW 3000",
                "SJC,VOR/DME,CA,SAN JOSE,US,GENERAL,UNUSABLE 090-120 BELOW 3000",
                "SJC,VOR/DME,CA,SAN JOSE,US,LAT_LONG_SOURCE_CODE,NGS",
                "SJC,VOR/DME,CA,SAN JOSE,US,ELEV,56",
                "SJC,VOR/DME,CA,SAN JOSE,US,GENERAL,   ",
                "MSP,VOT,MN,MINNEAPOLIS,US,GENERAL,VOT GROUND TEST ONLY",
                "EWR,FAN MARKER,NJ,NEWARK,US,GENERAL,OUTBOARD OF RWY 29",
                "OLD,VOR,CA,OLD TOWN,US,GENERAL,SHOULD BE IGNORED",
            ]
        )
        nav_ckpt_csv = "\n".join(
            [
                "NAV_ID,NAV_TYPE,STATE_CODE,CITY,COUNTRY_CODE,AIR_GND_CODE,BRG,ALTITUDE,ARPT_ID,CHK_DESC",
                "SJC,VOR/DME,CA,SAN JOSE,US,G,295,,SJC,RUNUP PAD RWY 30L",
                "SJC,VOR/DME,CA,SAN JOSE,US,G1,120,,SJC,TAXIWAY B",
                "SJC,VOR/DME,CA,SAN JOSE,US,A,180,3500,,OVER BAY BRIDGE",
                "OAK,VORTAC,CA,OAKLAND,US,X2,090,4000,OAK,CUSTOM CODE",
                "SJC,VOR/DME,CA,SAN JOSE,US,G,090,1000,SJC,",
            ]
        )

        result = parse_nasr_navaids_csvs(
            io.StringIO(nav_base_csv),
            io.StringIO(nav_rmk_csv),
            io.StringIO(nav_ckpt_csv),
        )

        self.assertEqual(len(result), 2)
        sjc = result[0]
        self.assertEqual(sjc["id"], "SJC")
        self.assertEqual(sjc["nav_type"], "VOR/DME")
        self.assertEqual(sjc["remarks"], ["UNUSABLE 090-120 BELOW 3000"])
        self.assertEqual(
            sjc["checkpoints"],
            [
                {"type": "GROUND", "bearing": 295, "description": "RUNUP PAD RWY 30L", "airport_id": "SJC"},
                {"type": "GROUND", "bearing": 120, "description": "TAXIWAY B", "airport_id": "SJC"},
                {"type": "AIRBORNE", "bearing": 180, "description": "OVER BAY BRIDGE", "altitude_ft": 3500},
            ],
        )

        oak = result[1]
        self.assertEqual(oak["id"], "OAK")
        self.assertEqual(oak["remarks"], [])
        self.assertEqual(
            oak["checkpoints"],
            [{"type": "X2", "bearing": 90, "description": "CUSTOM CODE", "altitude_ft": 4000, "airport_id": "OAK"}],
        )

    def test_parse_nasr_fix_charts_csvs_dedups_and_guards_multi_region_collisions(self) -> None:
        fix_base_csv = "\n".join(
            [
                "FIX_ID,ICAO_REGION_CODE,FIX_USE_CODE,CHARTS",
                'SUNOL,K2,RP,"IAP, STAR"',
                "MULTI,K2,RP,IAP",
                "MULTI,K4,RP,STAR",
                "PARTIAL,K2,RP,IAP",
                "PARTIAL,K4,RP,",
                "AGREE,K2,RP,DP",
                "AGREE,K4,RP,DP",
                "CNFIX,K2,CN,ENROUTE LOW",
            ]
        )
        fix_chrt_csv = "\n".join(
            [
                "FIX_ID,ICAO_REGION_CODE,CHARTING_TYPE_DESC",
                "SUNOL,K2,STAR",
                "SUNOL,K2,ENROUTE LOW",
                "MULTI,K2,SID",
                "CNFIX,K2,SECTIONAL",
                "CHRT1,PA,VFR TERMINAL AREA",
            ]
        )

        parsed = parse_nasr_fix_charts_csvs(io.StringIO(fix_base_csv), io.StringIO(fix_chrt_csv))
        self.assertEqual(parsed["by_key"]["SUNOL|K2"], "IAP, STAR, ENROUTE LOW")
        self.assertEqual(parsed["by_key"]["MULTI|K2"], "IAP, SID")
        self.assertEqual(parsed["by_key"]["MULTI|K4"], "STAR")
        self.assertEqual(parsed["by_key"]["CHRT1|PA"], "VFR TERMINAL AREA")
        self.assertNotIn("CNFIX|K2", parsed["by_key"])

        self.assertEqual(parsed["by_id"]["SUNOL"], "IAP, STAR, ENROUTE LOW")
        self.assertEqual(parsed["by_id"]["AGREE"], "DP")
        self.assertEqual(parsed["by_id"]["CHRT1"], "VFR TERMINAL AREA")
        self.assertNotIn("MULTI", parsed["by_id"])
        self.assertNotIn("PARTIAL", parsed["by_id"])

    def test_parse_nasr_airway_mcas_csv_merges_rows(self) -> None:
        awy_csv = "\n".join(
            [
                "AWY_ID,FROM_POINT,TO_POINT,MIN_CROSS_ALT,MIN_CROSS_ALT_DIR,MIN_CROSS_ALT_NAV_PT,MIN_CROSS_ALT_OPPOSITE,MIN_CROSS_ALT_OPPOSITE_DIR",
                "V25,AUGER,REBAS,25000,W BND,AUGER,,",
                "V25,AUGER,REBAS,,,,19000,E BND",
                "J1,SJC,BSR,18000,S BND,SJC,21000,N BND",
                "V99,ALPHA,BRAVO,,,BRAVO,14000,E BND",
                "V2,NOALT,SKIP,,,,,",
                "V2,BADALT,SKIP,N/A,,,,",
            ]
        )

        parsed = parse_nasr_airway_mcas_csv(io.StringIO(awy_csv))
        self.assertEqual(
            parsed,
            {
                "V25|AUGER|REBAS": {
                    "mca": 25000,
                    "mca_dir": "W BND",
                    "mca_point": "AUGER",
                    "mca_opposite": 19000,
                    "mca_opposite_dir": "E BND",
                },
                "J1|SJC|BSR": {
                    "mca": 18000,
                    "mca_dir": "S BND",
                    "mca_point": "SJC",
                    "mca_opposite": 21000,
                    "mca_opposite_dir": "N BND",
                },
                "V99|ALPHA|BRAVO": {
                    "mca": 0,
                    "mca_dir": "",
                    "mca_point": "BRAVO",
                    "mca_opposite": 14000,
                    "mca_opposite_dir": "E BND",
                },
            },
        )


class TestNasrFetchEnrichment(unittest.TestCase):
    def test_zip_ingestion_caches_enrichment_files_and_guards_cache_hit(self) -> None:
        zip_buf = io.BytesIO()
        with zipfile.ZipFile(zip_buf, "w") as z:
            z.writestr(
                "APT_BASE.csv",
                "\n".join(
                    [
                        "SITE_NO,SITE_TYPE_CODE,ARPT_ID,ICAO_ID,ARPT_NAME,OWNERSHIP_TYPE_CODE,FACILITY_USE_CODE,LAT_DECIMAL,LONG_DECIMAL,ELEV,ARPT_STATUS,FAR_139_TYPE_CODE,FUEL_TYPES,TWR_TYPE_CODE",
                        "001,A,SJC,KSJC,SAN JOSE INTL,PU,PU,37.36,-121.92,62,O,I D,100LL,ATCT",
                        "002,A,NOF,,NO FREQ STRIP,PU,PU,37.10,-121.50,100,O,,,NON-ATCT",
                    ]
                ),
            )
            z.writestr(
                "FRQ.csv",
                "\n".join(
                    [
                        "FACILITY,FACILITY_TYPE,SERVICED_FACILITY,SERVICED_SITE_TYPE,FREQ,FREQ_USE,SECTORIZATION,REMARK",
                        "SJC,ATCT,SJC,AIRPORT,124.0,TWR,,",
                        "SJC,ATIS,SJC,AIRPORT,126.95,ATIS,,",
                    ]
                ),
            )
            z.writestr(
                "PJA_BASE.csv",
                "PJA_ID,ARPT_ID,DROP_ZONE_NAME,CITY,LAT_DECIMAL,LONG_DECIMAL,PJA_RADIUS,MAX_ALTITUDE,MAX_ALTITUDE_TYPE_CODE,TIME_OF_USE,PJA_USE\n"
                "PJA1,E16,DZ NAME,SAN MARTIN,37.08,-121.59,2.0,14500,MSL,SR-SS,CIVIL\n",
            )
            z.writestr(
                "FIX_BASE.csv",
                "\n".join(
                    [
                        "FIX_ID,ICAO_REGION_CODE,LAT_DECIMAL,LONG_DECIMAL,FIX_USE_CODE,CHARTS,STATE_CODE,COMPULSORY,NAME",
                        "VPBAY,K2,37.80,-122.40,VFR,SAN FRANCISCO TERMINAL AREA,CA,N,BAY BRIDGE",
                        "SECFX,K2,37.60,-122.20,RP,SECTIONAL,CA,N,SOUTH TOWER",
                    ]
                ),
            )
            z.writestr(
                "FIX_CHRT.csv",
                "\n".join(
                    [
                        "FIX_ID,ICAO_REGION_CODE,CHARTING_TYPE_DESC",
                        "VPBAY,K2,SECTIONAL",
                        "SECFX,K2,VFR FLYWAY PLANNING",
                    ]
                ),
            )
            z.writestr(
                "NAV_BASE.csv",
                "NAV_ID,NAV_TYPE,STATE_CODE,CITY,COUNTRY_CODE,NAV_STATUS,LAT_DECIMAL,LONG_DECIMAL\n"
                "SJC,VOR/DME,CA,SAN JOSE,US,OPERATIONAL,37.37,-121.94\n",
            )
            z.writestr(
                "NAV_RMK.csv",
                "NAV_ID,NAV_TYPE,STATE_CODE,CITY,COUNTRY_CODE,REF_COL_NAME,REMARK\nSJC,VOR/DME,CA,SAN JOSE,US,GEN,TEST RMK\n",
            )
            z.writestr(
                "NAV_CKPT.csv",
                "NAV_ID,NAV_TYPE,STATE_CODE,CITY,COUNTRY_CODE,AIR_GND_CODE,BRG,ALTITUDE,ARPT_ID,CHK_DESC\n"
                "SJC,VOR/DME,CA,SAN JOSE,US,G,295,,SJC,PAD\n",
            )
            z.writestr(
                "AWY_SEG_ALT.csv",
                "AWY_ID,FROM_POINT,TO_POINT,MIN_CROSS_ALT,MIN_CROSS_ALT_DIR,MIN_CROSS_ALT_NAV_PT,"
                "MIN_CROSS_ALT_OPPOSITE,MIN_CROSS_ALT_OPPOSITE_DIR\n"
                "V25,AUGER,REBAS,25000,W BND,AUGER,,\n",
            )

        mock_resp = MagicMock()
        mock_resp.content = zip_buf.getvalue()
        mock_resp.raise_for_status = MagicMock()

        orig_cwd = os.getcwd()
        with tempfile.TemporaryDirectory() as tmpdir:
            try:
                os.chdir(tmpdir)
                # Empty loaders return safe defaults before cache exists
                self.assertEqual(nasr_fetch.load_nasr_navaids(), [])
                self.assertEqual(nasr_fetch.load_nasr_fix_charts(), {"by_key": {}, "by_id": {}})
                self.assertEqual(nasr_fetch.load_nasr_airway_mcas(), {})

                with (
                    patch("src.nasr.fetch.find_latest_csv_zip_url", return_value=("https://example.test/nasr.zip", "2026-10-29")),
                    patch("src.nasr.fetch.requests.get", return_value=mock_resp) as mock_get,
                ):
                    meta = nasr_fetch.get_airport_metadata()
                    self.assertEqual(mock_get.call_count, 1)
                    self.assertEqual(
                        meta["KSJC"]["frequencies"],
                        [{"freq": 124.0, "use": "TWR"}, {"freq": 126.95, "use": "ATIS"}],
                    )
                    self.assertNotIn("frequencies", meta["NOF"])

                    facs = nasr_fetch.load_nasr_facilities()
                    fac_by_id = {f["id"]: f for f in facs}
                    self.assertEqual(
                        fac_by_id["KSJC"]["frequencies"],
                        [{"freq": 124.0, "use": "TWR"}, {"freq": 126.95, "use": "ATIS"}],
                    )
                    self.assertNotIn("frequencies", fac_by_id["NOF"])

                    vfr_fixes = nasr_fetch.load_nasr_vfr_fixes()
                    self.assertEqual(vfr_fixes["vfr_waypoints"][0]["charts"], "SAN FRANCISCO TERMINAL AREA, SECTIONAL")
                    self.assertEqual(vfr_fixes["sectional_fixes"][0]["charts"], "SECTIONAL, VFR FLYWAY PLANNING")

                    navaids = nasr_fetch.load_nasr_navaids()
                    self.assertEqual(len(navaids), 1)
                    self.assertEqual(navaids[0]["remarks"], ["TEST RMK"])

                    fix_charts = nasr_fetch.load_nasr_fix_charts()
                    self.assertEqual(fix_charts["by_key"]["VPBAY|K2"], "SAN FRANCISCO TERMINAL AREA, SECTIONAL")

                    mcas = nasr_fetch.load_nasr_airway_mcas()
                    self.assertEqual(mcas["V25|AUGER|REBAS"]["mca"], 25000)

                    # Cache hit when all 9 files exist
                    nasr_fetch.get_airport_metadata()
                    self.assertEqual(mock_get.call_count, 1)

                    # Removing any new cache file forces re-download
                    for path in ("data/nasr_navaids.json", "data/nasr_fix_charts.json", "data/nasr_airway_mcas.json"):
                        expected_calls = mock_get.call_count + 1
                        os.remove(path)
                        nasr_fetch.get_airport_metadata()
                        self.assertEqual(mock_get.call_count, expected_calls)
                        self.assertTrue(os.path.exists(path))
            finally:
                os.chdir(orig_cwd)


class TestCifpConvertEnrichmentWiring(unittest.TestCase):
    def test_build_airport_features_serializes_frequencies_only_when_non_empty(self) -> None:
        nasr_facilities = [
            {
                "id": "KSJC",
                "arpt_id": "SJC",
                "icao_id": "KSJC",
                "name": "SAN JOSE INTL",
                "lat": 37.36,
                "lon": -121.92,
                "elevation": 62.0,
                "facility_use": "PU",
                "longest_runway": 11000,
                "surface": "H",
                "facility_type": "civil_hard",
                "is_military": False,
                "has_fuel": True,
                "has_tower": True,
                "far_139": "I D",
                "frequencies": [{"freq": 124.0, "use": "TWR"}],
            },
            {
                "id": "NOF",
                "name": "NO FREQ STRIP",
                "lat": 37.10,
                "lon": -121.50,
                "elevation": 100.0,
                "facility_use": "PU",
                "longest_runway": 2500,
                "surface": "S",
                "facility_type": "civil_soft",
                "is_military": False,
                "has_fuel": False,
                "has_tower": False,
                "far_139": "",
            },
        ]
        cifp_airports = [
            _DummyCifpRecord(
                {
                    "airport_id": "KCIF",
                    "airport_name": "CIFP WITH META FREQ",
                    "lat": 38.0,
                    "lon": -121.0,
                    "elevation": 50.0,
                    "longest_surface": "H",
                    "usage": "C",
                    "longest": 5000,
                    "is_ifr": True,
                }
            ),
        ]
        cifp_heliports = [
            _DummyCifpRecord(
                {
                    "heliport_id": "XHLP",
                    "heliport_name": "HELIPORT NO FREQ",
                    "lat": 39.0,
                    "lon": -120.0,
                    "elevation": 100.0,
                    "usage": "P",
                    "is_ifr": False,
                }
            ),
        ]
        airport_metadata = {
            "KCIF": {"has_fuel": True, "has_tower": False, "far_139": "", "frequencies": [{"freq": 122.8, "use": "CTAF"}]},
        }

        feats, _ = build_airport_features(cifp_airports, cifp_heliports, nasr_facilities, airport_metadata)
        self.assertEqual(feats["KSJC"]["properties"]["frequencies"], '[{"freq":124.0,"use":"TWR"}]')
        self.assertEqual(feats["KCIF"]["properties"]["frequencies"], '[{"freq":122.8,"use":"CTAF"}]')
        self.assertNotIn("frequencies", feats["NOF"]["properties"])
        self.assertNotIn("frequencies", feats["XHLP"]["properties"])

    def test_build_pmtiles_fgb_wires_navaids_waypoints_vfr_and_airways_enrichment(self) -> None:
        mock_cifp = MagicMock()
        mock_cifp.get_airports.return_value = []
        mock_cifp.get_heliports.return_value = []
        mock_cifp.get_vhf_navaids.return_value = [
            _DummyCifpRecord(
                {
                    "vhf_id": "DUP",
                    "vhf_name": "DUP WEST VOR",
                    "lat": 37.40,
                    "lon": -122.00,
                    "elevation": 50.0,
                    "frequency": 114.1,
                    "nav_class": "V H  ",
                }
            ),
            _DummyCifpRecord(
                {
                    "vhf_id": "FAR",
                    "vhf_name": "TOO FAR VOR",
                    "lat": 40.00,
                    "lon": -100.00,
                    "elevation": 500.0,
                    "frequency": 115.0,
                    "nav_class": "V H  ",
                }
            ),
            _DummyCifpRecord(
                {
                    "vhf_id": "EWR",
                    "vhf_name": "NEWARK VOR/DME",
                    "lat": 40.70,
                    "lon": -74.18,
                    "elevation": 20.0,
                    "frequency": 113.75,
                    "nav_class": "VDH  ",
                }
            ),
        ]
        mock_cifp.get_ndb_navaids.return_value = [
            _DummyCifpRecord(
                {
                    "ndb_id": "DUP",
                    "ndb_name": "DUP NDB",
                    "lat": 37.41,
                    "lon": -122.01,
                    "elevation": 40.0,
                    "frequency": 340.0,
                }
            ),
        ]
        mock_cifp.get_enroute_waypoints.return_value = [
            _DummyCifpRecord(
                {
                    "waypoint_id": "AUGER",
                    "waypoint_region": "K2",
                    "lat": 37.50,
                    "lon": -122.10,
                    "type": "C  ",
                    "usage": "H",
                    "name_description": "AUGER",
                }
            ),
            _DummyCifpRecord(
                {
                    "waypoint_id": "REBAS",
                    "waypoint_region": "K4",
                    "lat": 37.60,
                    "lon": -122.20,
                    "type": "R  ",
                    "usage": "L",
                    "name_description": "REBAS",
                }
            ),
            _DummyCifpRecord(
                {
                    "waypoint_id": "COLID",
                    "waypoint_region": "K9",
                    "lat": 37.70,
                    "lon": -122.30,
                    "type": "R  ",
                    "usage": "L",
                    "name_description": "COLLISION",
                }
            ),
            _DummyCifpRecord(
                {
                    "waypoint_id": "VPBAY",
                    "waypoint_region": "K2",
                    "lat": 37.80,
                    "lon": -122.40,
                    "type": "V  ",
                    "name_description": "BAY BRIDGE",
                }
            ),
        ]
        mock_cifp.get_terminal_waypoints.return_value = []
        mock_cifp.get_procedures.return_value = []
        mock_cifp.get_airway_points.return_value = [
            _DummyCifpRecord({"airway_id": "V25", "seq_no": 10, "point_id": "AUGER", "min_alt_1": "5000"}),
            _DummyCifpRecord({"airway_id": "V25", "seq_no": 20, "point_id": "REBAS", "min_alt_1": "6000"}),
            _DummyCifpRecord({"airway_id": "V25", "seq_no": 30, "point_id": "COLID", "min_alt_1": "6000"}),
            _DummyCifpRecord({"airway_id": "J1", "seq_no": 10, "point_id": "REBAS", "min_alt_1": "18000"}),
            _DummyCifpRecord({"airway_id": "J1", "seq_no": 20, "point_id": "AUGER", "min_alt_1": "18000"}),
            _DummyCifpRecord({"airway_id": "V99", "seq_no": 10, "point_id": "AUGER", "min_alt_1": "4000"}),
            _DummyCifpRecord({"airway_id": "V99", "seq_no": 20, "point_id": "REBAS", "min_alt_1": "4000"}),
        ]
        mock_cifp.get_runways.return_value = []
        mock_cifp.get_loc_gss.return_value = []
        mock_cifp.get_moras.return_value = []

        nasr_navaids_stub = [
            {
                "id": "DUP",
                "nav_type": "VOR/DME",
                "lat": 37.45,
                "lon": -122.05,
                "remarks": ["FARTHER VOR"],
                "checkpoints": [],
            },
            {
                "id": "DUP",
                "nav_type": "VOR/DME",
                "lat": 37.402,
                "lon": -122.002,
                "remarks": ["CLOSER VOR"],
                "checkpoints": [{"type": "GROUND", "bearing": 295, "description": "PAD"}],
            },
            {
                "id": "DUP",
                "nav_type": "NDB",
                "lat": 37.411,
                "lon": -122.011,
                "remarks": ["NDB RMK"],
                "checkpoints": [],
            },
            {
                "id": "FAR",
                "nav_type": "VOR",
                "lat": 40.30,
                "lon": -100.00,
                "remarks": ["OUT OF PROXIMITY"],
                "checkpoints": [],
            },
            {
                "id": "EWR",
                "nav_type": "FAN MARKER",
                "lat": 40.703,
                "lon": -74.187,
                "remarks": ["FAN MARKER SHOULD NOT MATCH VOR"],
                "checkpoints": [],
            },
        ]
        nasr_fix_charts_stub = {
            "by_key": {
                "AUGER|K2": "IAP, ENROUTE HIGH",
                "COLID|K2": "IAP",
                "COLID|K4": "STAR",
                "VPBAY|K2": "SECTIONAL, VFR TERMINAL AREA",
            },
            "by_id": {
                "AUGER": "IAP, ENROUTE HIGH",
                "REBAS": "RNAV, SID",
                "VPBAY": "SECTIONAL, VFR TERMINAL AREA",
            },
        }
        nasr_vfr_stub = {
            "vfr_waypoints": [
                {"id": "VPBAY", "lat": 37.80, "lon": -122.40, "name": "BAY BRIDGE", "charts": "SECTIONAL, HELI", "state": "CA"}
            ],
            "sectional_fixes": [],
        }
        nasr_airway_mcas_stub = {
            "V25|AUGER|REBAS": {
                "mca": 25000,
                "mca_dir": "W BND",
                "mca_point": "AUGER",
                "mca_opposite": 19000,
                "mca_opposite_dir": "E BND",
            },
            "J1|AUGER|REBAS": {
                "mca": 18000,
                "mca_dir": "N BND",
                "mca_point": "REBAS",
                "mca_opposite": 22000,
                "mca_opposite_dir": "S BND",
            },
            "V99|AUGER|REBAS": {
                "mca": 0,
                "mca_dir": "",
                "mca_point": "REBAS",
                "mca_opposite": 14000,
                "mca_opposite_dir": "E BND",
            },
        }

        orig_cwd = os.getcwd()
        with tempfile.TemporaryDirectory() as tmpdir:
            try:
                os.chdir(tmpdir)
                with (
                    patch("src.cifp.convert.CIFP", return_value=mock_cifp),
                    patch("src.cifp.convert.load_nasr_metadata", return_value={}),
                    patch("src.cifp.convert.load_nasr_facilities", return_value=[]),
                    patch("src.cifp.convert.load_nasr_vfr_fixes", return_value=nasr_vfr_stub),
                    patch("src.cifp.convert.load_nasr_navaids", return_value=nasr_navaids_stub),
                    patch("src.cifp.convert.load_nasr_fix_charts", return_value=nasr_fix_charts_stub),
                    patch("src.cifp.convert.load_nasr_airway_mcas", return_value=nasr_airway_mcas_stub),
                ):
                    build_pmtiles_fgb("DUMMY")

                nav_gdf = gpd.read_file("data/navaids.fgb", engine="pyogrio")
                vor_row = nav_gdf[(nav_gdf["id"] == "DUP") & (nav_gdf["type"] == "vor")].iloc[0]
                self.assertEqual(vor_row["remarks"], '["CLOSER VOR"]')
                self.assertEqual(vor_row["checkpoints"], '[{"type":"GROUND","bearing":295,"description":"PAD"}]')

                ndb_row = nav_gdf[(nav_gdf["id"] == "DUP") & (nav_gdf["type"] == "ndb")].iloc[0]
                self.assertEqual(ndb_row["remarks"], '["NDB RMK"]')
                self.assertEqual(ndb_row["checkpoints"], "")

                far_row = nav_gdf[nav_gdf["id"] == "FAR"].iloc[0]
                self.assertEqual(far_row["remarks"], "")
                self.assertEqual(far_row["checkpoints"], "")

                ewr_row = nav_gdf[nav_gdf["id"] == "EWR"].iloc[0]
                self.assertEqual(ewr_row["remarks"], "")
                self.assertEqual(ewr_row["checkpoints"], "")

                wpt_gdf = gpd.read_file("data/waypoints.fgb", engine="pyogrio")
                by_wpt = {row["id"]: row for _, row in wpt_gdf.iterrows()}
                self.assertEqual(by_wpt["AUGER"]["charts"], "IAP, ENROUTE HIGH")
                self.assertEqual(by_wpt["REBAS"]["charts"], "RNAV, SID")
                self.assertEqual(by_wpt["COLID"]["charts"], "")

                vfr_gdf = gpd.read_file("data/vfr_waypoints.fgb", engine="pyogrio")
                vpbay_row = vfr_gdf[vfr_gdf["id"] == "VPBAY"].iloc[0]
                self.assertEqual(vpbay_row["charts"], "SECTIONAL, HELI, VFR TERMINAL AREA")

                awy_gdf = gpd.read_file("data/airways.fgb", engine="pyogrio")
                self.assertEqual(len(awy_gdf), 4)
                v25_seg1 = awy_gdf[(awy_gdf["airway"] == "V25") & (awy_gdf["mea"] == 5000)].iloc[0]
                self.assertEqual(v25_seg1["mca"], 25000)
                self.assertEqual(v25_seg1["mca_info"], "25000 ft W BND @ AUGER; opp 19000 ft E BND")

                v25_seg2 = awy_gdf[(awy_gdf["airway"] == "V25") & (awy_gdf["mea"] == 6000)].iloc[0]
                self.assertEqual(v25_seg2["mca"], 0)
                self.assertEqual(v25_seg2["mca_info"], "")

                j1_seg = awy_gdf[awy_gdf["airway"] == "J1"].iloc[0]
                self.assertEqual(j1_seg["mca"], 22000)
                self.assertEqual(j1_seg["mca_info"], "18000 ft N BND @ REBAS; opp 22000 ft S BND")

                v99_seg = awy_gdf[awy_gdf["airway"] == "V99"].iloc[0]
                self.assertEqual(v99_seg["mca"], 14000)
                self.assertEqual(v99_seg["mca_info"], "14000 ft E BND @ REBAS")
            finally:
                os.chdir(orig_cwd)


if __name__ == "__main__":
    unittest.main()
