"""
Parse FAA NASR 28-day enrichment datasets (`FRQ.csv`, `NAV_*.csv`, `FIX_CHRT.csv`, `AWY_SEG_ALT.csv`).

Provides pure, stream-oriented CSV parsers for airport/facility frequencies,
navaid remarks and VOR checkpoints, fix charting designations, and airway
minimum crossing altitudes (MCAs).
"""

import csv
import math
import os
import re
from collections import defaultdict
from collections.abc import Iterable

from src.nasr.facilities import _open_csv_stream, _parse_coord

FREQ_VALID_SITE_TYPES = frozenset(
    {
        "AIRPORT",
        "HELIPORT",
        "SEAPLANE BASE",
        "GLIDERPORT",
        "ULTRALIGHT",
        "BALLOONPORT",
    }
)
FREQ_SITE_PREFIXES = ("AWOS", "ASOS", "RCO", "FSS", "RADIO")
FREQ_RE = re.compile(r"^(\d+(?:\.\d+)?)([RX])?(?:\s+(.*))?$", re.IGNORECASE)
NAV_IGNORED_REF_COLS = frozenset({"LAT_LONG_SOURCE_CODE", "ELEV"})
NAV_EXCLUDED_TYPES = frozenset({"VOT", "FAN MARKER"})


def _parse_optional_num(value: object) -> int | float | None:
    text = str(value or "").strip()
    if not text:
        return None
    try:
        num = float(text)
    except ValueError:
        return None
    if not math.isfinite(num):
        return None
    return int(num) if num.is_integer() else num


def _parse_positive_int(value: object) -> int | None:
    text = str(value or "").strip()
    if not text:
        return None
    try:
        num = float(text)
    except ValueError:
        return None
    if not math.isfinite(num) or num <= 0:
        return None
    return int(round(num))


def _nav_key(row: dict[str, str | None]) -> tuple[str, str, str, str, str]:
    return (
        (row.get("NAV_ID") or "").strip(),
        (row.get("NAV_TYPE") or "").strip(),
        (row.get("STATE_CODE") or "").strip(),
        (row.get("CITY") or "").strip(),
        (row.get("COUNTRY_CODE") or "").strip(),
    )


def merge_chart_strings(*parts: str) -> str:
    """Merge comma-separated chart designations while deduplicating case-insensitively."""
    tokens: list[str] = []
    seen_upper: set[str] = set()
    for part in parts:
        if not part:
            continue
        for raw_token in part.split(","):
            token = raw_token.strip()
            if not token:
                continue
            token_upper = token.upper()
            if token_upper not in seen_upper:
                seen_upper.add(token_upper)
                tokens.append(token)
    return ", ".join(tokens)


def parse_nasr_frequencies(csv_stream: Iterable[str] | str | os.PathLike[str]) -> dict[str, list[dict]]:
    """Parse NASR `FRQ.csv` into `{facility_id: [{freq, use, ...}]}`."""
    stream, should_close = _open_csv_stream(csv_stream)
    grouped: dict[str, list[dict]] = defaultdict(list)
    seen: dict[str, set[tuple[tuple[str, object], ...]]] = defaultdict(set)

    try:
        reader = csv.DictReader(stream)
        for row in reader:
            if (row.get("FACILITY_TYPE") or "").strip().upper() == "NAVAID":
                continue

            serviced_site_type = (row.get("SERVICED_SITE_TYPE") or "").strip().upper()
            if not (serviced_site_type in FREQ_VALID_SITE_TYPES or serviced_site_type.startswith(FREQ_SITE_PREFIXES)):
                continue

            facility_id = (row.get("SERVICED_FACILITY") or "").strip() or (row.get("FACILITY") or "").strip()
            if not facility_id:
                continue

            freq_use = (row.get("FREQ_USE") or "").strip()
            if not freq_use:
                continue

            freq_raw = (row.get("FREQ") or "").strip()
            match = FREQ_RE.match(freq_raw)
            if not match:
                continue

            val = float(match.group(1))
            if not math.isfinite(val) or val <= 0:
                continue
            freq_mhz = round(val / 1000.0, 4) if val >= 1000 else round(val, 4)

            flag = (match.group(2) or "").upper()
            trailing = (match.group(3) or "").strip()
            remark_col = (row.get("REMARK") or "").strip()
            remark = "; ".join(part for part in (trailing, remark_col) if part)
            sector = (row.get("SECTORIZATION") or "").strip()

            entry: dict[str, object] = {
                "freq": freq_mhz,
                "use": freq_use,
            }
            if sector:
                entry["sector"] = sector
            if flag == "R":
                entry["receive_only"] = True
            elif flag == "X":
                entry["on_request"] = True
            if remark:
                entry["remark"] = remark

            dedup_key = tuple(sorted(entry.items()))
            if dedup_key not in seen[facility_id]:
                seen[facility_id].add(dedup_key)
                grouped[facility_id].append(entry)
    finally:
        if should_close and hasattr(stream, "close"):
            stream.close()

    return dict(grouped)


def parse_nasr_navaids_csvs(
    nav_base_stream: Iterable[str] | str | os.PathLike[str] | None,
    nav_rmk_stream: Iterable[str] | str | os.PathLike[str] | None = None,
    nav_ckpt_stream: Iterable[str] | str | os.PathLike[str] | None = None,
) -> list[dict]:
    """Parse `NAV_BASE.csv`, `NAV_RMK.csv`, and `NAV_CKPT.csv` into enriched navaid records."""
    if nav_base_stream is None:
        return []

    navaids_by_key: dict[tuple[str, str, str, str, str], dict] = {}
    seen_remarks: dict[tuple[str, str, str, str, str], set[str]] = defaultdict(set)
    seen_checkpoints: dict[tuple[str, str, str, str, str], set[tuple[tuple[str, object], ...]]] = defaultdict(set)

    base_stream, should_close_base = _open_csv_stream(nav_base_stream)
    try:
        reader = csv.DictReader(base_stream)
        for row in reader:
            if (row.get("NAV_STATUS") or "").strip().upper() == "SHUTDOWN":
                continue
            key = _nav_key(row)
            if not key[0] or key[1].upper() in NAV_EXCLUDED_TYPES:
                continue
            coords = _parse_coord(row.get("LAT_DECIMAL"), row.get("LONG_DECIMAL"))
            if coords is None:
                continue
            lat, lon = coords
            if key not in navaids_by_key:
                navaids_by_key[key] = {
                    "id": key[0],
                    "nav_type": key[1],
                    "lat": lat,
                    "lon": lon,
                    "remarks": [],
                    "checkpoints": [],
                }
    finally:
        if should_close_base and hasattr(base_stream, "close"):
            base_stream.close()

    if nav_rmk_stream is not None:
        rmk_stream, should_close_rmk = _open_csv_stream(nav_rmk_stream)
        try:
            reader = csv.DictReader(rmk_stream)
            for row in reader:
                key = _nav_key(row)
                nav = navaids_by_key.get(key)
                if nav is None:
                    continue
                if (row.get("REF_COL_NAME") or "").strip().upper() in NAV_IGNORED_REF_COLS:
                    continue
                remark = (row.get("REMARK") or "").strip()
                if not remark:
                    continue
                if remark not in seen_remarks[key]:
                    seen_remarks[key].add(remark)
                    nav["remarks"].append(remark)
        finally:
            if should_close_rmk and hasattr(rmk_stream, "close"):
                rmk_stream.close()

    if nav_ckpt_stream is not None:
        ckpt_stream, should_close_ckpt = _open_csv_stream(nav_ckpt_stream)
        try:
            reader = csv.DictReader(ckpt_stream)
            for row in reader:
                key = _nav_key(row)
                nav = navaids_by_key.get(key)
                if nav is None:
                    continue
                chk_desc = (row.get("CHK_DESC") or "").strip()
                if not chk_desc:
                    continue
                air_gnd_raw = (row.get("AIR_GND_CODE") or "").strip().upper()
                if air_gnd_raw in {"G", "G1"}:
                    air_gnd = "GROUND"
                elif air_gnd_raw == "A":
                    air_gnd = "AIRBORNE"
                else:
                    air_gnd = air_gnd_raw

                bearing = _parse_optional_num(row.get("BRG"))
                altitude_ft = _parse_optional_num(row.get("ALTITUDE"))
                airport_id = (row.get("ARPT_ID") or "").strip()

                ckpt: dict[str, object] = {"type": air_gnd}
                if bearing is not None:
                    ckpt["bearing"] = bearing
                ckpt["description"] = chk_desc
                if altitude_ft is not None:
                    ckpt["altitude_ft"] = altitude_ft
                if airport_id:
                    ckpt["airport_id"] = airport_id

                dedup_key = tuple(sorted(ckpt.items()))
                if dedup_key not in seen_checkpoints[key]:
                    seen_checkpoints[key].add(dedup_key)
                    nav["checkpoints"].append(ckpt)
        finally:
            if should_close_ckpt and hasattr(ckpt_stream, "close"):
                ckpt_stream.close()

    return [nav for nav in navaids_by_key.values() if nav["remarks"] or nav["checkpoints"]]


def parse_nasr_fix_charts_csvs(
    fix_base_stream: Iterable[str] | str | os.PathLike[str] | None,
    fix_chrt_stream: Iterable[str] | str | os.PathLike[str] | None,
) -> dict[str, dict[str, str]]:
    """Parse `FIX_BASE.csv` and `FIX_CHRT.csv` into `{by_key: {'FIX|REGION': ...}, by_id: {'FIX': ...}}`."""
    charts_by_pair: dict[tuple[str, str], list[str]] = defaultdict(list)
    seen_by_pair: dict[tuple[str, str], set[str]] = defaultdict(set)
    cn_keys: set[tuple[str, str]] = set()
    non_cn_keys: set[tuple[str, str]] = set()

    def _add_tokens(pair: tuple[str, str], raw_value: str) -> None:
        for raw_token in raw_value.split(","):
            token = raw_token.strip()
            if not token:
                continue
            token_upper = token.upper()
            if token_upper not in seen_by_pair[pair]:
                seen_by_pair[pair].add(token_upper)
                charts_by_pair[pair].append(token)

    if fix_base_stream is not None:
        base_stream, should_close_base = _open_csv_stream(fix_base_stream)
        try:
            reader = csv.DictReader(base_stream)
            for row in reader:
                fix_id = (row.get("FIX_ID") or "").strip()
                if not fix_id:
                    continue
                region = (row.get("ICAO_REGION_CODE") or "").strip().upper()
                pair = (fix_id, region)
                if (row.get("FIX_USE_CODE") or "").strip().upper() == "CN":
                    cn_keys.add(pair)
                    continue
                non_cn_keys.add(pair)
                _add_tokens(pair, row.get("CHARTS") or "")
        finally:
            if should_close_base and hasattr(base_stream, "close"):
                base_stream.close()

    if fix_chrt_stream is not None:
        chrt_stream, should_close_chrt = _open_csv_stream(fix_chrt_stream)
        try:
            reader = csv.DictReader(chrt_stream)
            for row in reader:
                fix_id = (row.get("FIX_ID") or "").strip()
                if not fix_id:
                    continue
                if (row.get("FIX_USE_CODE") or "").strip().upper() == "CN":
                    continue
                region = (row.get("ICAO_REGION_CODE") or "").strip().upper()
                pair = (fix_id, region)
                if pair in cn_keys and pair not in non_cn_keys:
                    continue
                _add_tokens(pair, row.get("CHARTING_TYPE_DESC") or "")
        finally:
            if should_close_chrt and hasattr(chrt_stream, "close"):
                chrt_stream.close()

    by_key: dict[str, str] = {}
    id_candidates: dict[str, set[str]] = defaultdict(set)
    for pair in non_cn_keys:
        if not charts_by_pair.get(pair):
            id_candidates[pair[0]].add("")
    for (fix_id, region), tokens in charts_by_pair.items():
        if not tokens:
            continue
        chart_str = ", ".join(tokens)
        by_key[f"{fix_id}|{region}"] = chart_str
        id_candidates[fix_id].add(chart_str)

    by_id = {fix_id: next(iter(vals)) for fix_id, vals in id_candidates.items() if len(vals) == 1 and next(iter(vals)) != ""}
    return {"by_key": by_key, "by_id": by_id}


def parse_nasr_airway_mcas_csv(awy_seg_alt_stream: Iterable[str] | str | os.PathLike[str]) -> dict[str, dict]:
    """Parse NASR `AWY_SEG_ALT.csv` into `{awy_id|from_pt|to_pt: {mca, mca_dir, mca_point, mca_opposite, mca_opposite_dir}}`."""
    stream, should_close = _open_csv_stream(awy_seg_alt_stream)
    mcas: dict[str, dict] = {}

    try:
        reader = csv.DictReader(stream)
        for row in reader:
            awy_id = (row.get("AWY_ID") or "").strip()
            from_pt = (row.get("FROM_POINT") or "").strip()
            to_pt = (row.get("TO_POINT") or "").strip()
            if not awy_id or not from_pt or not to_pt:
                continue

            mca = _parse_positive_int(row.get("MIN_CROSS_ALT"))
            mca_opp = _parse_positive_int(row.get("MIN_CROSS_ALT_OPPOSITE"))
            if mca is None and mca_opp is None:
                continue

            mca_dir = (row.get("MIN_CROSS_ALT_DIR") or "").strip()
            mca_point = (row.get("MIN_CROSS_ALT_NAV_PT") or "").strip()
            mca_opp_dir = (row.get("MIN_CROSS_ALT_OPPOSITE_DIR") or "").strip()
            key = f"{awy_id}|{from_pt}|{to_pt}"

            if key not in mcas:
                mcas[key] = {
                    "mca": mca or 0,
                    "mca_dir": mca_dir if mca is not None else "",
                    "mca_point": mca_point,
                    "mca_opposite": mca_opp or 0,
                    "mca_opposite_dir": mca_opp_dir if mca_opp is not None else "",
                }
            else:
                existing = mcas[key]
                if mca is not None:
                    if existing["mca"] == 0 or mca > existing["mca"]:
                        existing["mca"] = mca
                        existing["mca_dir"] = mca_dir
                        if mca_point:
                            existing["mca_point"] = mca_point
                    elif mca == existing["mca"]:
                        if not existing["mca_dir"] and mca_dir:
                            existing["mca_dir"] = mca_dir
                        if not existing["mca_point"] and mca_point:
                            existing["mca_point"] = mca_point
                elif mca_point and not existing["mca_point"]:
                    existing["mca_point"] = mca_point
                if mca_opp is not None:
                    if existing["mca_opposite"] == 0 or mca_opp > existing["mca_opposite"]:
                        existing["mca_opposite"] = mca_opp
                        existing["mca_opposite_dir"] = mca_opp_dir
                    elif mca_opp == existing["mca_opposite"]:
                        if not existing["mca_opposite_dir"] and mca_opp_dir:
                            existing["mca_opposite_dir"] = mca_opp_dir
    finally:
        if should_close and hasattr(stream, "close"):
            stream.close()

    return mcas
