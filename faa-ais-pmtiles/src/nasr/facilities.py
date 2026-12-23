"""
Parse FAA NASR 28-day airport facilities (`APT_BASE.csv`) and runways (`APT_RWY.csv`).

Provides runway surface/length aggregation keyed by `(SITE_NO, SITE_TYPE_CODE)`,
facility classification for airports/heliports/seaplanes/ultralights/gliderports/balloonports,
and tower/fuel/FAR 139 metadata extraction.
"""

import csv
import io
import math
import os
import re
from collections import defaultdict
from collections.abc import Iterable, Mapping

from pyproj import Geod

HARD_SURFACE_TOKENS = frozenset({"ASPH", "CONC", "PEM", "PFC", "BRICK", "ALUM", "STEEL", "METAL", "ROOF", "DECK", "MATS"})
UNPAVED_BASE_TOKENS = frozenset({"GRVL", "GRAVEL", "DIRT", "TURF", "GRASS", "SAND", "SOD", "CLAY"})
MILITARY_OWNERSHIP_CODES = frozenset({"MA", "MN", "MR", "CG"})
VALID_BEACON_COLORS = frozenset({"WG", "WY", "WGY", "SWG", "W", "Y", "G"})
VALID_MARKING_TYPES = frozenset({"PIR", "NPI", "BSC", "STOL", "BUOY", "NONE"})
EDGE_LIGHTS_MAP: dict[str, str] = {
    "HIGH": "HIRL",
    "HIRL": "HIRL",
    "MED": "MIRL",
    "MIRL": "MIRL",
    "LOW": "LIRL",
    "LIRL": "LIRL",
    "NSTD": "PERI",
    "PERI": "PERI",
    "": "none",
    "NONE": "none",
    "N": "none",
}
RABBIT_ALS_CODES = frozenset({"ALSF1", "ALSF2", "MALSR", "SSALR", "SALSF", "ALSAF", "SSALF"})
_WGS84_GEOD = Geod(ellps="WGS84")


def _open_csv_stream(csv_input: Iterable[str] | str | os.PathLike[str]) -> tuple[Iterable[str], bool]:
    """Normalize a file path, CSV string, or line iterable into a CSV stream."""
    if isinstance(csv_input, os.PathLike):
        return open(csv_input, encoding="utf-8", errors="replace"), True
    if isinstance(csv_input, str):
        if "\n" not in csv_input and ("," not in csv_input or os.path.exists(csv_input)):
            return open(csv_input, encoding="utf-8", errors="replace"), True
        return io.StringIO(csv_input), False
    return csv_input, False


def _surface_tokens(surface_code: str | None) -> set[str]:
    raw = (surface_code or "").strip().upper()
    if not raw:
        return set()
    return {tok.strip() for tok in re.split(r"[-/]", raw) if tok.strip()}


def _is_hard_surface(tokens: set[str]) -> bool:
    if not tokens:
        return False
    if tokens & HARD_SURFACE_TOKENS:
        return True
    if ("TRTD" in tokens or "TREATED" in tokens) and not (tokens & UNPAVED_BASE_TOKENS):
        return True
    return False


def _parse_runway_length(value: object) -> int:
    text = str(value or "").strip()
    if not text:
        return 0
    try:
        length = float(text)
    except ValueError:
        return 0
    if not math.isfinite(length) or length <= 0:
        return 0
    return int(round(length))


def _parse_coord(lat_raw: str | None, lon_raw: str | None) -> tuple[float, float] | None:
    lat_str = (lat_raw or "").strip()
    lon_str = (lon_raw or "").strip()
    if not lat_str or not lon_str:
        return None
    try:
        lat = float(lat_str)
        lon = float(lon_str)
    except ValueError:
        return None
    if not (math.isfinite(lat) and math.isfinite(lon)):
        return None
    if not (-90.0 <= lat <= 90.0 and -180.0 <= lon <= 180.0):
        return None
    return lat, lon


def _parse_elevation(elev_raw: str | None) -> float:
    text = (elev_raw or "").strip()
    if not text:
        return 0.0
    try:
        elev = float(text)
    except ValueError:
        return 0.0
    return elev if math.isfinite(elev) else 0.0


def _parse_optional_float(value: object) -> float | None:
    text = str(value if value is not None else "").strip()
    if not text:
        return None
    try:
        num = float(text)
    except ValueError:
        return None
    return num if math.isfinite(num) else None


def _parse_optional_positive_float(value: object) -> float | None:
    num = _parse_optional_float(value)
    if num is None or num <= 0:
        return None
    return num


def _normalize_heading(deg: float, decimals: int = 2) -> float:
    """Wrap true azimuth into canonical [0.0, 360.0) so rounding near 360 becomes 0.0."""
    return round(deg % 360.0, decimals) % 360.0


def _parse_mag_var(mag_var_raw: str | None, mag_hemis_raw: str | None) -> float | None:
    """Parse NASR MAG_VARN + MAG_HEMIS into signed degrees (East +, West -)."""
    val = _parse_optional_float(mag_var_raw)
    if val is None or val < 0 or val > 180:
        return None
    hemis = (mag_hemis_raw or "").strip().upper()
    if hemis == "E":
        return val
    if hemis == "W":
        return -val if val != 0.0 else 0.0
    if not hemis and val == 0.0:
        return 0.0
    return None


def _parse_beacon_color(value: str | None) -> str | None:
    """Return genuine NASR BCN_LENS_COLOR iff in the valid lens domain, else None."""
    code = (value or "").strip().upper()
    return code if code in VALID_BEACON_COLORS else None


def _normalize_edge_lights(value: str | None) -> str:
    code = (value or "").strip().upper()
    return EDGE_LIGHTS_MAP.get(code, "none")


def _normalize_marking_type(value: str | None) -> str:
    code = (value or "").strip().upper()
    return code if code in VALID_MARKING_TYPES else "NONE"


def _resolve_canonical_airport_id(
    row: dict[str, str | None],
    apt_id_by_site: Mapping[tuple[str, str] | str, str],
) -> str | None:
    site_no = (row.get("SITE_NO") or "").strip()
    site_type = (row.get("SITE_TYPE_CODE") or "").strip().upper()
    if site_no:
        if (site_no, site_type) in apt_id_by_site:
            return apt_id_by_site[(site_no, site_type)]
        if site_no in apt_id_by_site:
            return apt_id_by_site[site_no]
        return None
    return (row.get("ARPT_ID") or "").strip().upper() or None


def parse_nasr_runway_details(
    apt_rwy_stream: Iterable[str] | str | os.PathLike[str] | None,
    apt_rwy_end_stream: Iterable[str] | str | os.PathLike[str] | None,
    apt_id_by_site: Mapping[tuple[str, str] | str, str],
) -> dict[str, dict]:
    """Parse `APT_RWY.csv` and `APT_RWY_END.csv` into per-airport runway and end metadata.

    Keyed by canonical airport ID (`icao_id or arpt_id`), carrying `faa_id` (and `icao_id` when
    distinct from `faa_id`) for ICAO/FAA LID lookup without duplicating airport records.
    """
    result: dict[str, dict] = {}
    ends_by_rwy: dict[tuple[str, str], list[dict]] = defaultdict(list)

    def _ensure_airport(canonical_id: str, faa_id: str) -> dict:
        entry = result.get(canonical_id)
        if entry is None:
            entry = {
                "airport_id": canonical_id,
                "runways": {},
                "ends": {},
            }
            if faa_id:
                entry["faa_id"] = faa_id
            if canonical_id and faa_id and canonical_id != faa_id:
                entry["icao_id"] = canonical_id
            result[canonical_id] = entry
        elif faa_id and "faa_id" not in entry:
            entry["faa_id"] = faa_id
            if canonical_id != faa_id:
                entry["icao_id"] = canonical_id
        return entry

    if apt_rwy_stream is not None:
        stream, should_close = _open_csv_stream(apt_rwy_stream)
        try:
            reader = csv.DictReader(stream)
            for row in reader:
                canonical_id = _resolve_canonical_airport_id(row, apt_id_by_site)
                if not canonical_id:
                    continue
                rwy_id = (row.get("RWY_ID") or "").strip().upper()
                if not rwy_id:
                    continue
                faa_id = (row.get("ARPT_ID") or "").strip().upper()
                entry = _ensure_airport(canonical_id, faa_id)

                rwy_info: dict = {
                    "rwy_id": rwy_id,
                    "edge_lights": _normalize_edge_lights(row.get("RWY_LGT_CODE")),
                }
                length_ft = _parse_runway_length(row.get("RWY_LEN"))
                if length_ft > 0:
                    rwy_info["length_ft"] = length_ft
                width_ft = _parse_runway_length(row.get("RWY_WIDTH"))
                if width_ft > 0:
                    rwy_info["width_ft"] = width_ft
                surface_code = (row.get("SURFACE_TYPE_CODE") or "").strip().upper()
                if surface_code:
                    rwy_info["surface_code"] = surface_code
                entry["runways"][rwy_id] = rwy_info
        finally:
            if should_close and hasattr(stream, "close"):
                stream.close()

    if apt_rwy_end_stream is not None:
        stream, should_close = _open_csv_stream(apt_rwy_end_stream)
        try:
            reader = csv.DictReader(stream)
            for row in reader:
                canonical_id = _resolve_canonical_airport_id(row, apt_id_by_site)
                if not canonical_id:
                    continue
                rwy_id = (row.get("RWY_ID") or "").strip().upper()
                rwy_end_id = (row.get("RWY_END_ID") or "").strip().upper()
                if not rwy_id or not rwy_end_id:
                    continue
                faa_id = (row.get("ARPT_ID") or "").strip().upper()
                entry = _ensure_airport(canonical_id, faa_id)

                als_type = (row.get("APCH_LGT_SYSTEM_CODE") or "").strip().upper() or "NONE"
                displaced_thr_ft = _parse_runway_length(row.get("DISPLACED_THR_LEN"))

                end_info: dict = {
                    "rwy_id": rwy_id,
                    "rwy_end_id": rwy_end_id,
                    "marking_type": _normalize_marking_type(row.get("RWY_MARKING_TYPE_CODE")),
                    "vgsi": (row.get("VGSI_CODE") or "").strip().upper() or "NONE",
                    "als_type": als_type,
                    "has_rabbit": als_type in RABBIT_ALS_CODES,
                    "reil": (row.get("RWY_END_LGTS_FLAG") or "").strip().upper() == "Y",
                    "centerline_lights": (row.get("CNTRLN_LGTS_AVBL_FLAG") or "").strip().upper() == "Y",
                    "tdz_lights": (row.get("TDZ_LGT_AVBL_FLAG") or "").strip().upper() == "Y",
                    "displaced_thr_ft": displaced_thr_ft,
                }

                ils_type = (row.get("ILS_TYPE") or "").strip().upper()
                if ils_type:
                    end_info["ils_type"] = ils_type

                vgsi_angle = _parse_optional_positive_float(row.get("VISUAL_GLIDE_PATH_ANGLE"))
                if vgsi_angle is not None:
                    end_info["vgsi_angle"] = vgsi_angle

                end_coords = _parse_coord(row.get("LAT_DECIMAL"), row.get("LONG_DECIMAL"))
                if end_coords is not None:
                    end_info["end_lat"], end_info["end_lon"] = end_coords

                thr_coords = _parse_coord(row.get("LAT_DISPLACED_THR_DECIMAL"), row.get("LONG_DISPLACED_THR_DECIMAL"))
                if displaced_thr_ft > 0 and thr_coords is not None:
                    end_info["thr_lat"], end_info["thr_lon"] = thr_coords
                elif end_coords is not None:
                    end_info["thr_lat"], end_info["thr_lon"] = end_coords

                lahso_coords = _parse_coord(row.get("LAT_LAHSO_DECIMAL"), row.get("LONG_LAHSO_DECIMAL"))
                if lahso_coords is not None:
                    end_info["lahso_lat"], end_info["lahso_lon"] = lahso_coords

                lahso_ald_ft = _parse_runway_length(row.get("LAHSO_ALD"))
                if lahso_ald_ft > 0:
                    end_info["lahso_ald_ft"] = lahso_ald_ft

                lahso_rwy = (row.get("RWY_END_INTERSECT_LAHSO") or "").strip().upper()
                if lahso_rwy:
                    end_info["lahso_rwy"] = lahso_rwy

                raw_align = _parse_optional_float(row.get("TRUE_ALIGNMENT"))
                if raw_align is not None:
                    end_info["true_alignment"] = _normalize_heading(raw_align, 2)

                tdze_ft = _parse_optional_float(row.get("TDZ_ELEV"))
                if tdze_ft is None:
                    tdze_ft = _parse_optional_float(row.get("RWY_END_ELEV"))
                if tdze_ft is not None:
                    end_info["tdze_ft"] = tdze_ft

                entry["ends"][rwy_end_id] = end_info
                ends_by_rwy[(canonical_id, rwy_id)].append(end_info)
        finally:
            if should_close and hasattr(stream, "close"):
                stream.close()

    # Refine true_alignment between reciprocal runway ends using WGS84 geodesic inverse azimuth.
    for group in ends_by_rwy.values():
        if len(group) != 2:
            continue
        end_a, end_b = group
        lat_a, lon_a = end_a.get("end_lat"), end_a.get("end_lon")
        lat_b, lon_b = end_b.get("end_lat"), end_b.get("end_lon")
        if lat_a is None or lon_a is None or lat_b is None or lon_b is None:
            continue
        fwd_az, back_az, dist_m = _WGS84_GEOD.inv(lon_a, lat_a, lon_b, lat_b)
        if math.isfinite(fwd_az) and math.isfinite(back_az) and dist_m > 0.0:
            end_a["true_alignment"] = _normalize_heading(fwd_az, 2)
            end_b["true_alignment"] = _normalize_heading(back_az, 2)

    return result


def parse_nasr_runways(csv_stream: Iterable[str] | str | os.PathLike[str]) -> dict[tuple[str, str] | str, dict]:
    """Aggregate `APT_RWY.csv` rows by `(SITE_NO, SITE_TYPE_CODE)` with `SITE_NO` fallback when `SITE_TYPE_CODE` is blank."""
    stream, should_close = _open_csv_stream(csv_stream)
    grouped: dict[tuple[str, str], list[tuple[int, bool, bool, bool]]] = defaultdict(list)

    try:
        reader = csv.DictReader(stream)
        for row in reader:
            site_no = (row.get("SITE_NO") or "").strip()
            if not site_no:
                continue

            site_type = (row.get("SITE_TYPE_CODE") or "").strip().upper()
            rwy_id = (row.get("RWY_ID") or "").strip().upper()
            tokens = _surface_tokens(row.get("SURFACE_TYPE_CODE"))
            length = _parse_runway_length(row.get("RWY_LEN"))
            is_hard = _is_hard_surface(tokens)
            is_water = "WATER" in tokens
            is_fixed_wing_land = not rwy_id.startswith("H") and not is_water
            grouped[(site_no, site_type)].append((length, is_hard, is_water, is_fixed_wing_land))
    finally:
        if should_close and hasattr(stream, "close"):
            stream.close()

    runways: dict[tuple[str, str] | str, dict] = {}
    for (site_no, site_type), rows in grouped.items():
        if site_type not in ("H", "V", "C"):
            land_rows = [r for r in rows if r[3]]
            active_rows = land_rows if land_rows else rows
        else:
            active_rows = rows

        longest_runway = max((r[0] for r in active_rows), default=0)
        has_hard_surface = any(r[1] for r in active_rows)
        has_water_surface = any(r[2] for r in active_rows)
        surface = "H" if has_hard_surface else ("W" if site_type == "C" or has_water_surface else "S")

        summary = {
            "longest_runway": longest_runway,
            "has_hard_surface": has_hard_surface,
            "has_water_surface": has_water_surface,
            "surface": surface,
        }
        runways[(site_no, site_type)] = summary
        if not site_type:
            runways[site_no] = summary

    return runways


def classify_nasr_facility(
    site_type: str | None,
    facility_use: str | None,
    ownership: str | None,
    surface: str | None,
) -> tuple[str, bool]:
    """Return `(facility_type, is_military)` from NASR site, use, ownership, and surface codes."""
    st = (site_type or "").strip().upper()
    use = (facility_use or "").strip().upper()
    own = (ownership or "").strip().upper()
    surf = (surface or "").strip().upper()

    is_military = own in MILITARY_OWNERSHIP_CODES

    if st in ("H", "V"):
        return "heliport", is_military
    if st == "U":
        return "ultralight", is_military
    if st == "G":
        return "gliderport", is_military
    if st == "B":
        return "balloonport", is_military
    if st == "C":
        return ("seaplane" if use == "PU" else "seaplane_private"), is_military

    if is_military:
        return "military", True
    if use != "PU":
        return "private", False
    if surf == "H":
        return "civil_hard", False
    return "civil_soft", False


def parse_nasr_facilities(
    apt_base_stream: Iterable[str] | str | os.PathLike[str],
    apt_rwy_stream: Iterable[str] | str | os.PathLike[str] | None = None,
) -> tuple[list[dict], dict[str, dict]]:
    """Parse `APT_BASE.csv` (+ optional `APT_RWY.csv`) into `(facilities, metadata_lookup)`."""
    runways = parse_nasr_runways(apt_rwy_stream) if apt_rwy_stream is not None else {}

    stream, should_close = _open_csv_stream(apt_base_stream)
    facilities: list[dict] = []
    metadata_lookup: dict[str, dict] = {}

    try:
        reader = csv.DictReader(stream)
        for row in reader:
            arpt_id = (row.get("ARPT_ID") or "").strip()
            if not arpt_id:
                continue

            status = (row.get("ARPT_STATUS") or "").strip().upper()
            if status and status != "O":
                continue

            icao_id = (row.get("ICAO_ID") or "").strip()
            fuel_types = (row.get("FUEL_TYPES") or "").strip()
            twr_type = (row.get("TWR_TYPE_CODE") or "").strip().upper()
            far_139 = (row.get("FAR_139_TYPE_CODE") or "").strip()
            elevation = _parse_elevation(row.get("ELEV"))
            mag_var_deg = _parse_mag_var(row.get("MAG_VARN"), row.get("MAG_HEMIS"))
            beacon_color = _parse_beacon_color(row.get("BCN_LENS_COLOR"))

            has_fuel = bool(fuel_types)
            has_tower = bool(twr_type and twr_type != "NON-ATCT")

            metadata: dict = {
                "has_fuel": has_fuel,
                "has_tower": has_tower,
                "far_139": far_139,
                "arpt_id": arpt_id,
                "elevation": elevation,
            }
            if icao_id:
                metadata["icao_id"] = icao_id
            if twr_type:
                metadata["tower_type"] = twr_type
            if mag_var_deg is not None:
                metadata["mag_var_deg"] = mag_var_deg
            if beacon_color is not None:
                metadata["beacon_color"] = beacon_color
            metadata_lookup[arpt_id] = metadata
            if icao_id:
                metadata_lookup[icao_id] = metadata

            if status != "O":
                continue

            coords = _parse_coord(row.get("LAT_DECIMAL"), row.get("LONG_DECIMAL"))
            if coords is None:
                continue
            lat, lon = coords

            ident = icao_id or arpt_id
            if not ident:
                continue

            site_no = (row.get("SITE_NO") or "").strip()
            site_type = (row.get("SITE_TYPE_CODE") or "").strip().upper()
            facility_use = (row.get("FACILITY_USE_CODE") or "").strip().upper()
            ownership = (row.get("OWNERSHIP_TYPE_CODE") or "").strip().upper()

            runway_info = runways.get((site_no, site_type)) or (runways.get(site_no) if site_no else None) or {}
            longest_runway = int(runway_info.get("longest_runway", 0))
            has_hard_surface = bool(runway_info.get("has_hard_surface", False))
            has_water_surface = bool(runway_info.get("has_water_surface", False))
            surface = "H" if has_hard_surface else ("W" if site_type == "C" or has_water_surface else "S")

            facility_type, is_military = classify_nasr_facility(site_type, facility_use, ownership, surface)

            fac_entry: dict = {
                "id": ident,
                "arpt_id": arpt_id,
                "icao_id": icao_id,
                "name": (row.get("ARPT_NAME") or "").strip(),
                "lat": lat,
                "lon": lon,
                "elevation": elevation,
                "site_type": site_type,
                "facility_use": facility_use,
                "ownership": ownership,
                "longest_runway": longest_runway,
                "surface": surface,
                "facility_type": facility_type,
                "is_military": is_military,
                "has_fuel": has_fuel,
                "has_tower": has_tower,
                "far_139": far_139,
            }
            if twr_type:
                fac_entry["tower_type"] = twr_type
            if mag_var_deg is not None:
                fac_entry["mag_var_deg"] = mag_var_deg
            if beacon_color is not None:
                fac_entry["beacon_color"] = beacon_color
            facilities.append(fac_entry)
    finally:
        if should_close and hasattr(stream, "close"):
            stream.close()

    return facilities, metadata_lookup
