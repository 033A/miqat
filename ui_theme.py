#!/usr/bin/env python3
"""Centralized Miqat 6-Theme Design System, inline SVG duotone icons, and QSS builder.

Pure PyQt6 + Python stdlib (zero external image or font dependencies).
"""

from __future__ import annotations

import struct
from pathlib import Path
from typing import Any

from PyQt6.QtCore import QBuffer, QByteArray, QIODevice, QRectF, Qt
from PyQt6.QtGui import QIcon, QImage, QPainter, QPixmap
from platform_utils import IS_WINDOWS, get_data_dir

try:
    from PyQt6.QtSvg import QSvgRenderer  # type: ignore[import-not-found]
except Exception:
    QSvgRenderer = None  # type: ignore[assignment]


# ---------------------------------------------------------------------------
# Pure-Python Color & WCAG Contrast Helpers
# ---------------------------------------------------------------------------

def _hex_to_rgb(color: str) -> tuple[int, int, int]:
    c = str(color or "#000000").strip().lstrip("#")
    if len(c) == 3:
        c = "".join(ch * 2 for ch in c)
    if len(c) != 6:
        return (0, 0, 0)
    try:
        return (int(c[0:2], 16), int(c[2:4], 16), int(c[4:6], 16))
    except ValueError:
        return (0, 0, 0)


def _rgb_to_hex(rgb: tuple[int, int, int]) -> str:
    r, g, b = (max(0, min(255, int(v))) for v in rgb)
    return f"#{r:02X}{g:02X}{b:02X}"


def _rgba(color: str, alpha: float) -> str:
    r, g, b = _hex_to_rgb(color)
    a = max(0.0, min(1.0, float(alpha)))
    return f"rgba({r}, {g}, {b}, {a:.2f})"


def _mix_hex(a: str, b: str, t: float) -> str:
    ra, ga, ba = _hex_to_rgb(a)
    rb, gb, bb = _hex_to_rgb(b)
    f = max(0.0, min(1.0, float(t)))
    return _rgb_to_hex(
        (
            round(ra + (rb - ra) * f),
            round(ga + (gb - ga) * f),
            round(ba + (bb - ba) * f),
        )
    )


def _relative_luminance(color: str) -> float:
    def _lin(ch: int) -> float:
        s = ch / 255.0
        return s / 12.92 if s <= 0.03928 else ((s + 0.055) / 1.055) ** 2.4

    r, g, b = _hex_to_rgb(color)
    return 0.2126 * _lin(r) + 0.7152 * _lin(g) + 0.0722 * _lin(b)


def _contrast_ratio(c1: str, c2: str) -> float:
    l1 = _relative_luminance(c1)
    l2 = _relative_luminance(c2)
    hi, lo = max(l1, l2), min(l1, l2)
    return (hi + 0.05) / (lo + 0.05)


def _contrast_text(bg_hex: str, dark_ink: str = "#0B1018", light_ink: str = "#FFFFFF") -> str:
    return dark_ink if _contrast_ratio(bg_hex, dark_ink) >= _contrast_ratio(bg_hex, light_ink) else light_ink


# ---------------------------------------------------------------------------
# 6-Theme Token Registry
# ---------------------------------------------------------------------------

DEFAULT_THEME_ID = "nocturnal_emerald"

THEME_ORDER: tuple[str, ...] = (
    "nocturnal_emerald",
    "warm_daylight",
    "frosted_aurora",
    "desert_dusk",
    "andalusian_cobalt",
    "oled_stealth",
)

_RAW_THEMES: dict[str, dict[str, Any]] = {
    "nocturnal_emerald": {
        "id": "nocturnal_emerald",
        "name_key": "theme_nocturnal_emerald",
        "sidebar": "#093624",
        "sidebar_active": "#124E35",
        "sidebar_text": "#F8FAFC",
        "bg": "#111622",
        "card": "#1A2130",
        "surface": "#212A3C",
        "border": "rgba(255, 255, 255, 0.08)",
        "border_hex": "#2A3447",
        "primary": "#E6C252",
        "accent": "#00E599",
        "floating_bg": "#124E35",
        "floating_border": "#00E599",
        "danger": "#EF4444",
        "warning": "#F59E0B",
        "text": "#F8FAFC",
        "text_secondary": "#94A3B8",
        "text_muted": "#64748B",
        "is_light": False,
        "secondary_glow": "#38BDF8",
    },
    "warm_daylight": {
        "id": "warm_daylight",
        "name_key": "theme_warm_daylight",
        "sidebar": "#EAE0CE",
        "sidebar_active": "#DFD1B8",
        "sidebar_text": "#23201C",
        "bg": "#F7F2E8",
        "card": "#FFFDF9",
        "surface": "#F2EADF",
        "border": "rgba(35, 32, 28, 0.12)",
        "border_hex": "#D8CEBC",
        "primary": "#C85A32",
        "accent": "#4F7D63",
        "floating_bg": "#E4EFE7",
        "floating_border": "#5E8B6E",
        "danger": "#DC2626",
        "warning": "#D97706",
        "text": "#20231E",
        "text_secondary": "#57534E",
        "text_muted": "#78716C",
        "is_light": True,
        "secondary_glow": "#8DA37C",
    },
    "frosted_aurora": {
        "id": "frosted_aurora",
        "name_key": "theme_frosted_aurora",
        "sidebar": "#10132A",
        "sidebar_active": "#1E244D",
        "sidebar_text": "#F1F5FF",
        "bg": "#0C0F22",
        "card": "#161B36",
        "surface": "#20274A",
        "border": "rgba(148, 163, 255, 0.16)",
        "border_hex": "#2F396B",
        "primary": "#00E5FF",
        "accent": "#00FF94",
        "secondary_glow": "#A855F7",
        "floating_bg": "#142F3B",
        "floating_border": "#00E5FF",
        "danger": "#F43F5E",
        "warning": "#FBBF24",
        "text": "#F1F5FF",
        "text_secondary": "#A5B4FC",
        "text_muted": "#6D78A8",
        "is_light": False,
    },
    "desert_dusk": {
        "id": "desert_dusk",
        "name_key": "theme_desert_dusk",
        "sidebar": "#221712",
        "sidebar_active": "#332219",
        "sidebar_text": "#F7EDE2",
        "bg": "#16110E",
        "card": "#201814",
        "surface": "#2B201A",
        "border": "rgba(245, 211, 162, 0.10)",
        "border_hex": "#3C2D24",
        "primary": "#D97724",
        "accent": "#688E6B",
        "floating_bg": "#212E22",
        "floating_border": "#688E6B",
        "danger": "#E05252",
        "warning": "#E59F3C",
        "text": "#F5E9DC",
        "text_secondary": "#C4AC96",
        "text_muted": "#8C7664",
        "is_light": False,
        "secondary_glow": "#925A31",
    },
    "andalusian_cobalt": {
        "id": "andalusian_cobalt",
        "name_key": "theme_andalusian_cobalt",
        "sidebar": "#102B6B",
        "sidebar_active": "#1C3F8F",
        "sidebar_text": "#F8FAFC",
        "bg": "#F4F7FA",
        "card": "#FFFFFF",
        "surface": "#EDF2F7",
        "border": "rgba(16, 43, 107, 0.12)",
        "border_hex": "#CBD5E1",
        "primary": "#0D9488",
        "accent": "#C89A2E",
        "floating_bg": "#E6F6F4",
        "floating_border": "#0D9488",
        "danger": "#DC2626",
        "warning": "#D97706",
        "text": "#0F172A",
        "text_secondary": "#475569",
        "text_muted": "#64748B",
        "is_light": True,
        "secondary_glow": "#0284C7",
    },
    "oled_stealth": {
        "id": "oled_stealth",
        "name_key": "theme_oled_stealth",
        "sidebar": "#000000",
        "sidebar_active": "#14161B",
        "sidebar_text": "#F4F4F5",
        "bg": "#000000",
        "card": "#0C0D10",
        "surface": "#14161B",
        "border": "#22252A",
        "border_hex": "#22252A",
        "primary": "#E4E4E7",
        "accent": "#38BDF8",
        "signal_mint": "#10B981",
        "floating_bg": "#0A1A24",
        "floating_border": "#38BDF8",
        "danger": "#EF4444",
        "warning": "#F59E0B",
        "text": "#F4F4F5",
        "text_secondary": "#A1A1AA",
        "text_muted": "#71717A",
        "is_light": False,
        "secondary_glow": "#10B981",
    },
}


def _enrich_theme(raw: dict[str, Any]) -> dict[str, Any]:
    t = dict(raw)
    is_light = bool(t["is_light"])
    sidebar_is_light = _relative_luminance(t["sidebar"]) > 0.45
    ok_col = str(t.get("signal_mint") or t["accent"])

    t["ok"] = ok_col
    t["secondary_glow"] = str(t.get("secondary_glow") or t["accent"])
    t["sidebar_is_light"] = sidebar_is_light
    t["swatches"] = [t["sidebar"], t["bg"], t["primary"], t["accent"]]
    t["on_primary"] = _contrast_text(t["primary"])
    t["on_accent"] = _contrast_text(t["accent"])
    t["on_floating"] = _contrast_text(t["floating_bg"], dark_ink=t["text"], light_ink="#F8FAFC")

    t["sidebar_hover"] = _mix_hex(t["sidebar"], t["sidebar_active"], 0.55)
    t["sidebar_muted"] = _mix_hex(t["sidebar_text"], t["sidebar"], 0.35)
    t["sidebar_inactive_text"] = _mix_hex(t["sidebar_text"], t["sidebar"], 0.22)
    t["sidebar_footer_bg"] = (
        _rgba(t["sidebar_text"], 0.06) if sidebar_is_light else _rgba("#000000", 0.26)
    )
    t["sidebar_border"] = (
        _rgba(t["sidebar_text"], 0.14) if sidebar_is_light else _rgba("#FFFFFF", 0.10)
    )

    t["input_bg"] = _mix_hex(t["bg"], t["card"], 0.35) if not is_light else t["card"]
    t["hover_bg"] = _mix_hex(t["surface"], t["text"], 0.08 if not is_light else 0.05)
    t["pressed_bg"] = _mix_hex(t["surface"], t["bg"], 0.35)
    t["disabled_bg"] = _mix_hex(t["bg"], t["surface"], 0.45)
    t["border_strong"] = _rgba(t["text"], 0.20 if is_light else 0.16)
    t["tile_border"] = _rgba(t["text"], 0.10 if is_light else 0.07)
    t["active_card_bg"] = _mix_hex(t["card"], t["primary"], 0.10 if is_light else 0.09)

    t["primary_soft"] = _rgba(t["primary"], 0.14 if is_light else 0.16)
    t["primary_border"] = _rgba(t["primary"], 0.48 if is_light else 0.45)
    t["accent_soft"] = _rgba(t["accent"], 0.14 if is_light else 0.14)
    t["accent_border"] = _rgba(t["accent"], 0.45 if is_light else 0.45)
    t["ok_soft"] = _rgba(ok_col, 0.14)
    t["danger_soft"] = _rgba(t["danger"], 0.12 if is_light else 0.15)
    t["warning_soft"] = _rgba(t["warning"], 0.13 if is_light else 0.14)

    t["danger_text"] = "#B91C1C" if is_light else "#FCA5A5"
    t["warning_text"] = "#B45309" if is_light else "#FCD34D"
    t["ok_text"] = _mix_hex(ok_col, "#000000", 0.22) if is_light else ok_col
    t["info_text"] = t["accent"] if not is_light else _mix_hex(t["accent"], "#000000", 0.20)
    t["ring_mid"] = t["secondary_glow"]
    return t


THEMES: dict[str, dict[str, Any]] = {
    tid: _enrich_theme(_RAW_THEMES[tid]) for tid in THEME_ORDER
}

_ACTIVE_THEME_ID: str = DEFAULT_THEME_ID


def resolve_theme_id(theme_id: str | None) -> str:
    if isinstance(theme_id, str) and theme_id in THEMES:
        return theme_id
    return DEFAULT_THEME_ID


def get_active_theme_id() -> str:
    return _ACTIVE_THEME_ID


def get_theme(theme_id: str | None = None) -> dict[str, Any]:
    tid = _ACTIVE_THEME_ID if theme_id is None else resolve_theme_id(theme_id)
    return THEMES[tid]


def set_active_theme(theme_id: str | None) -> dict[str, Any]:
    global _ACTIVE_THEME_ID
    _ACTIVE_THEME_ID = resolve_theme_id(theme_id)
    return THEMES[_ACTIVE_THEME_ID]


# ---------------------------------------------------------------------------
# Backward-Compatible Design System Constants (Default: Nocturnal Emerald)
# ---------------------------------------------------------------------------

_DEF = THEMES[DEFAULT_THEME_ID]
COL_SIDEBAR = _DEF["sidebar"]
COL_SIDEBAR_ACTIVE = _DEF["sidebar_active"]
COL_SIDEBAR_HOVER = _DEF["sidebar_hover"]
COL_WINDOW_BG = _DEF["bg"]
COL_CARD_BG = _DEF["card"]
COL_CARD_BORDER = _DEF["border"]
COL_CARD_BORDER_HEX = _DEF["border_hex"]
COL_TILE_BG = _DEF["surface"]
COL_TILE_BORDER = _DEF["tile_border"]

COL_GOLD = _DEF["primary"]
COL_GOLD_SOFT = _DEF["primary_soft"]
COL_MINT = _DEF["accent"]
COL_MINT_SOFT = _DEF["accent_soft"]
COL_JADE = _DEF["floating_bg"]
COL_JADE_BORDER = "#22C55E"
COL_CRIMSON = _DEF["danger"]
COL_CRIMSON_SOFT = _DEF["danger_soft"]
COL_AMBER = _DEF["warning"]
COL_AMBER_SOFT = _DEF["warning_soft"]

COL_TEXT = _DEF["text"]
COL_TEXT_SEC = _DEF["text_secondary"]
COL_TEXT_MUTED = _DEF["text_muted"]

DEFAULT_APP_ICON_PATH = (
    Path.home() / ".local" / "share" / "icons" / "hicolor" / "scalable" / "apps" / "miqat.svg"
)


# ---------------------------------------------------------------------------
# Pure SVG App Emblem (Crescent + Clock + Shield) — Theme-Parameterized
# ---------------------------------------------------------------------------

def build_app_icon_svg(theme_id: str | None = None) -> str:
    """Return theme-tinted scalable SVG app emblem (Crescent + Clock + Shield)."""
    t = get_theme(theme_id)
    bg_a = _mix_hex(t["sidebar"], t["primary"], 0.10) if not t["sidebar_is_light"] else t["sidebar_active"]
    bg_b = t["sidebar"]
    bg_c = t["bg"] if not t["sidebar_is_light"] else _mix_hex(t["sidebar"], t["primary"], 0.08)
    primary = t["primary"]
    accent = t["accent"]
    mid = _mix_hex(primary, accent, 0.5)
    shield_top = _mix_hex(t["sidebar"], accent, 0.22) if not t["sidebar_is_light"] else _mix_hex(t["card"], accent, 0.16)
    shield_bot = t["sidebar"]
    hand_col = t["sidebar_text"]
    return f"""<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 128 128" width="128" height="128">
  <defs>
    <linearGradient id="bgGrad" x1="0%" y1="0%" x2="100%" y2="100%">
      <stop offset="0%" stop-color="{bg_a}"/>
      <stop offset="52%" stop-color="{bg_b}"/>
      <stop offset="100%" stop-color="{bg_c}"/>
    </linearGradient>
    <linearGradient id="rimGrad" x1="0%" y1="0%" x2="100%" y2="100%">
      <stop offset="0%" stop-color="{accent}" stop-opacity="0.78"/>
      <stop offset="50%" stop-color="{bg_a}" stop-opacity="0.5"/>
      <stop offset="100%" stop-color="{primary}" stop-opacity="0.75"/>
    </linearGradient>
    <linearGradient id="crescentGrad" x1="15%" y1="10%" x2="85%" y2="90%">
      <stop offset="0%" stop-color="{primary}"/>
      <stop offset="55%" stop-color="{mid}"/>
      <stop offset="100%" stop-color="{accent}"/>
    </linearGradient>
    <linearGradient id="shieldGrad" x1="0%" y1="0%" x2="0%" y2="100%">
      <stop offset="0%" stop-color="{shield_top}"/>
      <stop offset="100%" stop-color="{shield_bot}"/>
    </linearGradient>
    <radialGradient id="coreGlow" cx="46%" cy="46%" r="42%">
      <stop offset="0%" stop-color="{accent}" stop-opacity="0.28"/>
      <stop offset="65%" stop-color="{bg_a}" stop-opacity="0.08"/>
      <stop offset="100%" stop-color="{bg_b}" stop-opacity="0"/>
    </radialGradient>
  </defs>

  <rect x="6" y="6" width="116" height="116" rx="28" fill="url(#bgGrad)" stroke="url(#rimGrad)" stroke-width="3"/>
  <circle cx="58" cy="58" r="46" fill="url(#coreGlow)"/>

  <g stroke="{primary}" stroke-opacity="0.55" stroke-width="2.5" stroke-linecap="round">
    <line x1="58" y1="24" x2="58" y2="30"/>
    <line x1="58" y1="86" x2="58" y2="92"/>
    <line x1="24" y1="58" x2="30" y2="58"/>
    <line x1="86" y1="58" x2="92" y2="58"/>
  </g>

  <circle cx="58" cy="58" r="35" fill="none" stroke="{accent}" stroke-opacity="0.28" stroke-width="2"/>
  <path d="M76 23.5 A38 38 0 1 0 92 75 A31 31 0 1 1 76 23.5 Z" fill="url(#crescentGrad)"/>

  <g stroke-linecap="round" stroke-linejoin="round">
    <line x1="58" y1="58" x2="58" y2="38" stroke="{hand_col}" stroke-width="4"/>
    <line x1="58" y1="58" x2="73" y2="52" stroke="{primary}" stroke-width="3.5"/>
    <circle cx="58" cy="58" r="4.5" fill="{primary}" stroke="{bg_b}" stroke-width="1.5"/>
  </g>

  <g transform="translate(68, 62)">
    <path d="M23 4 L42 11.5 L42 25.5 C42 38.5 33.8 48.5 23 53 C12.2 48.5 4 38.5 4 25.5 L4 11.5 Z"
          fill="url(#shieldGrad)" stroke="{primary}" stroke-width="3" stroke-linejoin="round"/>
    <path d="M23 9.5 L36.5 15 L36.5 25 C36.5 34.5 30.6 42.2 23 46 C15.4 42.2 9.5 34.5 9.5 25 L9.5 15 Z"
          fill="{accent}" fill-opacity="0.16" stroke="{accent}" stroke-opacity="0.55" stroke-width="1.2" stroke-linejoin="round"/>
    <path d="M15.5 27.5 L20.8 32.8 L31.2 21.5" fill="none" stroke="{accent}" stroke-width="3.6"
          stroke-linecap="round" stroke-linejoin="round"/>
  </g>
</svg>
"""


MIQAT_APP_ICON_SVG = build_app_icon_svg(DEFAULT_THEME_ID)


# ---------------------------------------------------------------------------
# Duotone Icon Pack (24x24, 1.75px strokes, theme-aware duotone fills)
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

_PIXMAP_CACHE: dict[tuple[str, int, str, str, str], QPixmap] = {}


def clear_icon_cache() -> None:
    _PIXMAP_CACHE.clear()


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
    theme_id: str | None = None,
    on_sidebar: bool = False,
) -> QPixmap:
    """Return a cached duotone SVG QPixmap keyed by (name, size, stroke, fill, theme_id)."""
    resolved_tid = _ACTIVE_THEME_ID if theme_id is None else resolve_theme_id(theme_id)
    t = THEMES[resolved_tid]
    template = DUOTONE_ICONS.get(name, DUOTONE_ICONS["timeline"])
    if color is not None:
        stroke = color
        fill = color
    elif on_sidebar:
        stroke = t["primary"] if active else t["sidebar_inactive_text"]
        fill = t["primary"] if active else t["accent"]
    else:
        stroke = t["primary"] if active else t["text_secondary"]
        fill = t["primary"] if active else t["accent"]

    key = (name, int(size), stroke, fill, resolved_tid)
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
    theme_id: str | None = None,
    on_sidebar: bool = False,
) -> QIcon:
    """Return a QIcon with theme-aware normal/active duotone SVG pixmaps."""
    if color is not None or active:
        return QIcon(
            get_pixmap(name, size=size, active=active, color=color, theme_id=theme_id, on_sidebar=on_sidebar)
        )
    icon = QIcon()
    icon.addPixmap(
        get_pixmap(name, size=size, active=False, theme_id=theme_id, on_sidebar=on_sidebar),
        QIcon.Mode.Normal,
        QIcon.State.Off,
    )
    icon.addPixmap(
        get_pixmap(name, size=size, active=True, theme_id=theme_id, on_sidebar=on_sidebar),
        QIcon.Mode.Normal,
        QIcon.State.On,
    )
    icon.addPixmap(
        get_pixmap(name, size=size, active=True, theme_id=theme_id, on_sidebar=on_sidebar),
        QIcon.Mode.Active,
        QIcon.State.On,
    )
    return icon


def create_miqat_app_icon(theme_id: str | None = None) -> QIcon:
    """Build multi-resolution Miqat window/tray icon from inline SVG emblem."""
    svg = build_app_icon_svg(theme_id)
    icon = QIcon()
    for sz in (32, 64, 128):
        pm = render_svg_pixmap(svg, sz)
        if not pm.isNull():
            icon.addPixmap(pm)
    return icon


def export_app_icon_svg(target_path: Path | None = None) -> Path:
    """Write the scalable Miqat SVG app icon to hicolor icons dir (or data dir on Windows)."""
    if target_path is not None:
        out = Path(target_path)
    elif IS_WINDOWS:
        out = get_data_dir() / "miqat.svg"
    else:
        out = Path.home() / ".local" / "share" / "icons" / "hicolor" / "scalable" / "apps" / "miqat.svg"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(MIQAT_APP_ICON_SVG, encoding="utf-8")
    return out


def export_app_icon_ico(
    target_path: Path | str,
    sizes: tuple[int, ...] = (16, 32, 48, 64, 128, 256),
    theme_id: str | None = None,
) -> Path:
    """Generate a multi-resolution PNG-in-ICO Windows icon from the inline SVG emblem.

    Uses only PyQt6 and Python stdlib (zero Pillow dependency).
    """
    out = Path(target_path)
    out.parent.mkdir(parents=True, exist_ok=True)
    svg = build_app_icon_svg(theme_id)
    png_blobs: list[tuple[int, bytes]] = []
    for sz in sizes:
        img = QImage(sz, sz, QImage.Format.Format_ARGB32)
        img.fill(Qt.GlobalColor.transparent)
        painter = QPainter(img)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)
        if QSvgRenderer is not None:
            renderer = QSvgRenderer(QByteArray(svg.encode("utf-8")))
            if renderer.isValid():
                renderer.render(painter, QRectF(0, 0, sz, sz))
        painter.end()
        buf = QByteArray()
        qbuf = QBuffer(buf)
        qbuf.open(QIODevice.OpenModeFlag.WriteOnly)
        img.save(qbuf, "PNG")
        qbuf.close()
        png_blobs.append((sz, bytes(buf)))

    # ICO header: reserved(2), type=1(2), count(2)
    header = struct.pack("<HHH", 0, 1, len(png_blobs))
    entries = bytearray()
    payload = bytearray()
    offset = 6 + 16 * len(png_blobs)
    for sz, blob in png_blobs:
        dim = 0 if sz >= 256 else sz
        entries += struct.pack("<BBBBHHII", dim, dim, 0, 0, 1, 32, len(blob), offset)
        payload += blob
        offset += len(blob)

    out.write_bytes(header + bytes(entries) + bytes(payload))
    return out


# ---------------------------------------------------------------------------
# Theme-Aware Global PyQt6 QSS Builder
# ---------------------------------------------------------------------------

def build_qss(theme_id: str | None = None) -> str:
    """Build the complete unified Miqat QSS stylesheet for ``theme_id``."""
    t = get_theme(theme_id)
    is_light = bool(t["is_light"])
    prim_hover = _mix_hex(t["primary"], "#FFFFFF" if not is_light else "#000000", 0.14)
    fl_hover = _mix_hex(t["floating_bg"], t["accent"], 0.16)
    scroll_bg = _rgba(t["text_secondary"], 0.30 if not is_light else 0.36)
    scroll_hover = _rgba(t["accent"], 0.52)
    tab_sel_text = t["primary"] if not is_light else _mix_hex(t["primary"], "#000000", 0.18)
    acc_btn_text = _mix_hex(t["accent"], "#000000", 0.25) if is_light else t["accent"]
    acc_btn_bg = _rgba(t["accent"], 0.14 if is_light else 0.16)
    prim_btn_fg = t["on_floating"] if not is_light else t["text"]
    check_border = _rgba(t["text"], 0.32 if is_light else 0.24)
    nav_checked_fg = t["sidebar_text"]
    nav_hover_fg = t["sidebar_text"]
    btn_border = _rgba(t["text"], 0.14 if is_light else 0.10)
    btn_border_hover = _rgba(t["text"], 0.24 if is_light else 0.18)
    menu_bg = t["card"]

    return f"""
QMainWindow, QWidget, QDialog {{
    background-color: {t["bg"]};
    color: {t["text"]};
    font-family: "Noto Sans", "Inter", system-ui, sans-serif;
    font-size: 13px;
}}
QFrame#sidebar {{
    background-color: {t["sidebar"]};
    border: none;
    border-right: 1px solid {t["sidebar_border"]};
}}
QFrame#sidebar QLabel {{
    background: transparent;
    border: none;
}}
QFrame#sidebarFooter {{
    background-color: {t["sidebar_footer_bg"]};
    border-top: 1px solid {t["sidebar_border"]};
    border-radius: 10px;
}}
QPushButton#navBtn {{
    background-color: transparent;
    color: {t["sidebar_inactive_text"]};
    border: none;
    border-left: 3px solid transparent;
    border-radius: 10px;
    padding: 9px 12px;
    font-size: 13px;
    font-weight: 600;
    text-align: left;
}}
QPushButton#navBtn:hover {{
    background-color: {t["sidebar_hover"]};
    color: {nav_hover_fg};
}}
QPushButton#navBtn:checked {{
    background-color: {t["sidebar_active"]};
    color: {nav_checked_fg};
    border-left: 3px solid {t["primary"]};
    font-weight: 700;
}}
QFrame#card, QFrame#bentoCard, QFrame#heroCard {{
    background-color: {t["card"]};
    border: 1px solid {t["border"]};
    border-radius: 14px;
}}
QFrame#innerTile {{
    background-color: {t["surface"]};
    border: 1px solid {t["tile_border"]};
    border-radius: 10px;
}}
QFrame#activeCard {{
    background-color: {t["active_card_bg"]};
    border: 1.5px solid {t["primary"]};
    border-radius: 14px;
}}
QTabWidget::pane {{
    border: 1px solid {t["border"]};
    border-radius: 14px;
    background: {t["card"]};
    padding: 8px;
}}
QTabBar::tab {{
    background: {t["surface"]};
    color: {t["text_secondary"]};
    padding: 7px 14px;
    margin-right: 6px;
    border: 1px solid {t["border"]};
    border-bottom: none;
    border-top-left-radius: 9px;
    border-top-right-radius: 9px;
    font-weight: 600;
    font-size: 12.5px;
}}
QTabBar::tab:hover {{
    background: {t["hover_bg"]};
    color: {t["text"]};
}}
QTabBar::tab:selected {{
    background: {t["floating_bg"]};
    color: {tab_sel_text};
    border-color: {t["primary_border"]};
    border-bottom: 2px solid {t["primary"]};
}}
QPushButton {{
    background-color: {t["surface"]};
    color: {t["text"]};
    border: 1px solid {btn_border};
    border-radius: 8px;
    padding: 6px 12px;
    font-weight: 600;
    font-size: 12.5px;
}}
QPushButton:hover {{
    background-color: {t["hover_bg"]};
    border-color: {btn_border_hover};
}}
QPushButton:pressed {{
    background-color: {t["pressed_bg"]};
}}
QPushButton:disabled {{
    background-color: {t["disabled_bg"]};
    color: {t["text_muted"]};
    border-color: {t["border"]};
}}
QPushButton#primary {{
    background-color: {t["floating_bg"]};
    border: 1px solid {t["floating_border"]};
    color: {prim_btn_fg};
}}
QPushButton#primary:hover {{
    background-color: {fl_hover};
    border-color: {t["accent"]};
}}
QPushButton#primary:disabled {{
    background-color: {t["disabled_bg"]};
    border-color: {t["border"]};
    color: {t["text_muted"]};
}}
QPushButton#goldBtn {{
    background-color: {t["primary"]};
    border: 1px solid {t["primary"]};
    color: {t["on_primary"]};
    font-weight: 800;
}}
QPushButton#goldBtn:hover {{
    background-color: {prim_hover};
}}
QPushButton#accent {{
    background-color: {acc_btn_bg};
    border: 1px solid {t["accent_border"]};
    color: {acc_btn_text};
}}
QPushButton#accent:hover {{
    background-color: {t["floating_bg"]};
    border-color: {t["accent"]};
}}
QPushButton#warn {{
    background-color: {t["warning_soft"]};
    border: 1px solid {t["warning"]};
    color: {t["warning_text"]};
}}
QPushButton#warn:hover {{
    background-color: {_rgba(t["warning"], 0.26)};
}}
QPushButton#danger {{
    background-color: {t["danger_soft"]};
    border: 1px solid {t["danger"]};
    color: {t["danger_text"]};
}}
QPushButton#danger:hover {{
    background-color: {_rgba(t["danger"], 0.24)};
}}
QLineEdit, QComboBox, QSpinBox, QTextEdit, QListWidget, QTimeEdit {{
    background-color: {t["input_bg"]};
    color: {t["text"]};
    border: 1px solid {btn_border};
    border-radius: 8px;
    padding: 5px 8px;
}}
QLineEdit:focus, QComboBox:focus, QSpinBox:focus, QTextEdit:focus, QTimeEdit:focus {{
    border-color: {t["accent"]};
}}
QComboBox::drop-down {{
    border: none;
    width: 22px;
}}
QComboBox QAbstractItemView {{
    background-color: {t["card"]};
    color: {t["text"]};
    border: 1px solid {t["border_hex"]};
    selection-background-color: {t["floating_bg"]};
    selection-color: {t["primary"] if not is_light else t["text"]};
}}
QProgressBar {{
    background-color: {t["bg"]};
    border: 1px solid {t["border"]};
    border-radius: 5px;
    text-align: center;
    color: {t["text"]};
}}
QProgressBar::chunk {{
    background: qlineargradient(x1:0, y1:0, x2:1, y2:0, stop:0 {t["floating_bg"]}, stop:0.55 {t["accent"]}, stop:1 {t["primary"]});
    border-radius: 4px;
}}
QCheckBox, QRadioButton {{
    spacing: 7px;
    color: {t["text"]};
}}
QCheckBox::indicator {{
    width: 16px;
    height: 16px;
    border-radius: 5px;
    border: 1px solid {check_border};
    background: {t["input_bg"]};
}}
QCheckBox::indicator:hover {{
    border-color: {t["accent"]};
}}
QCheckBox::indicator:checked {{
    background: {t["accent"]};
    border-color: {t["accent"]};
}}
QSlider::groove:horizontal {{
    height: 5px;
    background: {t["bg"]};
    border: 1px solid {t["border"]};
    border-radius: 3px;
}}
QSlider::sub-page:horizontal {{
    background: qlineargradient(x1:0, y1:0, x2:1, y2:0, stop:0 {t["floating_bg"]}, stop:1 {t["accent"]});
    border-radius: 3px;
}}
QSlider::handle:horizontal {{
    background: {t["accent"]};
    border: 2px solid {t["bg"]};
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
    background: {scroll_bg};
    min-height: 28px;
    border-radius: 4px;
}}
QScrollBar::handle:vertical:hover {{
    background: {scroll_hover};
}}
QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {{
    height: 0px;
}}
QScrollBar::add-page:vertical, QScrollBar::sub-page:vertical {{
    background: transparent;
}}
QMenu {{
    background-color: {menu_bg};
    color: {t["text"]};
    border: 1px solid {t["border_hex"]};
    border-radius: 8px;
    padding: 4px;
}}
QMenu::item {{
    padding: 6px 14px;
    border-radius: 6px;
}}
QMenu::item:selected {{
    background-color: {t["floating_bg"]};
    color: {t["text"]};
}}
QLabel {{
    background: transparent;
    border: none;
}}
"""


build_app_qss = build_qss


__all__ = [
    "DEFAULT_THEME_ID",
    "THEME_ORDER",
    "THEMES",
    "resolve_theme_id",
    "get_active_theme_id",
    "get_theme",
    "set_active_theme",
    "clear_icon_cache",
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
    "build_app_icon_svg",
    "MIQAT_APP_ICON_SVG",
    "DUOTONE_ICONS",
    "render_svg_pixmap",
    "get_pixmap",
    "get_icon",
    "create_miqat_app_icon",
    "export_app_icon_svg",
    "build_qss",
    "build_app_qss",
]
