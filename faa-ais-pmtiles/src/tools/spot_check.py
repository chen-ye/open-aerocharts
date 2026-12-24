"""
Performs automated quality assurance checks on generated PMTiles.

Decodes specific tiles at given zoom levels to verify the presence and properties
of key features (e.g., major airports, specific waypoints, zoom-gated airport
surface diagram layers, enriched runway end/lighting attributes, and archive size bounds).
"""

import json
import math
import os
import subprocess
import sys

MIB = 1024 * 1024
MAX_AIRPORT_DIAGRAMS_MIB = 41.0
MAX_TOTAL_ARCHIVES_MIB = 105.0


def run_decode(pmtiles_path, z, x, y):
    cmd = ["tippecanoe-decode", pmtiles_path, str(z), str(x), str(y)]
    result = subprocess.run(cmd, capture_output=True, text=True)
    if result.returncode != 0:
        return None
    return result.stdout


def parse_tile_layers(tile_json):
    """Parse tippecanoe-decode output into {layer_name: [feature, ...]}."""
    if not tile_json:
        return {}
    try:
        data = json.loads(tile_json)
    except json.JSONDecodeError:
        return {}
    layers = {}
    for layer_collection in data.get("features", []):
        layer_name = layer_collection.get("properties", {}).get("layer")
        if layer_name:
            layers[layer_name] = layer_collection.get("features", [])
    return layers


def check_feature_in_tile(tile_json, layer_name, matches):
    """
    Check if a feature exists in the tile that matches all provided property criteria.
    matches is a dict { "prop_name": "expected_value" }
    """
    layers = parse_tile_layers(tile_json)
    for feature in layers.get(layer_name, []):
        props = feature.get("properties", {})
        if all(props.get(k) == v for k, v in matches.items()):
            return True
    return False


def _is_finite_number(val):
    return isinstance(val, (int, float)) and not isinstance(val, bool) and math.isfinite(val)


def _is_canonical_angle(val):
    return _is_finite_number(val) and 0.0 <= float(val) < 360.0


def _iter_geom_coords(geom):
    """Yield all (lon, lat) coordinate pairs from a GeoJSON geometry."""
    gtype = geom.get("type")
    coords = geom.get("coordinates") or []
    if gtype == "Point":
        if len(coords) >= 2:
            yield (coords[0], coords[1])
    elif gtype in ("LineString", "MultiPoint"):
        for pt in coords:
            if len(pt) >= 2:
                yield (pt[0], pt[1])
    elif gtype in ("Polygon", "MultiLineString"):
        for ring in coords:
            for pt in ring:
                if len(pt) >= 2:
                    yield (pt[0], pt[1])
    elif gtype == "MultiPolygon":
        for poly in coords:
            for ring in poly:
                for pt in ring:
                    if len(pt) >= 2:
                        yield (pt[0], pt[1])


def _point_in_ring(lon, lat, ring):
    inside = False
    n = len(ring)
    if n < 3:
        return False
    x1, y1 = ring[0][0], ring[0][1]
    for i in range(1, n):
        x2, y2 = ring[i][0], ring[i][1]
        if (y1 > lat) != (y2 > lat):
            x_int = x1 + (lat - y1) * (x2 - x1) / (y2 - y1)
            if lon < x_int:
                inside = not inside
        x1, y1 = x2, y2
    return inside


def _point_in_geojson_polygon(lon, lat, geom):
    gtype = geom.get("type")
    coords = geom.get("coordinates") or []
    polys = [coords] if gtype == "Polygon" else (coords if gtype == "MultiPolygon" else [])
    for poly in polys:
        if not poly:
            continue
        if _point_in_ring(lon, lat, poly[0]) and not any(_point_in_ring(lon, lat, hole) for hole in poly[1:]):
            return True
    return False


def _assert_runway_endpoints_and_bearings(features, context_label):
    """Validate runway endpoint, ILS, bearing, and non-empty airport_id invariants."""
    if not features:
        return f"{context_label}: expected non-empty runways layer"
    for feat in features:
        props = feat.get("properties", {})
        airport_id = props.get("airport_id")
        if not isinstance(airport_id, str) or not airport_id.strip():
            return f"{context_label}: empty airport_id on runway {props}"
        for b_key in ("bearing_1", "bearing_2"):
            if b_key in props and not _is_canonical_angle(props[b_key]):
                return f"{context_label}: non-canonical {b_key}={props.get(b_key)!r}"
        for prefix in ("end1", "end2"):
            if not _is_finite_number(props.get(f"{prefix}_lon")) or not _is_finite_number(props.get(f"{prefix}_lat")):
                return f"{context_label}: missing/non-finite {prefix}_lon/lat on {props.get('runway_id')}"
            label = props.get(f"{prefix}_label")
            if not isinstance(label, str) or not label.strip():
                return f"{context_label}: missing {prefix}_label on {props.get('runway_id')}"
            disp = props.get(f"{prefix}_displaced_thr_ft")
            if not _is_finite_number(disp) or disp < 0:
                return f"{context_label}: invalid {prefix}_displaced_thr_ft={disp!r}"
            if not isinstance(props.get(f"{prefix}_has_ils"), bool):
                return f"{context_label}: {prefix}_has_ils is not bool on {props.get('runway_id')}"
    return None


def _run_surface_and_enrichment_checks(output_dir, decode_cached):
    """Run deep MVT assertions for airport_diagrams.pmtiles, airports_navaids.pmtiles, and archive sizes."""
    results = []

    def record(name, err):
        results.append((name, err))

    diag_path = os.path.join(output_dir, "airport_diagrams.pmtiles")
    apt_path = os.path.join(output_dir, "airports_navaids.pmtiles")

    # 1. Zoom-gate assertions on airport_diagrams.pmtiles
    z10_ksfo = parse_tile_layers(decode_cached(diag_path, 10, 163, 396))
    z10_rwys = z10_ksfo.get("runways", [])
    z10_higher_layers = (
        "surface_pavement",
        "runway_labels",
        "atc_towers",
        "hotspots",
        "gates",
        "hold_shorts",
        "taxiway_centerlines",
    )
    z10_leaked = {k: len(z10_ksfo.get(k, [])) for k in z10_higher_layers if z10_ksfo.get(k)}
    if not z10_rwys:
        record("Diagram Z10 zoom gate: KSFO runways-only (10/163/396)", "No runways found at Z10")
    elif not all(
        _is_finite_number(f.get("properties", {}).get("length")) and _is_finite_number(f.get("properties", {}).get("width"))
        for f in z10_rwys
    ):
        record(
            "Diagram Z10 zoom gate: KSFO runways-only (10/163/396)",
            "Non-numeric runway length/width at Z10",
        )
    elif z10_leaked:
        record(
            "Diagram Z10 zoom gate: KSFO runways-only (10/163/396)",
            f"Higher-zoom layers leaked into Z10: {z10_leaked}",
        )
    else:
        record("Diagram Z10 zoom gate: KSFO runways-only (10/163/396)", None)

    for apt, (x, y) in (("KSFO", (327, 792)), ("KABQ", (417, 810))):
        z11_layers = parse_tile_layers(decode_cached(diag_path, 11, x, y))
        z13_only = ("gates", "hold_shorts", "taxiway_centerlines")
        leaked = {k: len(z11_layers.get(k, [])) for k in z13_only if z11_layers.get(k)}
        z11_pav = z11_layers.get("surface_pavement", [])
        z11_kinds = {f.get("properties", {}).get("kind") for f in z11_pav}
        if not {"apron", "taxiway"}.issubset(z11_kinds):
            record(
                f"Diagram Z11 zoom gate: {apt} surface_pavement aprons & taxiways (11/{x}/{y})",
                f"Expected apron & taxiway kinds in surface_pavement, got count={len(z11_pav)} kinds={z11_kinds}",
            )
        elif leaked:
            record(
                f"Diagram Z11 zoom gate: {apt} surface_pavement aprons & taxiways (11/{x}/{y})",
                f"Z13 layers leaked into Z11: {leaked}",
            )
        else:
            record(f"Diagram Z11 zoom gate: {apt} surface_pavement aprons & taxiways (11/{x}/{y})", None)

    for apt, (x, y) in (("KSFO", (655, 1585)), ("KABQ", (835, 1621))):
        z12_layers = parse_tile_layers(decode_cached(diag_path, 12, x, y))
        missing = [k for k in ("runway_labels", "atc_towers", "hotspots") if not z12_layers.get(k)]
        z13_leaked = {k: len(z12_layers.get(k, [])) for k in ("gates", "hold_shorts", "taxiway_centerlines") if z12_layers.get(k)}
        if missing:
            record(
                f"Diagram Z12 zoom gate: {apt} labels/towers/hotspots (12/{x}/{y})",
                f"Missing Z12 layers: {missing}",
            )
        elif z13_leaked:
            record(
                f"Diagram Z12 zoom gate: {apt} labels/towers/hotspots (12/{x}/{y})",
                f"Z13 layers leaked into Z12: {z13_leaked}",
            )
        else:
            record(f"Diagram Z12 zoom gate: {apt} labels/towers/hotspots (12/{x}/{y})", None)

    # 2. Z14 full surface assertions across KSFO, KABQ, KORD, KPAO, and Y37
    ksfo_z14 = parse_tile_layers(decode_cached(diag_path, 14, 2622, 6341))
    ksfo_28r_z14 = parse_tile_layers(decode_cached(diag_path, 14, 2623, 6342))
    kabq_z14 = parse_tile_layers(decode_cached(diag_path, 14, 3340, 6487))
    kabq_twr_z14 = parse_tile_layers(decode_cached(diag_path, 14, 3340, 6486))
    kord_z14 = parse_tile_layers(decode_cached(diag_path, 14, 4191, 6083))
    kpao_z14 = parse_tile_layers(decode_cached(diag_path, 14, 2634, 6350))
    y37_z14 = parse_tile_layers(decode_cached(diag_path, 14, 3741, 5668))

    for label, tile_layers in (
        ("KSFO 14/2622/6341", ksfo_z14),
        ("KABQ 14/3340/6487", kabq_z14),
        ("KORD 14/4191/6083", kord_z14),
        ("KPAO 14/2634/6350", kpao_z14),
        ("Y37 14/3741/5668", y37_z14),
    ):
        err = _assert_runway_endpoints_and_bearings(tile_layers.get("runways", []), label)
        if not err:
            for layer_name, feats in tile_layers.items():
                for feat in feats:
                    aid = feat.get("properties", {}).get("airport_id")
                    if aid == "":
                        err = f"{label}: empty airport_id == '' in layer {layer_name}"
                        break
                if err:
                    break
        record(f"Runways endpoints, canonical bearings & non-empty airport_id ({label})", err)

    # KSFO 10L/28R specific runway properties
    ksfo_10l_28r = next(
        (
            f["properties"]
            for f in ksfo_z14.get("runways", [])
            if f.get("properties", {}).get("airport_id") == "KSFO" and f.get("properties", {}).get("runway_id") == "10L/28R"
        ),
        None,
    )
    if not ksfo_10l_28r:
        record("KSFO 10L/28R runway end2 ILS & displaced threshold (14/2622/6341)", "Runway 10L/28R not found")
    elif (
        ksfo_10l_28r.get("end2_label") != "28R"
        or ksfo_10l_28r.get("end2_has_ils") is not True
        or ksfo_10l_28r.get("end2_ils_type") != "ILS/DME"
        or ksfo_10l_28r.get("end2_displaced_thr_ft") != 300
    ):
        record(
            "KSFO 10L/28R runway end2 ILS & displaced threshold (14/2622/6341)",
            f"Unexpected KSFO 10L/28R properties: {ksfo_10l_28r}",
        )
    else:
        record("KSFO 10L/28R runway end2 ILS & displaced threshold (14/2622/6341)", None)

    # KABQ 08/26 specific runway properties
    kabq_08_26 = next(
        (
            f["properties"]
            for f in kabq_z14.get("runways", [])
            if f.get("properties", {}).get("airport_id") == "KABQ" and f.get("properties", {}).get("runway_id") == "08/26"
        ),
        None,
    )
    if not kabq_08_26:
        record("KABQ 08/26 runway end1 1000ft displaced threshold (14/3340/6487)", "Runway 08/26 not found")
    elif kabq_08_26.get("end1_label") != "08" or kabq_08_26.get("end1_displaced_thr_ft") != 1000:
        record(
            "KABQ 08/26 runway end1 1000ft displaced threshold (14/3340/6487)",
            f"Unexpected KABQ 08/26 properties: {kabq_08_26}",
        )
    else:
        record("KABQ 08/26 runway end1 1000ft displaced threshold (14/3340/6487)", None)

    # KSFO 28R runway_labels enrichment
    ksfo_28r_lbl = next(
        (
            f["properties"]
            for f in ksfo_28r_z14.get("runway_labels", [])
            if f.get("properties", {}).get("airport_id") == "KSFO" and f.get("properties", {}).get("label") == "28R"
        ),
        None,
    )
    if not ksfo_28r_lbl:
        record("KSFO 28R runway_labels ALSF2/rabbit/lighting/VGSI/bearing (14/2623/6342)", "KSFO 28R label not found")
    elif (
        ksfo_28r_lbl.get("als_type") != "ALSF2"
        or ksfo_28r_lbl.get("has_rabbit") is not True
        or ksfo_28r_lbl.get("centerline_lights") is not True
        or ksfo_28r_lbl.get("tdz_lights") is not True
        or not _is_finite_number(ksfo_28r_lbl.get("vgsi_angle"))
        or not _is_canonical_angle(ksfo_28r_lbl.get("bearing"))
        or abs(float(ksfo_28r_lbl["bearing"]) - 297.81) >= 0.5
    ):
        record(
            "KSFO 28R runway_labels ALSF2/rabbit/lighting/VGSI/bearing (14/2623/6342)",
            f"Unexpected KSFO 28R label properties: {ksfo_28r_lbl}",
        )
    else:
        record("KSFO 28R runway_labels ALSF2/rabbit/lighting/VGSI/bearing (14/2623/6342)", None)

    # surface_pavement single-source AM > DTPP > OSM checks across KSFO, KABQ, KOAK, KSQL, KTRK, KPAO, and KHAF
    for apt, tile_layers, coord_str in (
        ("KSFO", ksfo_z14, "14/2622/6341"),
        ("KABQ", kabq_z14, "14/3340/6487"),
    ):
        pav = [f["properties"] for f in tile_layers.get("surface_pavement", []) if f.get("properties", {}).get("airport_id") == apt]
        aprons = [p for p in pav if p.get("kind") == "apron"]
        non_am = [p for p in pav if p.get("source") != "AM"]
        bad_oper = [p for p in aprons if p.get("apron_oper") not in {"2", "5", "7"}]
        if not aprons:
            record(f"{apt} surface_pavement FAA AM single-source & apron_oper ({coord_str})", "No aprons found")
        elif non_am or bad_oper:
            record(
                f"{apt} surface_pavement FAA AM single-source & apron_oper ({coord_str})",
                f"non_am={non_am}, bad_oper={bad_oper}",
            )
        else:
            record(f"{apt} surface_pavement FAA AM single-source & apron_oper ({coord_str})", None)

    kabq_twys = [
        f["properties"]
        for f in kabq_z14.get("surface_pavement", [])
        if f.get("properties", {}).get("airport_id") == "KABQ" and f.get("properties", {}).get("kind") == "taxiway"
    ]
    kabq_hots = [f["properties"] for f in kabq_z14.get("hotspots", []) if f.get("properties", {}).get("airport_id") == "KABQ"]
    if not kabq_twys or not kabq_hots or any(p.get("source") != "AM" for p in kabq_twys + kabq_hots):
        record(
            "KABQ surface_pavement taxiways & hotspots 100% AM (0 DTPP/OSM duplicates, 14/3340/6487)",
            f"twy_sources={ {p.get('source') for p in kabq_twys} }, hotspot_sources={ {p.get('source') for p in kabq_hots} }",
        )
    else:
        record("KABQ surface_pavement taxiways & hotspots 100% AM (0 DTPP/OSM duplicates, 14/3340/6487)", None)

    # KOAK: 3 DTPP hotspots (HS 1..3) with descriptions at Z12 + DTPP pavement covering Terminal 1 & South Cargo at Z14
    koak_z12 = parse_tile_layers(decode_cached(diag_path, 12, 657, 1583))
    koak_hots = [f["properties"] for f in koak_z12.get("hotspots", []) if f.get("properties", {}).get("airport_id") == "KOAK"]
    koak_hot_ids = {p.get("hot_id") for p in koak_hots}
    if (
        len(koak_hots) != 3
        or koak_hot_ids != {"HS 1", "HS 2", "HS 3"}
        or any(p.get("source") != "DTPP" or not str(p.get("description") or "").strip() for p in koak_hots)
    ):
        record("KOAK 3 DTPP hotspots HS 1-3 with descriptions (12/657/1583)", f"Got: {koak_hots}")
    else:
        record("KOAK 3 DTPP hotspots HS 1-3 with descriptions (12/657/1583)", None)

    koak_south_z14 = parse_tile_layers(decode_cached(diag_path, 14, 2629, 6336))
    koak_dtpp_south = [
        f
        for f in koak_south_z14.get("surface_pavement", [])
        if f.get("properties", {}).get("airport_id") == "KOAK"
        and f.get("properties", {}).get("source") == "DTPP"
        and f.get("properties", {}).get("kind") == "mixed"
    ]
    koak_covers_t1 = any(_point_in_geojson_polygon(-122.214, 37.712, f.get("geometry", {})) for f in koak_dtpp_south)
    koak_covers_sc = any(_point_in_geojson_polygon(-122.223, 37.712, f.get("geometry", {})) for f in koak_dtpp_south)
    if not koak_dtpp_south or not koak_covers_t1 or not koak_covers_sc:
        record(
            "KOAK DTPP surface_pavement covering Terminal 1 & South Cargo ramp (14/2629/6336)",
            f"dtpp_count={len(koak_dtpp_south)}, covers_t1={koak_covers_t1}, covers_sc={koak_covers_sc}",
        )
    else:
        record("KOAK DTPP surface_pavement covering Terminal 1 & South Cargo ramp (14/2629/6336)", None)

    # KSQL: DTPP surface_pavement covering West Ramp (lon < -122.251)
    ksql_z14 = parse_tile_layers(decode_cached(diag_path, 14, 2628, 6347))
    ksql_dtpp_pav = [
        f
        for f in ksql_z14.get("surface_pavement", [])
        if f.get("properties", {}).get("airport_id") == "KSQL"
        and f.get("properties", {}).get("source") == "DTPP"
        and f.get("properties", {}).get("kind") == "mixed"
    ]
    ksql_has_west = any(lon < -122.251 for f in ksql_dtpp_pav for lon, _lat in _iter_geom_coords(f.get("geometry", {}))) and any(
        _point_in_geojson_polygon(-122.2515, 37.513, f.get("geometry", {})) for f in ksql_dtpp_pav
    )
    if not ksql_dtpp_pav or not ksql_has_west:
        record(
            "KSQL DTPP surface_pavement covering West Ramp lon < -122.251 (14/2628/6347)",
            f"dtpp_count={len(ksql_dtpp_pav)}, has_west={ksql_has_west}",
        )
    else:
        record("KSQL DTPP surface_pavement covering West Ramp lon < -122.251 (14/2628/6347)", None)

    # KTRK: DTPP HS 1 hotspot + strict single-source DTPP surface_pavement (kind="mixed", zero OSM splice)
    ktrk_z14 = parse_tile_layers(decode_cached(diag_path, 14, 2724, 6242))
    ktrk_hots = [f["properties"] for f in ktrk_z14.get("hotspots", []) if f.get("properties", {}).get("airport_id") == "KTRK"]
    ktrk_hs1_ok = any(
        p.get("hot_id") == "HS 1" and p.get("source") == "DTPP" and str(p.get("description") or "").strip() for p in ktrk_hots
    )
    ktrk_pav = [f["properties"] for f in ktrk_z14.get("surface_pavement", []) if f.get("properties", {}).get("airport_id") == "KTRK"]
    ktrk_sources = {p.get("source") for p in ktrk_pav}
    ktrk_kinds = {p.get("kind") for p in ktrk_pav}
    if not ktrk_hs1_ok or ktrk_sources != {"DTPP"} or ktrk_kinds != {"mixed"}:
        record(
            "KTRK DTPP HS 1 & single-source DTPP mixed surface_pavement (14/2724/6242)",
            f"hots={ktrk_hots}, sources={ktrk_sources}, kinds={ktrk_kinds}",
        )
    else:
        record("KTRK DTPP HS 1 & single-source DTPP mixed surface_pavement (14/2724/6242)", None)

    # KPAO: strict single-source DTPP mixed surface_pavement with hold_shorts present
    kpao_pav = [f["properties"] for f in kpao_z14.get("surface_pavement", []) if f.get("properties", {}).get("airport_id") == "KPAO"]
    kpao_holds = [f for f in kpao_z14.get("hold_shorts", []) if f.get("properties", {}).get("airport_id") == "KPAO"]
    kpao_sources = {p.get("source") for p in kpao_pav}
    kpao_kinds = {p.get("kind") for p in kpao_pav}
    if kpao_sources != {"DTPP"} or kpao_kinds != {"mixed"} or not kpao_holds:
        record(
            "KPAO single-source DTPP mixed surface_pavement & hold_shorts present (14/2634/6350)",
            f"sources={kpao_sources}, kinds={kpao_kinds}, holds={len(kpao_holds)}",
        )
    else:
        record("KPAO single-source DTPP mixed surface_pavement & hold_shorts present (14/2634/6350)", None)

    # KHAF: non-APD GA airport preserves tier-3 OSM single-source apron & taxiway fallback
    khaf_z14 = parse_tile_layers(decode_cached(diag_path, 14, 2616, 6347))
    khaf_pav = [f["properties"] for f in khaf_z14.get("surface_pavement", []) if f.get("properties", {}).get("airport_id") == "KHAF"]
    khaf_sources = {p.get("source") for p in khaf_pav}
    khaf_kinds = {p.get("kind") for p in khaf_pav}
    if khaf_sources != {"OSM"} or not {"apron", "taxiway"}.issubset(khaf_kinds):
        record(
            "KHAF non-APD tier-3 OSM single-source surface_pavement fallback (14/2616/6347)",
            f"sources={khaf_sources}, kinds={khaf_kinds}",
        )
    else:
        record("KHAF non-APD tier-3 OSM single-source surface_pavement fallback (14/2616/6347)", None)

    # gates canonical [0.0, 360.0) heading & hold_shorts LineString + facing_deg
    gates_err = None
    oriented_gate_count = 0
    for apt, tile_layers in (("KSFO", ksfo_z14), ("KABQ", kabq_z14), ("KORD", kord_z14)):
        gates = tile_layers.get("gates", [])
        if not gates:
            gates_err = f"{apt}: expected non-empty gates at Z14"
            break
        for g in gates:
            props = g.get("properties", {})
            if "heading" in props:
                oriented_gate_count += 1
                if not _is_canonical_angle(props["heading"]):
                    gates_err = f"{apt}: non-canonical gate heading={props['heading']!r}"
                    break
        if gates_err:
            break
    if not gates_err and oriented_gate_count == 0:
        gates_err = "Expected oriented stands with heading in [0.0, 360.0)"
    record("Gates stand fusion & canonical [0, 360) headings (KSFO/KABQ/KORD Z14)", gates_err)

    hs_err = None
    for apt, tile_layers in (
        ("KSFO", ksfo_z14),
        ("KABQ", kabq_z14),
        ("KORD", kord_z14),
        ("KPAO", kpao_z14),
        ("Y37", y37_z14),
    ):
        bars = tile_layers.get("hold_shorts", [])
        if not bars:
            hs_err = f"{apt}: expected non-empty hold_shorts at Z14"
            break
        oriented_bars = 0
        for bar in bars:
            if bar.get("geometry", {}).get("type") != "LineString":
                hs_err = f"{apt}: hold_shorts geometry is {bar.get('geometry', {}).get('type')!r}, expected LineString"
                break
            props = bar.get("properties", {})
            if "facing_deg" in props:
                oriented_bars += 1
                if not _is_canonical_angle(props["facing_deg"]):
                    hs_err = f"{apt}: non-canonical facing_deg={props['facing_deg']!r}"
                    break
        if not hs_err and oriented_bars == 0:
            hs_err = f"{apt}: expected hold_shorts with facing_deg in [0.0, 360.0)"
        if hs_err:
            break
    record("Hold-short LineStrings & canonical [0, 360) facing_deg (KSFO/KABQ/KORD/KPAO/Y37 Z14)", hs_err)

    # atc_towers & hotspots assertions (KABQ 207' / 5533', KORD multi-tower, Y37 non-ICAO 0 towers)
    kabq_twrs = [f["properties"] for f in kabq_twr_z14.get("atc_towers", []) if f.get("properties", {}).get("airport_id") == "KABQ"]
    if len(kabq_twrs) != 1 or kabq_twrs[0].get("agl_ft") != 207 or kabq_twrs[0].get("amsl_ft") != 5533:
        record("KABQ fused ATC tower agl_ft=207 & amsl_ft=5533 (14/3340/6486)", f"Got: {kabq_twrs}")
    else:
        record("KABQ fused ATC tower agl_ft=207 & amsl_ft=5533 (14/3340/6486)", None)

    kord_twrs = [f["properties"] for f in kord_z14.get("atc_towers", []) if f.get("properties", {}).get("airport_id") == "KORD"]
    if len(kord_twrs) < 2:
        record("KORD multi-tower preservation (14/4191/6083)", f"Expected >=2 towers in tile, got {len(kord_twrs)}")
    else:
        record("KORD multi-tower preservation (14/4191/6083)", None)

    y37_rwys = [f["properties"] for f in y37_z14.get("runways", []) if f.get("properties", {}).get("airport_id") == "Y37"]
    y37_twrs = y37_z14.get("atc_towers", [])
    if len(y37_rwys) < 2 or y37_twrs:
        record(
            "Y37 non-ICAO airport_id='Y37' & 0 ATC towers (14/3741/5668)",
            f"runways={len(y37_rwys)}, towers={y37_twrs}",
        )
    else:
        record("Y37 non-ICAO airport_id='Y37' & 0 ATC towers (14/3741/5668)", None)

    hot_err = None
    for apt, tile_layers in (("KSFO", ksfo_z14), ("KABQ", kabq_z14), ("KORD", kord_z14)):
        hots = [f["properties"] for f in tile_layers.get("hotspots", []) if f.get("properties", {}).get("airport_id") == apt]
        if not hots or any(not str(p.get("hot_id", "")).startswith("HS ") for p in hots):
            hot_err = f"{apt}: missing or malformed hotspots {hots}"
            break
    record("FAA AM_Hotspot polygons & hot_id labels (KSFO/KABQ/KORD Z14)", hot_err)

    # 3. airports_navaids.pmtiles enriched airports & localizers antenna points
    for z, x, y in ((8, 40, 99), (10, 163, 396)):
        apt_tile = parse_tile_layers(decode_cached(apt_path, z, x, y))
        ksfo_apt = next(
            (f["properties"] for f in apt_tile.get("airports", []) if f.get("properties", {}).get("id") == "KSFO"),
            None,
        )
        if not ksfo_apt:
            record(f"Enriched KSFO airport properties in airports_navaids ({z}/{x}/{y})", "KSFO not found")
        elif (
            not _is_finite_number(ksfo_apt.get("elevation"))
            or ksfo_apt.get("has_tower") is not True
            or ksfo_apt.get("icao_id") != "KSFO"
            or ksfo_apt.get("faa_id") != "SFO"
            or ksfo_apt.get("beacon_color") != "WG"
            or not _is_finite_number(ksfo_apt.get("mag_var_deg"))
        ):
            record(
                f"Enriched KSFO airport properties in airports_navaids ({z}/{x}/{y})",
                f"Unexpected KSFO properties: {ksfo_apt}",
            )
        else:
            record(f"Enriched KSFO airport properties in airports_navaids ({z}/{x}/{y})", None)

        if z == 10:
            antennas = [
                f
                for f in apt_tile.get("localizers", [])
                if f.get("properties", {}).get("airport") == "KSFO" and f.get("properties", {}).get("part") == "antenna"
            ]
            if not antennas or any(
                f.get("geometry", {}).get("type") != "Point"
                or not _is_finite_number(f.get("properties", {}).get("loc_lon"))
                or not _is_finite_number(f.get("properties", {}).get("loc_lat"))
                or not _is_canonical_angle(f.get("properties", {}).get("true_bearing"))
                for f in antennas
            ):
                record(
                    "KSFO localizers part='antenna' Point preservation (10/163/396)",
                    f"Invalid/missing localizer antennas: {antennas}",
                )
            else:
                record("KSFO localizers part='antenna' Point preservation (10/163/396)", None)

    # 4. Deduplicated boundary_lines layer in boundary.pmtiles
    bnd_path = os.path.join(output_dir, "boundary.pmtiles")
    for label, (z, x, y), expected_left, expected_right in (
        ("SEATTLE/SALT LAKE CITY deduplicated boundary_lines border (7/21/46)", (7, 21, 46), "SALT LAKE CITY", "SEATTLE"),
        ("OAKLAND/LOS ANGELES deduplicated boundary_lines border (7/21/50)", (7, 21, 50), "LOS ANGELES", "OAKLAND"),
    ):
        bnd_layers = parse_tile_layers(decode_cached(bnd_path, z, x, y))
        bnd_lines = bnd_layers.get("boundary_lines", [])
        matching = [
            f["properties"]
            for f in bnd_lines
            if f.get("properties", {}).get("tier") == "artcc"
            and {f.get("properties", {}).get("left_name"), f.get("properties", {}).get("right_name")} == {expected_left, expected_right}
        ]
        if len(matching) != 1:
            record(label, f"Expected exactly 1 deduplicated shared border feature, got {len(matching)}: {matching}")
        elif (
            matching[0].get("left_name") != expected_left
            or matching[0].get("right_name") != expected_right
            or matching[0].get("shared") is not True
        ):
            record(label, f"Unexpected boundary_lines properties: {matching[0]}")
        else:
            record(label, None)

    # 5. Archive size guard
    size_label = f"Archive size budget guard (<= {MAX_AIRPORT_DIAGRAMS_MIB:.0f} MiB diagrams, < {MAX_TOTAL_ARCHIVES_MIB:.0f} MiB total)"
    if not os.path.exists(diag_path):
        record(size_label, f"Missing {diag_path}")
    else:
        diag_mib = os.path.getsize(diag_path) / MIB
        total_bytes = sum(
            os.path.getsize(os.path.join(output_dir, fn))
            for fn in os.listdir(output_dir)
            if fn.endswith(".pmtiles") or fn == "airspaces_3d.bin"
        )
        total_mib = total_bytes / MIB
        if diag_mib > MAX_AIRPORT_DIAGRAMS_MIB:
            record(
                size_label,
                f"airport_diagrams.pmtiles is {diag_mib:.2f} MiB > {MAX_AIRPORT_DIAGRAMS_MIB:.2f} MiB",
            )
        elif total_mib >= MAX_TOTAL_ARCHIVES_MIB:
            record(
                size_label,
                f"total archives {total_mib:.2f} MiB >= {MAX_TOTAL_ARCHIVES_MIB:.2f} MiB",
            )
        else:
            record(size_label, None)

    return results


def main():
    # Paths are relative to faa-ais-pmtiles root
    output_dir = "output"
    tile_cache = {}

    def decode_cached(path, z, x, y):
        key = (path, z, x, y)
        if key not in tile_cache:
            tile_cache[key] = run_decode(path, z, x, y)
        return tile_cache[key]

    checks = [
        {
            "name": "Rank 1 Check: KSFO at Z8",
            "file": "airports_navaids.pmtiles",
            "z": 8,
            "x": 40,
            "y": 99,
            "layer": "airports",
            "matches": {"id": "KSFO", "rank": 1},
        },
        {
            "name": "Rank 1 Check: KATL at Z8",
            "file": "airports_navaids.pmtiles",
            "z": 8,
            "x": 67,
            "y": 102,
            "layer": "airports",
            "matches": {"id": "KATL", "rank": 1},
        },
        {
            "name": "Rank 2 Check: KMER at Z8",
            "file": "airports_navaids.pmtiles",
            "z": 8,
            "x": 42,
            "y": 99,
            "layer": "airports",
            "matches": {"id": "KMER", "rank": 2},
        },
        {
            "name": "KSJC in airports_navaids at Z8",
            "file": "airports_navaids.pmtiles",
            "z": 8,
            "x": 41,
            "y": 99,
            "layer": "airports",
            "matches": {"id": "KSJC"},
        },
        {
            "name": "V230 airway in enroute at Z8",
            "file": "enroute.pmtiles",
            "z": 8,
            "x": 41,
            "y": 99,
            "layer": "airways",
            "matches": {"airway": "V230"},
        },
        {
            "name": "Obstacles in waypoints_obstacles at Z10",
            "file": "waypoints_obstacles.pmtiles",
            "z": 10,
            "x": 165,
            "y": 397,
            "layer": "obstacles",
            "matches": {"type": "T-L TWR"},
        },
        {
            "name": "Waypoint VINCO in waypoints_obstacles at Z10",
            "file": "waypoints_obstacles.pmtiles",
            "z": 10,
            "x": 165,
            "y": 397,
            "layer": "waypoints",
            "matches": {"id": "VINCO"},
        },
        {
            "name": "Heliport KJRA in airports_navaids at Z8",
            "file": "airports_navaids.pmtiles",
            "z": 8,
            "x": 75,
            "y": 96,
            "layer": "airports",
            "matches": {"id": "KJRA", "facility_type": "heliport"},
        },
        {
            "name": "Gliderport CA69 in airports_navaids at Z10",
            "file": "airports_navaids.pmtiles",
            "z": 10,
            "x": 170,
            "y": 402,
            "layer": "airports",
            "matches": {"id": "CA69", "facility_type": "gliderport"},
        },
        {
            "name": "Ultralight 0CL8 in airports_navaids at Z10",
            "file": "airports_navaids.pmtiles",
            "z": 10,
            "x": 177,
            "y": 403,
            "layer": "airports",
            "matches": {"id": "0CL8", "facility_type": "ultralight"},
        },
        {
            "name": "Grid MORA N36W119 in enroute at Z6",
            "file": "enroute.pmtiles",
            "z": 6,
            "x": 10,
            "y": 25,
            "layer": "grid_mora_labels",
            "matches": {
                "cell_id": "N36W119",
                "mora_ft": 16800,
                "thousands": "16",
                "hundreds": "8",
                "is_high": True,
            },
        },
        {
            "name": "VFR Waypoint VPAAQ in vfr at Z8",
            "file": "vfr.pmtiles",
            "z": 8,
            "x": 40,
            "y": 99,
            "layer": "vfr_waypoints",
            "matches": {"id": "VPAAQ", "type": "vfr"},
        },
        {
            "name": "NASR-backfilled MTR VR1257 in vfr at Z8",
            "file": "vfr.pmtiles",
            "z": 8,
            "x": 41,
            "y": 100,
            "layer": "mtrs",
            "matches": {"route_id": "VR1257", "mtr_type": "VR", "source": "nasr"},
        },
        {
            "name": "ADDS MTR IR207 in vfr at Z8",
            "file": "vfr.pmtiles",
            "z": 8,
            "x": 41,
            "y": 99,
            "layer": "mtrs",
            "matches": {"route_id": "IR207", "mtr_type": "IR"},
        },
        {
            "name": "Mountain Pass Altamont Pass in vfr at Z7",
            "file": "vfr.pmtiles",
            "z": 7,
            "x": 20,
            "y": 49,
            "layer": "mountain_passes",
            "matches": {"name": "Altamont Pass"},
        },
        {
            "name": "Wind Farm Golden Hills in vfr at Z8",
            "file": "vfr.pmtiles",
            "z": 8,
            "x": 41,
            "y": 99,
            "layer": "wind_farms",
            "matches": {"name": "Golden Hills", "source": "uswtdb"},
        },
        {
            "name": "Powerline 500 kV in vfr at Z8",
            "file": "vfr.pmtiles",
            "z": 8,
            "x": 41,
            "y": 99,
            "layer": "powerlines",
            "matches": {"voltage_kv": 500},
        },
        {
            "name": "VFR Waypoint VPAAQ excluded from IFR waypoints at Z10",
            "file": "waypoints_obstacles.pmtiles",
            "z": 10,
            "x": 163,
            "y": 396,
            "layer": "waypoints",
            "matches": {"id": "VPAAQ"},
            "expect_absent": True,
        },
        {
            "name": "IFR NRS Waypoint KL12G preserved in waypoints at Z10",
            "file": "waypoints_obstacles.pmtiles",
            "z": 10,
            "x": 170,
            "y": 415,
            "layer": "waypoints",
            "matches": {"id": "KL12G", "type": "named"},
        },
        {
            "name": "PALM SPRINGS TRSA in airspaces at Z8",
            "file": "airspaces.pmtiles",
            "z": 8,
            "x": 45,
            "y": 102,
            "layer": "airspaces",
            "matches": {
                "name": "PALM SPRINGS TRSA",
                "type": "TRSA",
                "airspace_class": "TRSA",
                "is_sua": False,
                "lower_limit": "SFC",
                "upper_limit": "10000",
            },
        },
        {
            "name": "TRSA excluded from boundary_airspace at Z8",
            "file": "boundary.pmtiles",
            "z": 8,
            "x": 45,
            "y": 102,
            "layer": "boundary_airspace",
            "matches": {"type": "TRSA"},
            "expect_absent": True,
        },
    ]

    failed = False
    for check in checks:
        path = os.path.join(output_dir, check["file"])
        if not os.path.exists(path):
            print(f"FAILED: {check['name']} - File not found: {path}")
            failed = True
            continue

        tile_json = decode_cached(path, check["z"], check["x"], check["y"])
        found = check_feature_in_tile(tile_json, check["layer"], check["matches"])
        expect_absent = bool(check.get("expect_absent", False))
        if (not expect_absent and found) or (expect_absent and not found):
            print(f"PASSED: {check['name']}")
        else:
            status_word = "unexpectedly found" if expect_absent else "not found"
            print(
                f"FAILED: {check['name']} - Feature matching {check['matches']} "
                f"{status_word} in tile {check['z']}/{check['x']}/{check['y']}"
            )
            failed = True

    for name, err in _run_surface_and_enrichment_checks(output_dir, decode_cached):
        if err is None:
            print(f"PASSED: {name}")
        else:
            print(f"FAILED: {name} - {err}")
            failed = True

    if failed:
        sys.exit(1)
    else:
        print("\nAll spot checks passed!")


if __name__ == "__main__":
    main()
