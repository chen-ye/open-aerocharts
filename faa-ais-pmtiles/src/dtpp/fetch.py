"""Fetch FAA d-TPP Airport Diagram (APD) PDFs and Chart Supplement `all_hotspot.pdf`.

Implements deterministic 28-day `YYNN` cycle discovery (anchor 2024-01-25 = 2401), 56-day
Chart Supplement fallback across `[0, -28d, +28d, -56d]`, selective civil + missing-hotspot
filtering against FAA ADDS `AM_*` coverage, pooled concurrent downloads with exponential backoff,
atomic `.tmp` writes, and `data/dtpp/.cycle` caching.
"""

from __future__ import annotations

import argparse
import concurrent.futures
import datetime
import io
import json
import os
import re
import threading
import time
import xml.etree.ElementTree as ET
from pathlib import Path
from typing import Any

import requests
from pypdf import PdfReader
from requests.adapters import HTTPAdapter

from src.dtpp import (
    DTPP_CACHE_DIR,
    DTPP_HOTSPOT_PDF_NAME,
    DTPP_MANIFEST_NAME,
    DTPP_METAFILE_NAME,
    DTPP_PDFS_DIRNAME,
)
from src.runways.merge import load_airport_and_nasr_context, resolve_canonical_airport_id

DTPP_BASE_URL = "https://aeronav.faa.gov/d-tpp"
AFD_BASE_URL = "https://aeronav.faa.gov/afd"
DTPP_ANCHOR_DATE = datetime.date(2024, 1, 25)  # Cycle 2401
MIN_HOTSPOT_PDF_BYTES = 50_000
MIN_APD_PDF_BYTES = 1_000
_MONTH_ABBR = ("jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec")
_HOTSPOT_IDENT_RE = re.compile(r"\(([A-Z0-9]{3,4})\)")
_HOTSPOT_LINE_WITH_HS_RE = re.compile(r"\(([A-Z0-9]{3,4})\)\s*(?:HS\s*\d+\b|$)")
_PDF_NAME_RE = re.compile(r"[A-Za-z0-9._-]+\.pdf", re.IGNORECASE)
_USER_AGENT = "open-aerocharts/1.0 (+https://github.com/chen-ye/open-aerocharts)"


def date_to_dtpp_cycle(cycle_date: datetime.date) -> str:
    """Convert an AIRAC/d-TPP effective date into FAA 4-digit `YYNN` cycle code."""
    seq = (cycle_date.timetuple().tm_yday - 1) // 28 + 1
    return f"{cycle_date.year % 100:02d}{seq:02d}"


def date_to_afd_token(d: datetime.date) -> str:
    """Format a Chart Supplement folder token `ddmmmyyyy` without locale dependence."""
    return f"{d.day:02d}{_MONTH_ABBR[d.month - 1]}{d.year:04d}"


def get_dtpp_cycle_candidates(today: datetime.date | None = None) -> list[tuple[str, datetime.date]]:
    """Return `(yynn, effective_date)` candidates for the active and immediately preceding 28-day cycle."""
    ref = today or datetime.date.today()
    cycles_passed = (ref - DTPP_ANCHOR_DATE).days // 28
    out: list[tuple[str, datetime.date]] = []
    for offset in (0, -1):
        cd = DTPP_ANCHOR_DATE + datetime.timedelta(days=(cycles_passed + offset) * 28)
        out.append((date_to_dtpp_cycle(cd), cd))
    return out


def get_afd_candidate_dates(cycle_date: datetime.date) -> list[tuple[str, datetime.date]]:
    """Return Chart Supplement probe order `[0, -28d, +28d, -56d]` relative to a 28-day d-TPP date."""
    return [
        (date_to_afd_token(cycle_date + datetime.timedelta(days=delta)), cycle_date + datetime.timedelta(days=delta))
        for delta in (0, -28, 28, -56)
    ]


def make_pooled_session(pool_size: int = 16) -> requests.Session:
    session = requests.Session()
    session.headers.update({"User-Agent": _USER_AGENT})
    adapter = HTTPAdapter(pool_connections=pool_size, pool_maxsize=pool_size, max_retries=0)
    session.mount("https://", adapter)
    session.mount("http://", adapter)
    return session


def _atomic_write_bytes(dest: Path, payload: bytes) -> None:
    dest.parent.mkdir(parents=True, exist_ok=True)
    tmp = dest.with_name(f"{dest.name}.{os.getpid()}.{threading.get_ident()}.tmp")
    with open(tmp, "wb") as f:
        f.write(payload)
    os.replace(tmp, dest)


def _atomic_write_text(dest: Path, text: str) -> None:
    _atomic_write_bytes(dest, text.encode("utf-8"))


def _get_bytes_with_retries(
    session: requests.Session,
    url: str,
    timeout: int = 30,
    retries: int = 4,
    stream_probe: bool = False,
    allow_404: bool = False,
) -> tuple[int, bytes]:
    last_err: Exception | None = None
    for attempt in range(retries):
        try:
            with session.get(url, stream=stream_probe, timeout=timeout) as resp:
                status = resp.status_code
                if status == 404 and allow_404:
                    return 404, b""
                if status == 200:
                    return 200, resp.content
                if status in (429, 500, 502, 503, 504):
                    raise RuntimeError(f"Transient HTTP {status} for {url}")
                raise RuntimeError(f"Unexpected HTTP {status} for {url}")
        except (requests.RequestException, RuntimeError) as exc:
            last_err = exc
            if attempt < retries - 1:
                time.sleep(0.75 * (2**attempt))
    assert last_err is not None
    raise last_err


def _parse_xml_bytes(xml_bytes: bytes) -> ET.Element:
    """Parse XML bytes after rejecting DTD entity declarations."""
    if b"<!entity" in xml_bytes.lower():
        raise ValueError("Refusing to parse XML containing DTD entity declarations")
    return ET.fromstring(xml_bytes)


def discover_dtpp_cycle(
    session: requests.Session,
    today: datetime.date | None = None,
) -> tuple[str, datetime.date, bytes]:
    """Find the latest live d-TPP `YYNN` cycle via `GET stream=True` and validate `<digital_tpp cycle>`."""
    errors: list[str] = []
    for yynn, cd in get_dtpp_cycle_candidates(today):
        url = f"{DTPP_BASE_URL}/{yynn}/xml_data/d-TPP_Metafile.xml"
        try:
            status, body = _get_bytes_with_retries(session, url, timeout=30, retries=3, stream_probe=True, allow_404=True)
            if status != 200 or not body:
                errors.append(f"{yynn}: HTTP {status}")
                continue
            root = _parse_xml_bytes(body)
            xml_cycle = str(root.attrib.get("cycle") or "").strip()
            if xml_cycle != yynn:
                errors.append(f"{yynn}: XML cycle mismatch ({xml_cycle!r})")
                continue
            return yynn, cd, body
        except (ET.ParseError, ValueError, requests.RequestException, RuntimeError) as exc:
            errors.append(f"{yynn}: {exc}")
    raise RuntimeError(f"Could not discover live d-TPP cycle ({'; '.join(errors)})")


def discover_afd_hotspot_pdf(
    session: requests.Session,
    cycle_date: datetime.date,
) -> tuple[str, bytes]:
    """Probe 56-day Chart Supplement `all_hotspot.pdf` across `[0, -28d, +28d, -56d]`."""
    errors: list[str] = []
    for token, _cand_date in get_afd_candidate_dates(cycle_date):
        url = f"{AFD_BASE_URL}/{token}/all_hotspot.pdf"
        try:
            status, body = _get_bytes_with_retries(session, url, timeout=30, retries=3, stream_probe=True, allow_404=True)
            if status == 200 and len(body) >= MIN_HOTSPOT_PDF_BYTES and body.startswith(b"%PDF"):
                return token, body
            errors.append(f"{token}: HTTP {status}, len={len(body)}")
        except (requests.RequestException, RuntimeError) as exc:
            errors.append(f"{token}: {exc}")
    raise RuntimeError(f"Could not discover Chart Supplement all_hotspot.pdf ({'; '.join(errors)})")


def parse_apd_metafile(
    xml_bytes: bytes,
    alias_to_canonical: dict[str, str] | None = None,
) -> tuple[str, list[dict[str, Any]]]:
    """Parse `<digital_tpp>` XML for `chart_code == 'APD'`, filtering `DELETE_THIS.PDF` placeholders."""
    root = _parse_xml_bytes(xml_bytes)
    cycle = str(root.attrib.get("cycle") or "").strip()
    by_airport: dict[str, list[dict[str, Any]]] = {}

    for state_el in root.findall("state_code"):
        state_id = str(state_el.attrib.get("ID") or "").strip()
        for city_el in state_el.findall("city_name"):
            city_id = str(city_el.attrib.get("ID") or "").strip()
            for apt_el in city_el.findall("airport_name"):
                apt_name = str(apt_el.attrib.get("ID") or "").strip()
                military = str(apt_el.attrib.get("military") or "N").strip().upper()
                apt_ident = str(apt_el.attrib.get("apt_ident") or "").strip().upper()
                icao_ident = str(apt_el.attrib.get("icao_ident") or "").strip().upper()
                alnum = str(apt_el.attrib.get("alnum") or "").strip()
                airport_id = resolve_canonical_airport_id(icao_ident, apt_ident, None, alias_to_canonical)
                if not airport_id:
                    continue

                for rec_el in apt_el.findall("record"):
                    chart_code = (rec_el.findtext("chart_code") or "").strip().upper()
                    if chart_code != "APD":
                        continue
                    pdf_name = (rec_el.findtext("pdf_name") or "").strip()
                    if not pdf_name or pdf_name.upper() == "DELETE_THIS.PDF":
                        continue
                    if ".." in pdf_name or _PDF_NAME_RE.fullmatch(pdf_name) is None:
                        continue
                    useraction = (rec_el.findtext("useraction") or "").strip().upper()
                    if useraction == "D":
                        continue
                    chart_name = (rec_el.findtext("chart_name") or "").strip()
                    entry = {
                        "airport_id": airport_id,
                        "icao_ident": icao_ident,
                        "apt_ident": apt_ident,
                        "apt_name": apt_name,
                        "city": city_id,
                        "state": state_id,
                        "alnum": alnum,
                        "military": military,
                        "chart_name": chart_name,
                        "pdf_name": pdf_name,
                        "useraction": useraction,
                    }
                    by_airport.setdefault(airport_id, []).append(entry)

    # Prefer the primary "AIRPORT DIAGRAM" sheet when an airport has auxiliary lakebed APDs (e.g. KEDW).
    records: list[dict[str, Any]] = []
    for airport_id in sorted(by_airport):
        cands = by_airport[airport_id]
        cands.sort(key=lambda r: (0 if r["chart_name"].upper() == "AIRPORT DIAGRAM" else 1, len(r["pdf_name"]), r["pdf_name"]))
        records.append(cands[0])
    return cycle, records


def _load_am_airports(path: str | Path, alias_to_canonical: dict[str, str] | None) -> set[str]:
    p = Path(path)
    if not p.exists():
        return set()
    with open(p, encoding="utf-8") as f:
        data = json.load(f)
    out: set[str] = set()
    for ft in data.get("features", []):
        props = ft.get("properties") or {}
        cid = resolve_canonical_airport_id(
            props.get("ICAO_ID") or props.get("icao_id"),
            props.get("FAA_ID") or props.get("faa_id"),
            None,
            alias_to_canonical,
        )
        if cid:
            out.add(cid)
    return out


def extract_hotspot_airport_ids(
    pdf_bytes: bytes,
    alias_to_canonical: dict[str, str] | None = None,
    valid_airport_ids: set[str] | None = None,
) -> set[str]:
    """Extract canonical airport IDs listed in Chart Supplement `all_hotspot.pdf`."""
    reader = PdfReader(io.BytesIO(pdf_bytes))
    found: set[str] = set()
    for page in reader.pages:
        spans: list[tuple[float, float, str]] = []

        def visitor(text: str, cm: list[float], tm: list[float], _font_dict: Any, _font_size: float) -> None:
            cleaned = text.strip()
            if not cleaned:
                return
            x = tm[4] * cm[0] + tm[5] * cm[2] + cm[4]
            y = tm[4] * cm[1] + tm[5] * cm[3] + cm[5]
            spans.append((x, y, cleaned))

        try:
            page.extract_text(visitor_text=visitor)
        except Exception:
            continue

        for x, _y, text in spans:
            if x >= 210.0:
                continue
            m = _HOTSPOT_LINE_WITH_HS_RE.search(text)
            if m is None:
                # Fallback for airport header wraps where only `(IDENT)` appears in the left column.
                for raw in _HOTSPOT_IDENT_RE.findall(text):
                    if raw in {"CITY", "HOT", "RWY", "TWY", "ILS", "RNAV", "VFR", "IFR"}:
                        continue
                    cid = resolve_canonical_airport_id(None, raw, None, alias_to_canonical)
                    if valid_airport_ids is None or cid in valid_airport_ids:
                        found.add(cid)
                continue
            raw = m.group(1)
            cid = resolve_canonical_airport_id(None, raw, None, alias_to_canonical)
            if valid_airport_ids is None or cid in valid_airport_ids:
                found.add(cid)
    return found


def select_apd_records(
    records: list[dict[str, Any]],
    am_pavement_airports: set[str],
    am_hotspot_airports: set[str],
    hotspot_airports: set[str],
    include_all_civil: bool = False,
    include_all: bool = False,
    airport_filter: set[str] | None = None,
) -> list[dict[str, Any]]:
    """Compute the selective download union `(non-AM civil) ∪ (hotspot absent from AM_Hotspot)`."""
    selected: list[dict[str, Any]] = []
    for rec in records:
        cid = rec["airport_id"]
        if airport_filter is not None:
            idents = {cid, rec["icao_ident"], rec["apt_ident"]}
            if not (idents & airport_filter):
                continue
        is_civil = rec["military"] != "M"
        needs_pavement = is_civil and (include_all_civil or cid not in am_pavement_airports)
        needs_hotspot = cid in hotspot_airports and cid not in am_hotspot_airports
        reasons: list[str] = []
        if include_all:
            reasons.append("all")
        if needs_pavement:
            reasons.append("civil_all" if (include_all_civil and cid in am_pavement_airports) else "non_am_civil")
        if needs_hotspot:
            reasons.append("missing_hotspot")
        if airport_filter is not None and not reasons:
            reasons.append("explicit_filter")
        if reasons:
            selected.append({**rec, "selection_reasons": reasons})
    return selected


def _download_one_pdf(
    session: requests.Session,
    yynn: str,
    pdf_name: str,
    dest: Path,
    force: bool = False,
) -> tuple[str, int, bool]:
    if not force and dest.exists() and dest.stat().st_size >= MIN_APD_PDF_BYTES:
        with open(dest, "rb") as f:
            if f.read(4) == b"%PDF":
                return pdf_name, dest.stat().st_size, False
    url = f"{DTPP_BASE_URL}/{yynn}/{pdf_name}"
    status, payload = _get_bytes_with_retries(session, url, timeout=45, retries=4, stream_probe=False)
    if status != 200 or len(payload) < MIN_APD_PDF_BYTES or not payload.startswith(b"%PDF"):
        raise RuntimeError(f"Invalid PDF payload for {pdf_name}: HTTP {status}, len={len(payload)}")
    _atomic_write_bytes(dest, payload)
    return pdf_name, len(payload), True


def fetch_dtpp(
    cache_dir: str | Path = DTPP_CACHE_DIR,
    include_all_civil: bool = False,
    include_all: bool = False,
    airports: set[str] | None = None,
    force: bool = False,
    max_workers: int = 12,
    today: datetime.date | None = None,
    am_aprons_path: str | Path = "data/am_aprons_raw.geojson",
    am_taxiways_path: str | Path = "data/am_taxiways_raw.geojson",
    am_hotspots_path: str | Path = "data/am_hotspots_raw.geojson",
) -> dict[str, Any]:
    """Discover, cache, and selectively download FAA d-TPP APD PDFs and `all_hotspot.pdf`."""
    t0 = time.perf_counter()
    cache = Path(cache_dir)
    pdfs_dir = cache / DTPP_PDFS_DIRNAME
    cycle_path = cache / ".cycle"
    metafile_path = cache / DTPP_METAFILE_NAME
    hotspot_path = cache / DTPP_HOTSPOT_PDF_NAME
    manifest_path = cache / DTPP_MANIFEST_NAME

    alias_to_canonical, _airport_info, _nasr_runways = load_airport_and_nasr_context()
    # Augment alias map from raw AM files if an airport isn't in NASR/CIFP context.
    for raw_path in (am_aprons_path, am_taxiways_path, am_hotspots_path):
        p = Path(raw_path)
        if not p.exists():
            continue
        with open(p, encoding="utf-8") as f:
            data = json.load(f)
        for ft in data.get("features", []):
            props = ft.get("properties") or {}
            icao = str(props.get("ICAO_ID") or "").strip().upper()
            faa = str(props.get("FAA_ID") or "").strip().upper()
            if icao and faa:
                alias_to_canonical.setdefault(faa, alias_to_canonical.get(icao, icao))

    session = make_pooled_session(pool_size=max(16, max_workers + 4))
    cached_cycle_token = cycle_path.read_text(encoding="utf-8").strip() if cycle_path.exists() else ""
    expected_candidates = [yynn for yynn, _ in get_dtpp_cycle_candidates(today)]
    cache_fresh = (
        not force
        and cached_cycle_token == expected_candidates[0]
        and metafile_path.exists()
        and hotspot_path.exists()
        and manifest_path.exists()
    )

    if cache_fresh:
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        yynn = manifest["cycle"]
        afd_token = manifest["afd_token"]
        xml_bytes = metafile_path.read_bytes()
        hotspot_bytes = hotspot_path.read_bytes()
    else:
        yynn, cycle_date, xml_bytes = discover_dtpp_cycle(session, today=today)
        afd_token, hotspot_bytes = discover_afd_hotspot_pdf(session, cycle_date)
        _atomic_write_bytes(metafile_path, xml_bytes)
        _atomic_write_bytes(hotspot_path, hotspot_bytes)
        # If cycle rolled forward, purge stale PDFs from prior cycle before re-downloading.
        if cached_cycle_token and cached_cycle_token != yynn and pdfs_dir.exists():
            for old_pdf in pdfs_dir.glob("*.PDF"):
                old_pdf.unlink(missing_ok=True)
            for old_pdf in pdfs_dir.glob("*.pdf"):
                old_pdf.unlink(missing_ok=True)

    xml_cycle, all_records = parse_apd_metafile(xml_bytes, alias_to_canonical=alias_to_canonical)
    if xml_cycle:
        yynn = xml_cycle

    valid_apt_ids = {r["airport_id"] for r in all_records}
    for r in all_records:
        if r["apt_ident"]:
            alias_to_canonical.setdefault(r["apt_ident"], r["airport_id"])
        if r["icao_ident"]:
            alias_to_canonical.setdefault(r["icao_ident"], r["airport_id"])

    am_pavement_airports = _load_am_airports(am_aprons_path, alias_to_canonical) | _load_am_airports(am_taxiways_path, alias_to_canonical)
    am_hotspot_airports = _load_am_airports(am_hotspots_path, alias_to_canonical)
    hotspot_airports = extract_hotspot_airport_ids(hotspot_bytes, alias_to_canonical=alias_to_canonical, valid_airport_ids=valid_apt_ids)

    norm_filter: set[str] | None = None
    if airports:
        norm_filter = set()
        for tok in airports:
            t = tok.strip().upper()
            if t:
                norm_filter.add(t)
                norm_filter.add(alias_to_canonical.get(t, t))

    selected = select_apd_records(
        all_records,
        am_pavement_airports=am_pavement_airports,
        am_hotspot_airports=am_hotspot_airports,
        hotspot_airports=hotspot_airports,
        include_all_civil=include_all_civil,
        include_all=include_all,
        airport_filter=norm_filter,
    )

    pdfs_dir.mkdir(parents=True, exist_ok=True)
    downloaded_count = 0
    reused_count = 0
    total_bytes = 0
    failed: list[str] = []

    with concurrent.futures.ThreadPoolExecutor(max_workers=max_workers) as pool:
        future_map = {
            pool.submit(_download_one_pdf, session, yynn, rec["pdf_name"], pdfs_dir / rec["pdf_name"], force=force): rec["pdf_name"]
            for rec in selected
        }
        for fut in concurrent.futures.as_completed(future_map):
            pdf_name = future_map[fut]
            try:
                _name, nbytes, did_download = fut.result()
                total_bytes += nbytes
                if did_download:
                    downloaded_count += 1
                else:
                    reused_count += 1
            except Exception as exc:
                failed.append(f"{pdf_name}: {exc}")

    if failed:
        raise RuntimeError(f"Failed downloading {len(failed)} d-TPP APD PDFs (first 5): {failed[:5]}")

    summary = {
        "cycle": yynn,
        "afd_token": afd_token,
        "total_apd_records": len(all_records),
        "civil_apd_count": sum(1 for r in all_records if r["military"] != "M"),
        "military_apd_count": sum(1 for r in all_records if r["military"] == "M"),
        "am_pavement_airports": len(am_pavement_airports),
        "am_hotspot_airports": len(am_hotspot_airports),
        "hotspot_pdf_airports": len(hotspot_airports),
        "selected_count": len(selected),
        "downloaded_count": downloaded_count,
        "reused_count": reused_count,
        "total_pdf_mb": round(total_bytes / (1024 * 1024), 2),
        "wall_sec": round(time.perf_counter() - t0, 2),
        "records": selected,
    }
    _atomic_write_text(manifest_path, json.dumps(summary, indent=2))
    _atomic_write_text(cycle_path, yynn)
    print(
        f"d-TPP {yynn} (AFD {afd_token}): {len(selected)} selected APDs "
        f"({downloaded_count} fetched, {reused_count} cached, {summary['total_pdf_mb']:.2f} MB) in {summary['wall_sec']:.2f}s"
    )
    return summary


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description="Fetch FAA d-TPP civil APD PDFs and Chart Supplement all_hotspot.pdf")
    parser.add_argument("--cache-dir", default=DTPP_CACHE_DIR, help="Output cache directory (default: data/dtpp)")
    parser.add_argument("--include-all-civil", action="store_true", help="Include civil APDs already covered by FAA AM_*")
    parser.add_argument("--include-all", action="store_true", help="Include all APD records (including military)")
    parser.add_argument("--airports", default="", help="Comma-separated ICAO/FAA airport IDs to fetch/benchmark")
    parser.add_argument("--force", action="store_true", help="Re-download even when cached for the active cycle")
    parser.add_argument("--max-workers", type=int, default=12, help="Concurrent download worker count (default: 12)")
    args = parser.parse_args(argv)

    apt_filter = {s.strip().upper() for s in args.airports.split(",") if s.strip()} if args.airports else None
    fetch_dtpp(
        cache_dir=args.cache_dir,
        include_all_civil=args.include_all_civil,
        include_all=args.include_all,
        airports=apt_filter,
        force=args.force,
        max_workers=args.max_workers,
    )


if __name__ == "__main__":
    main()
