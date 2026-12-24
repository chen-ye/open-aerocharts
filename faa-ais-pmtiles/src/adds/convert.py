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
from collections import defaultdict

import geojson
import geopandas as gpd
import shapefile
import shapely
from shapely.geometry import LineString, Polygon
from shapely.geometry.polygon import orient
from shapely.strtree import STRtree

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


_ARTCC_TIER_SECONDARY_TYPES = frozenset({"CTA", "FIR", "OCA", "UTA"})
_FIR_TIER_TYPES = frozenset({"FIR", "OCA", "UTA", "CTA", "CTA-P"})
_EXCLUDED_FIR_LOCAL_TYPES = frozenset({"ARTCC_H", "ARTCC", "CERAP"})


def _classify_boundary_line_tier(type_code: str, local_type: str) -> tuple[str | None, int]:
    """Map boundary airspace (type, local_type) to rendering tier and precedence rank."""
    if local_type == "ARTCC_H" or type_code == "TRSA":
        return None, 99
    if type_code == "ARTCC" or local_type == "CERAP" or (type_code in _ARTCC_TIER_SECONDARY_TYPES and local_type == "ARTCC"):
        return "artcc", 0
    if type_code == "ACC":
        return "artcc", 1
    if local_type not in _EXCLUDED_FIR_LOCAL_TYPES and type_code in _FIR_TIER_TYPES:
        if type_code == "FIR":
            return "fir", 2
        if type_code in ("OCA", "UTA"):
            return "fir", 3
        return "fir", 4
    return None, 99


def _gc_densify_segment(
    p1: tuple[float, float],
    p2: tuple[float, float],
    max_step_deg: float = 0.05,
) -> list[tuple[float, float]]:
    """Densify oblique chords along spherical great circles so chord & geodesic FAA polygons coincide."""
    x1, y1 = p1[0], p1[1]
    x2, y2 = p2[0], p2[1]
    dx = x2 - x1
    dy = y2 - y1
    dist = math.hypot(dx, dy)
    # Keep short edges, meridians, parallels (e.g. 49th parallel), and antimeridian jumps straight.
    if dist <= max_step_deg or abs(dx) < 1e-4 or abs(dy) < 1e-4 or abs(dx) > 180.0:
        return [(x1, y1), (x2, y2)]

    steps = max(2, int(math.ceil(dist / max_step_deg)))
    lon1, lat1 = math.radians(x1), math.radians(y1)
    lon2, lat2 = math.radians(x2), math.radians(y2)
    ax, ay, az = math.cos(lat1) * math.cos(lon1), math.cos(lat1) * math.sin(lon1), math.sin(lat1)
    bx, by, bz = math.cos(lat2) * math.cos(lon2), math.cos(lat2) * math.sin(lon2), math.sin(lat2)
    dot = max(-1.0, min(1.0, ax * bx + ay * by + az * bz))
    omega = math.acos(dot)
    if omega < 1e-9:
        return [(x1, y1), (x2, y2)]

    sin_omega = math.sin(omega)
    pts: list[tuple[float, float]] = [(x1, y1)]
    for k in range(1, steps):
        frac = k / steps
        wa = math.sin((1.0 - frac) * omega) / sin_omega
        wb = math.sin(frac * omega) / sin_omega
        cx = wa * ax + wb * bx
        cy = wa * ay + wb * by
        cz = wa * az + wb * bz
        pts.append((math.degrees(math.atan2(cy, cx)), math.degrees(math.atan2(cz, math.hypot(cx, cy)))))
    pts.append((x2, y2))
    return pts


def _chain_directed_segments(
    segs: list[tuple[tuple[float, float], tuple[float, float]]],
    snap_decimals: int = 5,
) -> list[list[tuple[float, float]]]:
    """Merge consecutive directed segments into continuous polylines preserving orientation."""

    def qkey(pt: tuple[float, float]) -> tuple[float, float]:
        return (round(pt[0], snap_decimals), round(pt[1], snap_decimals))

    out_edges: dict[tuple[float, float], list[int]] = defaultdict(list)
    in_deg: dict[tuple[float, float], int] = defaultdict(int)
    out_deg: dict[tuple[float, float], int] = defaultdict(int)
    for idx, (a, b) in enumerate(segs):
        ka, kb = qkey(a), qkey(b)
        out_edges[ka].append(idx)
        out_deg[ka] += 1
        in_deg[kb] += 1

    used = [False] * len(segs)
    chains: list[list[tuple[float, float]]] = []

    def trace(start_idx: int) -> list[tuple[float, float]]:
        a, b = segs[start_idx]
        used[start_idx] = True
        pts = [a, b]
        cur_k = qkey(b)
        prev_dx = b[0] - a[0]
        prev_dy = b[1] - a[1]
        prev_len = math.hypot(prev_dx, prev_dy) or 1.0
        while True:
            cands = [idx for idx in out_edges.get(cur_k, ()) if not used[idx]]
            if not cands:
                break
            if len(cands) == 1:
                nxt = cands[0]
            else:
                best_dot = -2.0
                nxt = cands[0]
                for idx in cands:
                    ca, cb = segs[idx]
                    cdx, cdy = cb[0] - ca[0], cb[1] - ca[1]
                    clen = math.hypot(cdx, cdy) or 1.0
                    d = (prev_dx * cdx + prev_dy * cdy) / (prev_len * clen)
                    if d > best_dot:
                        best_dot = d
                        nxt = idx
            used[nxt] = True
            na, nb = segs[nxt]
            pts.append(nb)
            prev_dx, prev_dy = nb[0] - na[0], nb[1] - na[1]
            prev_len = math.hypot(prev_dx, prev_dy) or 1.0
            cur_k = qkey(nb)
        return pts

    for idx, (a, _) in enumerate(segs):
        if used[idx]:
            continue
        ka = qkey(a)
        if in_deg[ka] == 0 or in_deg[ka] != out_deg[ka]:
            chains.append(trace(idx))

    for idx in range(len(segs)):
        if not used[idx]:
            chains.append(trace(idx))

    return chains


def build_deduped_boundary_lines(
    gdf: gpd.GeoDataFrame,
    *,
    dedup_tolerance_deg: float = 0.008,
    cos_angle_threshold: float = 0.95,
    min_chain_length_deg: float = 1e-3,
    stats: dict[str, int] | None = None,
) -> gpd.GeoDataFrame:
    """Deduplicate shared ARTCC/ACC/FIR polygon borders into single directed LineStrings.

    Each emitted LineString carries:
      - tier: "artcc" | "fir"
      - left_name: owning polygon name strictly to the LEFT of the line direction (or "")
      - right_name: adjacent polygon name strictly to the RIGHT of the line direction (or "")
      - shared: True when both left_name and right_name are non-empty
    """
    records: list[dict] = []
    raw_edge_count = 0

    for _, row in gdf.iterrows():
        type_code = str(row.get("type") or "").strip().upper()
        local_type = str(row.get("local_type") or "").strip().upper()
        tier, rank = _classify_boundary_line_tier(type_code, local_type)
        if tier is None:
            continue

        geom = row.geometry
        if geom is None or geom.is_empty:
            continue

        name = str(row.get("name") or row.get("ident") or type_code).strip()
        if geom.geom_type == "Polygon":
            poly_parts = [geom]
        elif geom.geom_type == "MultiPolygon":
            poly_parts = list(geom.geoms)
        elif geom.geom_type == "GeometryCollection":
            poly_parts = [g for g in geom.geoms if isinstance(g, Polygon)]
        else:
            continue

        valid_parts = [orient(p, sign=1.0) for p in poly_parts if not p.is_empty]
        if not valid_parts:
            continue

        n_verts = sum(len(p.exterior.coords) - 1 for p in valid_parts)
        raw_edge_count += sum(len(r.coords) - 1 for p in valid_parts for r in (p.exterior, *p.interiors))
        records.append(
            {
                "tier": tier,
                "rank": rank,
                "name": name,
                "parts": valid_parts,
                "n_verts": n_verts,
                "area": float(geom.area),
            }
        )

    # Higher-priority tiers first; within a tier, prefer denser geodesic polygons over coarse straight chords.
    records.sort(key=lambda r: (r["rank"], -r["n_verts"], -r["area"], r["name"]))

    accepted: list[dict] = []
    accepted_geoms: list[LineString] = []
    tree: STRtree | None = None
    tree_size = 0

    for rec in records:
        cand_segs: list[tuple[tuple[float, float], tuple[float, float]]] = []
        for poly in rec["parts"]:
            # Collapse collinear vertices (~1 m tolerance) while preserving geodesic curvature.
            simp = poly.simplify(1e-5, preserve_topology=True)
            sparts = [simp] if simp.geom_type == "Polygon" else [g for g in getattr(simp, "geoms", ()) if isinstance(g, Polygon)]
            for sp in sparts:
                if sp.is_empty:
                    continue
                oriented = orient(sp, sign=1.0)
                for ring in (oriented.exterior, *oriented.interiors):
                    coords = list(ring.coords)
                    for a, b in zip(coords, coords[1:]):
                        if a[0] == b[0] and a[1] == b[1]:
                            continue
                        pts = _gc_densify_segment((float(a[0]), float(a[1])), (float(b[0]), float(b[1])))
                        for p, q in zip(pts, pts[1:]):
                            if p != q:
                                cand_segs.append((p, q))

        if accepted_geoms and tree_size != len(accepted_geoms):
            tree = STRtree(accepted_geoms)
            tree_size = len(accepted_geoms)

        new_segs: list[dict] = []
        for p0, p1 in cand_segs:
            dx = p1[0] - p0[0]
            dy = p1[1] - p0[1]
            seg_len = math.hypot(dx, dy)
            if seg_len < 1e-7:
                continue
            ux, uy = dx / seg_len, dy / seg_len
            covered: list[tuple[float, float]] = []

            if tree is not None:
                query_box = shapely.box(
                    min(p0[0], p1[0]) - dedup_tolerance_deg,
                    min(p0[1], p1[1]) - dedup_tolerance_deg,
                    max(p0[0], p1[0]) + dedup_tolerance_deg,
                    max(p0[1], p1[1]) + dedup_tolerance_deg,
                )
                for idx in tree.query(query_box):
                    acc = accepted[idx]
                    dot = ux * acc["ux"] + uy * acc["uy"]
                    if abs(dot) < cos_angle_threshold:
                        continue
                    ap0, ap1 = acc["p0"], acc["p1"]
                    tp0 = (ap0[0] - p0[0]) * ux + (ap0[1] - p0[1]) * uy
                    tp1 = (ap1[0] - p0[0]) * ux + (ap1[1] - p0[1]) * uy
                    t_min, t_max = (tp0, tp1) if tp0 <= tp1 else (tp1, tp0)
                    ov_lo = max(0.0, t_min)
                    ov_hi = min(seg_len, t_max)
                    if ov_hi - ov_lo <= 1e-7:
                        continue
                    span = tp1 - tp0
                    if abs(span) < 1e-9:
                        continue
                    sp0 = (ap0[0] - p0[0]) * (-uy) + (ap0[1] - p0[1]) * ux
                    sp1 = (ap1[0] - p0[0]) * (-uy) + (ap1[1] - p0[1]) * ux
                    d_lo = abs(sp0 + ((ov_lo - tp0) / span) * (sp1 - sp0))
                    d_hi = abs(sp0 + ((ov_hi - tp0) / span) * (sp1 - sp0))
                    if d_lo <= dedup_tolerance_deg and d_hi <= dedup_tolerance_deg:
                        covered.append((ov_lo, ov_hi))
                        q_lo = (p0[0] + ux * ov_lo, p0[1] + uy * ov_lo)
                        q_hi = (p0[0] + ux * ov_hi, p0[1] + uy * ov_hi)
                        s0 = (q_lo[0] - ap0[0]) * acc["ux"] + (q_lo[1] - ap0[1]) * acc["uy"]
                        s1 = (q_hi[0] - ap0[0]) * acc["ux"] + (q_hi[1] - ap0[1]) * acc["uy"]
                        s_lo = max(0.0, min(s0, s1))
                        s_hi = min(acc["L"], max(s0, s1))
                        if s_hi - s_lo > 1e-7:
                            claim = (s_lo, s_hi, rec["rank"], rec["name"])
                            if dot < 0.0:
                                acc["right_claims"].append(claim)
                            else:
                                acc["left_claims"].append(claim)

            if not covered:
                uncovered = [(0.0, seg_len)]
            else:
                covered.sort()
                merged_cov = [covered[0]]
                for lo, hi in covered[1:]:
                    if lo <= merged_cov[-1][1] + 1e-5:
                        merged_cov[-1] = (merged_cov[-1][0], max(merged_cov[-1][1], hi))
                    else:
                        merged_cov.append((lo, hi))
                uncovered = []
                cursor = 0.0
                for lo, hi in merged_cov:
                    if lo - cursor > 1e-4:
                        uncovered.append((cursor, lo))
                    cursor = max(cursor, hi)
                if seg_len - cursor > 1e-4:
                    uncovered.append((cursor, seg_len))

            for u0, u1 in uncovered:
                q0 = p0 if u0 == 0.0 else (p0[0] + ux * u0, p0[1] + uy * u0)
                q1 = p1 if u1 == seg_len else (p0[0] + ux * u1, p0[1] + uy * u1)
                sub_len = u1 - u0
                if sub_len < 1e-5:
                    continue
                new_segs.append(
                    {
                        "p0": q0,
                        "p1": q1,
                        "L": sub_len,
                        "ux": ux,
                        "uy": uy,
                        "tier": rec["tier"],
                        "left_claims": [(0.0, sub_len, rec["rank"], rec["name"])],
                        "right_claims": [],
                    }
                )

        for seg in new_segs:
            accepted.append(seg)
            accepted_geoms.append(LineString([seg["p0"], seg["p1"]]))

    by_attr: dict[tuple[str, str, str, bool], list[tuple[tuple[float, float], tuple[float, float]]]] = defaultdict(list)
    bp_snap = 5e-4
    for seg in accepted:
        seg_len = seg["L"]
        pts_t = {0.0, seg_len}
        for lo, hi, _, _ in seg["left_claims"] + seg["right_claims"]:
            if lo > bp_snap and seg_len - lo > bp_snap:
                pts_t.add(lo)
            if hi > bp_snap and seg_len - hi > bp_snap:
                pts_t.add(hi)
        sorted_t = sorted(pts_t)
        clean_t = [sorted_t[0]]
        for tv in sorted_t[1:]:
            if tv - clean_t[-1] > bp_snap:
                clean_t.append(tv)
        clean_t[-1] = seg_len

        p0, ux, uy = seg["p0"], seg["ux"], seg["uy"]
        for t_a, t_b in zip(clean_t, clean_t[1:]):
            if t_b - t_a < 1e-5:
                continue
            mid = 0.5 * (t_a + t_b)
            l_cands = [(rk, nm) for lo, hi, rk, nm in seg["left_claims"] if lo - bp_snap <= mid <= hi + bp_snap]
            r_cands = [(rk, nm) for lo, hi, rk, nm in seg["right_claims"] if lo - bp_snap <= mid <= hi + bp_snap]
            left_name = min(l_cands)[1] if l_cands else ""
            right_name = min(r_cands)[1] if r_cands else ""
            if left_name and left_name == right_name:
                # Internal sector divider inside the same ACC/FIR: avoid mirrored duplicate label.
                right_name = ""

            q0 = p0 if t_a == 0.0 else (p0[0] + ux * t_a, p0[1] + uy * t_a)
            q1 = seg["p1"] if t_b == seg_len else (p0[0] + ux * t_b, p0[1] + uy * t_b)

            # Canonicalize shared-border direction so contiguous spans merge into one unbroken chain.
            if left_name and right_name and left_name > right_name:
                q0, q1 = q1, q0
                left_name, right_name = right_name, left_name

            shared = bool(left_name and right_name)
            by_attr[(seg["tier"], left_name, right_name, shared)].append((q0, q1))

    rows: list[dict] = []
    for (tier, left_name, right_name, shared), segs in sorted(by_attr.items()):
        for chain in _chain_directed_segments(segs):
            line = LineString(chain)
            if line.length < min_chain_length_deg:
                continue
            rows.append(
                {
                    "tier": tier,
                    "left_name": left_name,
                    "right_name": right_name,
                    "shared": shared,
                    "geometry": line,
                }
            )

    if stats is not None:
        stats["raw_edges"] = raw_edge_count
        stats["accepted_segments"] = len(accepted)
        stats["chains"] = len(rows)
        stats["shared_chains"] = sum(1 for r in rows if r["shared"])
        stats["artcc_chains"] = sum(1 for r in rows if r["tier"] == "artcc")
        stats["fir_chains"] = sum(1 for r in rows if r["tier"] == "fir")

    if not rows:
        return gpd.GeoDataFrame(
            {
                "tier": gpd.pd.Series(dtype="object"),
                "left_name": gpd.pd.Series(dtype="object"),
                "right_name": gpd.pd.Series(dtype="object"),
                "shared": gpd.pd.Series(dtype="bool"),
            },
            geometry=gpd.GeoSeries([], crs="EPSG:4326"),
            crs="EPSG:4326",
        )

    return gpd.GeoDataFrame(rows, geometry="geometry", crs="EPSG:4326")


def convert_boundary_airspace(
    raw_path: str = "data/boundary_airspace_raw.geojson",
    output: str = "data/boundary_airspace.fgb",
    lines_output: str | None = None,
) -> None:
    """Convert boundary airspace GeoJSON to polygon and deduplicated line FlatGeobufs."""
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

    resolved_lines_output = lines_output or os.path.join(os.path.dirname(output) or ".", "boundary_lines.fgb")
    os.makedirs(os.path.dirname(resolved_lines_output) or ".", exist_ok=True)
    line_stats: dict[str, int] = {}
    lines_gdf = build_deduped_boundary_lines(gdf, stats=line_stats)
    lines_gdf.to_file(
        resolved_lines_output,
        driver="FlatGeobuf",
        engine="pyogrio",
        layer_options={"SPATIAL_INDEX": "NO"},
    )
    print(
        f"  Wrote {len(lines_gdf)} deduplicated boundary line chains "
        f"({line_stats.get('artcc_chains', 0)} artcc, {line_stats.get('fir_chains', 0)} fir, "
        f"{line_stats.get('shared_chains', 0)} shared from {line_stats.get('raw_edges', 0)} raw edges) "
        f"to {resolved_lines_output}"
    )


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
