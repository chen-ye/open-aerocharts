"""Convert FAA aeronautical data to FlatGeobuf with frontend-compatible properties.

Sources:
  - Class Airspace: ESRI Shapefiles from NFDC (B, C, D, E)
  - Special Use Airspace: GeoJSON from ADDS ArcGIS Hub (MOA, R, P, W, A)
  - Boundary Airspace: GeoJSON from ADDS ArcGIS Hub (ARTCC, FIR, CTA, ADIZ)
  - Holding Patterns: GeoJSON from ADDS ArcGIS Hub
  - Digital Obstacle File: GeoJSON from ADDS ArcGIS Hub
"""

import glob
import json
import math
import os

import geojson
import geopandas as gpd
import shapefile

from src.common.utils import parse_altitude

# ---------------------------------------------------------------------------
# Class Airspace (Shapefiles)
# ---------------------------------------------------------------------------

LOCAL_TYPE_TO_CLASS: dict[str, str] = {
    "CLASS_B": "B",
    "CLASS_C": "C",
    "CLASS_D": "D",
    "CLASS_E": "E",
    "CLASS_E2": "E",
    "CLASS_E3": "E",
    "CLASS_E4": "E",
    "CLASS_E5": "E",
    "CLASS_E6": "E",
    "CLASS_E7": "E",
    "TRSA": "TRSA",
    "MODE C": "MODE_C",
}


def classify_controlled_airspace(record: dict) -> dict:
    """Derive frontend-compatible properties from shapefile attributes."""
    raw_class = (record.get("CLASS") or "").strip().upper()
    local_type = (record.get("LOCAL_TYPE") or "").strip().upper()
    name = (record.get("NAME") or record.get("IDENT") or "").strip()

    airspace_class = LOCAL_TYPE_TO_CLASS.get(local_type, raw_class)
    display_type = airspace_class if airspace_class == "E" else local_type

    upper_val = record.get("UPPER_VAL") or ""
    lower_val = record.get("LOWER_VAL") or ""
    upper_code = (record.get("UPPER_CODE") or "").strip().upper()
    lower_code = (record.get("LOWER_CODE") or "").strip().upper()

    return {
        "name": name,
        "type": display_type,
        "airspace_class": airspace_class,
        "is_sua": False,
        "upper_limit": upper_val,
        "lower_limit": lower_val,
        "upper_m": parse_altitude(upper_val) * 0.3048,
        "lower_m": parse_altitude(lower_val) * 0.3048,
        "upper_is_agl": upper_code in ("SFC", "HEI"),
        "lower_is_agl": lower_code in ("SFC", "HEI"),
        # "local_type": local_type,
    }


def shape_to_geojson_geometry(
    shape: shapefile.Shape,
) -> geojson.Polygon | geojson.MultiPolygon | None:
    """Convert a pyshp Shape to a GeoJSON geometry."""
    geo = shape.__geo_interface__
    geom_type = geo.get("type")

    if geom_type == "Polygon":
        return geojson.Polygon(geo["coordinates"])
    elif geom_type == "MultiPolygon":
        return geojson.MultiPolygon(geo["coordinates"])
    return None


def convert_class_airspace(shp_dir: str = "shapefiles") -> list[geojson.Feature]:
    """Read Class Airspace shapefiles and return features."""
    shp_files = glob.glob(os.path.join(shp_dir, "**", "*.shp"), recursive=True)
    if not shp_files:
        print(f"  No .shp files found in {shp_dir}/")
        return []

    features: list[geojson.Feature] = []
    for shp_path in shp_files:
        print(f"  Reading {shp_path}...")
        sf = shapefile.Reader(shp_path)
        field_names = [f[0] for f in sf.fields[1:]]

        for sr in sf.shapeRecords():
            record = dict(zip(field_names, sr.record))
            geom = shape_to_geojson_geometry(sr.shape)
            if geom is None:
                continue
            props = classify_controlled_airspace(record)
            features.append(geojson.Feature(geometry=geom, properties=props))

    print(f"  {len(features)} controlled airspace features")
    return features


# ---------------------------------------------------------------------------
# SUA (ADDS GeoJSON)
# ---------------------------------------------------------------------------


def convert_sua(sua_path: str = "data/sua_raw.geojson") -> list[geojson.Feature]:
    """Read SUA GeoJSON and return features with mapped properties."""
    if not os.path.exists(sua_path):
        print(f"  SUA file not found at {sua_path}")
        return []

    with open(sua_path) as f:
        data = json.load(f)

    features: list[geojson.Feature] = []
    for ft in data.get("features", []):
        raw_props = ft.get("properties", {})
        geom = ft.get("geometry")
        if geom is None:
            continue

        type_code = (raw_props.get("TYPE_CODE") or "").strip().upper()
        name = (raw_props.get("NAME") or "").strip()

        upper_val = normalize_boundary_limit(
            raw_props.get("UPPER_VAL"),
            raw_props.get("UPPER_UOM"),
            raw_props.get("UPPER_CODE"),
        )
        lower_val = normalize_boundary_limit(
            raw_props.get("LOWER_VAL"),
            raw_props.get("LOWER_UOM"),
            raw_props.get("LOWER_CODE"),
        )

        upper_code = (raw_props.get("UPPER_CODE") or "").strip().upper()
        lower_code = (raw_props.get("LOWER_CODE") or "").strip().upper()

        features.append(
            geojson.Feature(
                geometry=geom,
                properties={
                    "name": name,
                    "type": type_code,
                    "airspace_class": type_code,
                    "is_sua": True,
                    "upper_limit": upper_val,
                    "lower_limit": lower_val,
                    "upper_m": parse_altitude(upper_val) * 0.3048,
                    "lower_m": parse_altitude(lower_val) * 0.3048,
                    "upper_is_agl": upper_code in ("SFC", "HEI"),
                    "lower_is_agl": lower_code in ("SFC", "HEI"),
                    "local_type": type_code,
                    "times_of_use": "" if raw_props.get("TIMESOFUSE") is None else str(raw_props.get("TIMESOFUSE")).strip(),
                    "gmt_offset": "" if raw_props.get("GMTOFFSET") is None else str(raw_props.get("GMTOFFSET")).strip(),
                    "dst_code": "" if raw_props.get("DST_CODE") is None else str(raw_props.get("DST_CODE")).strip(),
                    "controlling_agency": "" if raw_props.get("CONT_AGENT") is None else str(raw_props.get("CONT_AGENT")).strip(),
                    "comm_name": "" if raw_props.get("COMM_NAME") is None else str(raw_props.get("COMM_NAME")).strip(),
                    "sector": "" if raw_props.get("SECTOR") is None else str(raw_props.get("SECTOR")).strip(),
                    "exclusion": "" if raw_props.get("EXCLUSION") is None else str(raw_props.get("EXCLUSION")).strip(),
                    "remarks": "" if raw_props.get("REMARKS") is None else str(raw_props.get("REMARKS")).strip(),
                },
            )
        )

    print(f"  {len(features)} SUA features")
    return features


# ---------------------------------------------------------------------------
# Mode C Veils (ADDS Class_Airspace FeatureServer)
# ---------------------------------------------------------------------------


def convert_mode_c(raw_path: str = "data/mode_c_raw.geojson") -> list[geojson.Feature]:
    """Read Mode C Veil GeoJSON and return features with mapped properties."""
    if not os.path.exists(raw_path):
        print(f"  Mode C file not found at {raw_path}")
        return []

    with open(raw_path) as f:
        data = json.load(f)

    features: list[geojson.Feature] = []
    for ft in data.get("features", []):
        raw_props = ft.get("properties", {})
        geom = ft.get("geometry")
        if geom is None:
            continue

        name = (raw_props.get("NAME") or raw_props.get("IDENT") or "").strip()
        upper_val = normalize_boundary_limit(
            raw_props.get("UPPER_VAL"),
            raw_props.get("UPPER_UOM"),
            raw_props.get("UPPER_CODE"),
        )
        lower_val = normalize_boundary_limit(
            raw_props.get("LOWER_VAL"),
            raw_props.get("LOWER_UOM"),
            raw_props.get("LOWER_CODE"),
        )

        upper_code = (raw_props.get("UPPER_CODE") or "").strip().upper()
        lower_code = (raw_props.get("LOWER_CODE") or "").strip().upper()

        features.append(
            geojson.Feature(
                geometry=geom,
                properties={
                    "name": name,
                    "type": "MODE C",
                    "airspace_class": "MODE_C",
                    "is_sua": False,
                    "upper_limit": upper_val,
                    "lower_limit": lower_val,
                    "upper_m": parse_altitude(upper_val) * 0.3048,
                    "lower_m": parse_altitude(lower_val) * 0.3048,
                    "upper_is_agl": upper_code in ("SFC", "HEI"),
                    "lower_is_agl": lower_code in ("SFC", "HEI"),
                    "local_type": "MODE C",
                },
            )
        )

    print(f"  {len(features)} Mode C veil features")
    return features


# ---------------------------------------------------------------------------
# TRSA (ADDS Boundary Airspace GeoJSON)
# ---------------------------------------------------------------------------


def convert_trsa(raw_path: str = "data/boundary_airspace_raw.geojson") -> list[geojson.Feature]:
    """Read TRSA polygons from boundary airspace GeoJSON and return airspace-compatible features."""
    if not os.path.exists(raw_path):
        print(f"  Boundary airspace file not found at {raw_path}")
        return []

    with open(raw_path) as f:
        data = json.load(f)

    features: list[geojson.Feature] = []
    for ft in data.get("features", []):
        raw_props = ft.get("properties", {})
        type_code = (raw_props.get("TYPE_CODE") or "").strip().upper()
        if type_code != "TRSA":
            continue
        geom = ft.get("geometry")
        if geom is None:
            continue

        name = (raw_props.get("NAME") or raw_props.get("IDENT") or "").strip()
        upper_val = normalize_boundary_limit(
            raw_props.get("UPPER_VAL"),
            raw_props.get("UPPER_UOM"),
            raw_props.get("UPPER_CODE"),
        )
        lower_val = normalize_boundary_limit(
            raw_props.get("LOWER_VAL"),
            raw_props.get("LOWER_UOM"),
            raw_props.get("LOWER_CODE"),
        )

        upper_code = (raw_props.get("UPPER_CODE") or "").strip().upper()
        lower_code = (raw_props.get("LOWER_CODE") or "").strip().upper()

        features.append(
            geojson.Feature(
                geometry=geom,
                properties={
                    "name": name,
                    "type": "TRSA",
                    "airspace_class": "TRSA",
                    "is_sua": False,
                    "upper_limit": upper_val,
                    "lower_limit": lower_val,
                    "upper_m": parse_altitude(upper_val) * 0.3048,
                    "lower_m": parse_altitude(lower_val) * 0.3048,
                    "upper_is_agl": upper_code in ("SFC", "HEI"),
                    "lower_is_agl": lower_code in ("SFC", "HEI"),
                    "local_type": "TRSA",
                    "sector": "" if raw_props.get("SECTOR") is None else str(raw_props.get("SECTOR")).strip(),
                },
            )
        )

    print(f"  {len(features)} TRSA features")
    return features


# ---------------------------------------------------------------------------
# Airspaces (merged output)
# ---------------------------------------------------------------------------


def convert_airspaces(
    output_critical: str = "data/airspaces.fgb",
    output_e: str = "data/airspaces_e.fgb",
    shp_dir: str = "shapefiles",
    sua_path: str = "data/sua_raw.geojson",
    mode_c_path: str = "data/mode_c_raw.geojson",
    boundary_path: str = "data/boundary_airspace_raw.geojson",
) -> None:
    """Merge controlled airspace, SUA, Mode C veils, and TRSA into High-Priority and Class E files."""
    print("Processing controlled airspace (shapefiles)...")
    controlled = convert_class_airspace(shp_dir=shp_dir)

    print("Processing SUA (ArcGIS GeoJSON)...")
    sua = convert_sua(sua_path=sua_path)

    print("Processing Mode C veils (ArcGIS GeoJSON)...")
    mode_c = convert_mode_c(raw_path=mode_c_path)

    print("Processing TRSA (Boundary Airspace GeoJSON)...")
    trsa = convert_trsa(raw_path=boundary_path)

    all_features = controlled + sua + mode_c + trsa
    if not all_features:
        print("  No airspace features found, skipping.")
        return
    os.makedirs(os.path.dirname(output_critical) or ".", exist_ok=True)
    os.makedirs(os.path.dirname(output_e) or ".", exist_ok=True)

    gdf = gpd.GeoDataFrame.from_features(all_features, crs="EPSG:4326")
    gdf.geometry = gdf.geometry.force_2d()
    gdf.geometry = gdf.geometry.buffer(0)

    # Class E5, E6, E7 airspaces don't need distinct names and should merge perfectly
    e_non_surface = gdf["local_type"].isin(["CLASS_E5", "CLASS_E6", "CLASS_E7"])
    gdf.loc[e_non_surface, "name"] = ""

    dissolution_cols = [
        "name",
        "type",
        "airspace_class",
        "is_sua",
        "upper_limit",
        "lower_limit",
        "local_type",
        "upper_m",
        "lower_m",
        "upper_is_agl",
        "lower_is_agl",
        "times_of_use",
        "gmt_offset",
        "dst_code",
        "controlling_agency",
        "comm_name",
        "sector",
        "exclusion",
        "remarks",
    ]
    for col in dissolution_cols:
        if col not in gdf.columns:
            gdf[col] = ""
    gdf[dissolution_cols] = gdf[dissolution_cols].fillna("")

    # Split: Class E goes to enroute, everything else (B, C, D, SUA, MODE_C, TRSA) is critical
    is_e = gdf["airspace_class"] == "E"
    gdf_e = gdf[is_e].copy()
    gdf_critical = gdf[~is_e].copy()

    print(f"Dissolving {len(gdf_critical)} critical airspace geometries...")
    gdf_critical = gdf_critical.dissolve(by=dissolution_cols, as_index=False)
    gdf_critical.to_file(
        output_critical,
        driver="FlatGeobuf",
        engine="pyogrio",
        layer_options={"SPATIAL_INDEX": "NO"},
    )

    print(f"Dissolving {len(gdf_e)} Class E airspace geometries...")
    # For Class E, we ignore upper_limit and name/is_sua to merge sectors with same floor
    # This creates a cleaner "footprint" of the airspace tier (e.g. 700ft vs 1200ft)
    e_dissolve_cols = ["type", "airspace_class", "lower_limit", "local_type"]
    gdf_e = gdf_e.dissolve(by=e_dissolve_cols, as_index=False)
    gdf_e.to_file(
        output_e,
        driver="FlatGeobuf",
        engine="pyogrio",
        layer_options={"SPATIAL_INDEX": "NO"},
    )

    print(f"Wrote airspaces to {output_critical} and {output_e}")


# ---------------------------------------------------------------------------
# Boundary Airspace (ARTCC/FIR)
# ---------------------------------------------------------------------------


def normalize_boundary_limit(val: int | float | str | None, uom: str | None, code: str | None) -> str:
    """Normalize ADDS boundary airspace altitude limit values."""
    uom_norm = (uom or "").strip().upper()
    code_norm = (code or "").strip().upper()

    if val is None or isinstance(val, bool):
        return "UNL" if code_norm == "UNLTD" else ""

    if isinstance(val, str):
        val_str = val.strip()
        if not val_str:
            return "UNL" if code_norm == "UNLTD" else ""
        try:
            num = float(val_str)
        except ValueError:
            return val_str
    else:
        num = float(val)

    if not math.isfinite(num):
        return "UNL" if code_norm == "UNLTD" else ""

    if num <= -9998 or num < 0:
        return "UNL" if code_norm == "UNLTD" else ""

    if num == 0:
        return "SFC" if code_norm in ("SFC", "HEI", "") else "0"

    is_int = num.is_integer()
    if uom_norm == "FL":
        return f"FL{int(num):03d}" if is_int else f"FL{num}"
    if code_norm in ("SFC", "HEI"):
        return f"{int(num)} AGL" if is_int else f"{num} AGL"
    return f"{int(num)}" if is_int else str(num)


def convert_boundary_airspace(
    raw_path: str = "data/boundary_airspace_raw.geojson",
    output: str = "data/boundary_airspace.fgb",
) -> None:
    """Convert boundary airspace GeoJSON with simplified properties to FlatGeobuf."""
    if not os.path.exists(raw_path):
        print(f"  Boundary airspace file not found at {raw_path}")
        return

    print("Processing Boundary Airspace...")
    with open(raw_path) as f:
        data = json.load(f)

    features: list[geojson.Feature] = []
    for ft in data.get("features", []):
        raw = ft.get("properties", {})
        geom = ft.get("geometry")
        if geom is None:
            continue

        type_code = (raw.get("TYPE_CODE") or "").strip().upper()
        if type_code == "TRSA":
            continue
        name = (raw.get("NAME") or raw.get("IDENT") or "").strip()

        features.append(
            geojson.Feature(
                geometry=geom,
                properties={
                    "name": name,
                    "type": type_code,
                    "ident": (raw.get("IDENT") or "").strip(),
                    "sector": (raw.get("SECTOR") or "").strip(),
                    "local_type": (raw.get("LOCAL_TYPE") or "").strip().upper(),
                    "upper_limit": normalize_boundary_limit(
                        raw.get("UPPER_VAL"),
                        raw.get("UPPER_UOM"),
                        raw.get("UPPER_CODE"),
                    ),
                    "lower_limit": normalize_boundary_limit(
                        raw.get("LOWER_VAL"),
                        raw.get("LOWER_UOM"),
                        raw.get("LOWER_CODE"),
                    ),
                },
            )
        )

    if not features:
        print("  No boundary airspace features found.")
        return

    os.makedirs(os.path.dirname(output) or ".", exist_ok=True)
    gdf = gpd.GeoDataFrame.from_features(features, crs="EPSG:4326")
    gdf.geometry = gdf.geometry.force_2d()
    gdf.geometry = gdf.geometry.buffer(0)
    gdf = gdf[~gdf.geometry.is_empty].copy()
    gdf.sort_values(by="rank", ascending=True, inplace=True) if "rank" in gdf.columns else None
    gdf.to_file(
        output,
        driver="FlatGeobuf",
        engine="pyogrio",
        layer_options={"SPATIAL_INDEX": "NO"},
    )

    print(f"  Wrote {len(gdf)} boundary airspace features to {output}")


# ---------------------------------------------------------------------------
# Holding Patterns
# ---------------------------------------------------------------------------


def convert_holding_patterns(
    raw_path: str = "data/holding_patterns_raw.geojson",
    output: str = "data/holding_patterns.fgb",
) -> None:
    """Convert holding pattern GeoJSON with simplified properties to FlatGeobuf."""
    if not os.path.exists(raw_path):
        print(f"  Holding patterns file not found at {raw_path}")
        return

    print("Processing Holding Patterns...")
    with open(raw_path) as f:
        data = json.load(f)

    features: list[geojson.Feature] = []
    for ft in data.get("features", []):
        raw = ft.get("properties", {})
        geom = ft.get("geometry")
        if geom is None:
            continue

        features.append(
            geojson.Feature(
                geometry=geom,
                properties={
                    "name": (raw.get("NAME") or "").strip(),
                    "ident": (raw.get("IDENT") or "").strip(),
                    "course_out": raw.get("CRSOUT"),
                    "course_in": raw.get("CRSIN"),
                    "turn_dir": (raw.get("DIRTURN") or "").strip(),
                    "structures": (raw.get("STRUCTURES") or "").strip(),
                    "speed_limit": raw.get("SPEEDLIMIT"),
                    "rank": 5,
                },
            )
        )

    os.makedirs(os.path.dirname(output), exist_ok=True)
    gdf = gpd.GeoDataFrame.from_features(features, crs="EPSG:4326")
    gdf.geometry = gdf.geometry.force_2d()
    gdf.sort_values(by="rank", ascending=True, inplace=True) if "rank" in gdf.columns else None
    gdf.to_file(
        output,
        driver="FlatGeobuf",
        engine="pyogrio",
        layer_options={"SPATIAL_INDEX": "NO"},
    )

    print(f"  Wrote {len(features)} holding pattern features to {output}")


# ---------------------------------------------------------------------------
# Digital Obstacle File (DOF)
# ---------------------------------------------------------------------------


def convert_obstacles(
    raw_path: str = "data/dof_raw.geojson",
    output: str = "data/obstacles.fgb",
) -> None:
    """Convert DOF GeoJSON with simplified properties to FlatGeobuf."""
    if not os.path.exists(raw_path):
        print(f"  DOF file not found at {raw_path}")
        return

    print("Processing Digital Obstacle File...")
    with open(raw_path) as f:
        data = json.load(f)

    features: list[geojson.Feature] = []
    for ft in data.get("features", []):
        raw = ft.get("properties", {})
        geom = ft.get("geometry")
        if geom is None:
            continue

        obstacle_type = (raw.get("Type_Code") or "").strip()
        agl = raw.get("AGL")
        amsl = raw.get("AMSL")

        features.append(
            geojson.Feature(
                geometry=geom,
                properties={
                    "type": obstacle_type,
                    "agl": agl,
                    "amsl": amsl,
                    "lighting": (raw.get("Lighting") or "").strip(),
                    # "city": (raw.get("City") or "").strip(),
                    # "state": (raw.get("State") or "").strip(),
                    "rank": 6,
                },
            )
        )

    os.makedirs(os.path.dirname(output), exist_ok=True)
    gdf = gpd.GeoDataFrame.from_features(features, crs="EPSG:4326")
    gdf.geometry = gdf.geometry.force_2d()
    gdf.sort_values(by="rank", ascending=True, inplace=True) if "rank" in gdf.columns else None
    gdf.to_file(
        output,
        driver="FlatGeobuf",
        engine="pyogrio",
        layer_options={"SPATIAL_INDEX": "NO"},
    )

    print(f"  Wrote {len(features)} obstacle features to {output}")


# ---------------------------------------------------------------------------
# Airport Diagram Runways (ADDS GeoJSON)
# ---------------------------------------------------------------------------


def convert_am_runways(
    raw_path: str = "data/am_runways_raw.geojson",
    output: str = "data/am_runways.fgb",
) -> None:
    """Convert Airport Diagram Runway GeoJSON to FlatGeobuf."""
    if not os.path.exists(raw_path):
        print(f"  AM Runway file not found at {raw_path}")
        return

    print("Processing Airport Diagram Runways...")
    with open(raw_path) as f:
        data = json.load(f)

    features: list[geojson.Feature] = []
    for ft in data.get("features", []):
        raw = ft.get("properties", {})
        geom = ft.get("geometry")
        if geom is None:
            continue

        # SURFACE: 1=paved, 2=unpaved, etc.
        # RWY_OPER: 1=closed, 2=open, 4=other
        faa_id = (raw.get("FAA_ID") or "").strip()
        icao_id = (raw.get("ICAO_ID") or "").strip()
        airport_id = icao_id if icao_id else faa_id
        if not airport_id:
            continue

        features.append(
            geojson.Feature(
                geometry=geom,
                properties={
                    "airport_id": airport_id,
                    "faa_id": faa_id,
                    "icao_id": icao_id,
                    "rwy_id": (raw.get("RWY_ID") or "").strip(),
                    "surface": (raw.get("SURFACE") or "").strip(),
                    "rwy_oper": (raw.get("RWY_OPER") or "").strip(),
                    "rank": 2,
                },
            )
        )

    os.makedirs(os.path.dirname(output), exist_ok=True)
    gdf = gpd.GeoDataFrame.from_features(features, crs="EPSG:4326")
    gdf.geometry = gdf.geometry.force_2d()
    gdf.sort_values(by="rank", ascending=True, inplace=True) if "rank" in gdf.columns else None
    gdf.to_file(
        output,
        driver="FlatGeobuf",
        engine="pyogrio",
        layer_options={"SPATIAL_INDEX": "NO"},
    )

    print(f"  Wrote {len(features)} runway features to {output}")


# ---------------------------------------------------------------------------
# Airport Diagram Taxiways (ADDS GeoJSON)
# ---------------------------------------------------------------------------


def convert_am_taxiways(
    raw_path: str = "data/am_taxiways_raw.geojson",
    output: str = "data/am_taxiways.fgb",
) -> None:
    """Convert Airport Diagram Taxiway GeoJSON to FlatGeobuf."""
    if not os.path.exists(raw_path):
        print(f"  AM Taxiway file not found at {raw_path}")
        return

    print("Processing Airport Diagram Taxiways...")
    with open(raw_path) as f:
        data = json.load(f)

    features: list[geojson.Feature] = []
    for ft in data.get("features", []):
        raw = ft.get("properties", {})
        geom = ft.get("geometry")
        if geom is None:
            continue

        faa_id = (raw.get("FAA_ID") or "").strip()
        icao_id = (raw.get("ICAO_ID") or "").strip()
        airport_id = icao_id if icao_id else faa_id
        if not airport_id:
            continue

        features.append(
            geojson.Feature(
                geometry=geom,
                properties={
                    "airport_id": airport_id,
                    "faa_id": faa_id,
                    "icao_id": icao_id,
                    "designator": (raw.get("DESIGNATOR") or "").strip(),
                    "surface": (raw.get("SURFACE") or "").strip(),
                    "twy_oper": (raw.get("TWY_OPER") or "").strip(),
                    "rank": 3,
                },
            )
        )

    os.makedirs(os.path.dirname(output), exist_ok=True)
    gdf = gpd.GeoDataFrame.from_features(features, crs="EPSG:4326")
    gdf.geometry = gdf.geometry.force_2d()
    gdf.sort_values(by="rank", ascending=True, inplace=True) if "rank" in gdf.columns else None
    gdf.to_file(
        output,
        driver="FlatGeobuf",
        engine="pyogrio",
        layer_options={"SPATIAL_INDEX": "NO"},
    )

    print(f"  Wrote {len(features)} taxiway features to {output}")


# ---------------------------------------------------------------------------
# Main
# ---------------------------------------------------------------------------


def main() -> None:
    convert_airspaces()
    convert_boundary_airspace()
    convert_holding_patterns()
    convert_obstacles()
    convert_am_runways()
    convert_am_taxiways()


if __name__ == "__main__":
    main()
