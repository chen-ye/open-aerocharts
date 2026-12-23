"""Generate a Markdown alignment & extraction report (and optional 6-panel PNG) for FAA d-TPP APDs."""

from __future__ import annotations

import argparse
import datetime
import json
import math
import statistics
from collections import defaultdict
from pathlib import Path
from typing import Any

from PIL import Image, ImageDraw
from shapely.geometry import MultiPolygon, Polygon

from src.dtpp import (
    DTPP_CACHE_DIR,
    DTPP_GEOREF_PATH,
    DTPP_MANIFEST_NAME,
    DTPP_PDFS_DIRNAME,
    RGB_BLACK,
    RGB_PAVEMENT_GRAY,
)
from src.dtpp.georef import (
    AirportRef,
    apply_affine_pt,
    load_runway_refs,
)
from src.dtpp.pdf_stream import extract_page_vectors

DEFAULT_REPORT_PATH = Path("reports/dtpp_report.md")
DEFAULT_EXAMPLES_PATH = Path("reports/dtpp_alignment_examples.png")
DEFAULT_HOTSPOTS_RAW_PATH = Path("data/dtpp_hotspots_raw.geojson")
DEFAULT_PAVEMENT_RAW_PATH = Path("data/dtpp_pavement_raw.geojson")
DEFAULT_RUNWAYS_PATH = Path("data/diagrams/runways.geojsonl")


def _cycle_to_iso_date(cycle: str | None) -> str:
    """Convert a 4-digit d-TPP YYCC cycle code (e.g. '2612') into a deterministic ISO date string."""
    if not cycle or len(cycle) != 4 or not cycle.isdigit():
        return "unknown"
    yy = int(cycle[:2])
    cc = int(cycle[2:])
    if cc < 1 or cc > 14:
        return "unknown"
    year = 2000 + yy
    # Anchor: 2024-01-25 is cycle 2401; every cycle is 28 days.
    anchor = datetime.date(2024, 1, 25)
    # Find the first 28-day cycle date falling in `year`.
    jan1 = datetime.date(year, 1, 1)
    delta_days = (jan1 - anchor).days
    cycles_from_anchor = math.ceil(delta_days / 28.0)
    first_in_year = anchor + datetime.timedelta(days=cycles_from_anchor * 28)
    target = first_in_year + datetime.timedelta(days=(cc - 1) * 28)
    return target.isoformat()


def _percentile(sorted_vals: list[float], pct: float) -> float:
    if not sorted_vals:
        return 0.0
    if len(sorted_vals) == 1:
        return sorted_vals[0]
    k = (len(sorted_vals) - 1) * (pct / 100.0)
    f = math.floor(k)
    c = math.ceil(k)
    if f == c:
        return sorted_vals[int(k)]
    return sorted_vals[f] * (c - k) + sorted_vals[c] * (k - f)


def _fmt_opt(val: float | int | None, fmt: str = ".4f") -> str:
    if val is None:
        return "—"
    return format(val, fmt)


def _load_json(path: Path) -> dict[str, Any]:
    if not path.exists():
        return {}
    return json.loads(path.read_text(encoding="utf-8"))


def _count_geojson_features(path: Path) -> tuple[int, int]:
    """Return (feature_count, distinct_airport_count) for a GeoJSON FeatureCollection."""
    if not path.exists():
        return 0, 0
    data = json.loads(path.read_text(encoding="utf-8"))
    feats = data.get("features") or []
    apts = {str(f.get("properties", {}).get("airport_id") or "") for f in feats if f.get("properties", {}).get("airport_id")}
    return len(feats), len(apts)


def _rgb_dist(c1: tuple[float, float, float], c2: tuple[float, float, float]) -> float:
    return math.sqrt(sum((a - b) ** 2 for a, b in zip(c1, c2, strict=True)))


def _point_in_any_box(x: float, y: float, boxes: list[tuple[float, ...]]) -> bool:
    return any(b[0] <= x <= b[2] and b[1] <= y <= b[3] for b in boxes if len(b) == 4)


def _iter_polys(geom: Any) -> list[Polygon]:
    if isinstance(geom, Polygon):
        return [geom]
    if isinstance(geom, MultiPolygon):
        return list(geom.geoms)
    return []


def _select_example_airports(georef: dict[str, dict[str, Any]]) -> list[tuple[str, str]]:
    """Pick 6 representative (airport_id, role_label) cases for the 2×3 diagnostic PNG."""
    chosen: list[tuple[str, str]] = []
    seen: set[str] = set()

    def _add(aid: str, label: str) -> None:
        if aid in georef and aid not in seen and len(chosen) < 6:
            chosen.append((aid, label))
            seen.add(aid)

    # 1. Verified pass — prefer KWJF (recovered flipped plate) or any verified plate.
    if "KWJF" in georef and georef["KWJF"].get("verified"):
        _add("KWJF", "verified (flipped)")
    for aid, rec in sorted(georef.items()):
        if len(chosen) >= 2:
            break
        if rec.get("verified") and aid not in seen:
            _add(aid, "verified pass")

    # 2. High-IoU / width-normalized cases — prefer KILM and KACT.
    for preferred in ("KILM", "KACT"):
        if preferred in georef and georef[preferred].get("verified"):
            _add(preferred, "high-IoU verified")
    for aid, rec in sorted(georef.items(), key=lambda kv: -(kv[1].get("runway_iou") or 0.0)):
        if len(chosen) >= 4:
            break
        if rec.get("verified") and aid not in seen:
            _add(aid, "high-IoU verified")

    # 3. Top rejections.
    for aid, rec in sorted(
        georef.items(),
        key=lambda kv: (kv[1].get("verified", False), -(kv[1].get("runway_iou") or 0.0)),
    ):
        if len(chosen) >= 6:
            break
        if not rec.get("verified") and aid not in seen:
            _add(aid, f"reject: {rec.get('reject_reason') or 'unknown'}")

    return chosen


def _render_panel(
    airport_id: str,
    role_label: str,
    rec: dict[str, Any],
    pdf_path: Path,
    ref: AirportRef | None,
    panel_w: int = 440,
    panel_h: int = 340,
) -> Image.Image:
    """Render a single diagnostic panel: gray pavement, orange PDF black fills, cyan truth runways."""
    img = Image.new("RGB", (panel_w, panel_h), (245, 246, 248))
    draw = ImageDraw.Draw(img)

    header_h = 34
    draw.rectangle([0, 0, panel_w, header_h], fill=(32, 36, 42))
    iou_s = _fmt_opt(rec.get("runway_iou"), ".3f")
    err_s = _fmt_opt(rec.get("median_edge_err_m"), ".2f")
    title = f"{airport_id} [{role_label}]  IoU={iou_s}  err={err_s}m"
    draw.text((8, 10), title[:62], fill=(240, 242, 245))

    m_pdf_to_aeqd = rec.get("affine_pdf_to_aeqd")
    if not pdf_path.exists() or not m_pdf_to_aeqd or len(m_pdf_to_aeqd) != 6:
        draw.text((16, panel_h // 2), "PDF or affine unavailable", fill=(140, 40, 40))
        return img

    m = tuple(float(v) for v in m_pdf_to_aeqd)
    pv = extract_page_vectors(pdf_path)
    inset_boxes = [tuple(b) for b in (rec.get("inset_boxes_pt") or [])]

    pavement_aeqd: list[list[tuple[float, float]]] = []
    black_aeqd: list[list[tuple[float, float]]] = []
    xs: list[float] = []
    ys: list[float] = []

    for fp in pv.fills:
        is_gray = _rgb_dist(fp.color, RGB_PAVEMENT_GRAY) < 0.04
        is_black = _rgb_dist(fp.color, RGB_BLACK) < 0.08
        if not (is_gray or is_black):
            continue
        for poly in _iter_polys(fp.geom):
            cx, cy = poly.centroid.x, poly.centroid.y
            if inset_boxes and _point_in_any_box(cx, cy, inset_boxes):
                continue
            pts = [apply_affine_pt(m, x, y) for x, y in poly.exterior.coords]
            if len(pts) < 3:
                continue
            if is_gray:
                pavement_aeqd.append(pts)
            else:
                black_aeqd.append(pts)
                for px, py in pts:
                    xs.append(px)
                    ys.append(py)

    truth_aeqd: list[list[tuple[float, float]]] = []
    if ref is not None:
        for rwy in ref.runways:
            for poly in _iter_polys(rwy.poly_aeqd):
                pts = [(float(x), float(y)) for x, y in poly.exterior.coords]
                if len(pts) >= 3:
                    truth_aeqd.append(pts)
                    for px, py in pts:
                        xs.append(px)
                        ys.append(py)

    if not xs or not ys:
        draw.text((16, panel_h // 2), "No runway geometry to plot", fill=(140, 40, 40))
        return img

    min_x, max_x = min(xs), max(xs)
    min_y, max_y = min(ys), max(ys)
    span_x = max(max_x - min_x, 100.0)
    span_y = max(max_y - min_y, 100.0)
    pad = 16
    draw_w = panel_w - 2 * pad
    draw_h = panel_h - header_h - 2 * pad - 18
    scale = min(draw_w / span_x, draw_h / span_y) * 0.92
    cx_m = 0.5 * (min_x + max_x)
    cy_m = 0.5 * (min_y + max_y)
    cx_px = panel_w * 0.5
    cy_px = header_h + pad + draw_h * 0.5

    def to_px(xm: float, ym: float) -> tuple[float, float]:
        return (cx_px + (xm - cx_m) * scale, cy_px - (ym - cy_m) * scale)

    for pts in pavement_aeqd:
        draw.polygon([to_px(x, y) for x, y in pts], fill=(207, 207, 207))
    for pts in black_aeqd:
        draw.polygon([to_px(x, y) for x, y in pts], fill=(230, 126, 34))
    for pts in truth_aeqd:
        draw.polygon([to_px(x, y) for x, y in pts], outline=(0, 175, 210), width=2)

    # Scale bar (choose clean metric length ~15-30% of panel width).
    bar_m = 500
    if 1000 * scale < draw_w * 0.35:
        bar_m = 1000
    elif 500 * scale > draw_w * 0.45:
        bar_m = 250
    bar_px = max(20, int(round(bar_m * scale)))
    bx0, by0 = 12, panel_h - 14
    draw.line([(bx0, by0), (bx0 + bar_px, by0)], fill=(40, 44, 52), width=2)
    draw.line([(bx0, by0 - 3), (bx0, by0 + 3)], fill=(40, 44, 52), width=2)
    draw.line([(bx0 + bar_px, by0 - 3), (bx0 + bar_px, by0 + 3)], fill=(40, 44, 52), width=2)
    draw.text((bx0 + bar_px + 6, by0 - 6), f"{bar_m} m", fill=(40, 44, 52))

    return img


def render_alignment_examples(
    georef: dict[str, dict[str, Any]],
    pdfs_dir: Path,
    runways_path: Path,
    output_path: Path,
) -> Path:
    """Render a compact 2×3 diagnostic PNG of representative d-TPP alignments."""
    examples = _select_example_airports(georef)
    refs = load_runway_refs(runways_path) if runways_path.exists() else {}

    panel_w, panel_h = 440, 340
    cols, rows = 3, 2
    grid = Image.new("RGB", (cols * panel_w, rows * panel_h), (245, 246, 248))

    for idx, (aid, role_label) in enumerate(examples):
        r, c = divmod(idx, cols)
        rec = georef[aid]
        pdf_name = rec.get("pdf_name") or ""
        panel = _render_panel(aid, role_label, rec, pdfs_dir / pdf_name, refs.get(aid), panel_w=panel_w, panel_h=panel_h)
        grid.paste(panel, (c * panel_w, r * panel_h))

    output_path.parent.mkdir(parents=True, exist_ok=True)
    grid.save(output_path, format="PNG", optimize=True)
    return output_path


def generate_report_markdown(
    manifest: dict[str, Any],
    georef: dict[str, dict[str, Any]],
    pavement_counts: tuple[int, int],
    hotspot_counts: tuple[int, int],
    include_examples_image: bool = False,
    examples_rel_path: str = "dtpp_alignment_examples.png",
) -> str:
    """Format the d-TPP alignment & extraction report as Markdown."""
    cycle = str(manifest.get("cycle") or (next(iter(georef.values()), {}).get("cycle") if georef else "unknown"))
    afd_token = str(manifest.get("afd_token") or "unknown")
    gen_date = _cycle_to_iso_date(cycle)

    total_listed = manifest.get("total_apd_records")
    selected = manifest.get("selected_count") if manifest.get("selected_count") is not None else len(georef)
    verified_recs = [(aid, r) for aid, r in georef.items() if r.get("verified")]
    rejected_recs = [(aid, r) for aid, r in georef.items() if not r.get("verified")]
    n_verified = len(verified_recs)
    n_rejected = len(rejected_recs)
    n_total_georef = len(georef)
    pct_verified = (100.0 * n_verified / n_total_georef) if n_total_georef else 0.0
    pct_rejected = (100.0 * n_rejected / n_total_georef) if n_total_georef else 0.0

    ious = sorted(float(r["runway_iou"]) for _, r in verified_recs if r.get("runway_iou") is not None)
    errs = sorted(float(r["median_edge_err_m"]) for _, r in verified_recs if r.get("median_edge_err_m") is not None)
    med_iou = statistics.median(ious) if ious else 0.0
    med_err = statistics.median(errs) if errs else 0.0

    pav_feats, pav_apts = pavement_counts
    hs_feats, hs_apts = hotspot_counts

    lines: list[str] = [
        "# d-TPP Airport Diagram Alignment Report",
        "",
        f"- **Cycle:** `{cycle}`",
        f"- **AFD Token:** `{afd_token}`",
        f"- **Generated (Cycle Date):** `{gen_date}`",
        f"- **Verified Quality:** median IoU `{med_iou:.4f}`, median edge error `{med_err:.2f} m`",
        "",
        "_Auto-generated by `uv run dtpp-report` during the PMTiles build._",
        "",
        "## Selection & Alignment Funnel",
        "",
        "| Stage | Count | Share / Notes |",
        "| :--- | ---: | :--- |",
    ]
    if total_listed is not None:
        lines.append(f"| Total APD PDFs listed (`d-TPP_Metafile.xml`) | {total_listed} | — |")
    lines.extend(
        [
            f"| Selected APDs | {selected} | Civil non-`AM` + hotspot military |",
            f"| Verified alignment | {n_verified} | {pct_verified:.1f}% of selected |",
            f"| Rejected (OSM fallback) | {n_rejected} | {pct_rejected:.1f}% of selected |",
            f"| Pavement emitted (`dtpp_pavement_raw.geojson`) | {pav_feats} | {pav_apts} distinct airports |",
            f"| Hot spots emitted (`dtpp_hotspots_raw.geojson`) | {hs_feats} | {hs_apts} distinct airports |",
            "",
        ]
    )

    if include_examples_image:
        lines.extend(
            [
                "## Alignment Examples",
                "",
                f"![d-TPP alignment examples]({examples_rel_path})",
                "",
                "_Cyan outline: NASR/CIFP truth runways · Orange fill: PDF black fills · Gray fill: `RGB(0.812)` pavement._",
                "",
            ]
        )

    # Rejection breakdown by reason.
    by_reason: dict[str, list[tuple[str, dict[str, Any]]]] = defaultdict(list)
    for aid, r in rejected_recs:
        reason = str(r.get("reject_reason") or "unknown")
        by_reason[reason].append((aid, r))

    lines.extend(
        [
            "## Rejection Breakdown",
            "",
        ]
    )
    if not by_reason:
        lines.append("_No rejected airports._")
    else:
        lines.extend(
            [
                "| Reject Reason | Count | Example Airports (`airport_id`, IoU, edge err m, `osm_taxiway_frac2`) |",
                "| :--- | ---: | :--- |",
            ]
        )
        for reason, items in sorted(by_reason.items(), key=lambda kv: (-len(kv[1]), kv[0])):
            items_sorted = sorted(items, key=lambda kv: (-(kv[1].get("runway_iou") or -1.0), kv[0]))
            examples_str = "; ".join(
                f"`{aid}` (IoU={_fmt_opt(r.get('runway_iou'), '.3f')}, "
                f"err={_fmt_opt(r.get('median_edge_err_m'), '.2f')}m, "
                f"frac2={_fmt_opt(r.get('osm_taxiway_frac2'), '.3f')})"
                for aid, r in items_sorted[:4]
            )
            lines.append(f"| `{reason}` | {len(items)} | {examples_str} |")
    lines.append("")

    # OSM taxiway centerline containment summary.
    frac2_vals = sorted(float(r["osm_taxiway_frac2"]) for _, r in verified_recs if r.get("osm_taxiway_frac2") is not None)
    out2_warnings = [
        (aid, r)
        for aid, r in verified_recs
        if (r.get("osm_taxiway_frac2") is not None and float(r["osm_taxiway_frac2"]) < 0.75)
        or (r.get("osm_taxiway_out2_m") is not None and float(r["osm_taxiway_out2_m"]) >= 1500.0)
    ]
    out2_warnings.sort(key=lambda kv: (float(kv[1].get("osm_taxiway_frac2") or 1.0), -(float(kv[1].get("osm_taxiway_out2_m") or 0.0))))

    lines.extend(
        [
            "## OSM Taxiway Centerline Containment (`noOSM` Check)",
            "",
        ]
    )
    if not frac2_vals:
        lines.append("_No verified airports with `osm_taxiway_frac2` metrics._")
    else:
        lines.extend(
            [
                f"- **Verified airports measured:** `{len(frac2_vals)}`",
                f"- **`osm_taxiway_frac2` median:** `{_percentile(frac2_vals, 50):.4f}`",
                f"- **`osm_taxiway_frac2` p10:** `{_percentile(frac2_vals, 10):.4f}`",
                f"- **`osm_taxiway_frac2` min:** `{frac2_vals[0]:.4f}`",
                f"- **Warnings (`frac2 < 0.75` or `out2_m >= 1500`):** `{len(out2_warnings)}`",
                "",
            ]
        )
        if out2_warnings:
            lines.extend(
                [
                    "| Airport | `osm_taxiway_frac2` | `osm_taxiway_out2_m` | IoU | Edge Err (m) |",
                    "| :--- | ---: | ---: | ---: | ---: |",
                ]
            )
            for aid, r in out2_warnings[:25]:
                lines.append(
                    f"| `{aid}` | {_fmt_opt(r.get('osm_taxiway_frac2'), '.4f')} | "
                    f"{_fmt_opt(r.get('osm_taxiway_out2_m'), '.1f')} | "
                    f"{_fmt_opt(r.get('runway_iou'), '.4f')} | "
                    f"{_fmt_opt(r.get('median_edge_err_m'), '.2f')} |"
                )
            lines.append("")

    return "\n".join(lines).rstrip() + "\n"


def build_dtpp_report(
    cache_dir: Path | str = DTPP_CACHE_DIR,
    georef_path: Path | str = DTPP_GEOREF_PATH,
    hotspots_raw_path: Path | str = DEFAULT_HOTSPOTS_RAW_PATH,
    pavement_raw_path: Path | str = DEFAULT_PAVEMENT_RAW_PATH,
    runways_path: Path | str = DEFAULT_RUNWAYS_PATH,
    report_path: Path | str = DEFAULT_REPORT_PATH,
    examples_path: Path | str = DEFAULT_EXAMPLES_PATH,
    render_examples: bool = False,
) -> Path:
    """Read d-TPP artifacts, write reports/dtpp_report.md, and optionally render the 6-panel PNG."""
    cache_p = Path(cache_dir)
    manifest = _load_json(cache_p / DTPP_MANIFEST_NAME)
    georef = _load_json(Path(georef_path))
    pavement_counts = _count_geojson_features(Path(pavement_raw_path))
    hotspot_counts = _count_geojson_features(Path(hotspots_raw_path))

    ex_p = Path(examples_path)
    if render_examples and georef:
        render_alignment_examples(georef, cache_p / DTPP_PDFS_DIRNAME, Path(runways_path), ex_p)

    include_img = ex_p.exists()
    rep_p = Path(report_path)
    try:
        rel_img = ex_p.relative_to(rep_p.parent).as_posix()
    except ValueError:
        rel_img = ex_p.as_posix()

    md = generate_report_markdown(
        manifest=manifest,
        georef=georef,
        pavement_counts=pavement_counts,
        hotspot_counts=hotspot_counts,
        include_examples_image=include_img,
        examples_rel_path=rel_img,
    )
    rep_p.parent.mkdir(parents=True, exist_ok=True)
    rep_p.write_text(md, encoding="utf-8")
    print(f"Wrote d-TPP report to {rep_p} ({len(georef)} APDs)")
    if render_examples and ex_p.exists():
        print(f"Wrote alignment examples PNG to {ex_p} ({ex_p.stat().st_size / 1024:.1f} KB)")
    return rep_p


def main() -> None:
    parser = argparse.ArgumentParser(description="Generate d-TPP alignment report Markdown and optional diagnostic PNG.")
    parser.add_argument("--cache-dir", default=DTPP_CACHE_DIR)
    parser.add_argument("--georef", default=DTPP_GEOREF_PATH)
    parser.add_argument("--hotspots-raw", default=str(DEFAULT_HOTSPOTS_RAW_PATH))
    parser.add_argument("--pavement-raw", default=str(DEFAULT_PAVEMENT_RAW_PATH))
    parser.add_argument("--runways", default=str(DEFAULT_RUNWAYS_PATH))
    parser.add_argument("--output", default=str(DEFAULT_REPORT_PATH))
    parser.add_argument("--examples-output", default=str(DEFAULT_EXAMPLES_PATH))
    parser.add_argument("--render-examples", action="store_true", help="Render 6-panel PNG of representative alignments.")
    args = parser.parse_args()
    build_dtpp_report(
        cache_dir=args.cache_dir,
        georef_path=args.georef,
        hotspots_raw_path=args.hotspots_raw,
        pavement_raw_path=args.pavement_raw,
        runways_path=args.runways,
        report_path=args.output,
        examples_path=args.examples_output,
        render_examples=args.render_examples,
    )


if __name__ == "__main__":
    main()
