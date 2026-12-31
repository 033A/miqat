#!/usr/bin/env python3
"""Worldwide Location & Prayer Engine for Miqat.

Provides country-aware prayer calculation methods, DST-aware solar fallback
with high-latitude adjustments, timezone lookup, and async QThread workers
for AlAdhan timings, IP geolocation, and OpenStreetMap Nominatim city search.
"""

from __future__ import annotations

import json
import math
import re
import urllib.parse
import urllib.request
from datetime import date, datetime
from zoneinfo import ZoneInfo

from PyQt6.QtCore import QThread, pyqtSignal

USER_AGENT = "Miqat/2.0"
PRAYER_KEYS = ("Fajr", "Sunrise", "Dhuhr", "Asr", "Maghrib", "Isha")

ANCHOR_MODES: tuple[str, ...] = ("prayer", "circadian", "fixed")
DEFAULT_ANCHOR_MODE: str = "prayer"
ANCHOR_SLOTS: tuple[str, ...] = ("Fajr", "Dhuhr", "Asr", "Maghrib", "Isha")
ANCHOR_KEYS: tuple[str, ...] = ("anchor_1", "anchor_2", "anchor_3", "anchor_4", "anchor_5")
SLOT_TO_ANCHOR_KEY: dict[str, str] = dict(zip(ANCHOR_SLOTS, ANCHOR_KEYS))

FIXED_ANCHOR_PRESETS: dict[str, dict[str, str]] = {
    "early_bird": {
        "anchor_1": "05:30",
        "anchor_2": "11:00",
        "anchor_3": "14:00",
        "anchor_4": "17:30",
        "anchor_5": "20:30",
    },
    "standard": {
        "anchor_1": "07:00",
        "anchor_2": "12:30",
        "anchor_3": "15:30",
        "anchor_4": "18:30",
        "anchor_5": "21:30",
    },
    "night_owl": {
        "anchor_1": "09:00",
        "anchor_2": "14:00",
        "anchor_3": "17:00",
        "anchor_4": "20:30",
        "anchor_5": "23:30",
    },
}
DEFAULT_FIXED_ANCHORS: dict[str, str] = dict(FIXED_ANCHOR_PRESETS["standard"])

ANCHOR_ENGLISH_NAMES: dict[str, dict[str, str]] = {
    "prayer": {
        "Fajr": "Fajr",
        "Sunrise": "Sunrise",
        "Dhuhr": "Dhuhr",
        "Asr": "Asr",
        "Maghrib": "Maghrib",
        "Isha": "Isha",
        "Bedtime": "Bedtime",
    },
    "circadian": {
        "Fajr": "Sunrise",
        "Sunrise": "Sunrise",
        "Dhuhr": "Solar Noon",
        "Asr": "Afternoon Dip",
        "Maghrib": "Sunset",
        "Isha": "Wind-Down",
        "Bedtime": "Bedtime",
    },
    "fixed": {
        "Fajr": "Morning",
        "Sunrise": "Morning",
        "Dhuhr": "Midday",
        "Asr": "Afternoon",
        "Maghrib": "Evening",
        "Isha": "Wind-Down",
        "Bedtime": "Bedtime",
    },
}

# ---------------------------------------------------------------------------
# Public Constants
# ---------------------------------------------------------------------------

DEFAULT_LOCATION: dict = {
    "city": "Amman",
    "country": "Jordan",
    "country_code": "JO",
    "lat": 31.9539,
    "lon": 35.9106,
    "timezone": "Asia/Amman",
    "method": 23,
    "school": 0,
    "high_lat_method": 3,
}

ALADHAN_METHODS: list[tuple[int, str]] = [
    (0, "Jafari / Shia Ithna-Ashari (Qum)"),
    (1, "University of Islamic Sciences, Karachi"),
    (2, "Islamic Society of North America (ISNA)"),
    (3, "Muslim World League"),
    (4, "Umm Al-Qura University, Makkah"),
    (5, "Egyptian General Authority of Survey"),
    (7, "Institute of Geophysics, University of Tehran"),
    (8, "Gulf Region"),
    (9, "Kuwait"),
    (10, "Qatar"),
    (11, "Majlis Ugama Islam Singapura, Singapore"),
    (12, "Union Organization Islamic de France"),
    (13, "Diyanet İşleri Başkanlığı, Turkey"),
    (14, "Spiritual Administration of Muslims of Russia"),
    (15, "Moonsighting Committee Worldwide"),
    (16, "Dubai"),
    (17, "Jabatan Kemajuan Islam Malaysia (JAKIM)"),
    (18, "Tunisia"),
    (19, "Algeria"),
    (20, "Kementerian Agama Republik Indonesia (KEMENAG)"),
    (21, "Morocco"),
    (22, "Comunidade Islamica de Lisboa (Portugal)"),
    (23, "Ministry of Awqaf, Islamic Affairs and Holy Places, Jordan"),
]

_VALID_METHOD_IDS: frozenset[int] = frozenset(m_id for m_id, _ in ALADHAN_METHODS)

ASR_SCHOOLS: list[tuple[int, str]] = [
    (0, "Shafi / Maliki / Hanbali"),
    (1, "Hanafi"),
]

HIGH_LAT_METHODS: list[tuple[int, str]] = [
    (1, "Middle of the Night"),
    (2, "One Seventh of the Night"),
    (3, "Angle Based"),
]

COUNTRY_METHOD_MAP: dict[str, int] = {
    # Levant (Jordan Awqaf)
    "JO": 23,
    "PS": 23,
    "SY": 23,
    "LB": 23,
    # Arabian Peninsula & Gulf
    "SA": 4,
    "YE": 4,
    "AE": 16,
    "KW": 9,
    "QA": 10,
    "BH": 8,
    "OM": 8,
    # North America (ISNA)
    "US": 2,
    "CA": 2,
    "MX": 2,
    # North Africa & Egypt
    "EG": 5,
    "SD": 5,
    "LY": 5,
    "TN": 18,
    "DZ": 19,
    "MA": 21,
    # Turkey & Iran & Russia
    "TR": 13,
    "IR": 7,
    "RU": 14,
    # South Asia (Karachi)
    "PK": 1,
    "IN": 1,
    "BD": 1,
    "AF": 1,
    "LK": 1,
    # Southeast Asia
    "MY": 17,
    "BN": 17,
    "ID": 20,
    "SG": 11,
    # Europe
    "FR": 12,
    "PT": 22,
    "GB": 3,
    "DE": 3,
    "NO": 3,
    "SE": 3,
    "DK": 3,
    "FI": 3,
    "IS": 3,
    "NL": 3,
    "BE": 3,
    "CH": 3,
    "AT": 3,
    "ES": 3,
    "IT": 3,
    "IE": 3,
    # East Asia & Oceania
    "JP": 3,
    "KR": 3,
    "CN": 3,
    "AU": 3,
    "NZ": 3,
    # Africa & Middle East misc
    "IQ": 3,
    "ZA": 3,
    "NG": 3,
    "KE": 3,
}

# (fajr_angle_deg, isha_angle_deg_or_None, isha_minutes_after_maghrib_or_None)
_METHOD_PARAMS: dict[int, tuple[float, float | None, int | None]] = {
    0: (16.0, 14.0, None),   # Jafari
    1: (18.0, 18.0, None),   # Karachi
    2: (15.0, 15.0, None),   # ISNA
    3: (18.0, 17.0, None),   # MWL
    4: (18.5, None, 90),     # Umm Al-Qura
    5: (19.5, 17.5, None),   # Egypt
    7: (17.7, 14.0, None),   # Tehran
    8: (19.5, None, 90),     # Gulf
    9: (18.0, 17.5, None),   # Kuwait
    10: (18.0, None, 90),    # Qatar
    11: (20.0, 18.0, None),  # Singapore
    12: (12.0, 12.0, None),  # France
    13: (18.0, 17.0, None),  # Diyanet (Turkey)
    14: (16.0, 15.0, None),  # Russia
    15: (18.0, 18.0, None),  # Moonsighting Committee
    16: (18.2, 18.2, None),  # Dubai
    17: (20.0, 18.0, None),  # JAKIM (Malaysia)
    18: (18.0, 18.0, None),  # Tunisia
    19: (18.0, 17.0, None),  # Algeria
    20: (20.0, 18.0, None),  # KEMENAG (Indonesia)
    21: (19.0, 17.0, None),  # Morocco
    22: (18.0, 17.0, None),  # Portugal
    23: (18.0, 18.0, None),  # Jordan Awqaf
}

_COUNTRY_TZ_MAP: dict[str, str] = {
    "JO": "Asia/Amman",
    "PS": "Asia/Hebron",
    "SY": "Asia/Damascus",
    "LB": "Asia/Beirut",
    "IQ": "Asia/Baghdad",
    "GB": "Europe/London",
    "IE": "Europe/Dublin",
    "NO": "Europe/Oslo",
    "SE": "Europe/Stockholm",
    "DK": "Europe/Copenhagen",
    "FI": "Europe/Helsinki",
    "IS": "Atlantic/Reykjavik",
    "DE": "Europe/Berlin",
    "FR": "Europe/Paris",
    "NL": "Europe/Amsterdam",
    "BE": "Europe/Brussels",
    "CH": "Europe/Zurich",
    "AT": "Europe/Vienna",
    "ES": "Europe/Madrid",
    "IT": "Europe/Rome",
    "PT": "Europe/Lisbon",
    "TR": "Europe/Istanbul",
    "JP": "Asia/Tokyo",
    "KR": "Asia/Seoul",
    "CN": "Asia/Shanghai",
    "MY": "Asia/Kuala_Lumpur",
    "ID": "Asia/Jakarta",
    "PK": "Asia/Karachi",
    "IN": "Asia/Kolkata",
    "BD": "Asia/Dhaka",
    "LK": "Asia/Colombo",
    "EG": "Africa/Cairo",
    "SA": "Asia/Riyadh",
    "AE": "Asia/Dubai",
    "KW": "Asia/Kuwait",
    "QA": "Asia/Qatar",
    "BH": "Asia/Bahrain",
    "OM": "Asia/Muscat",
    "YE": "Asia/Aden",
    "SG": "Asia/Singapore",
    "BN": "Asia/Brunei",
    "TN": "Africa/Tunis",
    "DZ": "Africa/Algiers",
    "MA": "Africa/Casablanca",
    "LY": "Africa/Tripoli",
    "SD": "Africa/Khartoum",
    "RU": "Europe/Moscow",
    "IR": "Asia/Tehran",
    "NZ": "Pacific/Auckland",
    "ZA": "Africa/Johannesburg",
}

_HHMM_RE = re.compile(r"(\d{1,2}):(\d{2})")


# ---------------------------------------------------------------------------
# Pure Helper Functions
# ---------------------------------------------------------------------------

def _is_valid_tz(tz_name: str) -> bool:
    if not tz_name or not isinstance(tz_name, str):
        return False
    try:
        ZoneInfo(tz_name)
        return True
    except Exception:
        return False


def _clamp_float(val, lo: float, hi: float, default: float) -> float:
    if isinstance(val, bool):
        return default
    try:
        f = float(val)
    except (TypeError, ValueError):
        return default
    if not math.isfinite(f):
        return default
    return max(lo, min(hi, f))


def _coerce_int(val, valid: set[int] | frozenset[int], default: int) -> int:
    if isinstance(val, bool):
        return default
    try:
        n = int(val)
    except (TypeError, ValueError):
        return default
    return n if n in valid else default


def method_for_country(country_code: str | None) -> int:
    """Return default AlAdhan method ID for an ISO-2 country code (fallback MWL=3)."""
    if not country_code or not isinstance(country_code, str):
        return 3
    return COUNTRY_METHOD_MAP.get(country_code.strip().upper(), 3)


def prayer_cache_key(d: date, loc: dict) -> str:
    """Build deterministic cache key for a date and location configuration."""
    return (
        f"{float(loc['lat']):.2f},{float(loc['lon']):.2f}"
        f":{int(loc['method'])}:{int(loc['school'])}:{d.isoformat()}"
    )


def guess_timezone(lat: float, lon: float, country_code: str = "") -> str:
    """Guess an IANA timezone name from coordinates and optional ISO-2 country code."""
    cc = (country_code or "").strip().upper()
    if cc in _COUNTRY_TZ_MAP:
        return _COUNTRY_TZ_MAP[cc]
    if cc in ("US", "CA"):
        if lon >= -85.0:
            return "America/New_York"
        if lon >= -102.0:
            return "America/Chicago"
        if lon >= -115.0:
            return "America/Denver"
        return "America/Los_Angeles"

    # POSIX Etc/GMT sign convention is inverted: UTC+2 -> Etc/GMT-2, UTC-5 -> Etc/GMT+5.
    offset = max(-12, min(14, round(float(lon) / 15.0)))
    if offset == 0:
        return "Etc/GMT"
    if offset > 0:
        return f"Etc/GMT-{offset}"
    return f"Etc/GMT+{abs(offset)}"


def tz_offset_hours(d: date, tz_name: str, lon: float = 0.0) -> float:
    """Return DST-aware UTC offset in hours at local noon on date ``d``."""
    if tz_name and isinstance(tz_name, str):
        try:
            tz = ZoneInfo(tz_name.strip())
            dt = datetime(d.year, d.month, d.day, 12, 0, 0, tzinfo=tz)
            off = dt.utcoffset()
            if off is not None:
                return off.total_seconds() / 3600.0
        except Exception:
            pass
    return float(round(float(lon) / 15.0))


def parse_hhmm(s: str) -> int:
    """Parse ``'HH:MM'`` or ``'HH:MM (BST)'`` into minutes since midnight (0..1439)."""
    text = str(s).strip()
    m = _HHMM_RE.search(text)
    if not m:
        raise ValueError(f"Cannot parse time string: {s!r}")
    hours = int(m.group(1))
    minutes = int(m.group(2))
    return (hours * 60 + minutes) % 1440


def ensure_location_config(data: dict) -> bool:
    """Ensure ``data['settings']['location']`` exists with all 9 validated keys.

    Returns ``True`` if ``data`` was modified, ``False`` otherwise.
    """
    modified = False
    settings = data.get("settings")
    if not isinstance(settings, dict):
        settings = {}
        data["settings"] = settings
        modified = True

    loc = settings.get("location")
    if not isinstance(loc, dict):
        settings["location"] = dict(DEFAULT_LOCATION)
        return True

    def _set_if_changed(key: str, new_val) -> None:
        nonlocal modified
        if key not in loc or loc[key] != new_val or type(loc[key]) is not type(new_val):
            loc[key] = new_val
            modified = True

    city = loc.get("city")
    _set_if_changed("city", city.strip() if isinstance(city, str) and city.strip() else DEFAULT_LOCATION["city"])

    country = loc.get("country")
    _set_if_changed(
        "country",
        country.strip() if isinstance(country, str) and country.strip() else DEFAULT_LOCATION["country"],
    )

    raw_cc = loc.get("country_code")
    if isinstance(raw_cc, str):
        cc = raw_cc.strip().upper()[:2]
    else:
        cc = DEFAULT_LOCATION["country_code"]
    _set_if_changed("country_code", cc)

    lat = _clamp_float(loc.get("lat"), -90.0, 90.0, DEFAULT_LOCATION["lat"])
    _set_if_changed("lat", lat)

    lon = _clamp_float(loc.get("lon"), -180.0, 180.0, DEFAULT_LOCATION["lon"])
    _set_if_changed("lon", lon)

    tz_name = loc.get("timezone")
    if not isinstance(tz_name, str) or not _is_valid_tz(tz_name.strip()):
        tz_name = guess_timezone(lat, lon, cc)
    else:
        tz_name = tz_name.strip()
    _set_if_changed("timezone", tz_name)

    method = _coerce_int(loc.get("method"), _VALID_METHOD_IDS, DEFAULT_LOCATION["method"])
    _set_if_changed("method", method)

    school = _coerce_int(loc.get("school"), {0, 1}, DEFAULT_LOCATION["school"])
    _set_if_changed("school", school)

    high_lat = _coerce_int(loc.get("high_lat_method"), {1, 2, 3}, DEFAULT_LOCATION["high_lat_method"])
    _set_if_changed("high_lat_method", high_lat)

    return modified


def calc_solar_fallback(
    d: date,
    lat: float,
    lon: float,
    tz_name: str = "Asia/Amman",
    method: int = 23,
    school: int = 0,
    high_lat_method: int = 3,
) -> dict[str, int]:
    """Offline astronomical prayer-time calculator with DST and high-latitude handling.

    Returns integer minutes since midnight strictly ordered:
    ``0 <= Fajr < Sunrise < Dhuhr < Asr < Maghrib < Isha <= 1439``.
    """
    lat_deg = _clamp_float(lat, -89.5, 89.5, DEFAULT_LOCATION["lat"])
    lon_deg = _clamp_float(lon, -180.0, 180.0, DEFAULT_LOCATION["lon"])
    tz_offset = tz_offset_hours(d, tz_name, lon_deg)

    fajr_angle, isha_angle, isha_fixed_min = _METHOD_PARAMS.get(
        _coerce_int(method, _VALID_METHOD_IDS, 3),
        (18.0, 17.0, None),
    )
    hlm = _coerce_int(high_lat_method, {1, 2, 3}, 3)
    shadow_factor = 1.0 if _coerce_int(school, {0, 1}, 0) == 0 else 2.0

    doy = d.timetuple().tm_yday
    b = 2.0 * math.pi * (doy - 81) / 365.0
    eot = 9.87 * math.sin(2.0 * b) - 7.53 * math.cos(b) - 1.5 * math.sin(b)
    decl = math.asin(math.sin(math.radians(23.44)) * math.sin(b))
    lat_rad = math.radians(lat_deg)
    noon_h = 12.0 + tz_offset - (lon_deg / 15.0) - (eot / 60.0)

    denom = math.cos(lat_rad) * math.cos(decl)
    if abs(denom) < 1e-9:
        denom = 1e-9 if denom >= 0 else -1e-9

    def raw_cos_h(alt_deg: float) -> float:
        return (math.sin(math.radians(alt_deg)) - math.sin(lat_rad) * math.sin(decl)) / denom

    def safe_ha_hours(alt_deg: float) -> tuple[float, bool]:
        """Return (hour_angle_hours, was_clamped)."""
        c = raw_cos_h(alt_deg)
        if c < -1.0:
            return 12.0, True
        if c > 1.0:
            return 0.0, True
        return math.degrees(math.acos(c)) / 15.0, False

    def night_portion(angle_deg: float, night_h: float) -> float:
        if hlm == 1:  # Middle of the Night
            return night_h / 2.0
        if hlm == 2:  # One Seventh of the Night
            return night_h / 7.0
        # Angle Based (default 3)
        return night_h * (abs(angle_deg) / 60.0)

    sun_ha, _ = safe_ha_hours(-0.833)
    sunrise_h = noon_h - sun_ha
    maghrib_h = noon_h + sun_ha

    # Handle extreme polar cases where sunrise/maghrib collapse together
    if maghrib_h - sunrise_h < 0.25:
        sunrise_h = noon_h - 0.5
        maghrib_h = noon_h + 0.5

    night_h = 24.0 - (maghrib_h - sunrise_h)
    if night_h <= 0.1:
        night_h = 0.5

    # Fajr with high-latitude adjustment
    fajr_ha, fajr_clamped = safe_ha_hours(-fajr_angle)
    fajr_portion = night_portion(fajr_angle, night_h)
    fajr_h = noon_h - fajr_ha
    if fajr_clamped or (sunrise_h - fajr_h) > fajr_portion:
        fajr_h = sunrise_h - fajr_portion

    # Asr (Shafi/Maliki/Hanbali shadow_factor=1.0, Hanafi=2.0)
    asr_alt = math.degrees(math.atan(1.0 / (shadow_factor + math.tan(abs(lat_rad - decl)))))
    asr_ha, _ = safe_ha_hours(asr_alt)
    asr_h = noon_h + asr_ha

    # Isha (fixed minutes after Maghrib or angle-based with high-latitude adjustment)
    if isha_fixed_min is not None:
        isha_h = maghrib_h + (isha_fixed_min / 60.0)
    else:
        angle = isha_angle if isha_angle is not None else 17.0
        isha_ha, isha_clamped = safe_ha_hours(-angle)
        isha_portion = night_portion(angle, night_h)
        isha_h = noon_h + isha_ha
        if isha_clamped or (isha_h - maghrib_h) > isha_portion:
            isha_h = maghrib_h + isha_portion

    fajr = round(fajr_h * 60.0)
    sunrise = round(sunrise_h * 60.0)
    dhuhr = round(noon_h * 60.0)
    asr = round(asr_h * 60.0)
    maghrib = round(maghrib_h * 60.0)
    isha = round(isha_h * 60.0)

    # Guarantee strictly ordered integer minutes inside [0, 1439]
    fajr = max(0, min(1434, fajr))
    sunrise = max(fajr + 1, min(1435, sunrise))
    dhuhr = max(sunrise + 1, min(1436, dhuhr))
    asr = max(dhuhr + 1, min(1437, asr))
    maghrib = max(asr + 1, min(1438, maghrib))
    isha = max(maghrib + 1, min(1439, isha))

    return {
        "Fajr": fajr,
        "Sunrise": sunrise,
        "Dhuhr": dhuhr,
        "Asr": asr,
        "Maghrib": maghrib,
        "Isha": isha,
    }


def normalize_anchor_mode(mode) -> str:
    """Return a valid anchor mode ('prayer', 'circadian', 'fixed'), defaulting to 'prayer'."""
    if isinstance(mode, str):
        clean = mode.strip().lower()
        if clean in ANCHOR_MODES:
            return clean
    return DEFAULT_ANCHOR_MODE


def _format_hhmm(minutes: int) -> str:
    m = max(0, min(1439, int(minutes)))
    h, mm = divmod(m, 60)
    return f"{h:02d}:{mm:02d}"


def ensure_anchor_config(data: dict) -> bool:
    """Ensure ``data['anchor_mode']`` and ``data['fixed_anchors']`` exist and are valid.

    Existing installs default to ``"prayer"`` for 100% backward compatibility.
    Strictly idempotent: returns ``True`` only when *data* is modified.
    """
    modified = False
    mode = normalize_anchor_mode(data.get("anchor_mode"))
    if data.get("anchor_mode") != mode or not isinstance(data.get("anchor_mode"), str):
        data["anchor_mode"] = mode
        modified = True

    raw_fixed = data.get("fixed_anchors")
    if not isinstance(raw_fixed, dict):
        data["fixed_anchors"] = dict(DEFAULT_FIXED_ANCHORS)
        return True

    for key in ANCHOR_KEYS:
        val = raw_fixed.get(key)
        clean: str | None = None
        if isinstance(val, str):
            try:
                clean = _format_hhmm(parse_hhmm(val))
            except ValueError:
                clean = None
        target = clean if clean is not None else DEFAULT_FIXED_ANCHORS[key]
        if raw_fixed.get(key) != target:
            raw_fixed[key] = target
            modified = True

    return modified


def calc_circadian_anchors(
    d: date,
    lat: float,
    lon: float,
    tz_name: str = "Asia/Amman",
) -> dict[str, int]:
    """Compute 5 science-based solar circadian anchors reusing local solar math.

    Guarantees strict chronological order inside ``[0, 1439]``:
    ``Sunrise < Solar Noon < Afternoon Dip < Sunset < Wind-Down``.
    """
    solar = calc_solar_fallback(d, lat, lon, tz_name=tz_name)
    anchor_1 = max(0, min(1435, int(solar["Sunrise"])))
    anchor_4 = max(anchor_1 + 3, min(1438, int(solar["Maghrib"])))

    noon_raw = round((anchor_1 + anchor_4) / 2.0)
    anchor_2 = max(anchor_1 + 1, min(anchor_4 - 2, int(noon_raw)))

    max_dip = (anchor_4 - 15) if (anchor_4 - anchor_2) > 20 else (anchor_4 - 1)
    anchor_3 = max(anchor_2 + 1, min(max_dip, anchor_2 + 150))

    anchor_5 = min(1439, max(anchor_4 + 1, anchor_4 + 90))

    return {
        "Fajr": anchor_1,
        "Sunrise": anchor_1,
        "Dhuhr": anchor_2,
        "Asr": anchor_3,
        "Maghrib": anchor_4,
        "Isha": anchor_5,
    }


def calc_fixed_anchors(fixed_anchors: dict | None = None) -> dict[str, int]:
    """Parse user-editable clock anchors into strictly ordered 5-slot minutes."""
    src = fixed_anchors if isinstance(fixed_anchors, dict) else {}
    parsed: list[int] = []
    for key in ANCHOR_KEYS:
        raw = src.get(key)
        fallback = parse_hhmm(DEFAULT_FIXED_ANCHORS[key])
        if isinstance(raw, str):
            try:
                parsed.append(parse_hhmm(raw))
                continue
            except ValueError:
                pass
        elif isinstance(raw, int) and not isinstance(raw, bool) and 0 <= raw <= 1439:
            parsed.append(raw)
            continue
        parsed.append(fallback)

    a1 = max(0, min(1435, parsed[0]))
    a2 = max(a1 + 1, min(1436, parsed[1]))
    a3 = max(a2 + 1, min(1437, parsed[2]))
    a4 = max(a3 + 1, min(1438, parsed[3]))
    a5 = max(a4 + 1, min(1439, parsed[4]))

    return {
        "Fajr": a1,
        "Sunrise": a1,
        "Dhuhr": a2,
        "Asr": a3,
        "Maghrib": a4,
        "Isha": a5,
    }


def resolve_anchors_for_mode(
    d: date,
    loc: dict,
    anchor_mode: str,
    fixed_anchors: dict | None = None,
    cached_prayers: dict[str, int] | None = None,
) -> tuple[dict[str, int], bool]:
    """Resolve the active 5+1 slot timings and whether they came from live API cache."""
    mode = normalize_anchor_mode(anchor_mode)
    if mode == "circadian":
        return (
            calc_circadian_anchors(
                d,
                float(loc["lat"]),
                float(loc["lon"]),
                str(loc.get("timezone") or "Asia/Amman"),
            ),
            False,
        )
    if mode == "fixed":
        return (calc_fixed_anchors(fixed_anchors), False)
    if isinstance(cached_prayers, dict) and all(k in cached_prayers for k in PRAYER_KEYS):
        return (dict(cached_prayers), True)
    return (
        calc_solar_fallback(
            d,
            float(loc["lat"]),
            float(loc["lon"]),
            str(loc.get("timezone") or "Asia/Amman"),
            int(loc.get("method", 23)),
            int(loc.get("school", 0)),
            int(loc.get("high_lat_method", 3)),
        ),
        False,
    )


# ---------------------------------------------------------------------------
# HTTP Helper
# ---------------------------------------------------------------------------

def _fetch_json(url: str, timeout: float = 8.0):
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return json.loads(resp.read().decode("utf-8"))


# ---------------------------------------------------------------------------
# Async QThread Workers
# ---------------------------------------------------------------------------

class GlobalPrayerFetcher(QThread):
    """Fetch prayer timings for any coordinate/method/school from AlAdhan API."""

    fetched = pyqtSignal(str, dict)
    failed = pyqtSignal(str)

    def __init__(self, target_date: date, location: dict, parent=None):
        super().__init__(parent)
        self.target_date = target_date
        self.location = dict(location)

    def run(self):
        cache_key = prayer_cache_key(self.target_date, self.location)
        ddmmyyyy = self.target_date.strftime("%d-%m-%Y")
        params = urllib.parse.urlencode(
            {
                "latitude": self.location["lat"],
                "longitude": self.location["lon"],
                "method": int(self.location["method"]),
                "school": int(self.location["school"]),
                "latitudeAdjustmentMethod": int(self.location.get("high_lat_method", 3)),
            }
        )
        url = f"https://api.aladhan.com/v1/timings/{ddmmyyyy}?{params}"
        try:
            payload = _fetch_json(url, timeout=8.0)
            timings = payload["data"]["timings"]
            parsed = {k: parse_hhmm(timings[k]) for k in PRAYER_KEYS}
            self.fetched.emit(cache_key, parsed)
        except Exception as exc:
            self.failed.emit(f"{cache_key}: {exc}")


class LocationAutoDetector(QThread):
    """Auto-detect approximate location from IP via ipapi.co with ip-api.com fallback."""

    detected = pyqtSignal(dict)
    failed = pyqtSignal(str)

    def run(self):
        errors: list[str] = []

        # Primary: ipapi.co (HTTPS)
        try:
            data = _fetch_json("https://ipapi.co/json/", timeout=6.0)
            if not data.get("error"):
                cc = str(data.get("country_code") or "").strip().upper()
                lat = float(data["latitude"])
                lon = float(data["longitude"])
                tz = str(data.get("timezone") or "").strip()
                if not _is_valid_tz(tz):
                    tz = guess_timezone(lat, lon, cc)
                self.detected.emit(
                    {
                        "city": str(data.get("city") or "").strip(),
                        "country": str(data.get("country_name") or data.get("country") or "").strip(),
                        "country_code": cc,
                        "lat": lat,
                        "lon": lon,
                        "timezone": tz,
                        "method": method_for_country(cc),
                    }
                )
                return
            errors.append(f"ipapi.co: {data.get('reason') or 'error'}")
        except Exception as exc:
            errors.append(f"ipapi.co: {exc}")

        # Fallback: ip-api.com
        try:
            url = "http://ip-api.com/json/?fields=status,country,countryCode,city,lat,lon,timezone"
            data = _fetch_json(url, timeout=6.0)
            if data.get("status") == "success":
                cc = str(data.get("countryCode") or "").strip().upper()
                lat = float(data["lat"])
                lon = float(data["lon"])
                tz = str(data.get("timezone") or "").strip()
                if not _is_valid_tz(tz):
                    tz = guess_timezone(lat, lon, cc)
                self.detected.emit(
                    {
                        "city": str(data.get("city") or "").strip(),
                        "country": str(data.get("country") or "").strip(),
                        "country_code": cc,
                        "lat": lat,
                        "lon": lon,
                        "timezone": tz,
                        "method": method_for_country(cc),
                    }
                )
                return
            errors.append(f"ip-api.com: {data.get('message') or data.get('status')}")
        except Exception as exc:
            errors.append(f"ip-api.com: {exc}")

        self.failed.emit("; ".join(errors) or "Location auto-detection failed")


class CitySearcher(QThread):
    """Search cities worldwide using OpenStreetMap Nominatim."""

    results_ready = pyqtSignal(list)
    failed = pyqtSignal(str)

    def __init__(self, query: str, parent=None):
        super().__init__(parent)
        self.query = (query or "").strip()

    def run(self):
        if not self.query:
            self.results_ready.emit([])
            return

        params = urllib.parse.urlencode(
            {
                "format": "json",
                "addressdetails": 1,
                "limit": 8,
                "q": self.query,
            }
        )
        url = f"https://nominatim.openstreetmap.org/search?{params}"
        try:
            payload = _fetch_json(url, timeout=8.0)
            results: list[dict] = []
            for item in payload if isinstance(payload, list) else []:
                try:
                    lat = float(item["lat"])
                    lon = float(item["lon"])
                except (KeyError, TypeError, ValueError):
                    continue
                addr = item.get("address") if isinstance(item.get("address"), dict) else {}
                display_name = str(item.get("display_name") or "").strip()
                city = (
                    addr.get("city")
                    or addr.get("town")
                    or addr.get("village")
                    or addr.get("municipality")
                    or addr.get("county")
                    or addr.get("state")
                    or item.get("name")
                    or (display_name.split(",", 1)[0].strip() if display_name else "")
                )
                country = str(addr.get("country") or "").strip()
                cc = str(addr.get("country_code") or "").strip().upper()
                results.append(
                    {
                        "display_name": display_name,
                        "city": str(city).strip(),
                        "country": country,
                        "country_code": cc,
                        "lat": lat,
                        "lon": lon,
                        "timezone": guess_timezone(lat, lon, cc),
                        "method": method_for_country(cc),
                    }
                )
            self.results_ready.emit(results)
        except Exception as exc:
            self.failed.emit(str(exc))


__all__ = [
    "DEFAULT_LOCATION",
    "ALADHAN_METHODS",
    "ASR_SCHOOLS",
    "HIGH_LAT_METHODS",
    "COUNTRY_METHOD_MAP",
    "ANCHOR_MODES",
    "DEFAULT_ANCHOR_MODE",
    "ANCHOR_SLOTS",
    "ANCHOR_KEYS",
    "SLOT_TO_ANCHOR_KEY",
    "FIXED_ANCHOR_PRESETS",
    "DEFAULT_FIXED_ANCHORS",
    "ANCHOR_ENGLISH_NAMES",
    "ensure_location_config",
    "ensure_anchor_config",
    "normalize_anchor_mode",
    "calc_circadian_anchors",
    "calc_fixed_anchors",
    "resolve_anchors_for_mode",
    "method_for_country",
    "prayer_cache_key",
    "tz_offset_hours",
    "guess_timezone",
    "calc_solar_fallback",
    "parse_hhmm",
    "GlobalPrayerFetcher",
    "LocationAutoDetector",
    "CitySearcher",
]
