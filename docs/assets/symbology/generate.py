#!/usr/bin/env python3
"""Deterministically generate colored SVG symbology renditions for docs/symbology.md.

Run from any directory: `python3 docs/assets/symbology/generate.py` (stdlib only).
"""

from __future__ import annotations

import math
import xml.etree.ElementTree as ET
from pathlib import Path

OUT_DIR = Path(__file__).resolve().parent
REPO_ROOT = OUT_DIR.parents[2]
CARBON_DIR = REPO_ROOT / "client" / "src" / "assets" / "icons" / "carbon"

FONT_SANS = (
    "ui-sans-serif, system-ui, -apple-system, 'Segoe UI', Roboto, Helvetica, Arial, sans-serif"
)

# Exact @radix-ui/colors hexes read from node_modules/@radix-ui/colors
CRIMSON9 = "#e93d82"
CRIMSON_D11 = "#ff92ad"
VIOLET9 = "#6e56cf"
VIOLET_D11 = "#baa7ff"
INDIGO9 = "#3e63dd"
INDIGO_D11 = "#9eb1ff"
TEAL9 = "#12a594"
TEAL_D11 = "#0bd8b6"
BROWN9 = "#ad7f58"
PURPLE9 = "#8e4ec6"
BLUE9 = "#0090ff"
BLUE_D8 = "#2870bd"
GRAY9 = "#8d8d8d"
GRAY11 = "#646464"
GRAY_D11 = "#b4b4b4"
SLATE8 = "#b9bbc6"
SLATE_D8 = "#5a6169"
SLATE9 = "#8b8d98"
SLATE11 = "#60646c"
SLATE_D11 = "#b0b4ba"
SLATE12 = "#1c2024"
AMBER9 = "#ffc53d"
AMBER_D11 = "#ffca16"
ORANGE9 = "#f76b15"
PLUM9 = "#ab4aba"
SKY9 = "#7ce2fe"
SKY11 = "#00749e"
SKY_D11 = "#75c7f0"
GOLD9 = "#978365"
GOLD10 = "#8c7a5e"
GOLD11 = "#71624b"
GOLD_D11 = "#cbb99f"

# open-aerocharts dark map-tile chip & airport surface colors (from AeroMap.tsx)
OAC_BG = "#141821"
OAC_BORDER = "#303848"
OAC_LIGHT_BG = "#f4f6f9"
OAC_APRON = "#20222c"
OAC_TAXIWAY = "#303242"
OAC_SURF_OUTLINE = "#4e5268"
OAC_STOPWAY = "#454554"
OAC_STOPWAY_OUTLINE = "#7c8698"
OAC_RUNWAY = "#505161"
OAC_RUNWAY_OUTLINE = "#888b9e"
OAC_MARKING = "#f8fafc"
OAC_TWY_CL = "#8e98a8"
OAC_TWY_PILL_BG = "#181c24"
OAC_TWY_PILL_BORDER = "#6c7689"
OAC_TWY_PILL_TEXT = "#d4d8e0"
OAC_HS_CASING = "#101319"
OAC_HS_BAR = "#b8c2d0"
OAC_JETBRIDGE = "#646e7d"
OAC_GATE_FILL = "#e2e8f0"
OAC_GATE_STROKE = "#0f172a"

# Official FAA print-chart inks on crisp white paper-chart cards
CARD_BG = "#ffffff"
CARD_BORDER = "#cbd5e1"
FAA_BLUE = "#005fa3"
FAA_BLUE_SCREEN = "#bfdcf0"
FAA_BLUE_BAND = "#8dbbe0"
FAA_MAGENTA = "#a31f6d"
FAA_BROWN = "#8a5a2b"
FAA_BROWN_25 = "#b5906c"
FAA_BROWN_FILL = "#e5d5c5"
FAA_GREEN = "#1f7a3e"
FAA_BLACK = "#1a1d21"
FAA_BLACK_25 = "#a6abb2"
FAA_BLACK_15 = "#d9dce0"
IAC9_GRAY = "#e6e6e6"
IAC9_HOTSPOT = "#955101"

# ForeFlight Digital reference cards (ForeFlight Mobile Guide v18.9 / MFB v18.7 / EAD v18.6)
FF_LIGHT_BG = "#f8fafc"
FF_LIGHT_BORDER = "#cbd5e1"
FF_DARK_BG = "#181c24"
FF_DARK_BORDER = "#334155"
FF_BLUE = "#1565c0"
FF_BLUE_DARK_CHIP = "#3b82f6"
FF_MAGENTA = "#b81d78"
FF_CYAN = "#00c8e8"
FF_CYAN_DEEP = "#008fa8"
FF_CYAN_STAR = "#00a8c6"
FF_TEAL = "#00a68c"
FF_ORANGE = "#ea580c"
FF_OLIVE = "#8a7824"
FF_MAROON = "#881b28"
FF_YELLOW = "#facc15"
FF_YELLOW_BRIGHT = "#fde047"
FF_MTR_LINE = "#d4a017"
FF_GREEN = "#15803d"
FF_GREEN_GRID = "#22a559"
FF_RED = "#dc2626"
FF_RED_BRIGHT = "#ef4444"
FF_AMBER = "#f59e0b"
FF_BLACK = "#111827"
FF_NAVAID_GRAY = "#a3adb9"
FF_CHARCOAL = "#2b303a"
FF_APRON = "#dce2e9"
FF_TAXIWAY = "#7e8896"
FF_TAXIWAY_LIGHT = "#a8b2bf"
FF_BUILDING = "#5b6472"
FF_GRAY_LINE = "#64748b"


# ---------------------------------------------------------------------------
# SVG assembly helpers
# ---------------------------------------------------------------------------


def svg_doc(w: int | float, h: int | float, body: str, defs: str = "") -> str:
    defs_block = f"  <defs>\n{defs}\n  </defs>\n" if defs else ""
    return (
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{w}" height="{h}" '
        f'viewBox="0 0 {w} {h}" fill="none">\n'
        f"{defs_block}{body}\n"
        f"</svg>\n"
    )


def card_white(w: int, h: int, inner: str, defs: str = "", clip: bool = True) -> str:
    clip_def = (
        f'    <clipPath id="clip-card">'
        f'<rect x="1" y="1" width="{w - 2}" height="{h - 2}" rx="3.5"/></clipPath>'
    )
    all_defs = f"{clip_def}\n{defs}" if (clip and defs) else (clip_def if clip else defs)
    bg = f'  <rect x="0.5" y="0.5" width="{w - 1}" height="{h - 1}" rx="4" fill="{CARD_BG}"/>'
    border = (
        f'  <rect x="0.5" y="0.5" width="{w - 1}" height="{h - 1}" rx="4" '
        f'fill="none" stroke="{CARD_BORDER}" stroke-width="1"/>'
    )
    content = f'  <g clip-path="url(#clip-card)">\n{inner}\n  </g>' if clip else inner
    return svg_doc(w, h, f"{bg}\n{content}\n{border}", all_defs)


def card_dark(w: int, h: int, inner: str, defs: str = "", clip: bool = True) -> str:
    clip_def = (
        f'    <clipPath id="clip-card">'
        f'<rect x="1" y="1" width="{w - 2}" height="{h - 2}" rx="3.5"/></clipPath>'
    )
    all_defs = f"{clip_def}\n{defs}" if (clip and defs) else (clip_def if clip else defs)
    bg = f'  <rect x="0.5" y="0.5" width="{w - 1}" height="{h - 1}" rx="4" fill="{OAC_BG}"/>'
    border = (
        f'  <rect x="0.5" y="0.5" width="{w - 1}" height="{h - 1}" rx="4" '
        f'fill="none" stroke="{OAC_BORDER}" stroke-width="1"/>'
    )
    content = f'  <g clip-path="url(#clip-card)">\n{inner}\n  </g>' if clip else inner
    return svg_doc(w, h, f"{bg}\n{content}\n{border}", all_defs)


def card_ff_light(w: int, h: int, inner: str, defs: str = "", clip: bool = True) -> str:
    clip_def = (
        f'    <clipPath id="clip-card">'
        f'<rect x="1" y="1" width="{w - 2}" height="{h - 2}" rx="3.5"/></clipPath>'
    )
    all_defs = f"{clip_def}\n{defs}" if (clip and defs) else (clip_def if clip else defs)
    bg = f'  <rect x="0.5" y="0.5" width="{w - 1}" height="{h - 1}" rx="4" fill="{FF_LIGHT_BG}"/>'
    border = (
        f'  <rect x="0.5" y="0.5" width="{w - 1}" height="{h - 1}" rx="4" '
        f'fill="none" stroke="{FF_LIGHT_BORDER}" stroke-width="1"/>'
    )
    content = f'  <g clip-path="url(#clip-card)">\n{inner}\n  </g>' if clip else inner
    return svg_doc(w, h, f"{bg}\n{content}\n{border}", all_defs)


def card_ff_dark(w: int, h: int, inner: str, defs: str = "", clip: bool = True) -> str:
    clip_def = (
        f'    <clipPath id="clip-card">'
        f'<rect x="1" y="1" width="{w - 2}" height="{h - 2}" rx="3.5"/></clipPath>'
    )
    all_defs = f"{clip_def}\n{defs}" if (clip and defs) else (clip_def if clip else defs)
    bg = f'  <rect x="0.5" y="0.5" width="{w - 1}" height="{h - 1}" rx="4" fill="{FF_DARK_BG}"/>'
    border = (
        f'  <rect x="0.5" y="0.5" width="{w - 1}" height="{h - 1}" rx="4" '
        f'fill="none" stroke="{FF_DARK_BORDER}" stroke-width="1"/>'
    )
    content = f'  <g clip-path="url(#clip-card)">\n{inner}\n  </g>' if clip else inner
    return svg_doc(w, h, f"{bg}\n{content}\n{border}", all_defs)


def carbon_inner(name: str, color: str) -> tuple[float, str]:
    """Extract inner geometry from client/src/assets/icons/carbon/<name>.svg tinted to color."""
    svg_path = CARBON_DIR / f"{name}.svg"
    raw = svg_path.read_text(encoding="utf-8")
    root = ET.fromstring(raw)
    vb = root.attrib.get("viewBox", "0 0 32 32").split()
    src_size = float(vb[2])

    parts: list[str] = []
    for elem in root:
        tag = elem.tag.split("}")[-1]
        attrs: list[str] = []
        for k, v in elem.attrib.items():
            key = k.split("}")[-1]
            if key == "transform" and v == "translate(0 0)":
                continue
            val = color if v == "currentColor" else v
            attrs.append(f'{key}="{val}"')
        attr_str = " ".join(attrs)
        parts.append(f"<{tag} {attr_str}/>")
    return src_size, "\n".join(parts)


def carbon_icon_standalone(name: str, color: str, size: int = 36, pad: float | None = None) -> str:
    src_size, inner = carbon_inner(name, color)
    if pad is None:
        pad = 2.0 if src_size >= 32 else 4.0
    scale = (size - 2 * pad) / src_size
    if abs(scale - 1.0) < 1e-4:
        g = f'  <g transform="translate({pad:g}, {pad:g})">\n    ' + inner.replace("\n", "\n    ") + "\n  </g>"
    else:
        g = (
            f'  <g transform="translate({pad:g}, {pad:g}) scale({scale:.4f})">\n    '
            + inner.replace("\n", "\n    ")
            + "\n  </g>"
        )
    return svg_doc(size, size, g)


def carbon_embedded(name: str, color: str, x: float, y: float, target_size: float) -> str:
    src_size, inner = carbon_inner(name, color)
    scale = target_size / src_size
    return (
        f'    <g transform="translate({x:.2f}, {y:.2f}) scale({scale:.4f})">\n      '
        + inner.replace("\n", "\n      ")
        + "\n    </g>"
    )


def txt(
    x: float,
    y: float,
    text: str,
    color: str,
    size: float = 8.5,
    weight: str = "700",
    anchor: str = "middle",
    italic: bool = False,
    extra: str = "",
) -> str:
    style = ' font-style="italic"' if italic else ""
    ex = f" {extra}" if extra else ""
    return (
        f'    <text x="{x:g}" y="{y:g}" fill="{color}" font-family="{FONT_SANS}" '
        f'font-size="{size:g}" font-weight="{weight}" text-anchor="{anchor}"{style}{ex}>{text}</text>'
    )


def oac_badge(x: float, y: float, label: str, bg: str, fg: str = "#ffffff", size: float = 12) -> str:
    fs = 8.2 if len(label) == 1 else 7.0
    w = size if len(label) == 1 else size + 4
    return "\n".join(
        [
            f'    <rect x="{x:g}" y="{y:g}" width="{w:g}" height="{size:g}" rx="2.5" fill="{bg}"/>',
            txt(x + w / 2, y + size * 0.76, label, fg, size=fs, weight="700"),
        ]
    )


# ---------------------------------------------------------------------------
# Reusable FAA cartographic symbol primitives
# ---------------------------------------------------------------------------


def faa_ticks(cx: float, cy: float, r: float, tick_len: float, color: str, sw: float = 1.6) -> str:
    return (
        f'    <path d="M{cx:g} {cy - r - tick_len:g}V{cy - r + 0.4:g} '
        f"M{cx:g} {cy + r - 0.4:g}V{cy + r + tick_len:g} "
        f"M{cx - r - tick_len:g} {cy:g}H{cx - r + 0.4:g} "
        f'M{cx + r - 0.4:g} {cy:g}H{cx + r + tick_len:g}" '
        f'stroke="{color}" stroke-width="{sw:g}" stroke-linecap="butt"/>'
    )


def faa_apt_filled(
    cx: float,
    cy: float,
    r: float,
    color: str,
    ticks: bool = True,
    crossed: bool = True,
) -> str:
    parts = [f'    <circle cx="{cx:g}" cy="{cy:g}" r="{r:g}" fill="{color}"/>']
    if ticks:
        parts.append(faa_ticks(cx, cy, r, 2.4, color, sw=1.7))
    # Crisp white runway bar(s) inside filled circle
    d = r * 0.68
    if crossed:
        parts.append(
            f'    <line x1="{cx - d * 0.85:.2f}" y1="{cy + d * 0.55:.2f}" '
            f'x2="{cx + d * 0.85:.2f}" y2="{cy - d * 0.55:.2f}" '
            f'stroke="#ffffff" stroke-width="1.9" stroke-linecap="butt"/>'
        )
        parts.append(
            f'    <line x1="{cx - d * 0.42:.2f}" y1="{cy - d * 0.72:.2f}" '
            f'x2="{cx + d * 0.42:.2f}" y2="{cy + d * 0.72:.2f}" '
            f'stroke="#ffffff" stroke-width="1.6" stroke-linecap="butt"/>'
        )
    else:
        parts.append(
            f'    <line x1="{cx - d * 0.78:.2f}" y1="{cy + d * 0.62:.2f}" '
            f'x2="{cx + d * 0.78:.2f}" y2="{cy - d * 0.62:.2f}" '
            f'stroke="#ffffff" stroke-width="2.0" stroke-linecap="butt"/>'
        )
    return "\n".join(parts)


def faa_apt_open(
    cx: float,
    cy: float,
    r: float,
    color: str,
    ticks: bool = False,
    double: bool = False,
    letter: str | None = None,
    sw: float = 1.6,
) -> str:
    parts = [
        f'    <circle cx="{cx:g}" cy="{cy:g}" r="{r:g}" fill="none" stroke="{color}" stroke-width="{sw:g}"/>'
    ]
    if ticks:
        parts.append(faa_ticks(cx, cy, r, 2.3, color, sw=sw))
    if double:
        parts.append(
            f'    <circle cx="{cx:g}" cy="{cy:g}" r="{r * 0.62:.2f}" fill="none" stroke="{color}" stroke-width="{sw * 0.85:.2f}"/>'
        )
    if letter:
        parts.append(txt(cx, cy + r * 0.41, letter, color, size=r * 1.15, weight="700"))
    return "\n".join(parts)


def faa_runway_layout(cx: float, cy: float, color: str) -> str:
    # FAA VFR >8,069' hard-surface runway layout silhouette
    return "\n".join(
        [
            f'    <circle cx="{cx:g}" cy="{cy:g}" r="9.2" fill="none" stroke="{color}" stroke-width="0.8" stroke-opacity="0.35"/>',
            f'    <line x1="{cx - 7.2:.2f}" y1="{cy + 4.4:.2f}" x2="{cx + 7.2:.2f}" y2="{cy - 4.4:.2f}" stroke="{color}" stroke-width="2.4" stroke-linecap="butt"/>',
            f'    <line x1="{cx - 4.5:.2f}" y1="{cy - 6.6:.2f}" x2="{cx + 4.5:.2f}" y2="{cy + 6.6:.2f}" stroke="{color}" stroke-width="2.0" stroke-linecap="butt"/>',
        ]
    )


def faa_anchor(cx: float, cy: float, s: float, color: str) -> str:
    # Classic nautical anchor scaled by s (half-height ~ s)
    return "\n".join(
        [
            f'    <circle cx="{cx:g}" cy="{cy - s * 0.62:.2f}" r="{s * 0.19:.2f}" fill="none" stroke="{color}" stroke-width="{max(1.2, s * 0.17):.2f}"/>',
            f'    <line x1="{cx:g}" y1="{cy - s * 0.42:.2f}" x2="{cx:g}" y2="{cy + s * 0.72:.2f}" stroke="{color}" stroke-width="{max(1.3, s * 0.18):.2f}"/>',
            f'    <line x1="{cx - s * 0.42:.2f}" y1="{cy - s * 0.18:.2f}" x2="{cx + s * 0.42:.2f}" y2="{cy - s * 0.18:.2f}" stroke="{color}" stroke-width="{max(1.2, s * 0.16):.2f}"/>',
            f'    <path d="M{cx - s * 0.62:.2f} {cy + s * 0.28:.2f} A{s * 0.68:.2f} {s * 0.62:.2f} 0 0 0 {cx + s * 0.62:.2f} {cy + s * 0.28:.2f}" fill="none" stroke="{color}" stroke-width="{max(1.3, s * 0.18):.2f}" stroke-linecap="round"/>',
            f'    <path d="M{cx - s * 0.72:.2f} {cy + s * 0.42:.2f} L{cx - s * 0.64:.2f} {cy + s * 0.18:.2f} L{cx - s * 0.42:.2f} {cy + s * 0.30:.2f}" fill="none" stroke="{color}" stroke-width="{max(1.1, s * 0.15):.2f}" stroke-linejoin="round"/>',
            f'    <path d="M{cx + s * 0.72:.2f} {cy + s * 0.42:.2f} L{cx + s * 0.64:.2f} {cy + s * 0.18:.2f} L{cx + s * 0.42:.2f} {cy + s * 0.30:.2f}" fill="none" stroke="{color}" stroke-width="{max(1.1, s * 0.15):.2f}" stroke-linejoin="round"/>',
        ]
    )


def faa_wing_activity(cx: float, cy: float, letter: str, color: str) -> str:
    # FAA VFR wing/diamond activity symbol (Glider 'G' / Ultralight 'U')
    return "\n".join(
        [
            f'    <path d="M{cx - 9.5:.1f} {cy - 3.5:.1f} L{cx:g} {cy - 8.5:.1f} L{cx + 9.5:.1f} {cy - 3.5:.1f} '
            f'L{cx + 3.2:.1f} {cy - 2.0:.1f} L{cx:g} {cy + 2.5:.1f} L{cx - 3.2:.1f} {cy - 2.0:.1f} Z" '
            f'fill="none" stroke="{color}" stroke-width="1.35" stroke-linejoin="round"/>',
            txt(cx, cy + 10.6, letter, color, size=8.4, weight="700"),
        ]
    )


def faa_star5(cx: float, cy: float, r_out: float, r_in: float, color: str, sw: float = 1.4) -> str:
    pts: list[str] = []
    for i in range(10):
        ang = math.radians(-90 + i * 36)
        r = r_out if i % 2 == 0 else r_in
        pts.append(f"{cx + r * math.cos(ang):.2f},{cy + r * math.sin(ang):.2f}")
    return f'    <polygon points="{" ".join(pts)}" fill="none" stroke="{color}" stroke-width="{sw:g}" stroke-linejoin="miter"/>'


def faa_star4(
    cx: float,
    cy: float,
    r_out: float,
    r_in: float,
    color: str,
    filled: bool = False,
    sw: float = 1.45,
) -> str:
    pts: list[str] = []
    for i in range(8):
        ang = math.radians(-90 + i * 45)
        r = r_out if i % 2 == 0 else r_in
        pts.append(f"{cx + r * math.cos(ang):.2f},{cy + r * math.sin(ang):.2f}")
    if filled:
        return f'    <polygon points="{" ".join(pts)}" fill="{color}"/>'
    return f'    <polygon points="{" ".join(pts)}" fill="none" stroke="{color}" stroke-width="{sw:g}" stroke-linejoin="miter"/>'


def faa_hex(
    cx: float,
    cy: float,
    r: float,
    color: str,
    filled: bool = False,
    dot: bool = True,
    sw: float = 1.5,
) -> str:
    # Flat-top regular hexagon (0, 60, 120, 180, 240, 300 deg)
    pts = [
        f"{cx + r * math.cos(math.radians(a)):.2f},{cy + r * math.sin(math.radians(a)):.2f}"
        for a in (0, 60, 120, 180, 240, 300)
    ]
    fill = color if filled else "none"
    out = [f'    <polygon points="{" ".join(pts)}" fill="{fill}" stroke="{color}" stroke-width="{sw:g}" stroke-linejoin="miter"/>']
    if dot and not filled:
        out.append(f'    <circle cx="{cx:g}" cy="{cy:g}" r="1.5" fill="{color}"/>')
    return "\n".join(out)


def faa_vortac(cx: float, cy: float, r: float, color: str, filled: bool = False) -> str:
    # Flat-top hexagon + 3 solid rectangular lobes on upper-left (-120°), upper-right (-60°), bottom (+90°)
    # Wait: edges of flat-top hex have outward normals at -90 (top), -30 (upper-right), +30 (lower-right),
    # +90 (bottom), +150 (lower-left), -150 (upper-left).
    # Official FAA VORTAC puts lobes on upper-left (-150°), upper-right (-30°), and bottom (+90°)!
    parts = [faa_hex(cx, cy, r, color, filled=filled, dot=not filled, sw=1.4)]
    apothem = r * math.cos(math.radians(30))
    lobe_w = r * 0.96
    lobe_h = r * 0.40
    for deg in (-150, -30, 90):
        rad = math.radians(deg)
        nx, ny = math.cos(rad), math.sin(rad)
        tx, ty = -ny, nx
        # Rectangle sitting flush on the edge (from apothem to apothem + lobe_h)
        p1 = (cx + nx * apothem - tx * lobe_w / 2, cy + ny * apothem - ty * lobe_w / 2)
        p2 = (cx + nx * apothem + tx * lobe_w / 2, cy + ny * apothem + ty * lobe_w / 2)
        p3 = (
            cx + nx * (apothem + lobe_h) + tx * lobe_w / 2,
            cy + ny * (apothem + lobe_h) + ty * lobe_w / 2,
        )
        p4 = (
            cx + nx * (apothem + lobe_h) - tx * lobe_w / 2,
            cy + ny * (apothem + lobe_h) - ty * lobe_w / 2,
        )
        pts = " ".join(f"{x:.2f},{y:.2f}" for x, y in (p1, p2, p3, p4))
        parts.append(f'    <polygon points="{pts}" fill="{color}" stroke="{color}" stroke-width="0.6"/>')
    return "\n".join(parts)


def faa_tacan(cx: float, cy: float, r: float, color: str) -> str:
    # Official FAA 3-lobe open TACAN (continuous outline of inverted-Y + 3 open rectangular lobes + center dot)
    # Build as union outline: inner triangle/hex vertices with 3 rectangular open arms at -150°, -30°, +90°
    apothem = r * math.cos(math.radians(30))
    lobe_h = r * 0.44
    # Walk the 12 vertices of the open 3-lobe TACAN polygon cleanly!
    # The 3 non-lobe edges of the hexagon are at normals -90° (top), +30° (lower-right), +150° (lower-left).
    # Their endpoints are the 6 hex vertices at angles -120°, -60°, 0°, 60°, 120°, 180°.
    # Lobe 1 (upper-right): between -60° and 0° -> outward normal -30°
    # Lobe 2 (bottom): between 60° and 120° -> outward normal +90°
    # Lobe 3 (upper-left): between 180° and -120° -> outward normal -150°
    def hv(deg: float) -> tuple[float, float]:
        rad = math.radians(deg)
        return (cx + r * math.cos(rad), cy + r * math.sin(rad))

    def ext(p: tuple[float, float], normal_deg: float) -> tuple[float, float]:
        rad = math.radians(normal_deg)
        return (p[0] + lobe_h * math.cos(rad), p[1] + lobe_h * math.sin(rad))

    v_ul_top = hv(-120)
    v_ur_top = hv(-60)
    v_right = hv(0)
    v_lr_bot = hv(60)
    v_ll_bot = hv(120)
    v_left = hv(180)

    poly = [
        v_ul_top,
        v_ur_top,
        ext(v_ur_top, -30),
        ext(v_right, -30),
        v_right,
        v_lr_bot,
        ext(v_lr_bot, 90),
        ext(v_ll_bot, 90),
        v_ll_bot,
        v_left,
        ext(v_left, -150),
        ext(v_ul_top, -150),
    ]
    pts = " ".join(f"{x:.2f},{y:.2f}" for x, y in poly)
    _ = apothem
    return "\n".join(
        [
            f'    <polygon points="{pts}" fill="none" stroke="{color}" stroke-width="1.35" stroke-linejoin="miter"/>',
            f'    <circle cx="{cx:g}" cy="{cy:g}" r="1.5" fill="{color}"/>',
        ]
    )


def faa_ndb(
    cx: float,
    cy: float,
    color: str,
    solid_center: bool = False,
    dme_square_color: str | None = None,
) -> str:
    parts: list[str] = []
    # Two concentric stippled dot rings
    for ring_r, count, dot_r in ((5.8, 10, 0.95), (9.2, 16, 0.95)):
        for i in range(count):
            ang = math.radians(i * (360.0 / count))
            dx = cx + ring_r * math.cos(ang)
            dy = cy + ring_r * math.sin(ang)
            parts.append(f'    <circle cx="{dx:.2f}" cy="{dy:.2f}" r="{dot_r:g}" fill="{color}"/>')
    if dme_square_color:
        s = 5.4
        parts.append(
            f'    <rect x="{cx - s / 2:.2f}" y="{cy - s / 2:.2f}" width="{s:g}" height="{s:g}" '
            f'fill="#ffffff" stroke="{dme_square_color}" stroke-width="1.4"/>'
        )
        parts.append(f'    <circle cx="{cx:g}" cy="{cy:g}" r="1.0" fill="{dme_square_color}"/>')
    elif solid_center:
        parts.append(f'    <circle cx="{cx:g}" cy="{cy:g}" r="2.7" fill="{color}"/>')
    else:
        parts.append(
            f'    <circle cx="{cx:g}" cy="{cy:g}" r="2.5" fill="#ffffff" stroke="{color}" stroke-width="1.3"/>'
        )
    return "\n".join(parts)


def faa_compass_rose(cx: float, cy: float, r: float, color: str, north_arrow: bool = True) -> str:
    parts = [
        f'    <circle cx="{cx:g}" cy="{cy:g}" r="{r:g}" fill="none" stroke="{color}" stroke-width="1.0"/>'
    ]
    for deg in range(0, 360, 15):
        rad = math.radians(deg - 90)
        is_card = deg % 90 == 0
        is_30 = deg % 30 == 0
        inner = r - (3.2 if is_card else (2.2 if is_30 else 1.2))
        sw = 1.2 if is_card else 0.75
        x1, y1 = cx + inner * math.cos(rad), cy + inner * math.sin(rad)
        x2, y2 = cx + r * math.cos(rad), cy + r * math.sin(rad)
        parts.append(
            f'    <line x1="{x1:.2f}" y1="{y1:.2f}" x2="{x2:.2f}" y2="{y2:.2f}" '
            f'stroke="{color}" stroke-width="{sw:g}"/>'
        )
    if north_arrow:
        # Magnetic North pointer line & arrowhead at top
        parts.append(
            f'    <line x1="{cx:g}" y1="{cy - 2.0:g}" x2="{cx:g}" y2="{cy - r - 1.8:g}" '
            f'stroke="{color}" stroke-width="1.2"/>'
        )
        parts.append(
            f'    <polygon points="{cx:g},{cy - r - 2.4:.2f} {cx - 2.0:.2f},{cy - r + 1.2:.2f} '
            f'{cx + 2.0:.2f},{cy - r + 1.2:.2f}" fill="{color}"/>'
        )
    else:
        parts.append(f'    <circle cx="{cx:g}" cy="{cy:g}" r="1.2" fill="{color}"/>')
    return "\n".join(parts)


def faa_triangle(cx: float, cy: float, r: float, color: str, filled: bool = False) -> str:
    p1 = (cx, cy - r)
    p2 = (cx + r * 0.92, cy + r * 0.72)
    p3 = (cx - r * 0.92, cy + r * 0.72)
    pts = " ".join(f"{x:.2f},{y:.2f}" for x, y in (p1, p2, p3))
    if filled:
        return f'    <polygon points="{pts}" fill="{color}"/>'
    return f'    <polygon points="{pts}" fill="none" stroke="{color}" stroke-width="1.6" stroke-linejoin="miter"/>'


def faa_parachute(cx: float, cy: float, color: str) -> str:
    # FAA VFR magenta parachute canopy dome + shroud lines
    return "\n".join(
        [
            f'    <path d="M{cx - 8.5:.1f} {cy - 1.0:.1f} A8.5 8.5 0 0 1 {cx + 8.5:.1f} {cy - 1.0:.1f} Z" '
            f'fill="none" stroke="{color}" stroke-width="1.5" stroke-linejoin="round"/>',
            f'    <path d="M{cx - 8.0:.1f} {cy - 1.0:.1f} L{cx:g} {cy + 8.5:.1f} '
            f'M{cx - 3.2:.1f} {cy - 1.0:.1f} L{cx:g} {cy + 8.5:.1f} '
            f'M{cx + 3.2:.1f} {cy - 1.0:.1f} L{cx:g} {cy + 8.5:.1f} '
            f'M{cx + 8.0:.1f} {cy - 1.0:.1f} L{cx:g} {cy + 8.5:.1f}" '
            f'stroke="{color}" stroke-width="1.05" stroke-linecap="round"/>',
            f'    <circle cx="{cx:g}" cy="{cy + 9.2:.1f}" r="1.2" fill="{color}"/>',
        ]
    )


def faa_obstacle(cx: float, cy: float, color: str, major: bool = False, lit: bool = False) -> str:
    parts: list[str] = []
    if major:
        # Elongated inverted V (≥ 1,000' AGL)
        top_y = cy - 9.5 if not lit else cy - 5.2
        bot_y = cy + 9.0 if not lit else cy + 10.5
        half_w = 5.4
    else:
        # Standard inverted V (200'–999' AGL)
        top_y = cy - 6.0 if not lit else cy - 2.2
        bot_y = cy + 7.2 if not lit else cy + 9.2
        half_w = 6.2
    parts.append(
        f'    <path d="M{cx - half_w:.1f} {bot_y:.1f} L{cx:g} {top_y:.1f} L{cx + half_w:.1f} {bot_y:.1f}" '
        f'fill="none" stroke="{color}" stroke-width="1.65" stroke-linecap="round" stroke-linejoin="miter"/>'
    )
    parts.append(f'    <circle cx="{cx:g}" cy="{bot_y - 1.2:.1f}" r="1.45" fill="{color}"/>')
    if lit:
        # Radiating strobe rays around apex
        for deg in (-150, -120, -90, -60, -30):
            rad = math.radians(deg)
            r1 = 2.6
            r2 = 6.2
            x1, y1 = cx + r1 * math.cos(rad), top_y + r1 * math.sin(rad)
            x2, y2 = cx + r2 * math.cos(rad), top_y + r2 * math.sin(rad)
            parts.append(
                f'    <line x1="{x1:.2f}" y1="{y1:.2f}" x2="{x2:.2f}" y2="{y2:.2f}" '
                f'stroke="{color}" stroke-width="1.25" stroke-linecap="round"/>'
            )
    return "\n".join(parts)


def faa_square_wave(x1: float, x2: float, y: float, step: float, amp: float, color: str, sw: float = 1.3) -> str:
    pts = [f"M{x1:g} {y:g}"]
    x = x1
    up = True
    while x < x2 - 0.1:
        nx = min(x + step, x2)
        yy = y - amp if up else y + amp
        pts.append(f"V{yy:g} H{nx:g}")
        x = nx
        up = not up
    return f'    <path d="{" ".join(pts)}" fill="none" stroke="{color}" stroke-width="{sw:g}" stroke-linejoin="miter"/>'


def faa_inward_ticks(
    x1: float,
    x2: float,
    y: float,
    spacing: float,
    tick_len: float,
    color: str,
    sw: float = 1.35,
    down: bool = True,
) -> str:
    dy = tick_len if down else -tick_len
    parts = [f'    <line x1="{x1:g}" y1="{y:g}" x2="{x2:g}" y2="{y:g}" stroke="{color}" stroke-width="{sw:g}"/>']
    x = x1 + spacing * 0.6
    while x <= x2 - 1.5:
        parts.append(
            f'    <line x1="{x:.2f}" y1="{y:g}" x2="{x:.2f}" y2="{y + dy:.2f}" '
            f'stroke="{color}" stroke-width="1.2"/>'
        )
        x += spacing
    return "\n".join(parts)


def faa_hatch_line(x1: float, x2: float, y: float, color: str, down: bool = True, h: float = 5.5) -> str:
    dy = h if down else -h
    parts = [f'    <line x1="{x1:g}" y1="{y:g}" x2="{x2:g}" y2="{y:g}" stroke="{color}" stroke-width="1.45"/>']
    x = x1 + 2.0
    while x <= x2 - 1.5:
        parts.append(
            f'    <line x1="{x:.2f}" y1="{y:g}" x2="{x - 2.6:.2f}" y2="{y + dy:.2f}" '
            f'stroke="{color}" stroke-width="1.1"/>'
        )
        x += 4.2
    return "\n".join(parts)


def faa_sfra_blocks(x1: float, x2: float, y: float, color: str) -> str:
    parts = [f'    <line x1="{x1:g}" y1="{y:g}" x2="{x2:g}" y2="{y:g}" stroke="{color}" stroke-width="1.4"/>']
    x = x1 + 2.0
    while x <= x2 - 4.0:
        parts.append(f'    <rect x="{x:.1f}" y="{y + 0.6:.1f}" width="3.8" height="3.2" fill="{color}"/>')
        x += 7.4
    return "\n".join(parts)


def faa_adiz_dots(x1: float, x2: float, y: float, color: str) -> str:
    parts = [f'    <line x1="{x1:g}" y1="{y:g}" x2="{x2:g}" y2="{y:g}" stroke="{color}" stroke-width="1.4"/>']
    for row_idx, dy in enumerate((2.7, 4.9)):
        x = x1 + (2.0 if row_idx == 0 else 3.8)
        while x <= x2 - 1.5:
            parts.append(f'    <circle cx="{x:.1f}" cy="{y + dy:.1f}" r="0.9" fill="{color}"/>')
            x += 3.6
    return "\n".join(parts)


def faa_wind_turbine(cx: float, cy: float, color: str) -> str:
    return "\n".join(
        [
            f'    <line x1="{cx:g}" y1="{cy:g}" x2="{cx:g}" y2="{cy + 7.5:.1f}" stroke="{color}" stroke-width="1.25"/>',
            f'    <line x1="{cx - 2.5:.1f}" y1="{cy + 7.5:.1f}" x2="{cx + 2.5:.1f}" y2="{cy + 7.5:.1f}" stroke="{color}" stroke-width="1.15"/>',
            f'    <path d="M{cx:g} {cy:g} L{cx - 0.8:.1f} {cy - 5.2:.1f} '
            f'M{cx:g} {cy:g} L{cx + 4.8:.1f} {cy + 1.8:.1f} '
            f'M{cx:g} {cy:g} L{cx - 4.4:.1f} {cy + 2.6:.1f}" '
            f'stroke="{color}" stroke-width="1.25" stroke-linecap="round"/>',
            f'    <circle cx="{cx:g}" cy="{cy:g}" r="1.1" fill="{color}"/>',
        ]
    )


# ---------------------------------------------------------------------------
# Reusable ForeFlight Digital cartographic symbol primitives
# ---------------------------------------------------------------------------


def ff_apt_circle(
    cx: float,
    cy: float,
    r: float,
    color: str,
    ticks: bool = False,
    dot: bool = False,
    letter: str | None = None,
    letter_size: float | None = None,
    anchor: bool = False,
) -> str:
    parts: list[str] = []
    if ticks:
        # Unified black casing around circle + 4 cardinal fuel/service ticks
        t_out = r + 3.2
        t_in = r + 2.2
        parts.append(
            f'    <path d="M{cx:g} {cy - t_out:.2f}V{cy + t_out:.2f} '
            f'M{cx - t_out:.2f} {cy:g}H{cx + t_out:.2f}" '
            f'stroke="{FF_BLACK}" stroke-width="3.6" stroke-linecap="butt"/>'
        )
        parts.append(f'    <circle cx="{cx:g}" cy="{cy:g}" r="{r + 1.15:.2f}" fill="{FF_BLACK}"/>')
        parts.append(
            f'    <path d="M{cx:g} {cy - t_in:.2f}V{cy + t_in:.2f} '
            f'M{cx - t_in:.2f} {cy:g}H{cx + t_in:.2f}" '
            f'stroke="{color}" stroke-width="1.8" stroke-linecap="butt"/>'
        )
        parts.append(f'    <circle cx="{cx:g}" cy="{cy:g}" r="{r:g}" fill="{color}"/>')
    else:
        parts.append(
            f'    <circle cx="{cx:g}" cy="{cy:g}" r="{r:g}" fill="{color}" '
            f'stroke="{FF_BLACK}" stroke-width="1.25"/>'
        )
    if dot:
        parts.append(f'    <circle cx="{cx:g}" cy="{cy:g}" r="1.9" fill="#ffffff"/>')
    if letter:
        sz = letter_size if letter_size is not None else r * 1.15
        parts.append(txt(cx, cy + sz * 0.36, letter, "#ffffff", size=sz, weight="700"))
    if anchor:
        # Crisp delicate white anchor sized cleanly inside filled airport circle
        s = r * 0.72
        parts.append(
            "\n".join(
                [
                    f'    <circle cx="{cx:g}" cy="{cy - s * 0.62:.2f}" r="{s * 0.19:.2f}" fill="none" stroke="#ffffff" stroke-width="0.95"/>',
                    f'    <line x1="{cx:g}" y1="{cy - s * 0.42:.2f}" x2="{cx:g}" y2="{cy + s * 0.72:.2f}" stroke="#ffffff" stroke-width="1.05"/>',
                    f'    <line x1="{cx - s * 0.42:.2f}" y1="{cy - s * 0.16:.2f}" x2="{cx + s * 0.42:.2f}" y2="{cy - s * 0.16:.2f}" stroke="#ffffff" stroke-width="0.95"/>',
                    f'    <path d="M{cx - s * 0.62:.2f} {cy + s * 0.28:.2f} A{s * 0.68:.2f} {s * 0.62:.2f} 0 0 0 {cx + s * 0.62:.2f} {cy + s * 0.28:.2f}" fill="none" stroke="#ffffff" stroke-width="1.05" stroke-linecap="round"/>',
                    f'    <path d="M{cx - s * 0.72:.2f} {cy + s * 0.42:.2f} L{cx - s * 0.64:.2f} {cy + s * 0.18:.2f} L{cx - s * 0.42:.2f} {cy + s * 0.30:.2f}" fill="none" stroke="#ffffff" stroke-width="0.9" stroke-linejoin="round"/>',
                    f'    <path d="M{cx + s * 0.72:.2f} {cy + s * 0.42:.2f} L{cx + s * 0.64:.2f} {cy + s * 0.18:.2f} L{cx + s * 0.42:.2f} {cy + s * 0.30:.2f}" fill="none" stroke="#ffffff" stroke-width="0.9" stroke-linejoin="round"/>',
                ]
            )
        )
    return "\n".join(parts)


def ff_star5_filled(cx: float, cy: float, r_out: float, r_in: float, color: str) -> str:
    pts: list[str] = []
    for i in range(10):
        ang = math.radians(-90 + i * 36)
        r = r_out if i % 2 == 0 else r_in
        pts.append(f"{cx + r * math.cos(ang):.2f},{cy + r * math.sin(ang):.2f}")
    return f'    <polygon points="{" ".join(pts)}" fill="{color}"/>'


def ff_hollow_dot(cx: float, cy: float, r: float = 2.0, sw: float = 1.05) -> str:
    return (
        f'    <circle cx="{cx:g}" cy="{cy:g}" r="{r:g}" fill="#ffffff" '
        f'stroke="{FF_BLACK}" stroke-width="{sw:g}"/>'
    )


def ff_hex_navaid(cx: float, cy: float, r: float, sw: float = 1.35) -> str:
    pts = [
        f"{cx + r * math.cos(math.radians(a)):.2f},{cy + r * math.sin(math.radians(a)):.2f}"
        for a in (0, 60, 120, 180, 240, 300)
    ]
    return "\n".join(
        [
            f'    <polygon points="{" ".join(pts)}" fill="{FF_NAVAID_GRAY}" stroke="{FF_BLACK}" stroke-width="{sw:g}" stroke-linejoin="miter"/>',
            ff_hollow_dot(cx, cy, 2.0, sw=1.05),
        ]
    )


def ff_vortac_navaid(cx: float, cy: float, r: float) -> str:
    lobe_h = r * 0.44

    def hv(deg: float) -> tuple[float, float]:
        rad = math.radians(deg)
        return (cx + r * math.cos(rad), cy + r * math.sin(rad))

    def ext(p: tuple[float, float], normal_deg: float) -> tuple[float, float]:
        rad = math.radians(normal_deg)
        return (p[0] + lobe_h * math.cos(rad), p[1] + lobe_h * math.sin(rad))

    v_ul_top = hv(-120)
    v_ur_top = hv(-60)
    v_right = hv(0)
    v_lr_bot = hv(60)
    v_ll_bot = hv(120)
    v_left = hv(180)
    poly = [
        v_ul_top,
        v_ur_top,
        ext(v_ur_top, -30),
        ext(v_right, -30),
        v_right,
        v_lr_bot,
        ext(v_lr_bot, 90),
        ext(v_ll_bot, 90),
        v_ll_bot,
        v_left,
        ext(v_left, -150),
        ext(v_ul_top, -150),
    ]
    pts = " ".join(f"{x:.2f},{y:.2f}" for x, y in poly)
    return "\n".join(
        [
            f'    <polygon points="{pts}" fill="{FF_NAVAID_GRAY}" stroke="{FF_BLACK}" stroke-width="1.35" stroke-linejoin="miter"/>',
            ff_hollow_dot(cx, cy, 2.0, sw=1.05),
        ]
    )


def ff_triangle_pts(cx: float, cy: float, r: float) -> str:
    p1 = (cx, cy - r)
    p2 = (cx + r * 0.92, cy + r * 0.72)
    p3 = (cx - r * 0.92, cy + r * 0.72)
    return " ".join(f"{x:.2f},{y:.2f}" for x, y in (p1, p2, p3))


def ff_star4(
    cx: float,
    cy: float,
    r_out: float,
    r_in: float,
    fill: str,
    stroke: str = "none",
    sw: float = 1.2,
) -> str:
    pts: list[str] = []
    for i in range(8):
        ang = math.radians(-90 + i * 45)
        r = r_out if i % 2 == 0 else r_in
        pts.append(f"{cx + r * math.cos(ang):.2f},{cy + r * math.sin(ang):.2f}")
    if stroke == "none":
        return f'    <polygon points="{" ".join(pts)}" fill="{fill}"/>'
    return (
        f'    <polygon points="{" ".join(pts)}" fill="{fill}" stroke="{stroke}" '
        f'stroke-width="{sw:g}" stroke-linejoin="miter"/>'
    )


def ff_airspace_stack(cx: float, cy: float, top_lbl: str, bot_lbl: str, color: str) -> str:
    w, h = 24.0, 21.0
    x, y = cx - w / 2, cy - h / 2
    return "\n".join(
        [
            f'    <rect x="{x:.1f}" y="{y:.1f}" width="{w:g}" height="{h:g}" rx="2.4" fill="#ffffff" stroke="{color}" stroke-width="1.15"/>',
            txt(cx, cy - 1.8, top_lbl, color, size=7.6, weight="700"),
            f'    <line x1="{x + 3.5:.1f}" y1="{cy:g}" x2="{x + w - 3.5:.1f}" y2="{cy:g}" stroke="{color}" stroke-width="0.95"/>',
            txt(cx, cy + 7.6, bot_lbl, color, size=7.0, weight="700"),
        ]
    )


def ff_obstacle_chevron(cx: float, cy: float, color: str) -> str:
    return "\n".join(
        [
            f'    <path d="M{cx - 5.8:.1f} {cy + 6.2:.1f} L{cx:g} {cy - 6.2:.1f} L{cx + 5.8:.1f} {cy + 6.2:.1f}" '
            f'fill="none" stroke="{color}" stroke-width="1.75" stroke-linecap="round" stroke-linejoin="miter"/>',
            f'    <circle cx="{cx:g}" cy="{cy + 4.8:.1f}" r="1.35" fill="{color}"/>',
        ]
    )


# ---------------------------------------------------------------------------
# Builders by Section (1 through 8)
# ---------------------------------------------------------------------------


def build_section_1_airports() -> dict[str, str]:
    svgs: dict[str, str] = {}

    # open-aerocharts Carbon airport icons (crimson9)
    for name in (
        "apt-ifr-civil",
        "apt-civil-unpaved",
        "apt-ifr-military",
        "apt-ifr-military-civil",
        "apt-seaplane",
        "apt-helipad",
        "apt-private",
        "apt-ultralight",
        "apt-gliderport",
        "apt-balloonport",
        "apt-beacon",
    ):
        svgs[f"oac-{name}.svg"] = carbon_icon_standalone(name, CRIMSON9, 36)

    # FAA VFR Raster airports (on crisp white paper cards)
    svgs["vfr-apt-civil-hard.svg"] = card_white(
        92,
        32,
        "\n".join(
            [
                faa_apt_filled(17, 16, 8.2, FAA_BLUE, ticks=True, crossed=True),
                faa_apt_filled(46, 16, 8.2, FAA_MAGENTA, ticks=True, crossed=False),
                faa_runway_layout(75, 16, FAA_BLUE),
            ]
        ),
    )

    svgs["vfr-apt-civil-unpaved.svg"] = card_white(
        64,
        32,
        "\n".join(
            [
                faa_apt_open(18, 16, 8.0, FAA_BLUE, ticks=False),
                faa_apt_open(46, 16, 8.0, FAA_MAGENTA, ticks=True),
            ]
        ),
    )

    svgs["vfr-apt-military.svg"] = card_white(
        64,
        32,
        "\n".join(
            [
                faa_apt_open(18, 16, 8.2, FAA_BLUE, ticks=False, double=True),
                faa_apt_open(46, 16, 8.2, FAA_MAGENTA, ticks=False, double=True),
            ]
        ),
    )

    svgs["vfr-apt-seaplane.svg"] = card_white(
        64,
        32,
        "\n".join(
            [
                faa_anchor(18, 16, 9.2, FAA_BLUE),
                faa_apt_open(46, 16, 8.5, FAA_MAGENTA, ticks=True, sw=1.4),
                faa_anchor(46, 16, 6.2, FAA_MAGENTA),
            ]
        ),
    )

    svgs["vfr-apt-helipad.svg"] = card_white(
        64,
        32,
        "\n".join(
            [
                faa_apt_open(18, 16, 8.2, FAA_BLUE, letter="H"),
                faa_apt_open(46, 16, 8.2, FAA_MAGENTA, letter="H"),
            ]
        ),
    )

    svgs["vfr-apt-private.svg"] = card_white(
        40,
        32,
        faa_apt_open(20, 16, 8.2, FAA_MAGENTA, letter="R"),
    )

    svgs["vfr-apt-ultralight.svg"] = card_white(
        64,
        32,
        "\n".join(
            [
                faa_apt_open(17, 16, 8.0, FAA_MAGENTA, letter="F"),
                faa_wing_activity(46, 16, "U", FAA_MAGENTA),
            ]
        ),
    )

    svgs["vfr-apt-gliderport.svg"] = card_white(
        40,
        32,
        faa_wing_activity(20, 16, "G", FAA_MAGENTA),
    )

    svgs["vfr-apt-beacon.svg"] = card_white(
        64,
        32,
        "\n".join(
            [
                faa_star5(18, 16, 8.6, 3.6, FAA_BLUE),
                faa_star5(46, 16, 8.6, 3.6, FAA_MAGENTA),
            ]
        ),
    )

    # FAA IFR Raster airports
    svgs["ifr-apt-civil-hard.svg"] = card_white(
        76,
        32,
        "\n".join(
            [
                faa_apt_open(15, 16, 6.8, FAA_BLUE, ticks=True, sw=1.5),
                faa_apt_open(38, 16, 6.8, FAA_GREEN, ticks=True, sw=1.5),
                faa_apt_open(61, 16, 6.8, FAA_BROWN, ticks=True, sw=1.5),
            ]
        ),
    )

    svgs["ifr-apt-civil-unpaved.svg"] = card_white(
        64,
        32,
        "\n".join(
            [
                faa_apt_open(18, 16, 7.2, FAA_BROWN, ticks=True, sw=1.5),
                txt(46, 19.2, "34s", FAA_BROWN, size=9.5, weight="700"),
            ]
        ),
    )

    svgs["ifr-apt-military.svg"] = card_white(
        64,
        32,
        "\n".join(
            [
                faa_apt_open(18, 16, 7.8, FAA_BLUE, ticks=False, double=True, sw=1.5),
                faa_apt_open(46, 16, 7.5, FAA_GREEN, ticks=True, double=True, sw=1.5),
            ]
        ),
    )

    svgs["ifr-apt-seaplane.svg"] = card_white(
        40,
        32,
        "\n".join(
            [
                faa_apt_open(20, 16, 8.4, FAA_GREEN, ticks=True, sw=1.4),
                faa_anchor(20, 16, 6.0, FAA_GREEN),
            ]
        ),
    )

    svgs["ifr-apt-helipad.svg"] = card_white(
        40,
        32,
        faa_apt_open(20, 16, 8.2, FAA_GREEN, letter="H", sw=1.5),
    )

    svgs["ifr-apt-private.svg"] = card_white(
        64,
        32,
        "\n".join(
            [
                faa_apt_open(18, 16, 7.2, FAA_BROWN, ticks=True, sw=1.5),
                txt(46, 19.2, "Pvt", FAA_BROWN, size=9.2, weight="700"),
            ]
        ),
    )

    # ForeFlight Digital airports (Aeronautical Map)
    svgs["ff-apt-civil.svg"] = card_ff_light(
        64,
        32,
        "\n".join(
            [
                ff_apt_circle(18, 16, 7.2, FF_BLUE, ticks=True, dot=True),
                ff_apt_circle(46, 16, 7.2, FF_MAGENTA, ticks=True, dot=True),
            ]
        ),
    )

    svgs["ff-apt-military.svg"] = card_ff_light(
        64,
        32,
        "\n".join(
            [
                ff_apt_circle(18, 16, 8.4, FF_BLUE, letter="M", letter_size=9.6),
                ff_apt_circle(46, 16, 8.4, FF_MAGENTA, letter="M", letter_size=9.6),
            ]
        ),
    )

    svgs["ff-apt-seaplane.svg"] = card_ff_light(
        64,
        32,
        "\n".join(
            [
                ff_apt_circle(18, 16, 7.8, FF_BLUE, ticks=True, anchor=True),
                ff_apt_circle(46, 16, 7.8, FF_MAGENTA, ticks=True, anchor=True),
            ]
        ),
    )

    # Helipad: Light (white circle, black outline, black H) + cyan square H pad | Dark (white circle, cyan outline, cyan H)
    ff_heli_w, ff_heli_h = 88, 32
    ff_heli_split = 58
    ff_heli_clip = (
        f'    <clipPath id="clip-card">'
        f'<rect x="1" y="1" width="{ff_heli_w - 2}" height="{ff_heli_h - 2}" rx="3.5"/></clipPath>'
    )
    ff_heli_inner = "\n".join(
        [
            f'    <rect x="0" y="0" width="{ff_heli_split}" height="{ff_heli_h}" fill="{FF_LIGHT_BG}"/>',
            f'    <rect x="{ff_heli_split}" y="0" width="{ff_heli_w - ff_heli_split}" height="{ff_heli_h}" fill="{FF_DARK_BG}"/>',
            f'    <line x1="{ff_heli_split}" y1="0" x2="{ff_heli_split}" y2="{ff_heli_h}" stroke="{FF_LIGHT_BORDER}" stroke-width="1"/>',
            # Light circle H
            f'    <circle cx="16" cy="16" r="8.2" fill="#ffffff" stroke="{FF_BLACK}" stroke-width="1.45"/>',
            txt(16, 19.6, "H", FF_BLACK, size=10.2, weight="700"),
            # Cyan square H helipad
            f'    <rect x="34.5" y="8" width="16" height="16" rx="1.6" fill="{FF_CYAN}" stroke="{FF_BLACK}" stroke-width="1.35"/>',
            txt(42.5, 19.6, "H", FF_BLACK, size=10.0, weight="700"),
            # Dark circle H (white circle, cyan outline, cyan H)
            f'    <circle cx="73" cy="16" r="8.2" fill="#ffffff" stroke="{FF_CYAN}" stroke-width="1.75"/>',
            txt(73, 19.6, "H", FF_CYAN_DEEP, size=10.2, weight="700"),
        ]
    )
    ff_heli_border = (
        f'  <rect x="0.5" y="0.5" width="{ff_heli_w - 1}" height="{ff_heli_h - 1}" rx="4" '
        f'fill="none" stroke="{FF_LIGHT_BORDER}" stroke-width="1"/>'
    )
    svgs["ff-apt-helipad.svg"] = svg_doc(
        ff_heli_w,
        ff_heli_h,
        f'  <g clip-path="url(#clip-card)">\n{ff_heli_inner}\n  </g>\n{ff_heli_border}',
        ff_heli_clip,
    )

    svgs["ff-apt-private.svg"] = card_ff_light(
        64,
        32,
        "\n".join(
            [
                ff_apt_circle(18, 16, 8.4, FF_BLUE, letter="R", letter_size=9.8),
                ff_apt_circle(46, 16, 8.4, FF_MAGENTA, letter="R", letter_size=9.8),
            ]
        ),
    )

    svgs["ff-apt-ultralight.svg"] = card_ff_light(
        40,
        32,
        ff_apt_circle(20, 16, 8.6, FF_MAGENTA, letter="UL", letter_size=7.8),
    )

    svgs["ff-apt-gliderport.svg"] = card_ff_light(
        64,
        32,
        "\n".join(
            [
                ff_apt_circle(18, 16, 8.6, FF_MAGENTA, letter="G", letter_size=9.6),
                ff_apt_circle(46, 16, 8.6, FF_MAGENTA, letter="HG", letter_size=7.6),
            ]
        ),
    )

    svgs["ff-apt-balloonport.svg"] = card_ff_light(
        40,
        32,
        ff_apt_circle(20, 16, 8.6, FF_MAGENTA, letter="B", letter_size=9.8),
    )

    svgs["ff-apt-beacon.svg"] = card_ff_light(
        40,
        32,
        ff_star5_filled(20, 16.5, 9.4, 3.8, FF_BLUE),
    )

    return svgs


def build_section_2_diagrams() -> dict[str, str]:
    svgs: dict[str, str] = {}

    # 2a. Diagram Icons — split light/dark chip showing exact theme-aware neutral chart ink!
    def split_diag_icon(icon_name: str, with_twr_label: bool = False) -> str:
        w, h = 64, (36 if with_twr_label else 32)
        ic_sz = 19.0 if with_twr_label else 22.0
        ic_y = 2.5 if with_twr_label else (h - ic_sz) / 2
        inner = [
            f'    <rect x="0" y="0" width="{w / 2:g}" height="{h}" fill="{OAC_LIGHT_BG}"/>',
            f'    <rect x="{w / 2:g}" y="0" width="{w / 2:g}" height="{h}" fill="{OAC_BG}"/>',
            f'    <line x1="{w / 2:g}" y1="0" x2="{w / 2:g}" y2="{h}" stroke="{OAC_BORDER}" stroke-width="1"/>',
            carbon_embedded(icon_name, SLATE12, (w / 2 - ic_sz) / 2, ic_y, ic_sz),
            carbon_embedded(icon_name, SLATE_D11, w / 2 + (w / 2 - ic_sz) / 2, ic_y, ic_sz),
        ]
        if with_twr_label:
            inner.append(txt(w / 4, h - 4.5, "TWR", SLATE12, size=7.2, weight="700"))
            inner.append(txt(3 * w / 4, h - 4.5, "TWR", SLATE_D11, size=7.2, weight="700"))
        clip_def = (
            f'    <clipPath id="clip-card">'
            f'<rect x="1" y="1" width="{w - 2}" height="{h - 2}" rx="3.5"/></clipPath>'
        )
        border = (
            f'  <rect x="0.5" y="0.5" width="{w - 1}" height="{h - 1}" rx="4" '
            f'fill="none" stroke="{CARD_BORDER}" stroke-width="1"/>'
        )
        return svg_doc(
            w,
            h,
            f'  <g clip-path="url(#clip-card)">\n' + "\n".join(inner) + f"\n  </g>\n{border}",
            clip_def,
        )

    svgs["oac-diag-windsock.svg"] = split_diag_icon("diag-windsock")
    svgs["oac-diag-windsock-lit.svg"] = split_diag_icon("diag-windsock-lit")
    svgs["oac-diag-atc-tower.svg"] = split_diag_icon("diag-atc-tower", with_twr_label=True)

    # IAC 9 Diagram Icons
    svgs["iac9-diag-windsock.svg"] = card_white(
        40,
        32,
        "\n".join(
            [
                # Open wind cone on mast + base circle
                f'    <circle cx="13" cy="23.5" r="2.2" fill="none" stroke="{FAA_BLACK}" stroke-width="1.35"/>',
                f'    <line x1="13" y1="7" x2="13" y2="21.3" stroke="{FAA_BLACK}" stroke-width="1.5"/>',
                f'    <polygon points="13,8 30,11 30,15 13,18" fill="none" stroke="{FAA_BLACK}" stroke-width="1.35" stroke-linejoin="miter"/>',
                f'    <line x1="19" y1="9.1" x2="19" y2="16.9" stroke="{FAA_BLACK}" stroke-width="1.0"/>',
                f'    <line x1="25" y1="10.1" x2="25" y2="15.9" stroke="{FAA_BLACK}" stroke-width="1.0"/>',
            ]
        ),
    )

    # Lighted IAC 9 windsock: solid black wind cone w/ radiating light ticks
    rays: list[str] = []
    for deg in (-150, -115, -80, -45, -10, 145):
        rad = math.radians(deg)
        x1, y1 = 13 + 3.8 * math.cos(rad), 11 + 3.8 * math.sin(rad)
        x2, y2 = 13 + 6.8 * math.cos(rad), 11 + 6.8 * math.sin(rad)
        rays.append(
            f'    <line x1="{x1:.2f}" y1="{y1:.2f}" x2="{x2:.2f}" y2="{y2:.2f}" '
            f'stroke="{FAA_BLACK}" stroke-width="1.15" stroke-linecap="round"/>'
        )
    svgs["iac9-diag-windsock-lit.svg"] = card_white(
        40,
        32,
        "\n".join(
            [
                f'    <circle cx="13" cy="25.2" r="2.0" fill="{FAA_BLACK}"/>',
                f'    <line x1="13" y1="11" x2="13" y2="24" stroke="{FAA_BLACK}" stroke-width="1.5"/>',
                f'    <polygon points="13,12 30,15 30,19 13,22" fill="{FAA_BLACK}"/>',
                *rays,
            ]
        ),
    )

    svgs["iac9-diag-atc-tower.svg"] = card_white(
        56,
        32,
        "\n".join(
            [
                f'    <rect x="11" y="12.5" width="7" height="7" fill="{FAA_BLACK}"/>',
                txt(36.5, 19.2, "TWR", FAA_BLACK, size=9.5, weight="700"),
            ]
        ),
    )

    # 2b. Surface Layers & Markings (72x28 swatches)
    # 1. Aprons & Taxiways
    svgs["oac-surf-aprons.svg"] = card_dark(
        72,
        28,
        "\n".join(
            [
                f'    <rect x="1" y="1" width="70" height="26" fill="{OAC_HS_CASING}"/>',
                # Underlay casing outline beneath opaque apron + taxiway (zero seam!)
                f'    <path d="M8 22 V6 H38 V12 H64 V19 H38 V22 Z" fill="none" stroke="#626984" stroke-width="2.6" stroke-linejoin="round"/>',
                f'    <rect x="8" y="6" width="30" height="16" fill="#262a38"/>',
                f'    <rect x="38" y="12" width="26" height="7" fill="#3a3f54"/>',
            ]
        ),
    )

    hatch_iac9 = (
        '    <pattern id="pat-nonmov" width="5" height="5" patternUnits="userSpaceOnUse" patternTransform="rotate(45)">'
        f'<line x1="0" y1="0" x2="0" y2="5" stroke="{FAA_BLACK}" stroke-width="0.9" stroke-opacity="0.55"/>'
        "</pattern>"
    )
    svgs["iac9-surf-aprons.svg"] = card_white(
        72,
        28,
        "\n".join(
            [
                f'    <rect x="7" y="5" width="28" height="18" fill="{IAC9_GRAY}" stroke="{FAA_BLACK}" stroke-width="0.8"/>',
                f'    <rect x="37" y="5" width="28" height="18" fill="{IAC9_GRAY}"/>',
                f'    <rect x="37" y="5" width="28" height="18" fill="url(#pat-nonmov)" stroke="{FAA_BLACK}" stroke-width="0.8" stroke-dasharray="3 2"/>',
            ]
        ),
        defs=hatch_iac9,
    )

    # 2. Stopways / Blastpads
    svgs["oac-surf-stopways.svg"] = card_dark(
        72,
        28,
        "\n".join(
            [
                f'    <rect x="6" y="7" width="32" height="14" fill="{OAC_RUNWAY}" stroke="{OAC_RUNWAY_OUTLINE}" stroke-width="1"/>',
                f'    <line x1="35" y1="9" x2="35" y2="19" stroke="{OAC_MARKING}" stroke-width="1.2"/>',
                f'    <rect x="38" y="7" width="28" height="14" fill="{OAC_STOPWAY}" stroke="{OAC_STOPWAY_OUTLINE}" stroke-width="1.2"/>',
            ]
        ),
    )

    chevrons = " ".join(f"M{x} 8.5 L{x + 5.5} 14 L{x} 19.5" for x in (39, 46, 53, 60))
    svgs["iac9-surf-stopways.svg"] = card_white(
        72,
        28,
        "\n".join(
            [
                f'    <rect x="6" y="7" width="30" height="14" fill="{FAA_BLACK}"/>',
                f'    <rect x="36" y="7" width="30" height="14" fill="{IAC9_GRAY}" stroke="{FAA_BLACK}" stroke-width="0.9"/>',
                f'    <path d="{chevrons}" fill="none" stroke="{FAA_BLACK}" stroke-width="1.35" stroke-linejoin="miter"/>',
            ]
        ),
    )

    # 3. Helipads
    svgs["oac-surf-helipads.svg"] = card_dark(
        72,
        28,
        "\n".join(
            [
                f'    <rect x="26" y="4" width="20" height="20" rx="2" fill="{SLATE_D11}" fill-opacity="0.22" stroke="{SLATE_D11}" stroke-width="1.4"/>',
                txt(36, 17.8, "H", SLATE_D11, size=11, weight="700"),
            ]
        ),
    )

    svgs["iac9-surf-helipads.svg"] = card_white(
        72,
        28,
        "\n".join(
            [
                faa_apt_open(28, 14, 8.8, FAA_BLACK, letter="H", sw=1.45),
                txt(49, 17.2, "H1", FAA_BLACK, size=9.0, weight="700"),
            ]
        ),
    )

    # 4. Runways & Labels
    svgs["oac-surf-runways.svg"] = card_dark(
        72,
        28,
        "\n".join(
            [
                f'    <rect x="6" y="7" width="60" height="14" fill="{OAC_RUNWAY}" stroke="{OAC_RUNWAY_OUTLINE}" stroke-width="1"/>',
                # Threshold piano keys at left end
                f'    <path d="M9 9.5H15 M9 12.2H15 M9 15.8H15 M9 18.5H15" stroke="{OAC_MARKING}" stroke-width="1.15"/>',
                # Runway designator offset past piano keys
                txt(30, 17.2, "28R", OAC_MARKING, size=8.6, weight="700"),
                f'    <line x1="45" y1="14" x2="62" y2="14" stroke="{OAC_MARKING}" stroke-width="1.2" stroke-dasharray="5 3"/>',
            ]
        ),
    )

    svgs["iac9-surf-runways.svg"] = card_white(
        72,
        28,
        "\n".join(
            [
                # Paved solid black strip + 28R
                f'    <rect x="5" y="4.5" width="38" height="7.5" fill="{FAA_BLACK}"/>',
                txt(55.5, 11.2, "28R", FAA_BLACK, size=7.8, weight="700"),
                # Closed runway open outline w/ X (bottom-left)
                f'    <rect x="5" y="16" width="28" height="7.2" fill="none" stroke="{FAA_BLACK}" stroke-width="1.0"/>',
                f'    <path d="M16 17.4 L22 21.8 M22 17.4 L16 21.8" stroke="{FAA_BLACK}" stroke-width="1.25"/>',
                # Water dashed outline (bottom-right)
                f'    <rect x="39" y="16" width="28" height="7.2" fill="none" stroke="{FAA_BLACK}" stroke-width="1.0" stroke-dasharray="3.5 2"/>',
            ]
        ),
    )

    # 5. Procedural Runway Markings
    svgs["oac-surf-rwy-markings.svg"] = card_dark(
        72,
        28,
        "\n".join(
            [
                f'    <rect x="4" y="4" width="64" height="20" fill="{OAC_RUNWAY}" stroke="{OAC_RUNWAY_OUTLINE}" stroke-width="0.9"/>',
                # Edge stripes
                f'    <line x1="6" y1="6.2" x2="66" y2="6.2" stroke="{OAC_MARKING}" stroke-width="0.9" stroke-opacity="0.88"/>',
                f'    <line x1="6" y1="21.8" x2="66" y2="21.8" stroke="{OAC_MARKING}" stroke-width="0.9" stroke-opacity="0.88"/>',
                # Piano keys
                f'    <path d="M7.5 8.5H14.5 M7.5 11.2H14.5 M7.5 16.8H14.5 M7.5 19.5H14.5" stroke="{OAC_MARKING}" stroke-width="1.35"/>',
                # TDZ bar pairs (3 -> 2)
                f'    <path d="M20 8.8H26 M20 10.8H26 M20 17.2H26 M20 19.2H26" stroke="{OAC_MARKING}" stroke-width="1.15"/>',
                # Aiming points
                f'    <rect x="32" y="8.4" width="11" height="3.2" fill="{OAC_MARKING}"/>',
                f'    <rect x="32" y="16.4" width="11" height="3.2" fill="{OAC_MARKING}"/>',
                # TDZ 2-bar pair
                f'    <path d="M49 9.2H54.5 M49 18.8H54.5" stroke="{OAC_MARKING}" stroke-width="1.2"/>',
                # Dashed centerline
                f'    <line x1="18" y1="14" x2="65" y2="14" stroke="{OAC_MARKING}" stroke-width="1.25" stroke-dasharray="5.5 3.5"/>',
            ]
        ),
    )

    svgs["iac9-surf-rwy-markings.svg"] = card_white(
        72,
        28,
        f'    <rect x="6" y="7" width="60" height="14" fill="{FAA_BLACK}"/>',
    )

    # 6. Taxiway Centerlines & Pills
    svgs["oac-surf-twy-centerlines.svg"] = card_dark(
        72,
        28,
        "\n".join(
            [
                f'    <rect x="5" y="6" width="62" height="16" fill="{OAC_TAXIWAY}" stroke="{OAC_SURF_OUTLINE}" stroke-width="0.9"/>',
                # Solid taxiway centerline + dashed taxilane branch
                f'    <line x1="7" y1="14" x2="43" y2="14" stroke="{OAC_TWY_CL}" stroke-width="1.35"/>',
                f'    <line x1="43" y1="14" x2="65" y2="14" stroke="{OAC_TWY_CL}" stroke-width="1.0" stroke-dasharray="3 2"/>',
                # Bordered 9-slice taxiway pill
                f'    <rect x="17" y="7.5" width="15" height="13" rx="3" fill="{OAC_TWY_PILL_BG}" stroke="{OAC_TWY_PILL_BORDER}" stroke-width="1.2"/>',
                txt(24.5, 17.2, "A", OAC_TWY_PILL_TEXT, size=9.2, weight="700"),
            ]
        ),
    )

    svgs["iac9-surf-twy-centerlines.svg"] = card_white(
        72,
        28,
        "\n".join(
            [
                f'    <rect x="6" y="7" width="60" height="14" fill="{IAC9_GRAY}" stroke="{FAA_BLACK}" stroke-width="0.7"/>',
                txt(23, 17.2, "A", FAA_BLACK, size=9.5, weight="700"),
                txt(49, 16.5, "M", FAA_BLACK, size=9.5, weight="700"),
                f'    <line x1="44.2" y1="18.3" x2="53.8" y2="18.3" stroke="{FAA_BLACK}" stroke-width="1.15"/>',
            ]
        ),
    )

    # 7. Hold-Short Lines (Pattern A: 2 solid taxiway side + 2 dashed runway side)
    svgs["oac-surf-hold-short.svg"] = card_dark(
        72,
        28,
        "\n".join(
            [
                f'    <rect x="6" y="5" width="60" height="18" fill="{OAC_TAXIWAY}"/>',
                f'    <rect x="10" y="7.2" width="52" height="13.6" rx="1" fill="{OAC_HS_CASING}"/>',
                # 2 dashed bars (runway side, top) + 2 solid bars (taxiway side, bottom)
                f'    <line x1="12" y1="9.6" x2="60" y2="9.6" stroke="{OAC_HS_BAR}" stroke-width="1.35" stroke-dasharray="5 3"/>',
                f'    <line x1="12" y1="12.4" x2="60" y2="12.4" stroke="{OAC_HS_BAR}" stroke-width="1.35" stroke-dasharray="5 3"/>',
                f'    <line x1="12" y1="15.6" x2="60" y2="15.6" stroke="{OAC_HS_BAR}" stroke-width="1.35"/>',
                f'    <line x1="12" y1="18.4" x2="60" y2="18.4" stroke="{OAC_HS_BAR}" stroke-width="1.35"/>',
            ]
        ),
    )

    svgs["iac9-surf-hold-short.svg"] = card_white(
        72,
        28,
        "\n".join(
            [
                f'    <rect x="6" y="5" width="60" height="18" fill="{IAC9_GRAY}"/>',
                f'    <line x1="10" y1="9.8" x2="39" y2="9.8" stroke="{FAA_BLACK}" stroke-width="1.25" stroke-dasharray="4 2.5"/>',
                f'    <line x1="10" y1="12.3" x2="39" y2="12.3" stroke="{FAA_BLACK}" stroke-width="1.25" stroke-dasharray="4 2.5"/>',
                f'    <line x1="10" y1="15.3" x2="39" y2="15.3" stroke="{FAA_BLACK}" stroke-width="1.25"/>',
                f'    <line x1="10" y1="17.8" x2="39" y2="17.8" stroke="{FAA_BLACK}" stroke-width="1.25"/>',
                txt(53.5, 16.6, "HOLD", FAA_BLACK, size=7.2, weight="700"),
            ]
        ),
    )

    # 8. Gates & Jetbridges
    svgs["oac-surf-gates.svg"] = card_dark(
        72,
        28,
        "\n".join(
            [
                f'    <rect x="6" y="4" width="60" height="20" fill="{OAC_APRON}"/>',
                # Terminal footprint on left
                f'    <rect x="6" y="6" width="16" height="16" fill="#2b3040" stroke="{OAC_SURF_OUTLINE}" stroke-width="0.9"/>',
                # Jetbridge stroke to stand dot
                f'    <line x1="22" y1="14" x2="42" y2="14" stroke="{OAC_JETBRIDGE}" stroke-width="2.0"/>',
                f'    <circle cx="43" cy="14" r="3.4" fill="{OAC_GATE_FILL}" stroke="{OAC_GATE_STROKE}" stroke-width="1.1"/>',
                txt(56, 17.2, "B4", OAC_GATE_FILL, size=8.6, weight="700"),
            ]
        ),
    )

    svgs["iac9-surf-gates.svg"] = card_white(
        72,
        28,
        "\n".join(
            [
                f'    <rect x="10" y="6" width="52" height="16" fill="{FAA_BLACK_15}" stroke="{FAA_BLACK}" stroke-width="0.9"/>',
                txt(36, 16.8, "TERMINAL", FAA_BLACK, size=7.5, weight="700"),
            ]
        ),
    )

    # 9. Hot Spots
    svgs["oac-surf-hotspots.svg"] = card_dark(
        72,
        28,
        "\n".join(
            [
                f'    <ellipse cx="36" cy="14" rx="22" ry="10.5" fill="{AMBER9}" fill-opacity="0.14" '
                f'stroke="{AMBER9}" stroke-width="1.8" stroke-dasharray="3.5 2.2"/>',
                txt(36, 17.2, "HS 1", AMBER_D11, size=9.0, weight="700"),
            ]
        ),
    )

    svgs["iac9-surf-hotspots.svg"] = card_white(
        72,
        28,
        "\n".join(
            [
                f'    <circle cx="20" cy="14" r="8.2" fill="none" stroke="{IAC9_HOTSPOT}" stroke-width="1.6"/>',
                f'    <line x1="28.2" y1="14" x2="38" y2="14" stroke="{IAC9_HOTSPOT}" stroke-width="1.2"/>',
                f'    <rect x="38" y="7.5" width="26" height="13" fill="#ffffff" stroke="{IAC9_HOTSPOT}" stroke-width="1.4"/>',
                txt(51, 17.0, "HS 1", IAC9_HOTSPOT, size=8.6, weight="700"),
            ]
        ),
    )

    # 2c. Procedural Runway Marking Tiers (124x26 swatches on dark canvas)
    def rwy_tier_svg(tier: str) -> str:
        w, h = 124, 26
        parts = [
            f'    <rect x="4" y="4" width="116" height="18" fill="{OAC_RUNWAY}" stroke="{OAC_RUNWAY_OUTLINE}" stroke-width="0.9"/>'
        ]
        if tier in ("bsc", "npi", "pir"):
            if tier == "bsc":
                # Displaced threshold bar + arrowheads/shafts on left, then dashed centerline
                parts.append(
                    f'    <line x1="10" y1="13" x2="18" y2="13" stroke="{OAC_MARKING}" stroke-width="1.2"/>'
                )
                parts.append(
                    f'    <polygon points="22.5,13 17.5,10.5 17.5,15.5" fill="{OAC_MARKING}"/>'
                )
                parts.append(
                    f'    <line x1="26" y1="5.2" x2="26" y2="20.8" stroke="{OAC_MARKING}" stroke-width="1.9"/>'
                )
                parts.append(
                    f'    <line x1="33" y1="13" x2="115" y2="13" stroke="{OAC_MARKING}" stroke-width="1.2" stroke-dasharray="6.5 4.5"/>'
                )
            else:
                # Edge stripes
                parts.append(
                    f'    <line x1="6" y1="5.8" x2="118" y2="5.8" stroke="{OAC_MARKING}" stroke-width="0.9" stroke-opacity="0.88"/>'
                )
                parts.append(
                    f'    <line x1="6" y1="20.2" x2="118" y2="20.2" stroke="{OAC_MARKING}" stroke-width="0.9" stroke-opacity="0.88"/>'
                )
                # Piano keys
                parts.append(
                    f'    <path d="M8 7.8H16 M8 10.3H16 M8 15.7H16 M8 18.2H16" stroke="{OAC_MARKING}" stroke-width="1.35"/>'
                )
                # Dashed centerline
                parts.append(
                    f'    <line x1="22" y1="13" x2="116" y2="13" stroke="{OAC_MARKING}" stroke-width="1.2" stroke-dasharray="6.5 4.5"/>'
                )
                # Aiming points (1,020 ft slot)
                parts.append(
                    f'    <rect x="44" y="7.8" width="12" height="2.8" fill="{OAC_MARKING}"/>'
                )
                parts.append(
                    f'    <rect x="44" y="15.4" width="12" height="2.8" fill="{OAC_MARKING}"/>'
                )
            if tier == "pir":
                # TDZ bar pairs: 3 before aiming point, then 2, 2, 1, 1 after aiming point
                parts.append(
                    f'    <path d="M25 7.5H32 M25 9.2H32 M25 10.9H32 M25 15.1H32 M25 16.8H32 M25 18.5H32" stroke="{OAC_MARKING}" stroke-width="0.95"/>'
                )
                parts.append(
                    f'    <path d="M63 8.0H69 M63 9.9H69 M63 16.1H69 M63 18.0H69" stroke="{OAC_MARKING}" stroke-width="0.95"/>'
                )
                parts.append(
                    f'    <path d="M77 8.0H83 M77 9.9H83 M77 16.1H83 M77 18.0H83" stroke="{OAC_MARKING}" stroke-width="0.95"/>'
                )
                parts.append(
                    f'    <path d="M91 8.8H97 M91 17.2H97" stroke="{OAC_MARKING}" stroke-width="1.15"/>'
                )
                parts.append(
                    f'    <path d="M104 8.8H110 M104 17.2H110" stroke="{OAC_MARKING}" stroke-width="1.15"/>'
                )
        return card_dark(w, h, "\n".join(parts))

    for t in ("none", "bsc", "npi", "pir"):
        svgs[f"oac-rwy-tier-{t}.svg"] = rwy_tier_svg(t)

    # ForeFlight Digital — Enhanced Airport Diagrams (v18.6)
    svgs["ff-diag-windsock.svg"] = card_ff_light(
        40,
        32,
        f'    <circle cx="20" cy="16" r="7.2" fill="{FF_CYAN}" stroke="{FF_BLACK}" stroke-width="1.45"/>',
    )

    ff_twr_rays: list[str] = []
    for deg in (-145, -115, -90, -65, -35):
        rad = math.radians(deg)
        x1, y1 = 46 + 2.6 * math.cos(rad), 11.5 + 2.6 * math.sin(rad)
        x2, y2 = 46 + 6.0 * math.cos(rad), 11.5 + 6.0 * math.sin(rad)
        ff_twr_rays.append(
            f'    <line x1="{x1:.2f}" y1="{y1:.2f}" x2="{x2:.2f}" y2="{y2:.2f}" '
            f'stroke="{FF_BLACK}" stroke-width="1.15" stroke-linecap="round"/>'
        )
    svgs["ff-diag-atc-tower.svg"] = card_ff_light(
        64,
        32,
        "\n".join(
            [
                # Unlit ATC tower: white square, black border, black T
                f'    <rect x="11" y="9" width="14" height="14" fill="#ffffff" stroke="{FF_BLACK}" stroke-width="1.4"/>',
                txt(18, 19.6, "T", FF_BLACK, size=10.2, weight="700"),
                # Lit ATC tower: antenna/rays above white square T
                f'    <line x1="46" y1="11.5" x2="46" y2="14" stroke="{FF_BLACK}" stroke-width="1.35"/>',
                *ff_twr_rays,
                f'    <rect x="39" y="14" width="14" height="14" fill="#ffffff" stroke="{FF_BLACK}" stroke-width="1.4"/>',
                txt(46, 24.6, "T", FF_BLACK, size=10.2, weight="700"),
            ]
        ),
    )

    # Aprons & Taxiways: light-gray aprons + medium-gray taxiways + dark-gray building footprints
    svgs["ff-surf-aprons.svg"] = card_ff_light(
        72,
        28,
        "\n".join(
            [
                f'    <rect x="6" y="5" width="32" height="18" fill="{FF_APRON}" stroke="#b8c2ce" stroke-width="0.8"/>',
                f'    <rect x="38" y="11" width="28" height="7" fill="{FF_TAXIWAY_LIGHT}" stroke="#8792a1" stroke-width="0.8"/>',
                f'    <rect x="9" y="7.5" width="13" height="8" fill="{FF_BUILDING}" stroke="#3f4754" stroke-width="0.8"/>',
                f'    <rect x="24" y="7.5" width="8" height="5.5" fill="{FF_BUILDING}" stroke="#3f4754" stroke-width="0.8"/>',
            ]
        ),
    )

    # Helipads: cyan square, black border, black H
    svgs["ff-surf-helipads.svg"] = card_ff_light(
        72,
        28,
        "\n".join(
            [
                f'    <rect x="27" y="5" width="18" height="18" rx="1.6" fill="{FF_CYAN}" stroke="{FF_BLACK}" stroke-width="1.4"/>',
                txt(36, 17.8, "H", FF_BLACK, size=11.0, weight="700"),
            ]
        ),
    )

    # Runways & Labels: dark charcoal asphalt w/ white threshold, centerline, designator (16R)
    svgs["ff-surf-runways.svg"] = card_ff_light(
        72,
        28,
        "\n".join(
            [
                f'    <rect x="6" y="7" width="60" height="14" fill="{FF_CHARCOAL}" stroke="#1a1e26" stroke-width="0.8"/>',
                f'    <path d="M9 9.5H15 M9 12.2H15 M9 15.8H15 M9 18.5H15" stroke="#ffffff" stroke-width="1.15"/>',
                txt(30, 17.2, "16R", "#ffffff", size=8.6, weight="700"),
                f'    <line x1="45" y1="14" x2="62" y2="14" stroke="#ffffff" stroke-width="1.2" stroke-dasharray="5 3"/>',
            ]
        ),
    )

    # Procedural Runway Markings: white piano keys, dashed centerline, aiming/TDZ markings
    svgs["ff-surf-rwy-markings.svg"] = card_ff_light(
        72,
        28,
        "\n".join(
            [
                f'    <rect x="4" y="4" width="64" height="20" fill="{FF_CHARCOAL}" stroke="#1a1e26" stroke-width="0.8"/>',
                f'    <line x1="6" y1="6.2" x2="66" y2="6.2" stroke="#ffffff" stroke-width="0.85" stroke-opacity="0.85"/>',
                f'    <line x1="6" y1="21.8" x2="66" y2="21.8" stroke="#ffffff" stroke-width="0.85" stroke-opacity="0.85"/>',
                f'    <path d="M7.5 8.5H14.5 M7.5 11.2H14.5 M7.5 16.8H14.5 M7.5 19.5H14.5" stroke="#ffffff" stroke-width="1.35"/>',
                f'    <path d="M20 8.8H26 M20 10.8H26 M20 17.2H26 M20 19.2H26" stroke="#ffffff" stroke-width="1.15"/>',
                f'    <rect x="32" y="8.4" width="11" height="3.2" fill="#ffffff"/>',
                f'    <rect x="32" y="16.4" width="11" height="3.2" fill="#ffffff"/>',
                f'    <path d="M49 9.2H54.5 M49 18.8H54.5" stroke="#ffffff" stroke-width="1.2"/>',
                f'    <line x1="18" y1="14" x2="65" y2="14" stroke="#ffffff" stroke-width="1.25" stroke-dasharray="5.5 3.5"/>',
            ]
        ),
    )

    # Taxiway Centerlines & Pills: solid yellow centerlines + dark-charcoal rounded pills w/ bold yellow text (A, A1)
    svgs["ff-surf-twy-centerlines.svg"] = card_ff_light(
        72,
        28,
        "\n".join(
            [
                f'    <rect x="5" y="6" width="62" height="16" fill="{FF_TAXIWAY}" stroke="#5f6978" stroke-width="0.8"/>',
                f'    <line x1="7" y1="14" x2="65" y2="14" stroke="{FF_YELLOW_BRIGHT}" stroke-width="1.6"/>',
                f'    <rect x="13" y="8" width="14" height="12" rx="3" fill="{FF_CHARCOAL}" stroke="#11141a" stroke-width="0.9"/>',
                txt(20, 17.0, "A", FF_YELLOW, size=8.6, weight="700"),
                f'    <rect x="38" y="8" width="20" height="12" rx="3" fill="{FF_CHARCOAL}" stroke="#11141a" stroke-width="0.9"/>',
                txt(48, 17.0, "A1", FF_YELLOW, size=8.4, weight="700"),
            ]
        ),
    )

    # Hold-Short Lines: yellow 2-solid + 2-dashed bars + yellow surface-painted IDs
    svgs["ff-surf-hold-short.svg"] = card_ff_light(
        72,
        28,
        "\n".join(
            [
                f'    <rect x="5" y="5" width="62" height="18" fill="#6b7584" stroke="#515a68" stroke-width="0.8"/>',
                f'    <line x1="9" y1="9.6" x2="39" y2="9.6" stroke="{FF_YELLOW_BRIGHT}" stroke-width="1.35" stroke-dasharray="4.2 2.4"/>',
                f'    <line x1="9" y1="12.3" x2="39" y2="12.3" stroke="{FF_YELLOW_BRIGHT}" stroke-width="1.35" stroke-dasharray="4.2 2.4"/>',
                f'    <line x1="9" y1="15.3" x2="39" y2="15.3" stroke="{FF_YELLOW_BRIGHT}" stroke-width="1.35"/>',
                f'    <line x1="9" y1="18.0" x2="39" y2="18.0" stroke="{FF_YELLOW_BRIGHT}" stroke-width="1.35"/>',
                txt(53.5, 17.0, "16R", FF_YELLOW_BRIGHT, size=8.4, weight="700"),
            ]
        ),
    )

    # Hot Spots: translucent orange fill w/ solid orange outline
    svgs["ff-surf-hotspots.svg"] = card_ff_light(
        72,
        28,
        "\n".join(
            [
                f'    <rect x="6" y="10.5" width="60" height="7" fill="{FF_APRON}"/>',
                f'    <rect x="32.5" y="3" width="7" height="22" fill="{FF_APRON}"/>',
                f'    <ellipse cx="36" cy="14" rx="20" ry="9.5" fill="{FF_ORANGE}" fill-opacity="0.26" stroke="{FF_ORANGE}" stroke-width="1.8"/>',
            ]
        ),
    )

    return svgs


def build_section_3_airspace() -> dict[str, str]:
    svgs: dict[str, str] = {}

    # 1. Class B
    svgs["oac-airspace-b.svg"] = card_dark(
        72,
        32,
        "\n".join(
            [
                f'    <path d="M8 25 V9 H64" fill="none" stroke="{VIOLET9}" stroke-width="7" stroke-opacity="0.22" transform="translate(3.5, 3.5)"/>',
                f'    <path d="M8 25 V9 H64" fill="none" stroke="{VIOLET9}" stroke-width="1.5"/>',
                oac_badge(53, 14, "B", VIOLET9),
            ]
        ),
    )

    svgs["vfr-airspace-b.svg"] = card_white(
        72,
        32,
        "\n".join(
            [
                # Outer ring + inner core ring on left, altitude fraction cleanly in middle shelf
                f'    <path d="M5 30 A56 26 0 0 1 67 8" fill="none" stroke="{FAA_BLUE}" stroke-width="1.8"/>',
                f'    <path d="M5 30 A24 20 0 0 1 28 15" fill="none" stroke="{FAA_BLUE}" stroke-width="1.35"/>',
                txt(48, 17.5, "100", FAA_BLUE, size=8.0, weight="700"),
                f'    <line x1="41" y1="19.2" x2="55" y2="19.2" stroke="{FAA_BLUE}" stroke-width="1.05"/>',
                txt(48, 27.0, "30", FAA_BLUE, size=8.0, weight="700"),
            ]
        ),
    )

    svgs["ifr-airspace-b.svg"] = card_white(
        72,
        32,
        "\n".join(
            [
                f'    <rect x="9" y="6" width="54" height="20" rx="10" fill="{FAA_BLUE_SCREEN}" stroke="{FAA_BLUE}" stroke-width="1.5"/>',
                txt(36, 19.2, "CLASS B", FAA_BLUE, size=7.8, weight="700"),
            ]
        ),
    )

    # 2. Class C
    svgs["oac-airspace-c.svg"] = card_dark(
        72,
        32,
        "\n".join(
            [
                f'    <path d="M8 25 V9 H64" fill="none" stroke="{CRIMSON9}" stroke-width="7" stroke-opacity="0.22" transform="translate(3.5, 3.5)"/>',
                f'    <path d="M8 25 V9 H64" fill="none" stroke="{CRIMSON9}" stroke-width="1.5"/>',
                oac_badge(53, 14, "C", CRIMSON9),
            ]
        ),
    )

    svgs["vfr-airspace-c.svg"] = card_white(
        72,
        32,
        "\n".join(
            [
                f'    <path d="M5 30 A56 26 0 0 1 67 8" fill="none" stroke="{FAA_MAGENTA}" stroke-width="1.8"/>',
                f'    <path d="M5 30 A24 20 0 0 1 28 15" fill="none" stroke="{FAA_MAGENTA}" stroke-width="1.35"/>',
                txt(48, 17.5, "41", FAA_MAGENTA, size=8.0, weight="700"),
                f'    <line x1="42" y1="19.2" x2="54" y2="19.2" stroke="{FAA_MAGENTA}" stroke-width="1.05"/>',
                txt(48, 27.0, "12", FAA_MAGENTA, size=8.0, weight="700"),
            ]
        ),
    )

    svgs["ifr-airspace-c.svg"] = card_white(
        72,
        32,
        "\n".join(
            [
                f'    <rect x="9" y="6" width="54" height="20" rx="10" fill="{FAA_BLUE_SCREEN}" stroke="{FAA_BLUE}" stroke-width="1.4" stroke-dasharray="4 2.5"/>',
                f'    <rect x="29.5" y="9.5" width="13" height="13" fill="#ffffff" stroke="{FAA_BLUE}" stroke-width="1.3"/>',
                txt(36, 19.1, "C", FAA_BLUE, size=9.2, weight="700"),
            ]
        ),
    )

    # 3. Class D
    svgs["oac-airspace-d.svg"] = card_dark(
        72,
        32,
        "\n".join(
            [
                f'    <rect x="10" y="6" width="38" height="20" rx="10" fill="{INDIGO9}" fill-opacity="0.14" stroke="{INDIGO9}" stroke-width="1.5" stroke-dasharray="4.5 3.5"/>',
                oac_badge(53, 10, "D", INDIGO9),
            ]
        ),
    )

    svgs["vfr-airspace-d.svg"] = card_white(
        72,
        32,
        "\n".join(
            [
                f'    <rect x="8" y="5.5" width="56" height="21" rx="10.5" fill="none" stroke="{FAA_BLUE}" stroke-width="1.5" stroke-dasharray="4.5 3"/>',
                # Dashed ceiling box [25]
                f'    <rect x="24.5" y="10" width="23" height="12" fill="#ffffff" stroke="{FAA_BLUE}" stroke-width="1.1" stroke-dasharray="2.2 1.4"/>',
                txt(36, 19.0, "25", FAA_BLUE, size=8.5, weight="700"),
            ]
        ),
    )

    svgs["ifr-airspace-d.svg"] = card_white(
        72,
        32,
        "\n".join(
            [
                faa_apt_open(22, 16, 6.5, FAA_GREEN, ticks=True, sw=1.4),
                f'    <rect x="39" y="9.5" width="14" height="13" fill="#ffffff" stroke="{FAA_BLUE}" stroke-width="1.3"/>',
                txt(46, 19.1, "D", FAA_BLUE, size=9.2, weight="700"),
            ]
        ),
    )

    # 4. SUA / MOA
    sua_defs = "\n".join(
        [
            '    <pattern id="pat-sua-prw" width="5" height="5" patternUnits="userSpaceOnUse">',
            f'      <rect width="5" height="5" fill="{SKY9}" fill-opacity="0.08"/>',
            f'      <path d="M-1.5 1.5L1.5 -1.5 M-1.5 6.5L6.5 -1.5 M3.5 6.5L6.5 3.5" stroke="{SKY9}" stroke-width="1.05" stroke-opacity="0.65"/>',
            "    </pattern>",
            '    <pattern id="pat-sua-moa" width="5" height="5" patternUnits="userSpaceOnUse">',
            f'      <rect width="5" height="5" fill="{GOLD9}" fill-opacity="0.08"/>',
            f'      <path d="M-1.5 1.5L1.5 -1.5 M-1.5 6.5L6.5 -1.5 M3.5 6.5L6.5 3.5" stroke="{GOLD9}" stroke-width="1.05" stroke-opacity="0.65"/>',
            "    </pattern>",
            '    <pattern id="pat-sua-badge" width="4" height="4" patternUnits="userSpaceOnUse">',
            '      <path d="M-1 1L1 -1 M-1 5L5 -1 M3 5L5 3" stroke="#000000" stroke-width="1.05" stroke-opacity="0.16"/>',
            "    </pattern>",
        ]
    )
    svgs["oac-airspace-sua.svg"] = card_dark(
        72,
        32,
        "\n".join(
            [
                # P/R/W (top): sky solid hairline + diagonal pinstriped inner band + R badge
                '    <rect x="6" y="6" width="44" height="6.5" fill="url(#pat-sua-prw)"/>',
                f'    <line x1="6" y1="6" x2="50" y2="6" stroke="{SKY9}" stroke-width="1.3"/>',
                f'    <rect x="54.5" y="3.5" width="11" height="11" rx="2.3" fill="{SKY9}"/>',
                '    <rect x="54.5" y="3.5" width="11" height="11" rx="2.3" fill="url(#pat-sua-badge)"/>',
                txt(60, 11.9, "R", SLATE12, size=7.8, weight="700"),
                # A/MOA (bottom): gold dashed hairline + diagonal pinstriped inner band + M badge
                '    <rect x="6" y="19.5" width="44" height="6.5" fill="url(#pat-sua-moa)"/>',
                f'    <line x1="6" y1="19.5" x2="50" y2="19.5" stroke="{GOLD9}" stroke-width="1.3" stroke-dasharray="4 2.5"/>',
                f'    <rect x="54.5" y="17" width="11" height="11" rx="2.3" fill="{GOLD9}"/>',
                '    <rect x="54.5" y="17" width="11" height="11" rx="2.3" fill="url(#pat-sua-badge)"/>',
                txt(60, 25.4, "M", SLATE12, size=7.6, weight="700"),
            ]
        ),
        defs=sua_defs,
    )

    svgs["vfr-airspace-sua.svg"] = card_white(
        72,
        32,
        "\n".join(
            [
                faa_hatch_line(7, 65, 8, FAA_BLUE, down=True, h=5.0),
                faa_hatch_line(7, 65, 20, FAA_MAGENTA, down=True, h=5.0),
            ]
        ),
    )

    svgs["ifr-airspace-sua.svg"] = card_white(
        72,
        32,
        "\n".join(
            [
                faa_hatch_line(7, 65, 8, FAA_BLUE, down=True, h=5.0),
                faa_hatch_line(7, 65, 20, FAA_BROWN, down=True, h=5.0),
            ]
        ),
    )

    # 5. TRSA
    svgs["oac-airspace-trsa.svg"] = card_dark(
        72,
        32,
        "\n".join(
            [
                f'    <path d="M8 25 V9 H64" fill="none" stroke="{SLATE_D8}" stroke-width="7" stroke-opacity="0.38" transform="translate(3.5, 3.5)"/>',
                f'    <path d="M8 25 V9 H64" fill="none" stroke="{SLATE8}" stroke-width="1.4" stroke-opacity="0.85"/>',
                oac_badge(53, 14, "T", SLATE8, fg=SLATE12),
            ]
        ),
    )

    svgs["vfr-airspace-trsa.svg"] = card_white(
        72,
        32,
        "\n".join(
            [
                f'    <path d="M5 30 A56 26 0 0 1 67 8" fill="none" stroke="{FAA_BLACK_25}" stroke-width="2.0"/>',
                f'    <path d="M5 30 A24 20 0 0 1 28 15" fill="none" stroke="{FAA_BLACK_25}" stroke-width="1.5"/>',
                txt(48, 17.5, "60", FAA_BLACK, size=8.0, weight="700"),
                f'    <line x1="42" y1="19.2" x2="54" y2="19.2" stroke="{FAA_BLACK}" stroke-width="1.05"/>',
                txt(48, 27.0, "16", FAA_BLACK, size=8.0, weight="700"),
            ]
        ),
    )

    # 6. Class E
    svgs["oac-airspace-e.svg"] = card_dark(
        72,
        32,
        "\n".join(
            [
                # Soft vignette band (700'+)
                f'    <line x1="7" y1="10" x2="48" y2="10" stroke="{CRIMSON9}" stroke-width="7.5" stroke-opacity="0.22"/>',
                f'    <line x1="7" y1="6.5" x2="48" y2="6.5" stroke="{CRIMSON9}" stroke-width="1.1" stroke-opacity="0.65"/>',
                # Dashed SFC Class E
                f'    <line x1="7" y1="22.5" x2="48" y2="22.5" stroke="{CRIMSON9}" stroke-width="1.4" stroke-dasharray="6 4"/>',
                oac_badge(53, 10, "E", CRIMSON9),
            ]
        ),
    )

    e_grads = "\n".join(
        [
            '    <linearGradient id="g-e-mag" x1="0" y1="0" x2="0" y2="1">'
            f'<stop offset="0%" stop-color="{FAA_MAGENTA}" stop-opacity="0.72"/>'
            f'<stop offset="100%" stop-color="{FAA_MAGENTA}" stop-opacity="0.0"/>'
            "</linearGradient>",
            '    <linearGradient id="g-e-blue" x1="0" y1="0" x2="0" y2="1">'
            f'<stop offset="0%" stop-color="{FAA_BLUE}" stop-opacity="0.68"/>'
            f'<stop offset="100%" stop-color="{FAA_BLUE}" stop-opacity="0.0"/>'
            "</linearGradient>",
        ]
    )
    svgs["vfr-airspace-e.svg"] = card_white(
        72,
        32,
        "\n".join(
            [
                # 700' magenta vignette (top-left)
                f'    <rect x="6" y="4.5" width="28" height="9" fill="url(#g-e-mag)"/>',
                # 1,200' blue vignette (top-right)
                f'    <rect x="38" y="4.5" width="28" height="9" fill="url(#g-e-blue)"/>',
                # SFC dashed magenta (bottom)
                f'    <line x1="6" y1="23.5" x2="66" y2="23.5" stroke="{FAA_MAGENTA}" stroke-width="1.6" stroke-dasharray="6 4"/>',
            ]
        ),
        defs=e_grads,
    )

    svgs["ifr-airspace-e.svg"] = card_white(
        72,
        32,
        "\n".join(
            [
                f'    <rect x="1" y="1" width="35" height="30" fill="#ffffff"/>',
                f'    <rect x="36" y="1" width="35" height="30" fill="{FAA_BROWN_FILL}"/>',
                f'    <line x1="36" y1="1" x2="36" y2="31" stroke="{FAA_BROWN}" stroke-width="1.1"/>',
                txt(18.5, 19.2, "E", FAA_BLUE, size=10.5, weight="700"),
                txt(53.5, 19.2, "G", FAA_BROWN, size=10.5, weight="700"),
            ]
        ),
    )

    # 7. Parachute Area
    svgs["oac-airspace-pja.svg"] = card_dark(
        72,
        32,
        "\n".join(
            [
                f'    <circle cx="36" cy="16" r="9.2" fill="none" stroke="{PURPLE9}" stroke-width="4.2" stroke-opacity="0.26"/>',
                f'    <circle cx="36" cy="16" r="11.2" fill="none" stroke="{PURPLE9}" stroke-width="1.5" stroke-dasharray="4.2 2.8"/>',
            ]
        ),
    )

    svgs["vfr-airspace-pja.svg"] = card_white(
        72,
        32,
        faa_parachute(36, 15, FAA_MAGENTA),
    )

    # 8. Mode C
    svgs["oac-airspace-mode-c.svg"] = card_dark(
        72,
        32,
        "\n".join(
            [
                f'    <path d="M6 17.5 A48 26 0 0 1 66 17.5" fill="none" stroke="{CRIMSON9}" stroke-width="1.5"/>',
                txt(36, 25.5, "MODE C", CRIMSON_D11, size=7.4, weight="700"),
            ]
        ),
    )

    svgs["vfr-airspace-mode-c.svg"] = card_white(
        72,
        32,
        "\n".join(
            [
                f'    <path d="M6 17.5 A48 26 0 0 1 66 17.5" fill="none" stroke="{FAA_MAGENTA}" stroke-width="1.45"/>',
                txt(36, 25.5, "MODE C", FAA_MAGENTA, size=7.4, weight="700"),
            ]
        ),
    )

    svgs["ifr-airspace-mode-c.svg"] = card_white(
        72,
        32,
        "\n".join(
            [
                f'    <path d="M6 17.5 A48 26 0 0 1 66 17.5" fill="none" stroke="{FAA_BLUE}" stroke-width="1.45"/>',
                txt(36, 25.5, "MODE C", FAA_BLUE, size=7.4, weight="700"),
            ]
        ),
    )

    # ForeFlight Digital airspaces
    svgs["ff-airspace-b.svg"] = card_ff_light(
        72,
        32,
        "\n".join(
            [
                f'    <path d="M5 30 A52 26 0 0 1 39 7.5" fill="none" stroke="{FF_BLUE}" stroke-width="2.5"/>',
                f'    <path d="M5 30 A24 19 0 0 1 28 16" fill="none" stroke="{FF_BLUE}" stroke-width="1.6"/>',
                ff_airspace_stack(53.5, 16, "110", "SFC", FF_BLUE),
            ]
        ),
    )

    svgs["ff-airspace-c.svg"] = card_ff_light(
        72,
        32,
        "\n".join(
            [
                f'    <path d="M5 30 A52 26 0 0 1 39 7.5" fill="none" stroke="{FF_MAGENTA}" stroke-width="1.95"/>',
                f'    <path d="M5 30 A24 19 0 0 1 28 16" fill="none" stroke="{FF_MAGENTA}" stroke-width="1.4"/>',
                ff_airspace_stack(53.5, 16, "45", "SFC", FF_MAGENTA),
            ]
        ),
    )

    svgs["ff-airspace-d.svg"] = card_ff_light(
        72,
        32,
        "\n".join(
            [
                f'    <rect x="7" y="5.5" width="58" height="21" rx="10.5" fill="none" stroke="{FF_BLUE}" stroke-width="1.6" stroke-dasharray="4.5 3"/>',
                f'    <rect x="24" y="10" width="24" height="12" rx="2" fill="#ffffff"/>',
                txt(36, 19.2, "[45]", FF_BLUE, size=8.8, weight="700"),
            ]
        ),
    )

    svgs["ff-airspace-sua.svg"] = card_ff_light(
        72,
        32,
        "\n".join(
            [
                # P/R: orange border + orange diagonal hatch
                faa_hatch_line(7, 65, 4.8, FF_ORANGE, down=True, h=4.2),
                # W: blue border + blue diagonal hatch
                faa_hatch_line(7, 65, 13.8, FF_BLUE, down=True, h=4.2),
                # A/MOA: magenta border + magenta diagonal hatch
                faa_hatch_line(7, 65, 22.8, FF_MAGENTA, down=True, h=4.2),
            ]
        ),
    )

    svgs["ff-airspace-trsa.svg"] = card_ff_light(
        72,
        32,
        "\n".join(
            [
                f'    <path d="M5 30 A56 26 0 0 1 67 8" fill="none" stroke="{FF_GRAY_LINE}" stroke-width="2.0"/>',
                f'    <path d="M5 30 A26 20 0 0 1 32 14" fill="none" stroke="{FF_GRAY_LINE}" stroke-width="1.5"/>',
            ]
        ),
    )

    svgs["ff-airspace-e.svg"] = card_ff_light(
        72,
        32,
        f'    <line x1="7" y1="16" x2="65" y2="16" stroke="{FF_MAGENTA}" stroke-width="1.75" stroke-dasharray="6 4"/>',
    )

    svgs["ff-airspace-pja.svg"] = card_ff_light(
        72,
        32,
        f'    <circle cx="36" cy="16" r="10.8" fill="none" stroke="{FF_OLIVE}" stroke-width="1.75" stroke-dasharray="4.2 2.8"/>',
    )

    svgs["ff-airspace-mode-c.svg"] = card_ff_light(
        72,
        32,
        f'    <circle cx="36" cy="16" r="11.2" fill="none" stroke="{FF_MAGENTA}" stroke-width="1.2"/>',
    )

    return svgs


def build_section_4_airways() -> dict[str, str]:
    svgs: dict[str, str] = {}

    def oac_airway_pair(top_id: str, bot_id: str) -> str:
        return card_dark(
            76,
            32,
            "\n".join(
                [
                    # RNAV blue9 line + blueDark8 pill
                    f'    <line x1="6" y1="9" x2="70" y2="9" stroke="{BLUE9}" stroke-width="2.0" stroke-opacity="0.85"/>',
                    f'    <rect x="23" y="3" width="30" height="12" rx="3" fill="{BLUE_D8}"/>',
                    txt(38, 11.7, top_id, "#ffffff", size=7.8, weight="700"),
                    # Conventional gray line + gray11 pill
                    f'    <line x1="6" y1="23" x2="70" y2="23" stroke="{GRAY_D11}" stroke-width="2.0" stroke-opacity="0.85"/>',
                    f'    <rect x="25" y="17" width="26" height="12" rx="3" fill="{GRAY_D11}"/>',
                    txt(38, 25.7, bot_id, "#111318", size=7.8, weight="700"),
                ]
            ),
        )

    def ifr_airway_pair(top_id: str, bot_id: str) -> str:
        return card_white(
            76,
            32,
            "\n".join(
                [
                    # Blue RNAV Q/T
                    f'    <line x1="6" y1="9" x2="70" y2="9" stroke="{FAA_BLUE}" stroke-width="1.5"/>',
                    f'    <rect x="24" y="3.5" width="28" height="11" fill="#ffffff" stroke="{FAA_BLUE}" stroke-width="1.15"/>',
                    txt(38, 11.7, top_id, FAA_BLUE, size=7.6, weight="700"),
                    # Black J/V
                    f'    <line x1="6" y1="23" x2="70" y2="23" stroke="{FAA_BLACK}" stroke-width="1.5"/>',
                    f'    <rect x="26" y="17.5" width="24" height="11" fill="#ffffff" stroke="{FAA_BLACK}" stroke-width="1.15"/>',
                    txt(38, 25.7, bot_id, FAA_BLACK, size=7.6, weight="700"),
                ]
            ),
        )

    svgs["oac-airway-high.svg"] = oac_airway_pair("Q120", "J80")
    svgs["ifr-airway-high.svg"] = ifr_airway_pair("Q120", "J80")

    svgs["oac-airway-low.svg"] = oac_airway_pair("T257", "V25")
    svgs["vfr-airway-low.svg"] = card_white(
        76,
        32,
        "\n".join(
            [
                # Screened blue .060" Victor airway band w/ blue route ID
                f'    <line x1="6" y1="16" x2="70" y2="16" stroke="{FAA_BLUE_BAND}" stroke-width="6.5" stroke-opacity="0.72"/>',
                txt(38, 18.8, "V25", FAA_BLUE, size=8.4, weight="700"),
            ]
        ),
    )
    svgs["ifr-airway-low.svg"] = ifr_airway_pair("T257", "V25")

    def ff_airway_pair(top_id: str, bot_id: str) -> str:
        return card_ff_light(
            76,
            32,
            "\n".join(
                [
                    # Blue RNAV Q/T solid line + solid blue rounded pill w/ white text
                    f'    <line x1="6" y1="9" x2="70" y2="9" stroke="{FF_BLUE}" stroke-width="1.75"/>',
                    f'    <rect x="22.5" y="3.2" width="31" height="11.6" rx="5.5" fill="{FF_BLUE}"/>',
                    txt(38, 11.7, top_id, "#ffffff", size=7.6, weight="700"),
                    # Dark gray/black J/V solid line + solid black rounded pill w/ white text
                    f'    <line x1="6" y1="23" x2="70" y2="23" stroke="{FF_CHARCOAL}" stroke-width="1.75"/>',
                    f'    <rect x="22.5" y="17.2" width="31" height="11.6" rx="5.5" fill="{FF_BLACK}"/>',
                    txt(38, 25.7, bot_id, "#ffffff", size=7.6, weight="700"),
                ]
            ),
        )

    svgs["ff-airway-high.svg"] = ff_airway_pair("Q120", "J120")
    svgs["ff-airway-low.svg"] = ff_airway_pair("T344", "V553")

    return svgs


def build_section_5_navaids() -> dict[str, str]:
    svgs: dict[str, str] = {}

    # open-aerocharts Carbon NAVAID & waypoint icons
    oac_nav_colors = {
        "nav-vor": INDIGO9,
        "nav-vortac": INDIGO9,
        "nav-vordme": INDIGO9,
        "nav-dme": TEAL9,
        "nav-tacan": TEAL9,
        "nav-ndb": BROWN9,
        "nav-ndb-dme": BROWN9,
        "nav-vhfor": INDIGO9,
        "fix-compulsory": INDIGO9,
        "fix-non-compulsory": INDIGO9,
        "wpt-rnav-open": INDIGO9,
        "wpt-rnav-solid": CRIMSON9,
        "wpt-vfr-checkpoint": CRIMSON9,
    }
    for name, color in oac_nav_colors.items():
        svgs[f"oac-{name}.svg"] = carbon_icon_standalone(name, color, 36)

    # open-aerocharts nav-compass-rose (crisp 36x36 indigo9 tick-marked ring w/ magnetic N)
    svgs["oac-nav-compass-rose.svg"] = svg_doc(
        36,
        36,
        "\n".join(
            [
                f'  <circle cx="18" cy="18" r="13.0" fill="none" stroke="{INDIGO9}" stroke-width="1.65" stroke-dasharray="3.6 2.6"/>',
                f'  <path d="M18 2.6 V7.4 M18 28.6 V33.4 M2.6 18 H7.4 M28.6 18 H33.4" stroke="{INDIGO9}" stroke-width="2.0" stroke-linecap="round"/>',
                f'  <path d="M7.0 7.0 L10.0 10.0 M29.0 7.0 L26.0 10.0 M7.0 29.0 L10.0 26.0 M29.0 29.0 L26.0 26.0" stroke="{INDIGO9}" stroke-width="1.45" stroke-linecap="round"/>',
                f'  <polygon points="18,1.5 15.2,6.2 20.8,6.2" fill="{INDIGO9}"/>',
            ]
        ),
    )

    # FAA VFR & IFR NAVAIDs
    # 1. VOR
    svgs["vfr-nav-vor.svg"] = card_white(38, 32, faa_hex(19, 16, 8.8, FAA_BLUE, filled=False, dot=True))
    svgs["ifr-nav-vor.svg"] = card_white(
        64,
        32,
        "\n".join(
            [
                faa_hex(18, 16, 8.2, FAA_BLACK, filled=False, dot=True),
                faa_hex(46, 16, 8.2, FAA_BLACK, filled=True, dot=False),
            ]
        ),
    )

    # 2. VORTAC
    svgs["vfr-nav-vortac.svg"] = card_white(38, 32, faa_vortac(19, 16.5, 7.6, FAA_BLUE, filled=False))
    svgs["ifr-nav-vortac.svg"] = card_white(
        64,
        32,
        "\n".join(
            [
                faa_vortac(18, 16.5, 7.0, FAA_BLACK, filled=False),
                faa_vortac(46, 16.5, 7.0, FAA_BLACK, filled=True),
            ]
        ),
    )

    # 3. VOR/DME
    def faa_vordme(cx: float, cy: float, r: float, color: str, filled: bool = False) -> str:
        s = r * 1.9
        return "\n".join(
            [
                f'    <rect x="{cx - s / 2:.2f}" y="{cy - s / 2:.2f}" width="{s:.2f}" height="{s:.2f}" fill="none" stroke="{color}" stroke-width="1.45"/>',
                faa_hex(cx, cy, r * 0.92, color, filled=filled, dot=not filled, sw=1.35),
            ]
        )

    svgs["vfr-nav-vordme.svg"] = card_white(38, 32, faa_vordme(19, 16, 8.6, FAA_BLUE, filled=False))
    svgs["ifr-nav-vordme.svg"] = card_white(
        64,
        32,
        "\n".join(
            [
                faa_vordme(18, 16, 8.0, FAA_BLACK, filled=False),
                faa_vordme(46, 16, 8.0, FAA_BLACK, filled=True),
            ]
        ),
    )

    # 4. DME
    svgs["vfr-nav-dme.svg"] = card_white(
        38,
        32,
        "\n".join(
            [
                f'    <rect x="11.5" y="8.5" width="15" height="15" fill="none" stroke="{FAA_BLUE}" stroke-width="1.6"/>',
                f'    <circle cx="19" cy="16" r="1.5" fill="{FAA_BLUE}"/>',
            ]
        ),
    )
    svgs["ifr-nav-dme.svg"] = card_white(
        64,
        32,
        "\n".join(
            [
                f'    <rect x="11" y="9" width="14" height="14" fill="none" stroke="{FAA_BLACK}" stroke-width="1.6"/>',
                f'    <circle cx="18" cy="16" r="1.4" fill="{FAA_BLACK}"/>',
                f'    <rect x="39" y="9" width="14" height="14" fill="{FAA_BLACK}"/>',
            ]
        ),
    )

    # 5. TACAN
    svgs["vfr-nav-tacan.svg"] = card_white(38, 32, faa_tacan(19, 16.5, 7.6, FAA_BLUE))
    svgs["ifr-nav-tacan.svg"] = card_white(38, 32, faa_tacan(19, 16.5, 7.6, FAA_BLACK))

    # 6. NDB
    svgs["vfr-nav-ndb.svg"] = card_white(38, 32, faa_ndb(19, 16, FAA_MAGENTA, solid_center=False))
    svgs["ifr-nav-ndb.svg"] = card_white(
        64,
        32,
        "\n".join(
            [
                faa_ndb(18, 16, FAA_BROWN, solid_center=False),
                faa_ndb(46, 16, FAA_BROWN, solid_center=True),
            ]
        ),
    )

    # 7. NDB/DME
    svgs["vfr-nav-ndb-dme.svg"] = card_white(
        38, 32, faa_ndb(19, 16, FAA_MAGENTA, dme_square_color=FAA_MAGENTA)
    )
    svgs["ifr-nav-ndb-dme.svg"] = card_white(
        38, 32, faa_ndb(19, 16, FAA_BROWN, dme_square_color=FAA_BLACK)
    )

    # 8. VHFOR
    svgs["vfr-nav-vhfor.svg"] = card_white(38, 32, faa_hex(19, 16, 8.8, FAA_BLUE, filled=False, dot=True))
    svgs["ifr-nav-vhfor.svg"] = card_white(38, 32, faa_hex(19, 16, 8.8, FAA_BLACK, filled=False, dot=True))

    # 9. Compass Rose
    svgs["vfr-nav-compass-rose.svg"] = card_white(
        64,
        32,
        "\n".join(
            [
                faa_compass_rose(18, 17, 10.5, FAA_BLUE, north_arrow=True),
                faa_compass_rose(46, 16.5, 10.5, FAA_MAGENTA, north_arrow=False),
            ]
        ),
    )
    svgs["ifr-nav-compass-rose.svg"] = card_white(
        64,
        32,
        "\n".join(
            [
                faa_compass_rose(18, 17, 10.5, FAA_BLACK_25, north_arrow=True),
                faa_compass_rose(46, 17, 10.5, FAA_BROWN_25, north_arrow=True),
            ]
        ),
    )

    # 10. Compulsory Fix
    svgs["vfr-fix-compulsory.svg"] = card_white(38, 32, faa_triangle(19, 16.5, 7.6, FAA_BLUE, filled=True))
    svgs["ifr-fix-compulsory.svg"] = card_white(
        64,
        32,
        "\n".join(
            [
                faa_triangle(18, 16.5, 7.6, FAA_BLACK, filled=True),
                faa_triangle(46, 16.5, 7.6, FAA_BROWN, filled=True),
            ]
        ),
    )

    # 11. Non-Compulsory Fix
    svgs["vfr-fix-non-compulsory.svg"] = card_white(
        64,
        32,
        "\n".join(
            [
                # Intersecting blue radials w/ arrows (Sectionals)
                f'    <line x1="7" y1="24" x2="29" y2="8" stroke="{FAA_BLUE}" stroke-width="1.25"/>',
                f'    <line x1="7" y1="9" x2="29" y2="23" stroke="{FAA_BLUE}" stroke-width="1.25"/>',
                f'    <polygon points="18,16 11.5,18.2 13.6,21.0" fill="{FAA_BLUE}"/>',
                f'    <polygon points="18,16 12.8,10.5 11.1,13.5" fill="{FAA_BLUE}"/>',
                # Open blue triangle (Heli charts)
                faa_triangle(47, 16.5, 7.4, FAA_BLUE, filled=False),
            ]
        ),
    )
    svgs["ifr-fix-non-compulsory.svg"] = card_white(
        64,
        32,
        "\n".join(
            [
                faa_triangle(18, 16.5, 7.6, FAA_BLACK, filled=False),
                faa_triangle(46, 16.5, 7.6, FAA_BROWN, filled=False),
            ]
        ),
    )

    # 12. RNAV Open Waypoint
    svgs["vfr-wpt-rnav-open.svg"] = card_white(38, 32, faa_star4(19, 16, 9.5, 2.8, FAA_BLUE, filled=False))
    svgs["ifr-wpt-rnav-open.svg"] = card_white(
        64,
        32,
        "\n".join(
            [
                faa_star4(18, 16, 9.2, 2.7, FAA_BLUE, filled=False),
                faa_star4(46, 16, 9.2, 2.7, FAA_BLUE, filled=True),
            ]
        ),
    )

    # 13. VFR Waypoint (VP*)
    svgs["vfr-wpt-rnav-solid.svg"] = card_white(
        60,
        32,
        "\n".join(
            [
                faa_star4(16, 16, 8.8, 2.6, FAA_BLACK, filled=True),
                txt(41, 19.2, "VP*", FAA_BLACK, size=9.2, weight="700"),
            ]
        ),
    )

    # 14. VFR Checkpoint
    svgs["vfr-wpt-vfr-checkpoint.svg"] = card_white(
        64,
        32,
        "\n".join(
            [
                # Magenta pennant flag
                f'    <line x1="11" y1="6.5" x2="11" y2="25.5" stroke="{FAA_MAGENTA}" stroke-width="1.6" stroke-linecap="round"/>',
                f'    <polygon points="11.5,7 26,11.5 11.5,16" fill="{FAA_MAGENTA}"/>',
                txt(44, 18.2, "POINT", FAA_MAGENTA, size=7.8, weight="700"),
                f'    <line x1="30" y1="20.2" x2="58" y2="20.2" stroke="{FAA_MAGENTA}" stroke-width="1.15"/>',
            ]
        ),
    )

    # ForeFlight Digital NAVAIDs & Waypoints
    svgs["ff-nav-vor.svg"] = card_ff_light(38, 32, ff_hex_navaid(19, 16, 9.0))
    svgs["ff-nav-vortac.svg"] = card_ff_light(38, 32, ff_vortac_navaid(19, 16.5, 7.6))
    svgs["ff-nav-vordme.svg"] = card_ff_light(
        38,
        32,
        "\n".join(
            [
                f'    <rect x="10.4" y="7.4" width="17.2" height="17.2" fill="#ffffff" stroke="{FF_BLACK}" stroke-width="1.35"/>',
                ff_hex_navaid(19, 16, 8.0, sw=1.2),
            ]
        ),
    )
    svgs["ff-nav-dme.svg"] = card_ff_light(
        38,
        32,
        "\n".join(
            [
                f'    <rect x="11" y="8" width="16" height="16" fill="{FF_NAVAID_GRAY}" stroke="{FF_BLACK}" stroke-width="1.4"/>',
                f'    <rect x="16.2" y="13.2" width="5.6" height="5.6" fill="#ffffff" stroke="{FF_BLACK}" stroke-width="1.15"/>',
            ]
        ),
    )
    svgs["ff-nav-ndb.svg"] = card_ff_light(
        38,
        32,
        "\n".join(
            [
                f'    <circle cx="19" cy="16" r="8.5" fill="{FF_NAVAID_GRAY}" stroke="{FF_BLACK}" stroke-width="1.4"/>',
                ff_hollow_dot(19, 16, 2.1, sw=1.1),
            ]
        ),
    )
    svgs["ff-nav-ndb-dme.svg"] = card_ff_light(
        38,
        32,
        "\n".join(
            [
                f'    <rect x="10.4" y="7.4" width="17.2" height="17.2" fill="#ffffff" stroke="{FF_BLACK}" stroke-width="1.35"/>',
                f'    <circle cx="19" cy="16" r="7.2" fill="{FF_NAVAID_GRAY}" stroke="{FF_BLACK}" stroke-width="1.2"/>',
                ff_hollow_dot(19, 16, 1.85, sw=1.05),
            ]
        ),
    )
    svgs["ff-nav-compass-rose.svg"] = card_ff_light(
        38,
        32,
        faa_compass_rose(19, 17, 10.6, FF_BLUE, north_arrow=True),
    )

    # Compulsory fix: black-filled triangle w/ cyan halo
    comp_pts = ff_triangle_pts(19, 16.8, 7.6)
    svgs["ff-fix-compulsory.svg"] = card_ff_light(
        38,
        32,
        "\n".join(
            [
                f'    <polygon points="{comp_pts}" fill="{FF_CYAN}" stroke="{FF_CYAN}" stroke-width="4.4" stroke-linejoin="round"/>',
                f'    <polygon points="{comp_pts}" fill="{FF_BLACK}"/>',
            ]
        ),
    )

    # Non-compulsory fix: cyan-filled triangle w/ black outline
    noncomp_pts = ff_triangle_pts(19, 16.8, 7.8)
    svgs["ff-fix-non-compulsory.svg"] = card_ff_light(
        38,
        32,
        f'    <polygon points="{noncomp_pts}" fill="{FF_CYAN}" stroke="{FF_BLACK}" stroke-width="1.5" stroke-linejoin="miter"/>',
    )

    # IFR RNAV waypoint: cyan 4-point star (no black outline = comp., black outline = non-comp.)
    svgs["ff-wpt-rnav-open.svg"] = card_ff_light(
        64,
        32,
        "\n".join(
            [
                ff_star4(18, 16, 9.4, 3.0, fill=FF_CYAN_STAR, stroke="none"),
                ff_star4(46, 16, 9.2, 2.9, fill=FF_CYAN, stroke=FF_BLACK, sw=1.25),
            ]
        ),
    )

    # VFR waypoint (VP*): cyan/green triangle in segmented circle (filled black = comp.)
    vfr_tri_l = ff_triangle_pts(18, 16.6, 5.4)
    vfr_tri_r = ff_triangle_pts(46, 16.6, 5.4)
    svgs["ff-wpt-rnav-solid.svg"] = card_ff_light(
        64,
        32,
        "\n".join(
            [
                f'    <circle cx="18" cy="16" r="9.4" fill="none" stroke="{FF_TEAL}" stroke-width="1.45" stroke-dasharray="10 4.8" stroke-dashoffset="2"/>',
                f'    <polygon points="{vfr_tri_l}" fill="{FF_TEAL}" stroke="{FF_BLACK}" stroke-width="0.9" stroke-linejoin="miter"/>',
                f'    <circle cx="46" cy="16" r="9.4" fill="none" stroke="{FF_TEAL}" stroke-width="1.45" stroke-dasharray="10 4.8" stroke-dashoffset="2"/>',
                f'    <polygon points="{vfr_tri_r}" fill="{FF_BLACK}"/>',
            ]
        ),
    )

    # VFR checkpoint: turquoise/green flag icon
    svgs["ff-wpt-vfr-checkpoint.svg"] = card_ff_light(
        40,
        32,
        "\n".join(
            [
                f'    <line x1="13" y1="6.5" x2="13" y2="25.5" stroke="{FF_TEAL}" stroke-width="1.8" stroke-linecap="round"/>',
                f'    <polygon points="13.5,7 29.5,11.8 13.5,16.6" fill="{FF_TEAL}" stroke="{FF_BLACK}" stroke-width="0.85" stroke-linejoin="round"/>',
            ]
        ),
    )

    return svgs


def build_section_6_vfr() -> dict[str, str]:
    svgs: dict[str, str] = {}

    # 1. Military Training Routes (MTRs)
    svgs["oac-vfr-mtr.svg"] = card_dark(
        72,
        28,
        "\n".join(
            [
                # Subtle slate9 corridor band + thin subdued solid line
                f'    <line x1="6" y1="15.5" x2="66" y2="15.5" stroke="{SLATE9}" stroke-width="10" stroke-opacity="0.20"/>',
                f'    <line x1="6" y1="15.5" x2="66" y2="15.5" stroke="{SLATE9}" stroke-width="1.35" stroke-opacity="0.82"/>',
                txt(36, 11.2, "VR1251", SLATE_D11, size=6.9, weight="700"),
            ]
        ),
    )

    svgs["vfr-mtr.svg"] = card_white(
        72,
        28,
        "\n".join(
            [
                f'    <line x1="6" y1="17" x2="66" y2="17" stroke="{FAA_BLACK_25}" stroke-width="3.4"/>',
                f'    <polygon points="62,17 55,14.2 55,19.8" fill="{FAA_BLACK}"/>',
                txt(32, 12.2, "VR1251", FAA_BLACK, size=7.6, weight="700"),
            ]
        ),
    )

    svgs["ifr-mtr.svg"] = card_white(
        72,
        28,
        "\n".join(
            [
                f'    <line x1="6" y1="17" x2="66" y2="17" stroke="{FAA_BROWN_FILL}" stroke-width="3.6"/>',
                f'    <line x1="6" y1="17" x2="66" y2="17" stroke="{FAA_BROWN_25}" stroke-width="1.5"/>',
                f'    <polygon points="62,17 55.5,14.5 55.5,19.5" fill="{FAA_BROWN}"/>',
                txt(32, 12.2, "IR205", FAA_BROWN, size=7.6, weight="700"),
            ]
        ),
    )

    # 2. Mountain Passes
    svgs["oac-pass-mountain.svg"] = carbon_icon_standalone("pass-mountain", BROWN9, 36)
    svgs["vfr-pass-mountain.svg"] = card_white(
        72,
        28,
        "\n".join(
            [
                # Crisp FAA black )( mountain pass saddle + uppercase name & italic MSL elev
                f'    <path d="M12 7.5 Q17 14 12 20.5 M22 7.5 Q17 14 22 20.5" fill="none" stroke="{FAA_BLACK}" stroke-width="1.7" stroke-linecap="round"/>',
                txt(46, 12.2, "DONNER", FAA_BLACK, size=7.2, weight="700"),
                txt(46, 21.5, "7088", FAA_BLACK, size=7.5, weight="600", italic=True),
            ]
        ),
    )

    # 3. Wind Farms
    oac_wf_pat = (
        '    <pattern id="pat-oac-wf" width="8" height="8" patternUnits="userSpaceOnUse">'
        f'<path d="M-1 1L1 -1M-1 9L9 -1M7 9L9 7" stroke="{PURPLE9}" stroke-width="0.9" stroke-opacity="0.55"/>'
        f'<circle cx="2" cy="2" r="0.9" fill="{PURPLE9}" fill-opacity="0.85"/>'
        f'<circle cx="6" cy="6" r="0.9" fill="{PURPLE9}" fill-opacity="0.85"/>'
        "</pattern>"
    )
    svgs["oac-vfr-wind-farm.svg"] = card_dark(
        72,
        30,
        "\n".join(
            [
                f'    <polygon points="6,23.5 10,6 39,5 42,24" fill="url(#pat-oac-wf)" stroke="{PURPLE9}" stroke-width="1.4"/>',
                carbon_embedded("obs-wind-turbine", PLUM9, 44.5, 4.0, 22.0),
            ]
        ),
        defs=oac_wf_pat,
    )

    vfr_wf_pat = (
        '    <pattern id="pat-vfr-wf" width="6" height="6" patternUnits="userSpaceOnUse" patternTransform="rotate(45)">'
        f'<line x1="0" y1="0" x2="0" y2="6" stroke="{FAA_BLUE}" stroke-width="0.85" stroke-opacity="0.55"/>'
        "</pattern>"
    )
    svgs["vfr-wind-farm.svg"] = card_white(
        72,
        30,
        "\n".join(
            [
                f'    <polygon points="6,24 10,6 37,5 40,24" fill="url(#pat-vfr-wf)" stroke="{FAA_BLUE}" stroke-width="1.35" stroke-dasharray="2 2"/>',
                faa_wind_turbine(23, 14.5, FAA_BLUE),
                f'    <rect x="43" y="9" width="24" height="12" fill="#ffffff" stroke="{FAA_BLUE}" stroke-width="1.1"/>',
                txt(55, 18.0, "2150", FAA_BLUE, size=7.8, weight="700"),
            ]
        ),
        defs=vfr_wf_pat,
    )

    # 4. Power Transmission Lines
    pylons = " ".join(f"M{x} 9.5 V18.5" for x in (16, 30, 44, 58))
    svgs["oac-vfr-powerlines.svg"] = card_dark(
        72,
        28,
        "\n".join(
            [
                f'    <line x1="7" y1="14" x2="65" y2="14" stroke="{BROWN9}" stroke-width="1.45"/>',
                f'    <path d="{pylons}" stroke="{BROWN9}" stroke-width="1.45" stroke-linecap="round"/>',
            ]
        ),
    )

    svgs["vfr-powerlines.svg"] = card_white(
        72,
        28,
        "\n".join(
            [
                f'    <line x1="7" y1="14" x2="65" y2="14" stroke="{FAA_BLACK}" stroke-width="1.35"/>',
                f'    <path d="{pylons}" stroke="{FAA_BLACK}" stroke-width="1.45"/>',
            ]
        ),
    )

    # ForeFlight Digital VFR Elements
    # MTRs (MFB-only toggle): yellow/brown line, yellow label, yellow square/circle/star entry/enroute/exit pts
    svgs["ff-mtr.svg"] = card_ff_dark(
        72,
        28,
        "\n".join(
            [
                f'    <line x1="12" y1="19" x2="60" y2="19" stroke="{FF_MTR_LINE}" stroke-width="1.8"/>',
                f'    <rect x="9.5" y="16.5" width="5" height="5" fill="{FF_YELLOW}" stroke="#713f12" stroke-width="0.65"/>',
                f'    <circle cx="36" cy="19" r="2.5" fill="{FF_YELLOW}" stroke="#713f12" stroke-width="0.65"/>',
                ff_star5_filled(60, 19, 4.1, 1.7, FF_YELLOW),
                txt(36, 11.2, "VR1251", FF_YELLOW_BRIGHT, size=7.4, weight="700"),
            ]
        ),
    )

    # Mountain Passes: )( opposing-arc saddle + italic name/elev (High-Res Base Map)
    svgs["ff-pass-mountain.svg"] = card_ff_light(
        72,
        28,
        "\n".join(
            [
                f'    <path d="M11.5 7.5 Q16.5 14 11.5 20.5 M21.5 7.5 Q16.5 14 21.5 20.5" fill="none" stroke="{FF_CHARCOAL}" stroke-width="1.7" stroke-linecap="round"/>',
                txt(46, 12.0, "Donner", FF_CHARCOAL, size=7.4, weight="600", italic=True),
                txt(46, 21.2, "7088'", FF_CHARCOAL, size=7.4, weight="600", italic=True),
            ]
        ),
    )

    # Power Lines: maroon/dark-red solid line w/ perpendicular ticks
    svgs["ff-powerlines.svg"] = card_ff_light(
        72,
        28,
        "\n".join(
            [
                f'    <line x1="7" y1="14" x2="65" y2="14" stroke="{FF_MAROON}" stroke-width="1.5"/>',
                f'    <path d="{pylons}" stroke="{FF_MAROON}" stroke-width="1.45"/>',
            ]
        ),
    )

    return svgs


def build_section_7_boundaries() -> dict[str, str]:
    svgs: dict[str, str] = {}

    # 1. ARTCC / FIRs
    svgs["oac-bnd-artcc.svg"] = card_dark(
        72,
        32,
        "\n".join(
            [
                # Top: subtle teal square-wave (castellated) ARTCC boundary
                faa_square_wave(7, 65, 9.5, step=7.2, amp=2.4, color=TEAL9, sw=1.25),
                # Bottom: quiet long-dash teal FIR / OCA / UTA boundary
                f'    <line x1="7" y1="22.5" x2="65" y2="22.5" stroke="{TEAL9}" stroke-width="1.2" stroke-dasharray="8 4" stroke-opacity="0.72"/>',
            ]
        ),
    )

    svgs["vfr-bnd-artcc.svg"] = card_white(
        72,
        28,
        faa_inward_ticks(7, 65, 11.5, spacing=7.0, tick_len=5.5, color=FAA_BLUE, down=True),
    )

    svgs["ifr-bnd-artcc.svg"] = card_white(
        72,
        32,
        "\n".join(
            [
                # Top: ARTCC blue square-wave
                faa_square_wave(7, 65, 9.5, step=6.4, amp=3.0, color=FAA_BLUE, sw=1.3),
                # Bottom: FIR blue w/ inward ticks
                faa_inward_ticks(7, 65, 20.5, spacing=7.0, tick_len=5.0, color=FAA_BLUE, down=True),
            ]
        ),
    )

    # 2. CTA / ACC
    svgs["oac-bnd-cta.svg"] = card_dark(
        72,
        28,
        f'    <line x1="7" y1="14" x2="65" y2="14" stroke="{AMBER9}" stroke-width="1.8" stroke-dasharray="4 4"/>',
    )

    svgs["vfr-bnd-cta.svg"] = card_white(
        72,
        28,
        "\n".join(
            [
                # CTA solid blue on left, OCA inward ticks on right
                f'    <line x1="7" y1="11.5" x2="36" y2="11.5" stroke="{FAA_BLUE}" stroke-width="1.45"/>',
                faa_inward_ticks(36, 65, 11.5, spacing=6.8, tick_len=5.2, color=FAA_BLUE, down=True),
            ]
        ),
    )

    svgs["ifr-bnd-cta.svg"] = card_white(
        72,
        32,
        "\n".join(
            [
                # Top: CTA blue w/ inward ticks
                faa_inward_ticks(7, 65, 8.5, spacing=7.0, tick_len=4.8, color=FAA_BLUE, down=True),
                # Bottom: Canadian ACC blue square-wave
                faa_square_wave(7, 65, 22.5, step=6.4, amp=3.0, color=FAA_BLUE, sw=1.3),
            ]
        ),
    )

    # 3. Special Rules / ADIZ
    svgs["oac-bnd-special.svg"] = card_dark(
        72,
        28,
        "\n".join(
            [
                f'    <line x1="7" y1="10.5" x2="65" y2="10.5" stroke="{ORANGE9}" stroke-width="1.5"/>',
                *[
                    f'    <circle cx="{x:.1f}" cy="{10.5 + dy:.1f}" r="1.0" fill="{ORANGE9}" fill-opacity="0.8"/>'
                    for row_idx, dy in enumerate((3.2, 6.2))
                    for x in [7 + (2.4 if row_idx == 0 else 4.6) + 4.4 * k for k in range(14)]
                    if x <= 64.0
                ],
            ]
        ),
    )

    svgs["vfr-bnd-special.svg"] = card_white(
        72,
        32,
        "\n".join(
            [
                # Top: SFRA blue w/ inner blocks
                faa_sfra_blocks(7, 65, 8.0, FAA_BLUE),
                # Bottom: ADIZ magenta w/ dotted band
                faa_adiz_dots(7, 65, 19.5, FAA_MAGENTA),
            ]
        ),
    )

    svgs["ifr-bnd-special.svg"] = card_white(
        72,
        32,
        "\n".join(
            [
                # Top: SFRA blue w/ inner blocks
                faa_sfra_blocks(7, 65, 8.0, FAA_BLUE),
                # Bottom: ADIZ blue w/ dotted band
                faa_adiz_dots(7, 65, 19.5, FAA_BLUE),
            ]
        ),
    )

    # ForeFlight Digital Boundaries
    # ARTCC / FIRs: faint white/light-gray dashed line + blue crenellated sector stamp on #181c24 dark chip
    svgs["ff-bnd-artcc.svg"] = card_ff_dark(
        72,
        32,
        "\n".join(
            [
                f'    <line x1="7" y1="9.5" x2="65" y2="9.5" stroke="#e2e8f0" stroke-opacity="0.72" stroke-width="1.6" stroke-dasharray="6 4"/>',
                faa_square_wave(7, 65, 22.0, step=6.4, amp=3.0, color=FF_BLUE_DARK_CHIP, sw=1.4),
            ]
        ),
    )

    # Special Rules / ADIZ: DC SFRA shown as red TFR (top) + ADIZ thin magenta line w/ magenta dots (bottom)
    svgs["ff-bnd-special.svg"] = card_ff_light(
        72,
        32,
        "\n".join(
            [
                # Top: red TFR band for DC SFRA
                f'    <rect x="7" y="3.8" width="58" height="10.6" rx="5.3" fill="{FF_RED}" fill-opacity="0.14" stroke="{FF_RED}" stroke-width="1.3"/>',
                txt(36, 11.5, "TFR", FF_RED, size=6.8, weight="700"),
                # Bottom: thin magenta ADIZ line w/ magenta dots
                f'    <line x1="7" y1="20.2" x2="65" y2="20.2" stroke="{FF_MAGENTA}" stroke-width="1.1"/>',
                *[
                    f'    <circle cx="{x:.1f}" cy="{20.2 + dy:.1f}" r="0.9" fill="{FF_MAGENTA}"/>'
                    for row_idx, dy in enumerate((2.7, 4.9))
                    for x in [7 + (2.0 if row_idx == 0 else 3.8) + 3.6 * k for k in range(16)]
                    if x <= 63.5
                ],
            ]
        ),
    )

    return svgs


def build_section_8_obstacles_mora() -> dict[str, str]:
    svgs: dict[str, str] = {}

    for name in ("obs-minor", "obs-minor-lit", "obs-major", "obs-major-lit"):
        svgs[f"oac-{name}.svg"] = carbon_icon_standalone(name, PLUM9, 36, pad=0.0)

    svgs["vfr-obs-minor.svg"] = card_white(38, 32, faa_obstacle(19, 16, FAA_BLUE, major=False, lit=False))
    svgs["vfr-obs-minor-lit.svg"] = card_white(38, 32, faa_obstacle(19, 16, FAA_BLUE, major=False, lit=True))
    svgs["vfr-obs-major.svg"] = card_white(38, 32, faa_obstacle(19, 16, FAA_BLUE, major=True, lit=False))
    svgs["vfr-obs-major-lit.svg"] = card_white(38, 32, faa_obstacle(19, 16, FAA_BLUE, major=True, lit=True))

    # Grid MORA (open-aerocharts: 1°x1° teal <14k / crimson >=14k w/ superscript hundreds)
    svgs["oac-grid-mora.svg"] = card_dark(
        76,
        36,
        "\n".join(
            [
                # Teal 1°x1° quad on left (< 14k ft)
                f'    <rect x="4" y="4" width="34" height="28" fill="{TEAL9}" fill-opacity="0.06" stroke="{TEAL9}" stroke-width="1" stroke-opacity="0.5"/>',
                txt(18.5, 23.5, "12", TEAL_D11, size=13.5, weight="700"),
                txt(29.2, 16.5, "5", TEAL_D11, size=8.5, weight="700"),
                # Crimson 1°x1° quad on right (>= 14k ft)
                f'    <rect x="38" y="4" width="34" height="28" fill="{CRIMSON9}" fill-opacity="0.06" stroke="{CRIMSON9}" stroke-width="1" stroke-opacity="0.5"/>',
                txt(52.5, 23.5, "15", CRIMSON_D11, size=13.5, weight="700"),
                txt(63.2, 16.5, "2", CRIMSON_D11, size=8.5, weight="700"),
            ]
        ),
    )

    # FAA VFR MEF (30'x30' blue quad w/ bold blue thousands + raised hundreds)
    svgs["vfr-grid-mef.svg"] = card_white(
        68,
        36,
        "\n".join(
            [
                f'    <rect x="6" y="4" width="56" height="28" fill="none" stroke="{FAA_BLUE}" stroke-width="0.9" stroke-opacity="0.35"/>',
                f'    <line x1="34" y1="4" x2="34" y2="7.5" stroke="{FAA_BLUE}" stroke-width="0.9" stroke-opacity="0.45"/>',
                f'    <line x1="34" y1="28.5" x2="34" y2="32" stroke="{FAA_BLUE}" stroke-width="0.9" stroke-opacity="0.45"/>',
                txt(30.5, 24.0, "12", FAA_BLUE, size=14.5, weight="800"),
                txt(42.5, 16.5, "5", FAA_BLUE, size=9.2, weight="800"),
            ]
        ),
    )

    # FAA IFR Low OROCA (25% screened brown thousands + raised hundreds)
    svgs["ifr-grid-oroca.svg"] = card_white(
        68,
        36,
        "\n".join(
            [
                f'    <rect x="6" y="4" width="56" height="28" fill="none" stroke="{FAA_BROWN_25}" stroke-width="0.9" stroke-opacity="0.6"/>',
                txt(30.5, 24.0, "13", FAA_BROWN_25, size=14.5, weight="800"),
                txt(42.5, 16.5, "5", FAA_BROWN_25, size=9.2, weight="800"),
            ]
        ),
    )

    # ForeFlight Digital Obstacles (Hazard Advisor white/amber/red open tower chevrons on dark chip)
    svgs["ff-obs-hazard.svg"] = card_ff_dark(
        76,
        28,
        "\n".join(
            [
                ff_obstacle_chevron(16, 14, "#f8fafc"),
                ff_obstacle_chevron(38, 14, FF_AMBER),
                ff_obstacle_chevron(60, 14, FF_RED_BRIGHT),
            ]
        ),
    )

    # ForeFlight Digital Grid MORA: 1° x 1° thin green grid; <10k green, >=10k red split digits (8₂, 11₉)
    svgs["ff-grid-mora.svg"] = card_ff_light(
        76,
        36,
        "\n".join(
            [
                # Left 1°x1° green quad (< 10k ft -> green split digits 8₂)
                f'    <rect x="4" y="4" width="34" height="28" fill="none" stroke="{FF_GREEN_GRID}" stroke-width="0.95" stroke-opacity="0.72"/>',
                txt(18.5, 22.8, "8", FF_GREEN, size=13.8, weight="700"),
                txt(25.2, 25.6, "2", FF_GREEN, size=8.4, weight="700"),
                # Right 1°x1° green quad (>= 10k ft -> red split digits 11₉)
                f'    <rect x="38" y="4" width="34" height="28" fill="none" stroke="{FF_GREEN_GRID}" stroke-width="0.95" stroke-opacity="0.72"/>',
                txt(52.0, 22.8, "11", FF_RED, size=13.5, weight="700"),
                txt(62.8, 25.6, "9", FF_RED, size=8.4, weight="700"),
            ]
        ),
    )

    return svgs


def main() -> None:
    OUT_DIR.mkdir(parents=True, exist_ok=True)

    all_svgs: dict[str, str] = {}
    for builder in (
        build_section_1_airports,
        build_section_2_diagrams,
        build_section_3_airspace,
        build_section_4_airways,
        build_section_5_navaids,
        build_section_6_vfr,
        build_section_7_boundaries,
        build_section_8_obstacles_mora,
    ):
        batch = builder()
        dups = set(all_svgs).intersection(batch)
        if dups:
            raise RuntimeError(f"Duplicate SVG filename(s): {sorted(dups)}")
        all_svgs.update(batch)

    # Remove stale SVGs that are no longer generated
    for existing in OUT_DIR.glob("*.svg"):
        if existing.name not in all_svgs:
            existing.unlink()

    total_bytes = 0
    for filename, content in sorted(all_svgs.items()):
        # Sanity-check well-formed XML
        ET.fromstring(content)
        out_path = OUT_DIR / filename
        out_path.write_text(content, encoding="utf-8")
        total_bytes += out_path.stat().st_size

    print(f"Generated {len(all_svgs)} SVGs ({total_bytes:,} bytes) in {OUT_DIR}")


if __name__ == "__main__":
    main()
