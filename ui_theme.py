#!/usr/bin/env python3
"""Centralized Miqat Design System tokens, inline SVG duotone icon pack, and QSS builder.

Pure PyQt6 + Python stdlib (zero external image or font dependencies).
"""

from __future__ import annotations

from pathlib import Path

from PyQt6.QtCore import QByteArray, QRectF, Qt
from PyQt6.QtGui import QIcon, QPainter, QPixmap

try:
    from PyQt6.QtSvg import QSvgRenderer  # type: ignore[import-not-found]
except Exception:
    QSvgRenderer = None  # type: ignore[assignment]


# ---------------------------------------------------------------------------
# Exact Design System Tokens
# ---------------------------------------------------------------------------

COL_SIDEBAR = "#093624"          # Nocturnal Emerald
COL_SIDEBAR_ACTIVE = "#124E35"   # Deep Jade (active nav pill)
COL_SIDEBAR_HOVER = "#0D422C"
COL_WINDOW_BG = "#111622"        # Dark Obsidian
COL_CARD_BG = "#1A2130"          # Midnight Slate
COL_CARD_BORDER = "rgba(255, 255, 255, 0.08)"
COL_CARD_BORDER_HEX = "#2A3447"
COL_TILE_BG = "#212A3C"          # Elevated / Inner Tile Surface
COL_TILE_BORDER = "rgba(255, 255, 255, 0.06)"

COL_GOLD = "#E6C252"             # Champagne Gold
COL_GOLD_SOFT = "rgba(230, 194, 82, 0.16)"
COL_MINT = "#00E599"             # Aurora Mint
COL_MINT_SOFT = "rgba(0, 229, 153, 0.14)"
COL_JADE = "#124E35"             # Deep Jade
COL_JADE_BORDER = "#22C55E"
COL_CRIMSON = "#EF4444"          # Alert Crimson
COL_CRIMSON_SOFT = "rgba(239, 68, 68, 0.14)"
COL_AMBER = "#F59E0B"            # Warning Amber
COL_AMBER_SOFT = "rgba(245, 158, 11, 0.12)"

COL_TEXT = "#F8FAFC"             # Primary typography
COL_TEXT_SEC = "#94A3B8"         # Secondary typography
COL_TEXT_MUTED = "#64748B"       # Muted typography

DEFAULT_APP_ICON_PATH = (
    Path.home() / ".local" / "share" / "icons" / "hicolor" / "scalable" / "apps" / "miqat.svg"
)


# ---------------------------------------------------------------------------
# Pure SVG App Emblem (Crescent + Clock + Shield)
# ---------------------------------------------------------------------------

MIQAT_APP_ICON_SVG = """<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 128 128" width="128" height="128">
  <defs>
    <linearGradient id="bgGrad" x1="0%" y1="0%" x2="100%" y2="100%">
      <stop offset="0%" stop-color="#0D422C"/>
      <stop offset="52%" stop-color="#093624"/>
      <stop offset="100%" stop-color="#111622"/>
    </linearGradient>
    <linearGradient id="rimGrad" x1="0%" y1="0%" x2="100%" y2="100%">
      <stop offset="0%" stop-color="#00E599" stop-opacity="0.75"/>
      <stop offset="50%" stop-color="#124E35" stop-opacity="0.5"/>
      <stop offset="100%" stop-color="#E6C252" stop-opacity="0.7"/>
    </linearGradient>
    <linearGradient id="crescentGrad" x1="15%" y1="10%" x2="85%" y2="90%">
      <stop offset="0%" stop-color="#E6C252"/>
      <stop offset="55%" stop-color="#8CE08A"/>
      <stop offset="100%" stop-color="#00E599"/>
    </linearGradient>
    <linearGradient id="shieldGrad" x1="0%" y1="0%" x2="0%" y2="100%">
      <stop offset="0%" stop-color="#165E40"/>
      <stop offset="100%" stop-color="#093624"/>
    </linearGradient>
    <radialGradient id="coreGlow" cx="46%" cy="46%" r="42%">
      <stop offset="0%" stop-color="#00E599" stop-opacity="0.28"/>
      <stop offset="65%" stop-color="#124E35" stop-opacity="0.08"/>
      <stop offset="100%" stop-color="#093624" stop-opacity="0"/>
    </radialGradient>
  </defs>

  <rect x="6" y="6" width="116" height="116" rx="28" fill="url(#bgGrad)" stroke="url(#rimGrad)" stroke-width="3"/>
  <circle cx="58" cy="58" r="46" fill="url(#coreGlow)"/>

  <!-- Clock face tick marks -->
  <g stroke="#E6C252" stroke-opacity="0.55" stroke-width="2.5" stroke-linecap="round">
    <line x1="58" y1="24" x2="58" y2="30"/>
    <line x1="58" y1="86" x2="58" y2="92"/>
    <line x1="24" y1="58" x2="30" y2="58"/>
    <line x1="86" y1="58" x2="92" y2="58"/>
  </g>

  <!-- Subtle outer clock ring -->
  <circle cx="58" cy="58" r="35" fill="none" stroke="#00E599" stroke-opacity="0.28" stroke-width="2"/>

  <!-- Golden-to-mint crescent wrapping the clock -->
  <path d="M76 23.5 A38 38 0 1 0 92 75 A31 31 0 1 1 76 23.5 Z" fill="url(#crescentGrad)"/>

  <!-- Clock hands -->
  <g stroke-linecap="round" stroke-linejoin="round">
    <line x1="58" y1="58" x2="58" y2="38" stroke="#F8FAFC" stroke-width="4"/>
    <line x1="58" y1="58" x2="73" y2="52" stroke="#E6C252" stroke-width="3.5"/>
    <circle cx="58" cy="58" r="4.5" fill="#E6C252" stroke="#093624" stroke-width="1.5"/>
  </g>

  <!-- Guard Shield badge (bottom-right) -->
  <g transform="translate(68, 62)">
    <path d="M23 4 L42 11.5 L42 25.5 C42 38.5 33.8 48.5 23 53 C12.2 48.5 4 38.5 4 25.5 L4 11.5 Z"
          fill="url(#shieldGrad)" stroke="#E6C252" stroke-width="3" stroke-linejoin="round"/>
    <path d="M23 9.5 L36.5 15 L36.5 25 C36.5 34.5 30.6 42.2 23 46 C15.4 42.2 9.5 34.5 9.5 25 L9.5 15 Z"
          fill="#00E599" fill-opacity="0.16" stroke="#00E599" stroke-opacity="0.55" stroke-width="1.2" stroke-linejoin="round"/>
    <path d="M15.5 27.5 L20.8 32.8 L31.2 21.5" fill="none" stroke="#00E599" stroke-width="3.6"
          stroke-linecap="round" stroke-linejoin="round"/>
  </g>
</svg>
"""


# ---------------------------------------------------------------------------
# Duotone Icon Pack (24x24, 1.75px strokes, emerald/gold duotone fills)
# ---------------------------------------------------------------------------

DUOTONE_ICONS: dict[str, str] = {
    "timeline": """<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="none">
  <circle cx="12" cy="12" r="8.5" fill="{fill}" fill-opacity="0.22" stroke="{stroke}" stroke-width="1.75"/>
  <path d="M12 7.5V12l3.2 2" stroke="{stroke}" stroke-width="1.75" stroke-linecap="round" stroke-linejoin="round"/>
</svg>""",
    "focus_lock": """<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="none">
  <rect x="5" y="10.5" width="14" height="9.5" rx="2.5" fill="{fill}" fill-opacity="0.22" stroke="{stroke}" stroke-width="1.75"/>
  <path d="M8 10.5V7.8a4 4 0 0 1 8 0v2.7" stroke="{stroke}" stroke-width="1.75" stroke-linecap="round"/>
  <circle cx="12" cy="15.2" r="1.4" fill="{stroke}"/>
</svg>""",
    "content_guard": """<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="none">
  <path d="M12 3L4.5 6.2v5.4c0 4.8 3.1 8.4 7.5 9.9 4.4-1.5 7.5-5.1 7.5-9.9V6.2L12 3Z" fill="{fill}" fill-opacity="0.22" stroke="{stroke}" stroke-width="1.75" stroke-linejoin="round"/>
  <path d="M9 12.1l2.1 2.1 4.1-4.3" stroke="{stroke}" stroke-width="1.75" stroke-linecap="round" stroke-linejoin="round"/>
</svg>""",
    "game_guard": """<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="none">
  <path d="M6.8 8.5h10.4a3.8 3.8 0 0 1 3.7 4.6l-.8 3.6a2.3 2.3 0 0 1-3.8 1.2L14.4 16H9.6l-1.9 1.9a2.3 2.3 0 0 1-3.8-1.2l-.8-3.6A3.8 3.8 0 0 1 6.8 8.5Z" fill="{fill}" fill-opacity="0.22" stroke="{stroke}" stroke-width="1.75" stroke-linejoin="round"/>
  <path d="M7.5 12.5h3M9 11v3" stroke="{stroke}" stroke-width="1.75" stroke-linecap="round"/>
  <circle cx="15.5" cy="11.6" r="0.9" fill="{stroke}"/>
  <circle cx="17.2" cy="13.3" r="0.9" fill="{stroke}"/>
</svg>""",
    "shorts_regulator": """<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="none">
  <rect x="6.5" y="2.8" width="11" height="18.4" rx="2.6" fill="{fill}" fill-opacity="0.22" stroke="{stroke}" stroke-width="1.75"/>
  <path d="M10.4 9.2l4.4 2.8-4.4 2.8V9.2Z" fill="{stroke}" stroke="{stroke}" stroke-width="1.2" stroke-linejoin="round"/>
  <line x1="10.2" y1="18.2" x2="13.8" y2="18.2" stroke="{stroke}" stroke-width="1.75" stroke-linecap="round"/>
</svg>""",
    "settings": """<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="none">
  <path d="M12 8.8a3.2 3.2 0 1 0 0 6.4 3.2 3.2 0 0 0 0-6.4Z" fill="{fill}" fill-opacity="0.26" stroke="{stroke}" stroke-width="1.75"/>
  <path d="M19.4 13.5a1.5 1.5 0 0 0 .3 1.6l.1.1a1.8 1.8 0 0 1-2.5 2.5l-.1-.1a1.5 1.5 0 0 0-1.6-.3 1.5 1.5 0 0 0-.9 1.4v.2a1.8 1.8 0 0 1-3.6 0v-.1a1.5 1.5 0 0 0-1-1.4 1.5 1.5 0 0 0-1.6.3l-.1.1a1.8 1.8 0 0 1-2.5-2.5l.1-.1a1.5 1.5 0 0 0 .3-1.6 1.5 1.5 0 0 0-1.4-.9H4.7a1.8 1.8 0 0 1 0-3.6h.1a1.5 1.5 0 0 0 1.4-1 1.5 1.5 0 0 0-.3-1.6l-.1-.1a1.8 1.8 0 0 1 2.5-2.5l.1.1a1.5 1.5 0 0 0 1.6.3h.1a1.5 1.5 0 0 0 .9-1.4V4.7a1.8 1.8 0 0 1 3.6 0v.1a1.5 1.5 0 0 0 .9 1.4 1.5 1.5 0 0 0 1.6-.3l.1-.1a1.8 1.8 0 0 1 2.5 2.5l-.1.1a1.5 1.5 0 0 0-.3 1.6v.1a1.5 1.5 0 0 0 1.4.9h.2a1.8 1.8 0 0 1 0 3.6h-.1a1.5 1.5 0 0 0-1.4.9Z" stroke="{stroke}" stroke-width="1.55" stroke-linejoin="round"/>
</svg>""",
    "calm_gate": """<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="none">
  <circle cx="12" cy="12" r="8.2" fill="{fill}" fill-opacity="0.18" stroke="{stroke}" stroke-width="1.75"/>
  <circle cx="12" cy="12" r="4.2" fill="{fill}" fill-opacity="0.28" stroke="{stroke}" stroke-width="1.4" stroke-opacity="0.8"/>
</svg>""",
    "streaks": """<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="none">
  <path d="M12.6 3.5c.8 3.2-1.2 4.7-1.2 7 0 1 .7 1.7 1.6 1.7 1 0 1.8-.9 1.8-2.2 1.8 1.4 3.2 3.8 3.2 6a6 6 0 1 1-12 0c0-3.2 2.4-6.2 4.8-9.3.5-.7 1.2-2 1.8-3.2Z" fill="{fill}" fill-opacity="0.24" stroke="{stroke}" stroke-width="1.75" stroke-linejoin="round"/>
</svg>""",
    "lock": """<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="none">
  <rect x="5" y="10.5" width="14" height="9.5" rx="2.5" fill="{fill}" fill-opacity="0.24" stroke="{stroke}" stroke-width="1.8"/>
  <path d="M8.2 10.5V7.9a3.8 3.8 0 0 1 7.6 0v2.6" stroke="{stroke}" stroke-width="1.8" stroke-linecap="round"/>
</svg>""",
    "bridge": """<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="none">
  <circle cx="12" cy="12" r="4" fill="{fill}" stroke="{stroke}" stroke-width="1.5"/>
  <circle cx="12" cy="12" r="8" fill="none" stroke="{stroke}" stroke-opacity="0.4" stroke-width="1.5"/>
</svg>""",
    "steam": """<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="none">
  <circle cx="12" cy="12" r="8.5" fill="{fill}" fill-opacity="0.22" stroke="{stroke}" stroke-width="1.75"/>
  <circle cx="15" cy="9.5" r="2.6" stroke="{stroke}" stroke-width="1.6"/>
  <path d="M6.5 14.5l3.6 1.5a2.1 2.1 0 1 0 1.4-3.7l2.2-1.8" stroke="{stroke}" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round"/>
</svg>""",
    "epic": """<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="none">
  <path d="M5 4.5h14v11l-7 4.2-7-4.2v-11Z" fill="{fill}" fill-opacity="0.22" stroke="{stroke}" stroke-width="1.75" stroke-linejoin="round"/>
  <path d="M9.2 8.2h5.6M9.2 11.4h4.2M9.2 14.6h5.6M9.2 8.2v6.4" stroke="{stroke}" stroke-width="1.6" stroke-linecap="round"/>
</svg>""",
    # Prayer phase duotone icons
    "Fajr": """<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="none">
  <path d="M4 17.5h16" stroke="{stroke}" stroke-width="1.75" stroke-linecap="round"/>
  <path d="M7.5 17.5a4.5 4.5 0 0 1 9 0" fill="{fill}" fill-opacity="0.28" stroke="{stroke}" stroke-width="1.75"/>
  <path d="M12 6.5v2.2M6.8 9.2l1.5 1.5M17.2 9.2l-1.5 1.5M12 12.2v0" stroke="{stroke}" stroke-width="1.75" stroke-linecap="round"/>
</svg>""",
    "Sunrise": """<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="none">
  <path d="M3.5 18h17" stroke="{stroke}" stroke-width="1.75" stroke-linecap="round"/>
  <path d="M7 18a5 5 0 0 1 10 0" fill="{fill}" fill-opacity="0.32" stroke="{stroke}" stroke-width="1.75"/>
  <path d="M12 5.5v3.5M10 7.5l2-2 2 2M5.5 11.2l1.7 1.7M18.5 11.2l-1.7 1.7" stroke="{stroke}" stroke-width="1.75" stroke-linecap="round" stroke-linejoin="round"/>
</svg>""",
    "Dhuhr": """<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="none">
  <circle cx="12" cy="12" r="4.5" fill="{fill}" fill-opacity="0.3" stroke="{stroke}" stroke-width="1.75"/>
  <path d="M12 3.2v2.1M12 18.7v2.1M3.2 12h2.1M18.7 12h2.1M5.8 5.8l1.5 1.5M16.7 16.7l1.5 1.5M18.2 5.8l-1.5 1.5M7.3 16.7l-1.5 1.5" stroke="{stroke}" stroke-width="1.75" stroke-linecap="round"/>
</svg>""",
    "Asr": """<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="none">
  <circle cx="11" cy="11" r="4" fill="{fill}" fill-opacity="0.3" stroke="{stroke}" stroke-width="1.75"/>
  <path d="M11 4.2v1.6M4.2 11h1.6M16.2 11h1.6M6.2 6.2l1.1 1.1M15.8 6.2l-1.1 1.1" stroke="{stroke}" stroke-width="1.65" stroke-linecap="round"/>
  <path d="M6.5 18.2h12.2a2.5 2.5 0 0 0 .3-5 3.6 3.6 0 0 0-6.8-.8 2.4 2.4 0 0 0-5.7 5.8Z" fill="{fill}" fill-opacity="0.18" stroke="{stroke}" stroke-width="1.5" stroke-linejoin="round"/>
</svg>""",
    "Maghrib": """<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="none">
  <path d="M3.5 17.5h17" stroke="{stroke}" stroke-width="1.75" stroke-linecap="round"/>
  <path d="M7 17.5a5 5 0 0 1 10 0" fill="{fill}" fill-opacity="0.32" stroke="{stroke}" stroke-width="1.75"/>
  <path d="M12 5.5v4M10 8l2 2 2-2M5.5 11.5l1.6 1.6M18.5 11.5l-1.6 1.6" stroke="{stroke}" stroke-width="1.75" stroke-linecap="round" stroke-linejoin="round"/>
</svg>""",
    "Isha": """<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="none">
  <path d="M17.5 14.8A6.8 6.8 0 0 1 9.2 6.5a6.8 6.8 0 1 0 8.3 8.3Z" fill="{fill}" fill-opacity="0.28" stroke="{stroke}" stroke-width="1.75" stroke-linejoin="round"/>
  <path d="M16.8 5.2v2.4M15.6 6.4h2.4" stroke="{stroke}" stroke-width="1.5" stroke-linecap="round"/>
</svg>""",
    "Bedtime": """<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="none">
  <path d="M17.5 14.8A6.8 6.8 0 0 1 9.2 6.5a6.8 6.8 0 1 0 8.3 8.3Z" fill="{fill}" fill-opacity="0.24" stroke="{stroke}" stroke-width="1.75" stroke-linejoin="round"/>
</svg>""",
}

_PIXMAP_CACHE: dict[tuple[str, int, str, str], QPixmap] = {}


def render_svg_pixmap(svg_str: str, size: int = 24) -> QPixmap:
    """Render an inline SVG string into a crisp transparent QPixmap."""
    sz = max(8, int(size))
    data = QByteArray(svg_str.encode("utf-8"))
    pm = QPixmap(sz, sz)
    pm.fill(Qt.GlobalColor.transparent)

    if QSvgRenderer is not None:
        renderer = QSvgRenderer(data)
        if renderer.isValid():
            painter = QPainter(pm)
            painter.setRenderHint(QPainter.RenderHint.Antialiasing)
            renderer.render(painter, QRectF(0, 0, sz, sz))
            painter.end()
            return pm

    # Fallback via Qt image plugin loader
    fallback = QPixmap()
    if fallback.loadFromData(data, "SVG"):
        return fallback.scaled(
            sz,
            sz,
            Qt.AspectRatioMode.KeepAspectRatio,
            Qt.TransformationMode.SmoothTransformation,
        )
    return pm


def get_pixmap(
    name: str,
    size: int = 20,
    active: bool = False,
    color: str | None = None,
) -> QPixmap:
    """Return a cached duotone SVG QPixmap for a named icon."""
    template = DUOTONE_ICONS.get(name, DUOTONE_ICONS["timeline"])
    stroke = color or (COL_GOLD if active else "#CBD5E1")
    fill = color or (COL_GOLD if active else COL_MINT)
    key = (name, int(size), stroke, fill)
    cached = _PIXMAP_CACHE.get(key)
    if cached is not None and not cached.isNull():
        return cached
    svg = template.format(stroke=stroke, fill=fill)
    pm = render_svg_pixmap(svg, size)
    _PIXMAP_CACHE[key] = pm
    return pm


def get_icon(
    name: str,
    size: int = 20,
    active: bool = False,
    color: str | None = None,
) -> QIcon:
    """Return a QIcon containing both default and selected states for a duotone SVG."""
    if color is not None or active:
        return QIcon(get_pixmap(name, size=size, active=active, color=color))
    icon = QIcon()
    icon.addPixmap(get_pixmap(name, size=size, active=False), QIcon.Mode.Normal, QIcon.State.Off)
    icon.addPixmap(get_pixmap(name, size=size, active=True), QIcon.Mode.Normal, QIcon.State.On)
    icon.addPixmap(get_pixmap(name, size=size, active=True), QIcon.Mode.Active, QIcon.State.On)
    return icon


def create_miqat_app_icon() -> QIcon:
    """Build multi-resolution Miqat window/tray icon from inline SVG emblem."""
    icon = QIcon()
    for sz in (32, 64, 128):
        pm = render_svg_pixmap(MIQAT_APP_ICON_SVG, sz)
        if not pm.isNull():
            icon.addPixmap(pm)
    return icon


def export_app_icon_svg(target_path: Path | None = None) -> Path:
    """Write the scalable Miqat SVG app icon to hicolor icons dir (or target_path)."""
    out = (
        Path(target_path)
        if target_path is not None
        else Path.home() / ".local" / "share" / "icons" / "hicolor" / "scalable" / "apps" / "miqat.svg"
    )
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(MIQAT_APP_ICON_SVG, encoding="utf-8")
    return out


# ---------------------------------------------------------------------------
# Global PyQt6 QSS Theme
# ---------------------------------------------------------------------------

def build_app_qss() -> str:
    """Build the unified Miqat Design System QSS stylesheet."""
    return f"""
QMainWindow, QWidget {{
    background-color: {COL_WINDOW_BG};
    color: {COL_TEXT};
    font-family: "Noto Sans", "Inter", system-ui, sans-serif;
    font-size: 13px;
}}
QFrame#sidebar {{
    background-color: {COL_SIDEBAR};
    border: none;
    border-right: 1px solid {COL_CARD_BORDER};
}}
QFrame#sidebar QLabel {{
    background: transparent;
    border: none;
}}
QFrame#sidebarFooter {{
    background-color: rgba(17, 22, 34, 0.35);
    border-top: 1px solid rgba(255, 255, 255, 0.08);
    border-radius: 10px;
}}
QPushButton#navBtn {{
    background-color: transparent;
    color: #CBD5E1;
    border: none;
    border-left: 3px solid transparent;
    border-radius: 10px;
    padding: 9px 12px;
    font-size: 13px;
    font-weight: 600;
    text-align: left;
}}
QPushButton#navBtn:hover {{
    background-color: {COL_SIDEBAR_HOVER};
    color: {COL_TEXT};
}}
QPushButton#navBtn:checked {{
    background-color: {COL_SIDEBAR_ACTIVE};
    color: {COL_TEXT};
    border-left: 3px solid {COL_GOLD};
    font-weight: 700;
}}
QFrame#card, QFrame#bentoCard, QFrame#heroCard {{
    background-color: {COL_CARD_BG};
    border: 1px solid {COL_CARD_BORDER};
    border-radius: 14px;
}}
QFrame#innerTile {{
    background-color: {COL_TILE_BG};
    border: 1px solid {COL_TILE_BORDER};
    border-radius: 10px;
}}
QFrame#activeCard {{
    background-color: #1D2824;
    border: 1.5px solid {COL_GOLD};
    border-radius: 14px;
}}
QTabWidget::pane {{
    border: 1px solid {COL_CARD_BORDER};
    border-radius: 14px;
    background: {COL_CARD_BG};
    padding: 8px;
}}
QTabBar::tab {{
    background: {COL_TILE_BG};
    color: {COL_TEXT_SEC};
    padding: 7px 14px;
    margin-right: 6px;
    border: 1px solid {COL_CARD_BORDER};
    border-bottom: none;
    border-top-left-radius: 9px;
    border-top-right-radius: 9px;
    font-weight: 600;
    font-size: 12.5px;
}}
QTabBar::tab:hover {{
    background: #283348;
    color: {COL_TEXT};
}}
QTabBar::tab:selected {{
    background: {COL_JADE};
    color: {COL_GOLD};
    border-color: rgba(230, 194, 82, 0.35);
    border-bottom: 2px solid {COL_GOLD};
}}
QPushButton {{
    background-color: {COL_TILE_BG};
    color: {COL_TEXT};
    border: 1px solid rgba(255, 255, 255, 0.10);
    border-radius: 8px;
    padding: 6px 12px;
    font-weight: 600;
    font-size: 12.5px;
}}
QPushButton:hover {{
    background-color: #2A364C;
    border-color: rgba(255, 255, 255, 0.18);
}}
QPushButton:pressed {{
    background-color: #1B2333;
}}
QPushButton:disabled {{
    background-color: #161C29;
    color: {COL_TEXT_MUTED};
    border-color: rgba(255, 255, 255, 0.05);
}}
QPushButton#primary {{
    background-color: {COL_JADE};
    border: 1px solid rgba(0, 229, 153, 0.55);
    color: {COL_TEXT};
}}
QPushButton#primary:hover {{
    background-color: #166041;
    border-color: {COL_MINT};
}}
QPushButton#primary:disabled {{
    background-color: #0F2B20;
    border-color: rgba(0, 229, 153, 0.2);
    color: {COL_TEXT_SEC};
}}
QPushButton#goldBtn {{
    background-color: {COL_GOLD};
    border: 1px solid {COL_GOLD};
    color: {COL_WINDOW_BG};
    font-weight: 800;
}}
QPushButton#goldBtn:hover {{
    background-color: #EFD06D;
}}
QPushButton#accent {{
    background-color: #0E4431;
    border: 1px solid rgba(0, 229, 153, 0.45);
    color: {COL_MINT};
}}
QPushButton#accent:hover {{
    background-color: {COL_JADE};
    border-color: {COL_MINT};
}}
QPushButton#warn {{
    background-color: rgba(245, 158, 11, 0.18);
    border: 1px solid {COL_AMBER};
    color: #FCD34D;
}}
QPushButton#warn:hover {{
    background-color: rgba(245, 158, 11, 0.28);
}}
QPushButton#danger {{
    background-color: {COL_CRIMSON_SOFT};
    border: 1px solid {COL_CRIMSON};
    color: #FCA5A5;
}}
QPushButton#danger:hover {{
    background-color: rgba(239, 68, 68, 0.25);
}}
QLineEdit, QComboBox, QSpinBox, QTextEdit, QListWidget, QTimeEdit {{
    background-color: #131926;
    color: {COL_TEXT};
    border: 1px solid rgba(255, 255, 255, 0.10);
    border-radius: 8px;
    padding: 5px 8px;
}}
QLineEdit:focus, QComboBox:focus, QSpinBox:focus, QTextEdit:focus, QTimeEdit:focus {{
    border-color: {COL_MINT};
}}
QComboBox::drop-down {{
    border: none;
    width: 22px;
}}
QComboBox QAbstractItemView {{
    background-color: {COL_CARD_BG};
    color: {COL_TEXT};
    border: 1px solid {COL_CARD_BORDER_HEX};
    selection-background-color: {COL_JADE};
    selection-color: {COL_GOLD};
}}
QProgressBar {{
    background-color: #111622;
    border: 1px solid rgba(255, 255, 255, 0.06);
    border-radius: 5px;
    text-align: center;
    color: {COL_TEXT};
}}
QProgressBar::chunk {{
    background: qlineargradient(x1:0, y1:0, x2:1, y2:0, stop:0 {COL_JADE}, stop:0.55 {COL_MINT}, stop:1 {COL_GOLD});
    border-radius: 4px;
}}
QCheckBox {{
    spacing: 7px;
    color: {COL_TEXT};
}}
QCheckBox::indicator {{
    width: 16px;
    height: 16px;
    border-radius: 5px;
    border: 1px solid rgba(255, 255, 255, 0.22);
    background: #131926;
}}
QCheckBox::indicator:hover {{
    border-color: {COL_MINT};
}}
QCheckBox::indicator:checked {{
    background: {COL_MINT};
    border-color: {COL_MINT};
}}
QSlider::groove:horizontal {{
    height: 5px;
    background: #111622;
    border: 1px solid rgba(255, 255, 255, 0.08);
    border-radius: 3px;
}}
QSlider::sub-page:horizontal {{
    background: qlineargradient(x1:0, y1:0, x2:1, y2:0, stop:0 {COL_JADE}, stop:1 {COL_MINT});
    border-radius: 3px;
}}
QSlider::handle:horizontal {{
    background: {COL_MINT};
    border: 2px solid {COL_WINDOW_BG};
    width: 14px;
    height: 14px;
    margin: -5px 0;
    border-radius: 7px;
}}
QScrollArea {{
    border: none;
    background: transparent;
}}
QScrollBar:vertical {{
    background: transparent;
    width: 8px;
    margin: 2px;
}}
QScrollBar::handle:vertical {{
    background: rgba(148, 163, 184, 0.28);
    min-height: 28px;
    border-radius: 4px;
}}
QScrollBar::handle:vertical:hover {{
    background: rgba(0, 229, 153, 0.48);
}}
QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {{
    height: 0px;
}}
QScrollBar::add-page:vertical, QScrollBar::sub-page:vertical {{
    background: transparent;
}}
QLabel {{
    background: transparent;
    border: none;
}}
"""


__all__ = [
    "COL_SIDEBAR",
    "COL_SIDEBAR_ACTIVE",
    "COL_SIDEBAR_HOVER",
    "COL_WINDOW_BG",
    "COL_CARD_BG",
    "COL_CARD_BORDER",
    "COL_CARD_BORDER_HEX",
    "COL_TILE_BG",
    "COL_TILE_BORDER",
    "COL_GOLD",
    "COL_GOLD_SOFT",
    "COL_MINT",
    "COL_MINT_SOFT",
    "COL_JADE",
    "COL_JADE_BORDER",
    "COL_CRIMSON",
    "COL_CRIMSON_SOFT",
    "COL_AMBER",
    "COL_AMBER_SOFT",
    "COL_TEXT",
    "COL_TEXT_SEC",
    "COL_TEXT_MUTED",
    "DEFAULT_APP_ICON_PATH",
    "MIQAT_APP_ICON_SVG",
    "DUOTONE_ICONS",
    "render_svg_pixmap",
    "get_pixmap",
    "get_icon",
    "create_miqat_app_icon",
    "export_app_icon_svg",
    "build_app_qss",
]
