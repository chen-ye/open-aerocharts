import gzip
import inspect
import json
import os
import tempfile
import unittest
from unittest.mock import MagicMock, patch

from src.search.build_index import build_search_index


class _DummyPrimary:
    def __init__(self, data: dict) -> None:
        self._data = data

    def to_dict(self) -> dict:
        return self._data


class _DummyRecord:
    def __init__(self, data: dict) -> None:
        self.primary = _DummyPrimary(data)

    def has_primary(self) -> bool:
        return True


def _make_mock_cifp() -> MagicMock:
    mock_cifp = MagicMock()
    mock_cifp.get_airports.return_value = [
        _DummyRecord({"airport_id": "KSJC", "airport_name": "SAN JOSE INTL", "lat": 37.36, "lon": -121.92}),
    ]
    mock_cifp.get_heliports.return_value = []
    mock_cifp.get_vhf_navaids.return_value = [
        _DummyRecord({"vhf_id": "SJC", "vhf_name": "SAN JOSE", "lat": 37.37, "lon": -121.93}),
    ]
    mock_cifp.get_ndb_navaids.return_value = []
    mock_cifp.get_enroute_waypoints.return_value = [
        _DummyRecord({"waypoint_id": "TECKY", "lat": 37.20, "lon": -121.70, "type": "C  "}),
    ]
    mock_cifp.get_terminal_waypoints.return_value = []
    mock_cifp.get_procedures.return_value = [
        _DummyRecord({"fac_id": "KSJC", "procedure_id": "TECKY4", "transition_id": "", "fix_id": "TECKY", "seq_no": 10}),
    ]
    mock_cifp.get_airway_points.return_value = [
        _DummyRecord({"airway_id": "V230", "point_id": "SJC", "seq_no": 10}),
        _DummyRecord({"airway_id": "V230", "point_id": "TECKY", "seq_no": 20}),
    ]
    return mock_cifp


class TestSearchIndexGz(unittest.TestCase):
    def test_default_output_path_is_gzipped(self) -> None:
        sig = inspect.signature(build_search_index)
        self.assertEqual(sig.parameters["output_path"].default, "../client/public/search_index.json.gz")

    def test_gz_roundtrip_and_compact_encoding(self) -> None:
        mock_cifp = _make_mock_cifp()
        with tempfile.TemporaryDirectory() as tmpdir:
            gz_path = os.path.join(tmpdir, "search_index.json.gz")
            with patch("src.search.build_index.CIFP", return_value=mock_cifp):
                index_data = build_search_index(
                    cifp_path="DUMMY",
                    output_path=gz_path,
                    nasr_facilities_path="",
                    nasr_vfr_path="",
                )

            self.assertTrue(os.path.exists(gz_path))
            with open(gz_path, "rb") as raw_f:
                self.assertEqual(raw_f.read(2), b"\x1f\x8b")

            with gzip.open(gz_path, "rt", encoding="utf-8") as gz_f:
                raw_json = gz_f.read()

            self.assertEqual(raw_json, json.dumps(index_data, separators=(",", ":")))
            self.assertEqual(json.loads(raw_json), index_data)

            gz_path_2 = os.path.join(tmpdir, "search_index_copy.json.gz")
            with patch("src.search.build_index.CIFP", return_value=mock_cifp):
                build_search_index(
                    cifp_path="DUMMY",
                    output_path=gz_path_2,
                    nasr_facilities_path="",
                    nasr_vfr_path="",
                )
            with open(gz_path, "rb") as f1, open(gz_path_2, "rb") as f2:
                self.assertEqual(f1.read(), f2.read())

    def test_plain_json_output_when_not_gz(self) -> None:
        mock_cifp = _make_mock_cifp()
        with tempfile.TemporaryDirectory() as tmpdir:
            json_path = os.path.join(tmpdir, "search_index.json")
            with patch("src.search.build_index.CIFP", return_value=mock_cifp):
                index_data = build_search_index(
                    cifp_path="DUMMY",
                    output_path=json_path,
                    nasr_facilities_path="",
                    nasr_vfr_path="",
                )

            self.assertTrue(os.path.exists(json_path))
            with open(json_path, encoding="utf-8") as f:
                self.assertEqual(json.load(f), index_data)

    def test_excludes_zk_airways_and_keeps_tk_airways(self) -> None:
        mock_cifp = _make_mock_cifp()
        mock_cifp.get_airway_points.return_value = [
            _DummyRecord({"airway_id": "V230", "point_id": "SJC", "seq_no": 10}),
            _DummyRecord({"airway_id": "V230", "point_id": "TECKY", "seq_no": 20}),
            _DummyRecord({"airway_id": "ZK214", "point_id": "SJC", "seq_no": 10}),
            _DummyRecord({"airway_id": "ZK214", "point_id": "TECKY", "seq_no": 20}),
            _DummyRecord({"airway_id": "TK502", "point_id": "SJC", "seq_no": 10}),
            _DummyRecord({"airway_id": "TK504", "point_id": "TECKY", "seq_no": 10}),
        ]
        with tempfile.TemporaryDirectory() as tmpdir:
            json_path = os.path.join(tmpdir, "search_index.json")
            with patch("src.search.build_index.CIFP", return_value=mock_cifp):
                index_data = build_search_index(
                    cifp_path="DUMMY",
                    output_path=json_path,
                    nasr_facilities_path="",
                    nasr_vfr_path="",
                )

            self.assertEqual(set(index_data["airways"].keys()), {"V230", "TK502", "TK504"})


if __name__ == "__main__":
    unittest.main()
