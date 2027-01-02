#!/usr/bin/env python3
"""2-layer System-Level Adult / X Content Blocker for Miqat (KDE Plasma 6 / Wayland).

Layer 1 (System / Network):
  - Filtered DNS via NetworkManager (Cloudflare Family / CleanBrowsing Adult)
  - Marked blocklist in /etc/hosts via privileged pkexec helper

Layer 2 (Active Browser Guard):
  - KWin Wayland scripting monitor that closes or minimizes browser windows
    whose captions match adult/NSFW keywords, with anti-bypass strict controls.
"""

from __future__ import annotations

import atexit
import ipaddress
import json
import math
import os
import re
import secrets
import shutil
import struct
import subprocess
import sys
import tempfile
import zlib
from datetime import date, datetime, timedelta
from pathlib import Path
from urllib.parse import parse_qs, unquote_plus, urlsplit

from PyQt6.QtCore import QObject, QProcess, Qt, QTimer, QUrl, pyqtClassInfo, pyqtSignal, pyqtSlot
try:
    from PyQt6.QtDBus import QDBusConnection, QDBusMessage  # type: ignore[import-not-found]

    HAS_QT_DBUS = True
except Exception:
    QDBusConnection = None  # type: ignore[assignment]
    QDBusMessage = None  # type: ignore[assignment]
    HAS_QT_DBUS = False
from PyQt6.QtGui import QDesktopServices
from PyQt6.QtWidgets import (
    QApplication,
    QCheckBox,
    QComboBox,
    QDialog,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QMessageBox,
    QProgressBar,
    QPushButton,
    QScrollArea,
    QSpinBox,
    QVBoxLayout,
    QWidget,
)
from calm_gate import CalmGateDialog, RESULT_KEPT_GUARD, RESULT_UNLOCK
from i18n import get_anchor_mode, tr
from platform_utils import (
    IS_WINDOWS,
    WINDOWS_WATCHDOG_TASK,
    build_windows_watchdog_commands,
    get_autostart_command,
    get_data_dir,
    get_hosts_path,
    get_subprocess_kwargs,
    safe_chmod,
    set_windows_autostart,
)
from ui_theme import get_theme

APP_DIR = get_data_dir()
WIN_EDGE_POLICY_KEY = r"HKLM\SOFTWARE\Policies\Microsoft\Edge"
WIN_CHROME_POLICY_KEY = r"HKLM\SOFTWARE\Policies\Google\Chrome"
WIN_FIREFOX_POLICY_PATH = Path(r"C:\Program Files\Mozilla Firefox\distribution\policies.json")
HELPER_PATH = Path(__file__).resolve().parent / "miqat-guard-helper.py"
X_GUARD_EXT_DIR = APP_DIR / "miqat-guard-extension"
X_GUARD_EXT_VERSION = "2.3.0"
X_GUARD_MODES: tuple[str, ...] = ("hide_post", "replace_badge")
SHORTS_PLATFORMS: tuple[str, ...] = (
    "youtube_shorts",
    "instagram_reels",
    "tiktok",
    "facebook_reels",
)

HOSTS_START_MARKER = "# MIQAT-BLOCK-START"
HOSTS_END_MARKER = "# MIQAT-BLOCK-END"
LEGACY_HOSTS_START_MARKER = "# AMMAN-SCHEDULE-BLOCK-START"
LEGACY_HOSTS_END_MARKER = "# AMMAN-SCHEDULE-BLOCK-END"

ACCOUNTABILITY_PHRASE = "I am choosing to disable my protection"

GUARD_SERVICE_PREFIX = "org.ammanschedule.ContentGuard"
GUARD_PATH = "/Guard"
GUARD_IFACE = "org.ammanschedule.ContentGuard"
GUARD_PLUGIN = "amman_content_guard"
GUARD_JS_FILE = "kwin_content_guard.js"

BROWSER_CLASS_KEYWORDS: tuple[str, ...] = (
    "firefox",
    "chrom",
    "brave",
    "edge",
    "vivaldi",
    "opera",
    "librewolf",
    "zen",
    "floorp",
    "falkon",
    "epiphany",
)

PROTECTED_BROWSER_PROCESSES: tuple[str, ...] = (
    "msedge",
    "microsoft-edge",
    "chrome",
    "google-chrome",
    "chromium",
    "firefox",
    "brave",
    "brave-browser",
)


def is_browser_process(name_or_class: str) -> bool:
    """Return True if a process name or window class belongs to a web browser."""
    low = str(name_or_class or "").strip().lower()
    if not low:
        return False
    return any(tok in low for tok in PROTECTED_BROWSER_PROCESSES) or any(
        tok in low for tok in BROWSER_CLASS_KEYWORDS
    )

EXCLUDED_WINDOW_TITLES: tuple[str, ...] = (
    "Miqat",
    "Miqat Focus HUD",
    "Amman Prayer-Anchored Schedule",
    "Amman Focus HUD",
    "Content Guard",
)

DNS_PROVIDERS: dict[str, dict] = {
    "cloudflare_family": {
        "label": "Cloudflare Family (1.1.1.3 — Malware & Adult)",
        "ipv4": ["1.1.1.3", "1.0.0.3"],
        "ipv6": ["2606:4700:4700::1113", "2606:4700:4700::1003"],
    },
    "cleanbrowsing_adult": {
        "label": "CleanBrowsing Adult Filter (185.228.168.10)",
        "ipv4": ["185.228.168.10", "185.228.169.11"],
        "ipv6": ["2a0d:2a00:1::1", "2a0d:2a00:2::1"],
    },
    "none": {
        "label": "System Default (Unfiltered)",
        "ipv4": [],
        "ipv6": [],
    },
}

DEFAULT_ADULT_DOMAINS: list[str] = sorted({
    "4tube.com",
    "8tube.xxx",
    "adultfriendfinder.com",
    "ah-me.com",
    "alohatube.com",
    "anyporn.com",
    "anysex.com",
    "bangbros.com",
    "beeg.com",
    "bongacams.com",
    "bravotube.net",
    "brazzers.com",
    "bunkr.cr",
    "bunkr.si",
    "cam4.com",
    "camsoda.com",
    "chaturbate.com",
    "cliphunter.com",
    "clips4sale.com",
    "coomer.party",
    "coomer.su",
    "daftsex.com",
    "danbooru.donmai.us",
    "drtuber.com",
    "e-hentai.org",
    "efukt.com",
    "empflix.com",
    "eporner.com",
    "erome.com",
    "erothots.co",
    "exhentai.org",
    "extremetube.com",
    "fapello.com",
    "fapster.xxx",
    "fapvid.com",
    "fansly.com",
    "flirt4free.com",
    "footfetishdaily.com",
    "fuq.com",
    "fux.com",
    "gelbooru.com",
    "gotporn.com",
    "hanime.tv",
    "hclips.com",
    "hdzog.com",
    "heavy-r.com",
    "hellporno.com",
    "hentaihaven.xxx",
    "hotmovs.com",
    "hqporner.com",
    "iceporn.com",
    "imlive.com",
    "inporn.com",
    "iwantclips.com",
    "iwara.tv",
    "ixxx.com",
    "jable.tv",
    "javhd.com",
    "javmost.com",
    "jerkmate.com",
    "jizzbunker.com",
    "keezmovies.com",
    "kemono.su",
    "livejasmin.com",
    "madthumbs.com",
    "manyvids.com",
    "megatube.xxx",
    "missav.com",
    "missav.ws",
    "motherless.com",
    "moviefap.com",
    "myfreecams.com",
    "mylust.com",
    "naughtyamerica.com",
    "nhentai.net",
    "njav.tv",
    "nubilefilms.com",
    "nudevista.com",
    "nuvid.com",
    "ok.xxx",
    "onlyfans.com",
    "pervclips.com",
    "porn.com",
    "porn00.org",
    "porn300.com",
    "porndig.com",
    "porndoe.com",
    "porngo.com",
    "pornhat.com",
    "pornhd.com",
    "pornhd8k.com",
    "pornhub.com",
    "pornhubpremium.com",
    "pornktube.com",
    "pornmd.com",
    "pornmz.com",
    "pornone.com",
    "pornoxo.com",
    "pornrabbit.com",
    "porntrex.com",
    "porntube.com",
    "pornwhite.com",
    "pornzog.com",
    "realitykings.com",
    "redgifs.com",
    "redtube.com",
    "rule34.xxx",
    "rule34video.com",
    "sankakucomplex.com",
    "scrolller.com",
    "sexvid.xxx",
    "shameless.com",
    "simpcity.su",
    "slutload.com",
    "spankbang.com",
    "spankwire.com",
    "stileproject.com",
    "stripchat.com",
    "sunporno.com",
    "supjav.com",
    "sxyprn.com",
    "sxyprn.net",
    "thumbzilla.com",
    "tnaflix.com",
    "tube8.com",
    "tubedupe.com",
    "tubegalore.com",
    "tubepornclassic.com",
    "txxx.com",
    "upornia.com",
    "vjav.com",
    "voyeurhit.com",
    "vporn.com",
    "wankz.com",
    "watchmygf.me",
    "wikifeet.com",
    "wikifeetx.com",
    "xhamster.com",
    "xnxx.com",
    "xnxx2.com",
    "xnxx3.com",
    "xozilla.com",
    "xtube.com",
    "xvideos.com",
    "xvideos2.com",
    "xvideos3.com",
    "xxxbunker.com",
    "xxxfiles.com",
    "xxxvideos.com",
    "yespornplease.com",
    "yespornplease.sx",
    "youjizz.com",
    "youporn.com",
    "zbporn.com",
})

# Carefully curated to avoid false positives on university medical/science PDFs
DEFAULT_NSFW_KEYWORDS: list[str] = list(dict.fromkeys([
    "pornhub",
    "xvideos",
    "xnxx",
    "xhamster",
    "redtube",
    "youporn",
    "spankbang",
    "brazzers",
    "bangbros",
    "realitykings",
    "naughtyamerica",
    "chaturbate",
    "onlyfans",
    "stripchat",
    "bongacams",
    "myfreecams",
    "livejasmin",
    "camsoda",
    "cam4",
    "eporner",
    "tnaflix",
    "tube8",
    "motherless",
    "rule34",
    "nhentai",
    "e-hentai",
    "hanime",
    "hentaihaven",
    "hentai",
    "javhd",
    "missav",
    "supjav",
    "erome",
    "erothots",
    "coomer",
    "kemono",
    "redgifs",
    "fapello",
    "simpcity",
    "hqporner",
    "porntrex",
    "daftsex",
    "sxyprn",
    "youjizz",
    "txxx",
    "upornia",
    "beeg",
    "efukt",
    "mylust",
    "wikifeet",
    "footjob",
    "foot job",
    "footfetish",
    "foot fetish",
    "handjob",
    "hand job",
    "blowjob",
    "blow job",
    "titjob",
    "boobjob",
    "rimjob",
    "deepthroat",
    "creampie",
    "cumshot",
    "bukkake",
    "gangbang",
    "threesome",
    "bdsm",
    "femdom",
    "cuckold",
    "pegging",
    "fisting",
    "squirt",
    "squirting",
    "camgirl",
    "camwhore",
    "onlyfans leak",
    "leaked nudes",
    "nude video",
    "sex tape",
    "sextape",
    "hardcore porn",
    "amateur porn",
    "milf porn",
    "teen porn",
    "anal sex",
    "oral sex",
    "stepmom porn",
    "stepsis porn",
    "hentai video",
    "jav uncensored",
    "porn tube",
    "free porn",
    "live sex cam",
    "xxx video",
    "porn.com",
    "nsfw",
    "xxx",
]))

SEARCH_QUERY_PARAMS: tuple[str, ...] = (
    "q",
    "search",
    "p",
    "query",
    "k",
    "text",
    "wd",
    "search_query",
    "keyword",
    "keywords",
    "s",
)

EDGE_POLICY_PATH = Path("/etc/opt/edge/policies/managed/miqat_guard.json")
CHROME_POLICY_PATH = Path("/etc/opt/chrome/policies/managed/miqat_guard.json")
FIREFOX_POLICY_PATH = Path("/etc/firefox/policies/policies.json")
EDGE_UPDATE_URL = "https://edge.microsoft.com/extensionwebstorebase/v1/crx"
CHROME_UPDATE_URL = "https://clients2.google.com/service/update2/crx"
DEFAULT_FIREFOX_EXT_ID = "miqat-guard@033a.github.io"
WATCHDOG_SERVICE_NAME = "miqat.service"

_HOSTNAME_RE = re.compile(
    r"^(?=.{1,253}$)"
    r"(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+"
    r"(?:[a-z]{2,63}|xn--[a-z0-9-]{1,59})$"
)
_RESERVED_HOSTS = {"localhost", "localhost.localdomain", "local"}
_IGNORED_NM_TYPES = {
    "loopback",
    "bridge",
    "tun",
    "tap",
    "veth",
    "docker",
    "dummy",
    "vlan",
}
_PREFERRED_NM_TYPES = {"802-11-wireless", "802-3-ethernet", "wifi", "ethernet"}
_MAX_INTERCEPT_LOG = 50


# ---------------------------------------------------------------------------
# Pure Helpers (no root / D-Bus / NetworkManager required to import or test)
# ---------------------------------------------------------------------------

def ensure_guard_config(data: dict) -> bool:
    """Seed and normalize data['content_guard'] defaults. Returns True if modified."""
    modified = False
    cfg = data.get("content_guard")
    if not isinstance(cfg, dict):
        cfg = {}
        data["content_guard"] = cfg
        modified = True

    defaults: dict = {
        "dns_provider": "cloudflare_family",
        "hosts_enabled": True,
        "kwin_guard_enabled": True,
        "kwin_action": "close",
        "custom_domains": [],
        "custom_keywords": [],
        "strict_mode": "none",
        "cooldown_until": None,
        "doh_warn_enabled": True,
        "intercept_log": [],
        "x_guard_mode": "hide_post",
        "calm_gate_enabled": True,
        "calm_gate_levels": 5,
        "urges_defeated": 0,
        "shorts_block_during_focus": True,
        "shorts_block_before_prayer": True,
        "shorts_usage_today": {
            "date": "",
            "youtube_shorts": 0,
            "instagram_reels": 0,
            "tiktok": 0,
            "facebook_reels": 0,
            "bonusMin": 0,
            "blockedToday": 0,
        },
        "tamper_lock_enabled": False,
        "edge_extension_id": "",
        "chrome_extension_id": "",
        "firefox_extension_id": DEFAULT_FIREFOX_EXT_ID,
        "firefox_install_url": "",
        "watchdog_enabled": False,
    }
    for key, val in defaults.items():
        if key not in cfg:
            if isinstance(val, list):
                cfg[key] = list(val)
            elif isinstance(val, dict):
                cfg[key] = dict(val)
            else:
                cfg[key] = val
            modified = True

    legacy_guard = data.get("guard")
    if isinstance(legacy_guard, dict) and isinstance(legacy_guard.get("urges_defeated"), int):
        if cfg.get("urges_defeated", 0) < legacy_guard["urges_defeated"]:
            cfg["urges_defeated"] = int(legacy_guard["urges_defeated"])
            modified = True

    if cfg.get("dns_provider") not in DNS_PROVIDERS:
        cfg["dns_provider"] = "cloudflare_family"
        modified = True
    if cfg.get("kwin_action") not in ("close", "minimize"):
        cfg["kwin_action"] = "close"
        modified = True
    if cfg.get("strict_mode") not in ("none", "phrase_timer", "cooldown"):
        cfg["strict_mode"] = "none"
        modified = True
    if cfg.get("x_guard_mode") not in X_GUARD_MODES:
        cfg["x_guard_mode"] = "hide_post"
        modified = True
    for list_key in ("custom_domains", "custom_keywords", "intercept_log"):
        if not isinstance(cfg.get(list_key), list):
            cfg[list_key] = []
            modified = True
    for bool_key in (
        "hosts_enabled",
        "kwin_guard_enabled",
        "doh_warn_enabled",
        "calm_gate_enabled",
        "shorts_block_during_focus",
        "shorts_block_before_prayer",
        "tamper_lock_enabled",
        "watchdog_enabled",
    ):
        if not isinstance(cfg.get(bool_key), bool):
            cfg[bool_key] = bool(defaults[bool_key])
            modified = True
    for str_key in ("edge_extension_id", "chrome_extension_id", "firefox_extension_id", "firefox_install_url"):
        if not isinstance(cfg.get(str_key), str):
            cfg[str_key] = str(defaults[str_key])
            modified = True
    usage_today = cfg.get("shorts_usage_today")
    if not isinstance(usage_today, dict):
        clean_u, _ = normalize_shorts_usage_for_today(None)
        cfg["shorts_usage_today"] = clean_u
        modified = True
    else:
        clean_u, _was_reset = normalize_shorts_usage_for_today(usage_today)
        if usage_today != clean_u:
            cfg["shorts_usage_today"] = clean_u
            modified = True
    try:
        lvl = int(cfg.get("calm_gate_levels", 5))
    except (TypeError, ValueError):
        lvl = 5
    clamped_lvl = max(3, min(7, lvl))
    if cfg.get("calm_gate_levels") != clamped_lvl:
        cfg["calm_gate_levels"] = clamped_lvl
        modified = True
    try:
        urges = max(0, int(cfg.get("urges_defeated", 0)))
    except (TypeError, ValueError):
        urges = 0
    if cfg.get("urges_defeated") != urges:
        cfg["urges_defeated"] = urges
        modified = True
    if cfg.get("cooldown_until") is not None and not isinstance(cfg.get("cooldown_until"), str):
        cfg["cooldown_until"] = None
        modified = True

    return modified


def normalize_domain(raw: str) -> str | None:
    """Strip scheme, path, port, leading www., validate hostname, return lowercase or None."""
    if not isinstance(raw, str):
        return None
    if any(ch in raw for ch in ("\r", "\n", "\x00", "\t")):
        return None
    text = raw.strip()
    if not text or text.startswith("#"):
        return None
    if " " in text or "*" in text or "@" in text:
        return None

    candidate = text if "://" in text else f"http://{text}"
    try:
        parsed = urlsplit(candidate)
        host = parsed.hostname
    except ValueError:
        return None
    if not host:
        return None

    host = host.rstrip(".").lower()
    if host.startswith("www."):
        stripped = host[4:]
        if "." in stripped:
            host = stripped

    if host in _RESERVED_HOSTS:
        return None

    try:
        ipaddress.ip_address(host)
        return None
    except ValueError:
        pass

    if not _HOSTNAME_RE.match(host):
        return None
    return host


def normalize_shorts_usage_for_today(
    usage: dict | None,
    today_str: str | None = None,
) -> tuple[dict, bool]:
    """Return (normalized_usage, was_reset) for local today, zeroing any stale date."""
    today = (today_str or date.today().isoformat()).strip()[:32]
    fresh = {
        "date": today,
        "youtube_shorts": 0,
        "instagram_reels": 0,
        "tiktok": 0,
        "facebook_reels": 0,
        "bonusMin": 0,
        "blockedToday": 0,
    }
    if not isinstance(usage, dict):
        return fresh, True
    raw_date = usage.get("date")
    clean_date = raw_date.strip()[:32] if isinstance(raw_date, str) else ""
    if clean_date != today:
        return fresh, True

    def _clamp_int(val: object, upper: int) -> int:
        if isinstance(val, bool) or not isinstance(val, (int, float)):
            try:
                if isinstance(val, bool):
                    return 0
                num = float(val)  # type: ignore[arg-type]
            except (TypeError, ValueError):
                return 0
        else:
            num = float(val)
        if not math.isfinite(num):
            return 0
        return max(0, min(upper, int(num)))

    clean = {
        "date": today,
        "youtube_shorts": _clamp_int(usage.get("youtube_shorts", 0), 86400),
        "instagram_reels": _clamp_int(usage.get("instagram_reels", 0), 86400),
        "tiktok": _clamp_int(usage.get("tiktok", 0), 86400),
        "facebook_reels": _clamp_int(usage.get("facebook_reels", 0), 86400),
        "bonusMin": _clamp_int(usage.get("bonusMin", 0), 1440),
        "blockedToday": _clamp_int(usage.get("blockedToday", 0), 100000),
    }
    return clean, False


def normalize_keyword(raw: str) -> str | None:
    """Normalize a blocklist keyword: trim, lowercase, collapse whitespace, min length 2."""
    if not isinstance(raw, str):
        return None
    if any(ch in raw for ch in ("\r", "\n", "\x00", "\t")):
        return None
    cleaned = re.sub(r"\s+", " ", raw.strip().lower())
    if len(cleaned) < 2:
        return None
    return cleaned


def _extract_raw_hostname(host_or_url: str) -> str:
    if not isinstance(host_or_url, str):
        return ""
    text = host_or_url.strip()
    if not text:
        return ""
    candidate = text if "://" in text else f"http://{text}"
    try:
        host = urlsplit(candidate).hostname or ""
    except ValueError:
        return ""
    host = host.rstrip(".").lower()
    if host.startswith("www.") and "." in host[4:]:
        host = host[4:]
    return host


def is_blocked_domain(
    host_or_url: str,
    custom_domains: list[str] | None = None,
    domains: list[str] | None = None,
) -> tuple[bool, str]:
    """Return (blocked, matched_domain) checking exact and subdomain suffix matches."""
    host = _extract_raw_hostname(host_or_url)
    if not host:
        return (False, "")
    pool: set[str] = set()
    if domains is not None:
        src = domains
    else:
        src = list(DEFAULT_ADULT_DOMAINS) + list(custom_domains or [])
    for item in src:
        norm = normalize_domain(item)
        if norm:
            pool.add(norm)
    for dom in sorted(pool):
        if host == dom or host.endswith("." + dom):
            return (True, dom)
    return (False, "")


def _normalize_match_text(text: str) -> tuple[str, str]:
    """Return (spaced_lower, compact_alnum) forms for robust keyword matching."""
    low = unquote_plus(text).lower()
    spaced = re.sub(r"[^a-z0-9.]+", " ", low).strip()
    compact = re.sub(r"[^a-z0-9]+", "", low)
    return spaced, compact


def _keyword_matches_text(kw: str, spaced: str, compact: str) -> bool:
    if not kw:
        return False
    kw_low = kw.strip().lower()
    if not kw_low:
        return False
    if "." in kw_low:
        return kw_low in spaced
    kw_spaced = re.sub(r"[^a-z0-9]+", " ", kw_low).strip()
    kw_compact = re.sub(r"[^a-z0-9]+", "", kw_low)
    if not kw_spaced:
        return False
    # Exact word/phrase boundary match in spaced form
    pattern = r"(?:^|\s)" + re.escape(kw_spaced) + r"(?:\s|$)"
    if re.search(pattern, spaced):
        return True
    # Also match compound/concatenated forms (e.g. footjob <-> foot+job <-> foot-job)
    if len(kw_compact) >= 5 and kw_compact in compact:
        return True
    return False


def match_blocked_url_or_query(
    url: str,
    domains: list[str] | None = None,
    keywords: list[str] | None = None,
) -> tuple[bool, str, str]:
    """Check URL hostname, search query params, and path/fragment against blocklists.

    Returns (blocked, reason_type, matched_value) where reason_type is one of
    'domain', 'search_query', 'url_keyword', or ''.
    """
    if not isinstance(url, str) or not url.strip():
        return (False, "", "")
    text = url.strip()
    blocked_dom, matched_dom = is_blocked_domain(text, domains=domains)
    if blocked_dom:
        return (True, "domain", matched_dom)

    kw_pool: list[str] = []
    kw_src = keywords if keywords is not None else DEFAULT_NSFW_KEYWORDS
    for item in kw_src:
        norm = normalize_keyword(item)
        if norm and norm not in kw_pool:
            kw_pool.append(norm)

    candidate = text if "://" in text else f"http://{text}"
    try:
        parsed = urlsplit(candidate)
    except ValueError:
        return (False, "", "")

    if parsed.query:
        qs = parse_qs(parsed.query, keep_blank_values=False)
        for param in SEARCH_QUERY_PARAMS:
            values = qs.get(param) or qs.get(param.upper()) or []
            for val in values:
                spaced, compact = _normalize_match_text(val)
                if not spaced and not compact:
                    continue
                for kw in kw_pool:
                    if _keyword_matches_text(kw, spaced, compact):
                        return (True, "search_query", kw)

    path_frag = f"{parsed.path or ''} {parsed.fragment or ''}".strip()
    if path_frag:
        spaced, compact = _normalize_match_text(path_frag)
        for kw in kw_pool:
            if _keyword_matches_text(kw, spaced, compact):
                return (True, "url_keyword", kw)

    return (False, "", "")


def is_url_blocked(
    url: str,
    custom_domains: list[str] | None = None,
    custom_keywords: list[str] | None = None,
) -> tuple[bool, str]:
    """Convenience wrapper checking default + custom domains and keywords."""
    doms = list(DEFAULT_ADULT_DOMAINS) + list(custom_domains or [])
    kws = list(DEFAULT_NSFW_KEYWORDS) + list(custom_keywords or [])
    blocked, _reason, matched = match_blocked_url_or_query(url, domains=doms, keywords=kws)
    return (blocked, matched)


# ---------------------------------------------------------------------------
# Managed Browser Policy Builders & Systemd Watchdog Helpers
# ---------------------------------------------------------------------------

def _sanitize_chromium_ext_id(raw: str) -> str:
    val = str(raw or "").strip().lower()
    if re.fullmatch(r"[a-p]{32}", val):
        return val
    return ""


def _sanitize_firefox_ext_id(raw: str) -> str:
    val = str(raw or "").strip()
    if re.fullmatch(r"[A-Za-z0-9_.@\-]{3,128}", val):
        return val
    return ""


def build_edge_policy(
    extension_id: str = "",
    block_extensions_page: bool = True,
) -> dict:
    """Build a valid Microsoft Edge managed policy JSON dict for tamper locking."""
    policy: dict = {}
    if block_extensions_page:
        policy["URLBlocklist"] = [
            "edge://extensions",
            "edge://extensions/*",
        ]
    ext_id = _sanitize_chromium_ext_id(extension_id)
    if ext_id:
        policy["ExtensionSettings"] = {
            ext_id: {
                "installation_mode": "force_installed",
                "update_url": EDGE_UPDATE_URL,
            }
        }
    return policy


def build_chrome_policy(
    extension_id: str = "",
    block_extensions_page: bool = True,
) -> dict:
    """Build a valid Google Chrome managed policy JSON dict for tamper locking."""
    policy: dict = {}
    if block_extensions_page:
        policy["URLBlocklist"] = [
            "chrome://extensions",
            "chrome://extensions/*",
        ]
    ext_id = _sanitize_chromium_ext_id(extension_id)
    if ext_id:
        policy["ExtensionSettings"] = {
            ext_id: {
                "installation_mode": "force_installed",
                "update_url": CHROME_UPDATE_URL,
            }
        }
    return policy


def build_firefox_policy(
    extension_id: str = DEFAULT_FIREFOX_EXT_ID,
    install_url: str = "",
    block_about_addons: bool = True,
) -> dict:
    """Build a valid Mozilla Firefox Enterprise policies.json dict for tamper locking."""
    inner: dict = {}
    if block_about_addons:
        inner["BlockAboutAddons"] = True
    ext_id = _sanitize_firefox_ext_id(extension_id)
    url = str(install_url or "").strip()
    if ext_id:
        if url.startswith("https://") or url.startswith("file://"):
            inner["ExtensionSettings"] = {
                ext_id: {
                    "installation_mode": "force_installed",
                    "install_url": url,
                }
            }
        else:
            inner["ExtensionSettings"] = {
                ext_id: {
                    "installation_mode": "normal_installed",
                    "locked": True,
                }
            }
    return {"policies": inner}


def detect_installed_browsers() -> dict[str, bool]:
    """Detect whether Edge, Chrome, and/or Firefox are installed on the system."""
    has_edge = bool(
        shutil.which("microsoft-edge")
        or shutil.which("microsoft-edge-stable")
        or Path("/opt/microsoft/msedge").exists()
        or Path("/etc/opt/edge").exists()
    )
    has_chrome = bool(
        shutil.which("google-chrome")
        or shutil.which("google-chrome-stable")
        or Path("/opt/google/chrome").exists()
        or Path("/etc/opt/chrome").exists()
    )
    has_firefox = bool(
        shutil.which("firefox")
        or Path("/usr/lib64/firefox").exists()
        or Path("/usr/lib/firefox").exists()
        or Path("/etc/firefox").exists()
    )
    return {"edge": has_edge, "chrome": has_chrome, "firefox": has_firefox}


def build_browser_policy_bundle(
    cfg: dict | None = None,
    detected: dict[str, bool] | None = None,
) -> dict:
    """Build managed policy bundle dict keyed by detected browser ('edge', 'chrome', 'firefox')."""
    c = cfg if isinstance(cfg, dict) else {}
    det = detected if isinstance(detected, dict) else detect_installed_browsers()
    bundle: dict = {}
    if det.get("edge"):
        bundle["edge"] = build_edge_policy(extension_id=str(c.get("edge_extension_id", "")))
    if det.get("chrome"):
        bundle["chrome"] = build_chrome_policy(extension_id=str(c.get("chrome_extension_id", "")))
    if det.get("firefox"):
        bundle["firefox"] = build_firefox_policy(
            extension_id=str(c.get("firefox_extension_id", DEFAULT_FIREFOX_EXT_ID)),
            install_url=str(c.get("firefox_install_url", "")),
        )
    if not bundle:
        bundle["edge"] = build_edge_policy(extension_id=str(c.get("edge_extension_id", "")))
        bundle["chrome"] = build_chrome_policy(extension_id=str(c.get("chrome_extension_id", "")))
        bundle["firefox"] = build_firefox_policy(
            extension_id=str(c.get("firefox_extension_id", DEFAULT_FIREFOX_EXT_ID)),
            install_url=str(c.get("firefox_install_url", "")),
        )
    return bundle


def build_windows_hosts_script(
    action: str,
    domains_file: Path | None = None,
    hosts_path: Path | None = None,
) -> str:
    """Build a PowerShell script that atomically updates Windows hosts and flushes DNS."""
    hpath = str(hosts_path if hosts_path is not None else get_hosts_path("win32"))
    h_esc = hpath.replace("'", "''")
    start_m = HOSTS_START_MARKER
    end_m = HOSTS_END_MARKER
    leg_start = LEGACY_HOSTS_START_MARKER
    leg_end = LEGACY_HOSTS_END_MARKER

    strip_fn = (
        f"$hostsPath = '{h_esc}'\n"
        "$raw = if (Test-Path $hostsPath) { Get-Content -Raw -Encoding UTF8 $hostsPath } else { '' }\n"
        "$pattern = '(?s)\\r?\\n?' + [regex]::Escape('" + start_m + "') + '.*?' + [regex]::Escape('" + end_m + "') + '\\r?\\n?'\n"
        "$legPat = '(?s)\\r?\\n?' + [regex]::Escape('" + leg_start + "') + '.*?' + [regex]::Escape('" + leg_end + "') + '\\r?\\n?'\n"
        "$cleaned = [regex]::Replace([regex]::Replace($raw, $legPat, \"`r`n\"), $pattern, \"`r`n\").TrimEnd()\n"
    )
    if action == "remove":
        return (
            "$ErrorActionPreference = 'Stop'\n"
            + strip_fn
            + "$tmp = $hostsPath + '.miqat.tmp'\n"
            + "Set-Content -Path $tmp -Value ($cleaned + \"`r`n\") -Encoding UTF8 -NoNewline\n"
            + "Move-Item -Force $tmp $hostsPath\n"
            + "ipconfig /flushdns | Out-Null\n"
        )
    d_esc = str(domains_file or "").replace("'", "''")
    return (
        "$ErrorActionPreference = 'Stop'\n"
        + strip_fn
        + f"$domains = Get-Content -Encoding UTF8 '{d_esc}' | ForEach-Object {{ $_.Trim() }} | Where-Object {{ $_ -ne '' }}\n"
        + f"$lines = @('{start_m}')\n"
        + "foreach ($d in $domains) { $lines += \"0.0.0.0 $d\"; $lines += \"0.0.0.0 www.$d\" }\n"
        + f"$lines += '{end_m}'\n"
        + "$block = ($lines -join \"`r`n\")\n"
        + "$final = if ($cleaned) { $cleaned + \"`r`n`r`n\" + $block + \"`r`n\" } else { $block + \"`r`n\" }\n"
        + "$tmp = $hostsPath + '.miqat.tmp'\n"
        + "Set-Content -Path $tmp -Value $final -Encoding UTF8 -NoNewline\n"
        + "Move-Item -Force $tmp $hostsPath\n"
        + "ipconfig /flushdns | Out-Null\n"
    )


def build_windows_registry_policy_commands(
    bundle: dict | None,
    remove: bool = False,
) -> list[list[str]]:
    """Build reg.exe commands for Edge and Chrome HKLM managed tamper-lock policies."""
    cmds: list[list[str]] = []
    key_map = (("edge", WIN_EDGE_POLICY_KEY), ("chrome", WIN_CHROME_POLICY_KEY))
    if remove:
        for _browser, base_key in key_map:
            cmds.append(["reg", "delete", base_key, "/v", "ExtensionSettings", "/f"])
            cmds.append(["reg", "delete", f"{base_key}\\URLBlocklist", "/f"])
        return cmds

    src = bundle if isinstance(bundle, dict) else {}
    for browser, base_key in key_map:
        pol = src.get(browser)
        if not isinstance(pol, dict):
            continue
        ext_settings = pol.get("ExtensionSettings")
        if isinstance(ext_settings, dict) and ext_settings:
            single_line = json.dumps(ext_settings, separators=(",", ":"))
            cmds.append([
                "reg", "add", base_key, "/v", "ExtensionSettings", "/t", "REG_SZ", "/d", single_line, "/f"
            ])
        blocklist = pol.get("URLBlocklist")
        if isinstance(blocklist, list):
            for idx, pattern in enumerate(blocklist, 1):
                if isinstance(pattern, str) and pattern.strip():
                    cmds.append([
                        "reg", "add", f"{base_key}\\URLBlocklist", "/v", str(idx), "/t", "REG_SZ", "/d", pattern.strip(), "/f"
                    ])
    return cmds


def build_windows_policy_ps1(
    bundle: dict | None,
    remove: bool = False,
    firefox_policy_path: Path = WIN_FIREFOX_POLICY_PATH,
    firefox_ext_id: str = DEFAULT_FIREFOX_EXT_ID,
) -> str:
    """Build an elevated PowerShell script applying/removing Edge, Chrome, and Firefox policies."""
    lines = ["$ErrorActionPreference = 'Continue'"]
    for cmd in build_windows_registry_policy_commands(bundle, remove=remove):
        quoted = " ".join("'" + arg.replace("'", "''") + "'" for arg in cmd)
        lines.append(f"& {quoted} | Out-Null")
    ff_esc = str(firefox_policy_path).replace("'", "''")
    if remove:
        lines.append(f"$ffPath = '{ff_esc}'")
        lines.append(
            "if (Test-Path $ffPath) { try { "
            "$doc = Get-Content -Raw -Encoding UTF8 $ffPath | ConvertFrom-Json; "
            "if ($doc.policies) { "
            "$doc.policies.PSObject.Properties.Remove('BlockAboutAddons'); "
            f"if ($doc.policies.ExtensionSettings) {{ $doc.policies.ExtensionSettings.PSObject.Properties.Remove('{firefox_ext_id}') }} "
            "$doc | ConvertTo-Json -Depth 10 | Set-Content -Path $ffPath -Encoding UTF8 "
            "} } catch {} }"
        )
    elif isinstance(bundle, dict) and isinstance(bundle.get("firefox"), dict):
        ff_json = json.dumps(bundle["firefox"], indent=2).replace("'", "''")
        lines.append(f"$ffPath = '{ff_esc}'")
        lines.append("$ffDir = Split-Path -Parent $ffPath")
        lines.append("if (Test-Path (Split-Path -Parent $ffDir)) {")
        lines.append("  New-Item -ItemType Directory -Force -Path $ffDir | Out-Null")
        lines.append(f"  Set-Content -Path $ffPath -Value '{ff_json}' -Encoding UTF8")
        lines.append("}")
    return "\n".join(lines) + "\n"


def run_windows_elevated_powershell(ps1_path: Path) -> tuple[bool, str]:
    """Launch a PowerShell script with Windows UAC elevation (runas)."""
    if not IS_WINDOWS:
        return (False, "Windows UAC elevation is only available on Windows.")
    try:
        import ctypes

        params = f'-NoProfile -ExecutionPolicy Bypass -WindowStyle Hidden -File "{ps1_path}"'
        rc = ctypes.windll.shell32.ShellExecuteW(None, "runas", "powershell.exe", params, None, 0)
        if int(rc) > 32:
            return (True, "Elevated PowerShell command launched via UAC.")
        return (False, f"UAC elevation canceled or failed (code {rc}).")
    except Exception as exc:
        return (False, f"Failed to launch elevated PowerShell: {exc}")


def get_browser_policy_status(
    edge_path: Path = EDGE_POLICY_PATH,
    chrome_path: Path = CHROME_POLICY_PATH,
    firefox_path: Path = FIREFOX_POLICY_PATH,
    firefox_ext_id: str = DEFAULT_FIREFOX_EXT_ID,
) -> dict:
    """Inspect managed browser policy files/registry read-only and report active tamper locks."""
    if IS_WINDOWS and edge_path == EDGE_POLICY_PATH and chrome_path == CHROME_POLICY_PATH:
        edge_on = False
        chrome_on = False
        try:
            import winreg  # type: ignore[import-not-found]

            for label, subkey in (
                ("edge", r"SOFTWARE\Policies\Microsoft\Edge"),
                ("chrome", r"SOFTWARE\Policies\Google\Chrome"),
            ):
                active = False
                for candidate in (subkey, subkey + r"\URLBlocklist"):
                    try:
                        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, candidate, 0, winreg.KEY_READ):
                            active = True
                            break
                    except OSError:
                        continue
                if label == "edge":
                    edge_on = active
                else:
                    chrome_on = active
        except Exception:
            pass
        firefox_path = WIN_FIREFOX_POLICY_PATH
    else:
        edge_on = edge_path.is_file()
        chrome_on = chrome_path.is_file()
    firefox_on = False
    if firefox_path.is_file():
        try:
            doc = json.loads(firefox_path.read_text(encoding="utf-8"))
            policies = doc.get("policies", {}) if isinstance(doc, dict) else {}
            if isinstance(policies, dict):
                ext_settings = policies.get("ExtensionSettings", {})
                firefox_on = bool(
                    policies.get("BlockAboutAddons")
                    or (isinstance(ext_settings, dict) and firefox_ext_id in ext_settings)
                )
        except Exception:
            firefox_on = False
    active_list = [
        name for name, on in (("Edge", edge_on), ("Chrome", chrome_on), ("Firefox", firefox_on)) if on
    ]
    return {
        "edge": edge_on,
        "chrome": chrome_on,
        "firefox": firefox_on,
        "any_active": bool(active_list),
        "active_browsers": active_list,
    }


def get_watchdog_service_path(home: Path | None = None) -> Path:
    """Return path to ~/.config/systemd/user/miqat.service."""
    base = Path(home) if home is not None else Path.home()
    return base / ".config" / "systemd" / "user" / WATCHDOG_SERVICE_NAME


def build_watchdog_service_unit(
    python_exe: str | None = None,
    script_path: str | None = None,
) -> str:
    """Build a systemd user service unit keeping Miqat running via Restart=always."""
    py = str(python_exe or sys.executable or "/usr/bin/python3")
    script = str(script_path or (Path(__file__).resolve().parent / "miqat.py"))
    return (
        "[Unit]\n"
        "Description=Miqat Prayer-Anchored Focus & Content Guard\n"
        "After=graphical-session.target\n"
        "PartOf=graphical-session.target\n"
        "\n"
        "[Service]\n"
        "Type=simple\n"
        f'ExecStart="{py}" "{script}"\n'
        "Restart=always\n"
        "RestartSec=2\n"
        "\n"
        "[Install]\n"
        "WantedBy=graphical-session.target\n"
    )


def get_watchdog_status(service_path: Path | None = None) -> dict:
    """Inspect whether the systemd user watchdog unit (Linux) or Scheduled Task (Windows) is active."""
    if IS_WINDOWS and service_path is None:
        try:
            proc = subprocess.run(
                ["schtasks", "/Query", "/TN", WINDOWS_WATCHDOG_TASK],
                capture_output=True,
                text=True,
                timeout=4,
                check=False,
                **get_subprocess_kwargs("win32"),
            )
            ok = proc.returncode == 0
            return {"installed": ok, "enabled": ok, "path": f"schtasks:{WINDOWS_WATCHDOG_TASK}"}
        except (OSError, subprocess.SubprocessError):
            return {"installed": False, "enabled": False, "path": f"schtasks:{WINDOWS_WATCHDOG_TASK}"}
    path = service_path if service_path is not None else get_watchdog_service_path()
    installed = False
    if path.is_file():
        try:
            txt = path.read_text(encoding="utf-8")
            installed = "Restart=always" in txt and "RestartSec=2" in txt
        except OSError:
            installed = False
    enabled = False
    if installed and service_path is None:
        sc = shutil.which("systemctl")
        if sc:
            try:
                proc = subprocess.run(
                    [sc, "--user", "is-enabled", WATCHDOG_SERVICE_NAME],
                    capture_output=True,
                    text=True,
                    timeout=3,
                    check=False,
                )
                enabled = proc.returncode == 0 and proc.stdout.strip() in ("enabled", "static")
            except Exception:
                enabled = False
    return {"installed": installed, "enabled": enabled, "path": str(path)}


def install_watchdog_service(
    service_path: Path | None = None,
    python_exe: str | None = None,
    script_path: str | None = None,
    run_systemctl: bool = True,
) -> tuple[bool, str]:
    """Write ~/.config/systemd/user/miqat.service (Linux) or register schtasks + Run key (Windows)."""
    if IS_WINDOWS and service_path is None:
        cmd_str = get_autostart_command(executable=python_exe, script_path=script_path, platform_override="win32")
        ok_auto, _ = set_windows_autostart(True, command=cmd_str)
        last_err = ""
        for cmd in build_windows_watchdog_commands(True, command=cmd_str):
            try:
                proc = subprocess.run(
                    cmd,
                    capture_output=True,
                    text=True,
                    timeout=6,
                    check=False,
                    **get_subprocess_kwargs("win32"),
                )
                if proc.returncode != 0:
                    last_err = (proc.stderr or proc.stdout).strip()
            except (OSError, subprocess.SubprocessError) as exc:
                last_err = str(exc)
        if last_err:
            return (ok_auto, f"Watchdog task error: {last_err}")
        return (True, f"Windows watchdog task '{WINDOWS_WATCHDOG_TASK}' installed.")
    path = service_path if service_path is not None else get_watchdog_service_path()
    unit = build_watchdog_service_unit(python_exe=python_exe, script_path=script_path)
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        fd, tmp_name = tempfile.mkstemp(prefix=".miqat_svc_", dir=str(path.parent))
        tmp_path = Path(tmp_name)
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as fh:
                fh.write(unit)
                fh.flush()
                os.fsync(fh.fileno())
            safe_chmod(tmp_path, 0o644)
            os.replace(tmp_path, path)
        finally:
            if tmp_path.exists():
                try:
                    tmp_path.unlink()
                except OSError:
                    pass
    except OSError as exc:
        return (False, f"Failed to write watchdog unit: {exc}")

    if run_systemctl:
        sc = shutil.which("systemctl")
        if sc:
            try:
                subprocess.run(
                    [sc, "--user", "daemon-reload"],
                    capture_output=True,
                    text=True,
                    timeout=5,
                    check=False,
                )
                proc = subprocess.run(
                    [sc, "--user", "enable", WATCHDOG_SERVICE_NAME],
                    capture_output=True,
                    text=True,
                    timeout=5,
                    check=False,
                )
                if proc.returncode != 0:
                    detail = (proc.stderr or proc.stdout).strip()
                    return (True, f"Watchdog unit written to {path} (systemctl enable note: {detail})")
            except Exception as exc:
                return (True, f"Watchdog unit written to {path} (systemctl unavailable: {exc})")
    return (True, f"Watchdog service installed at {path}")


def remove_watchdog_service(
    service_path: Path | None = None,
    run_systemctl: bool = True,
) -> tuple[bool, str]:
    """Disable and remove systemd watchdog (Linux) or Scheduled Task + Run key (Windows)."""
    if IS_WINDOWS and service_path is None:
        set_windows_autostart(False)
        for cmd in build_windows_watchdog_commands(False):
            try:
                subprocess.run(
                    cmd,
                    capture_output=True,
                    text=True,
                    timeout=6,
                    check=False,
                    **get_subprocess_kwargs("win32"),
                )
            except (OSError, subprocess.SubprocessError) as exc:
                return (False, f"Failed to remove Windows watchdog task: {exc}")
        return (True, f"Windows watchdog task '{WINDOWS_WATCHDOG_TASK}' removed.")
    path = service_path if service_path is not None else get_watchdog_service_path()
    if run_systemctl:
        sc = shutil.which("systemctl")
        if sc:
            try:
                subprocess.run(
                    [sc, "--user", "disable", "--now", WATCHDOG_SERVICE_NAME],
                    capture_output=True,
                    text=True,
                    timeout=5,
                    check=False,
                )
            except Exception:
                pass
    try:
        if path.exists():
            path.unlink()
    except OSError as exc:
        return (False, f"Failed to remove watchdog unit: {exc}")
    if run_systemctl:
        sc = shutil.which("systemctl")
        if sc:
            try:
                subprocess.run(
                    [sc, "--user", "daemon-reload"],
                    capture_output=True,
                    text=True,
                    timeout=5,
                    check=False,
                )
            except Exception:
                pass
    return (True, f"Watchdog service removed from {path}")


def render_hosts_block(domains: list[str]) -> str:
    """Wrap deduplicated, sorted `0.0.0.0 <d>` and `0.0.0.0 www.<d>` lines between markers."""
    unique: set[str] = set()
    for raw in domains:
        norm = normalize_domain(raw)
        if norm:
            unique.add(norm)
    lines = [HOSTS_START_MARKER]
    for domain in sorted(unique):
        lines.append(f"0.0.0.0 {domain}")
        lines.append(f"0.0.0.0 www.{domain}")
    lines.append(HOSTS_END_MARKER)
    return "\n".join(lines)


def _find_marker_span(
    lines: list[str],
    start_marker: str = HOSTS_START_MARKER,
    end_marker: str = HOSTS_END_MARKER,
) -> tuple[int, int] | None:
    start_idx: int | None = None
    for idx, line in enumerate(lines):
        stripped = line.rstrip("\r\n")
        if stripped == start_marker and start_idx is None:
            start_idx = idx
        elif stripped == end_marker and start_idx is not None:
            return (start_idx, idx)
    return None


def _find_any_marker_span(lines: list[str]) -> tuple[int, int] | None:
    best: tuple[int, int] | None = None
    for start_m, end_m in (
        (HOSTS_START_MARKER, HOSTS_END_MARKER),
        (LEGACY_HOSTS_START_MARKER, LEGACY_HOSTS_END_MARKER),
    ):
        span = _find_marker_span(lines, start_m, end_m)
        if span is not None and (best is None or span[0] < best[0]):
            best = span
    return best


def apply_hosts_block(existing_text: str, domains: list[str]) -> str:
    """Idempotently replace marked block or append at end; strip any legacy block(s) first."""
    newline = "\r\n" if "\r\n" in existing_text else "\n"
    raw_block = render_hosts_block(domains)
    block_lines = [ln + newline for ln in raw_block.split("\n")]

    if not existing_text:
        return "".join(block_lines)

    lines = existing_text.splitlines(keepends=True)
    while True:
        legacy_span = _find_marker_span(lines, LEGACY_HOSTS_START_MARKER, LEGACY_HOSTS_END_MARKER)
        if legacy_span is None:
            break
        l_start, l_end = legacy_span
        cut_start = l_start
        if cut_start > 0 and lines[cut_start - 1] in ("\n", "\r\n"):
            cut_start -= 1
        lines = lines[:cut_start] + lines[l_end + 1 :]

    if not lines:
        return "".join(block_lines)

    span = _find_marker_span(lines, HOSTS_START_MARKER, HOSTS_END_MARKER)
    if span is not None:
        start_idx, end_idx = span
        if not lines[end_idx].endswith(("\n", "\r\n")):
            block_lines[-1] = block_lines[-1].rstrip("\r\n")
        return "".join(lines[:start_idx] + block_lines + lines[end_idx + 1 :])

    prefix = list(lines)
    if prefix and not prefix[-1].endswith(("\n", "\r\n")):
        prefix[-1] = prefix[-1] + newline
    prefix.append(newline)
    return "".join(prefix + block_lines)


def remove_hosts_block(existing_text: str) -> str:
    """Strip all Miqat and legacy Amman Schedule blocks and their single preceding blank line."""
    if not existing_text:
        return existing_text
    lines = existing_text.splitlines(keepends=True)
    removed = False
    while True:
        span = _find_any_marker_span(lines)
        if span is None:
            break
        removed = True
        start_idx, end_idx = span
        cut_start = start_idx
        if cut_start > 0 and lines[cut_start - 1] in ("\n", "\r\n"):
            cut_start -= 1
        lines = lines[:cut_start] + lines[end_idx + 1 :]
    if not removed:
        return existing_text
    return "".join(lines)


def parse_hosts_block_status(hosts_text: str) -> tuple[bool, list[str]]:
    """Return (has_block, unique_sorted_apex_domains) from hosts file text."""
    lines = hosts_text.splitlines()
    span = _find_marker_span(lines, HOSTS_START_MARKER, HOSTS_END_MARKER)
    if span is None:
        span = _find_marker_span(lines, LEGACY_HOSTS_START_MARKER, LEGACY_HOSTS_END_MARKER)
    if span is None:
        return (False, [])

    start_idx, end_idx = span
    apex_domains: set[str] = set()
    for line in lines[start_idx + 1 : end_idx]:
        stripped = line.split("#", 1)[0].strip()
        if not stripped:
            continue
        parts = stripped.split()
        if len(parts) >= 2 and parts[0] in ("0.0.0.0", "127.0.0.1", "::"):
            for host in parts[1:]:
                norm = normalize_domain(host)
                if norm:
                    apex_domains.add(norm)
    return (True, sorted(apex_domains))


def _split_nmcli_terse(line: str) -> list[str]:
    parts: list[str] = []
    buf: list[str] = []
    escaped = False
    for ch in line:
        if escaped:
            buf.append(ch)
            escaped = False
        elif ch == "\\":
            escaped = True
        elif ch == ":":
            parts.append("".join(buf))
            buf = []
        else:
            buf.append(ch)
    parts.append("".join(buf))
    return parts


def get_active_nm_connection_info() -> dict | None:
    """Return {uuid, name, device, type} for the primary active NM connection, or None."""
    try:
        proc = subprocess.run(
            ["nmcli", "-t", "-f", "UUID,NAME,DEVICE,TYPE,STATE", "con", "show", "--active"],
            capture_output=True,
            text=True,
            timeout=3,
            check=False,
        )
    except Exception:
        return None
    if proc.returncode != 0:
        return None

    preferred: list[dict] = []
    fallback: list[dict] = []
    for line in proc.stdout.splitlines():
        fields = _split_nmcli_terse(line)
        if len(fields) < 5:
            continue
        uuid, name, dev, ctype, state = (
            fields[0].strip(),
            fields[1].strip(),
            fields[2].strip(),
            fields[3].strip().lower(),
            fields[4].strip().lower(),
        )
        if not uuid or not dev or dev in ("--", "lo") or state != "activated":
            continue
        info = {"uuid": uuid, "name": name or uuid, "device": dev, "type": ctype}
        if ctype in _PREFERRED_NM_TYPES:
            preferred.append(info)
        elif ctype not in _IGNORED_NM_TYPES:
            fallback.append(info)

    if preferred:
        return preferred[0]
    if fallback:
        return fallback[0]
    return None


def get_active_nm_connection() -> str | None:
    """Return the active NetworkManager Wi-Fi/Ethernet connection name, or None."""
    info = get_active_nm_connection_info()
    return info["name"] if info else None


def _parse_nmcli_dev_show_dns(stdout: str) -> list[str]:
    """Parse IP4.DNS / IP6.DNS entries from `nmcli dev show` (terse or standard output)."""
    servers: list[str] = []
    for line in stdout.splitlines():
        stripped = line.strip()
        if not stripped:
            continue
        upper = stripped.upper()
        if not upper.startswith(("IP4.DNS", "IP6.DNS", "IPV4.DNS", "IPV6.DNS")):
            continue
        if ":" not in stripped:
            continue
        _head, tail = stripped.split(":", 1)
        for token in re.split(r"[\s,|]+", tail.strip()):
            tok = token.strip()
            if tok and tok != "--" and tok not in servers:
                servers.append(tok)
    return servers


def _parse_nm_dns_values(stdout: str) -> list[str]:
    servers: list[str] = []
    for line in stdout.splitlines():
        line = line.strip()
        if not line:
            continue
        # Handle both `KEY:value` and raw `-g` output (`a | b` or `a, b`)
        value = line
        if ":" in line:
            head, tail = line.split(":", 1)
            if head.startswith(("IP4.DNS", "IP6.DNS", "ipv4.dns", "ipv6.dns")):
                value = tail.strip()
        for token in re.split(r"[\s,|]+", value):
            tok = token.strip()
            if tok and tok != "--" and tok not in servers:
                servers.append(tok)
    return servers


def _evaluate_dns_servers(servers: list[str]) -> tuple[bool, str | None, bool]:
    """Return (clean_active, matched_provider, partial) for live DNS server list."""
    v4_servers: list[str] = []
    v6_servers: list[str] = []
    for s in servers:
        try:
            addr = ipaddress.ip_address(s)
        except ValueError:
            continue
        if addr.version == 4:
            v4_servers.append(s)
        else:
            v6_servers.append(s)

    if not v4_servers and not v6_servers:
        return (False, None, False)

    for key, info in DNS_PROVIDERS.items():
        if key == "none":
            continue
        allowed_v4 = set(info["ipv4"])
        allowed_v6 = set(info["ipv6"])
        has_v4 = any(ip in allowed_v4 for ip in v4_servers)
        has_v6 = any(ip in allowed_v6 for ip in v6_servers)
        if not has_v4 and not has_v6:
            continue
        all_v4_clean = bool(v4_servers) and all(ip in allowed_v4 for ip in v4_servers)
        all_v6_clean = (not v6_servers) or all(ip in allowed_v6 for ip in v6_servers)
        if all_v4_clean and all_v6_clean:
            return (True, key, False)
        return (False, key, True)

    return (False, None, False)


def get_dns_status() -> dict:
    """Inspect live runtime DNS via `nmcli dev show` against known filter providers."""
    info = get_active_nm_connection_info()
    if not info:
        return {
            "active": False,
            "provider": None,
            "connection": None,
            "uuid": None,
            "device": None,
            "dns_servers": [],
            "partial": False,
        }

    conn_name = info["name"]
    conn_uuid = info["uuid"]
    device = info["device"]

    servers: list[str] = []
    try:
        cmd = (
            ["nmcli", "-t", "-f", "IP4.DNS,IP6.DNS", "dev", "show", device]
            if device
            else ["nmcli", "dev", "show"]
        )
        proc = subprocess.run(cmd, capture_output=True, text=True, timeout=3, check=False)
        if proc.returncode == 0:
            servers = _parse_nmcli_dev_show_dns(proc.stdout)
        else:
            proc2 = subprocess.run(
                ["nmcli", "dev", "show"], capture_output=True, text=True, timeout=3, check=False
            )
            if proc2.returncode == 0:
                servers = _parse_nmcli_dev_show_dns(proc2.stdout)
    except Exception:
        return {
            "active": False,
            "provider": None,
            "connection": conn_name,
            "uuid": conn_uuid,
            "device": device,
            "dns_servers": [],
            "partial": False,
        }

    active, matched_provider, partial = _evaluate_dns_servers(servers)
    return {
        "active": active,
        "provider": matched_provider,
        "connection": conn_name,
        "uuid": conn_uuid,
        "device": device,
        "dns_servers": servers,
        "partial": partial,
    }


def get_hosts_status(hosts_path: Path | None = None) -> dict:
    """Read hosts_path (defaulting to OS hosts file) and return status dict."""
    target = hosts_path if hosts_path is not None else get_hosts_path()
    try:
        text = target.read_text(encoding="utf-8")
    except OSError:
        return {"active": False, "count": 0, "domains": []}
    has_block, domains = parse_hosts_block_status(text)
    return {
        "active": has_block and len(domains) > 0,
        "count": len(domains),
        "domains": domains,
    }


_FF_TRR_RE = re.compile(r'user_pref\("network\.trr\.mode"\s*,\s*([0-9]+)\s*\)')


def check_browser_doh_warnings() -> list[str]:
    """Read-only scan of Firefox and Chromium-family profiles for DoH bypass."""
    warnings: list[str] = []
    home = Path.home()

    # Firefox / LibreWolf / Floorp profiles (native + Flatpak)
    ff_roots = [
        ("Firefox", home / ".mozilla" / "firefox"),
        ("Firefox (Flatpak)", home / ".var" / "app" / "org.mozilla.firefox" / ".mozilla" / "firefox"),
        ("LibreWolf", home / ".librewolf"),
    ]
    for label, root in ff_roots:
        try:
            if not root.is_dir():
                continue
            for prefs in root.glob("*/prefs.js"):
                try:
                    content = prefs.read_text(encoding="utf-8", errors="ignore")
                except OSError:
                    continue
                matches = _FF_TRR_RE.findall(content)
                if matches:
                    mode = int(matches[-1])
                    if mode in (2, 3):
                        desc = "increased (DoH preferred)" if mode == 2 else "max (DoH only)"
                        warnings.append(
                            f"{label} profile '{prefs.parent.name}' has DNS-over-HTTPS mode={mode} ({desc}), which can bypass /etc/hosts & system DNS."
                        )
        except OSError:
            continue

    # Chromium-based browsers Local State (native + Flatpak)
    chromium_files = [
        ("Google Chrome", home / ".config" / "google-chrome" / "Local State"),
        ("Chromium", home / ".config" / "chromium" / "Local State"),
        ("Brave", home / ".config" / "BraveSoftware" / "Brave-Browser" / "Local State"),
        ("Microsoft Edge", home / ".config" / "microsoft-edge" / "Local State"),
        (
            "Google Chrome (Flatpak)",
            home / ".var" / "app" / "com.google.Chrome" / "config" / "google-chrome" / "Local State",
        ),
        (
            "Brave (Flatpak)",
            home / ".var" / "app" / "com.brave.Browser" / "config" / "BraveSoftware" / "Brave-Browser" / "Local State",
        ),
        (
            "Microsoft Edge (Flatpak)",
            home / ".var" / "app" / "com.microsoft.Edge" / "config" / "microsoft-edge" / "Local State",
        ),
    ]
    for label, state_path in chromium_files:
        try:
            if not state_path.is_file():
                continue
            payload = json.loads(state_path.read_text(encoding="utf-8", errors="ignore"))
            if not isinstance(payload, dict):
                continue
            doh_cfg = payload.get("dns_over_https")
            if isinstance(doh_cfg, dict):
                mode = str(doh_cfg.get("mode", "")).strip().lower()
                if mode in ("secure", "automatic"):
                    warnings.append(
                        f"{label} has DNS-over-HTTPS enabled (mode='{mode}'), which may bypass system DNS filtering."
                    )
        except (OSError, ValueError, TypeError):
            continue

    return warnings


def is_strict_locked(cfg: dict, now: datetime | None = None) -> tuple[bool, int]:
    """Return (locked, remaining_seconds) for an active cooldown_until timestamp."""
    if not isinstance(cfg, dict):
        return (False, 0)
    raw = cfg.get("cooldown_until")
    if not raw or not isinstance(raw, str):
        return (False, 0)
    try:
        iso = raw[:-1] + "+00:00" if raw.endswith("Z") else raw
        until = datetime.fromisoformat(iso)
    except ValueError:
        return (False, 0)

    if now is None:
        ref = datetime.now(tz=until.tzinfo) if until.tzinfo is not None else datetime.now()
    else:
        if until.tzinfo is not None and now.tzinfo is None:
            ref = now.astimezone(until.tzinfo)
        elif until.tzinfo is None and now.tzinfo is not None:
            ref = now.replace(tzinfo=None)
        else:
            ref = now

    delta = (until - ref).total_seconds()
    if delta > 0:
        return (True, int(math.ceil(delta)))
    return (False, 0)


def format_duration(seconds: int) -> str:
    """Format remaining seconds cleanly as `Xd Xh Xm Xs`."""
    s = max(0, int(seconds))
    days, s = divmod(s, 86400)
    hours, s = divmod(s, 3600)
    mins, secs = divmod(s, 60)
    parts: list[str] = []
    if days:
        parts.append(f"{days}d")
    if hours or days:
        parts.append(f"{hours}h")
    if mins or hours or days:
        parts.append(f"{mins}m")
    parts.append(f"{secs}s")
    return " ".join(parts)


# ---------------------------------------------------------------------------
# Layer 3: X (Twitter) Sensitive Media Guard Extension (MV3)
# ---------------------------------------------------------------------------

def generate_shield_png(size: int) -> bytes:
    """Generate a valid RGBA PNG Miqat emblem (emerald squircle, gold crescent/arc, mint shield)."""
    sz = int(size)
    if sz <= 0:
        raise ValueError(f"Icon size must be positive, got {size!r}.")

    def _chunk(tag: bytes, payload: bytes) -> bytes:
        crc = zlib.crc32(tag + payload) & 0xFFFFFFFF
        return struct.pack(">I", len(payload)) + tag + payload + struct.pack(">I", crc)

    def _dist_to_segment(px: float, py: float, ax: float, ay: float, bx: float, by: float) -> float:
        vx, vy = bx - ax, by - ay
        wx, wy = px - ax, py - ay
        denom = vx * vx + vy * vy
        if denom == 0.0:
            return math.hypot(px - ax, py - ay)
        t = max(0.0, min(1.0, (wx * vx + wy * vy) / denom))
        return math.hypot(px - (ax + t * vx), py - (ay + t * vy))

    def _in_round_rect(nx: float, ny: float, pad: float, rad: float) -> float:
        cx = max(pad + rad, min(1.0 - pad - rad, nx))
        cy = max(pad + rad, min(1.0 - pad - rad, ny))
        return math.hypot(nx - cx, ny - cy) - rad

    def _in_shield(nx: float, ny: float) -> bool:
        sx = (nx - 0.72) / 0.21
        sy = (ny - 0.50) / 0.43
        if sy < 0.0 or sy > 1.0:
            return False
        if sy <= 0.48:
            return abs(sx) <= 0.92
        t = (sy - 0.48) / 0.52
        return abs(sx) <= 0.92 * ((1.0 - t) ** 0.78)

    ss = 2
    stroke_w = max(0.028, 1.0 / sz)
    raw = bytearray()

    for y in range(sz):
        raw.append(0)
        for x in range(sz):
            acc_r = acc_g = acc_b = acc_a = 0.0
            for sy in range(ss):
                for sx in range(ss):
                    nx = (x + (sx + 0.5) / ss) / sz
                    ny = (y + (sy + 0.5) / ss) / sz
                    sdf = _in_round_rect(nx, ny, 0.05, 0.22)
                    if sdf > 0.0:
                        continue

                    # Background gradient: Nocturnal Emerald (#093624) -> Dark Obsidian (#111622)
                    g_t = max(0.0, min(1.0, (nx * 0.45 + ny * 0.55)))
                    r = 13.0 * (1.0 - g_t) + 17.0 * g_t
                    g = 66.0 * (1.0 - g_t) + 22.0 * g_t
                    b = 44.0 * (1.0 - g_t) + 34.0 * g_t
                    a = 255.0

                    # Subtle Aurora Mint / Gold rim
                    if sdf > -0.032:
                        rim_t = max(0.0, min(1.0, nx * 0.6 + ny * 0.4))
                        r = 0.0 * (1.0 - rim_t) + 230.0 * rim_t
                        g = 229.0 * (1.0 - rim_t) + 194.0 * rim_t
                        b = 153.0 * (1.0 - rim_t) + 82.0 * rim_t

                    # Crescent (gold -> mint gradient)
                    d_outer = math.hypot(nx - 0.46, ny - 0.47)
                    d_inner = math.hypot(nx - 0.54, ny - 0.42)
                    if d_outer <= 0.30 and d_inner >= 0.235:
                        ct = max(0.0, min(1.0, (ny - 0.17) / 0.60))
                        r = 230.0 * (1.0 - ct) + 0.0 * ct
                        g = 194.0 * (1.0 - ct) + 229.0 * ct
                        b = 82.0 * (1.0 - ct) + 153.0 * ct

                    # Clock hands
                    dh1 = _dist_to_segment(nx, ny, 0.46, 0.47, 0.46, 0.30)
                    dh2 = _dist_to_segment(nx, ny, 0.46, 0.47, 0.58, 0.42)
                    if dh1 <= stroke_w:
                        r, g, b = 248.0, 250.0, 252.0
                    elif dh2 <= stroke_w * 0.9:
                        r, g, b = 230.0, 194.0, 82.0

                    # Bottom-right guard shield (emerald fill, gold border, mint check)
                    if _in_shield(nx, ny):
                        r, g, b = 18.0, 78.0, 53.0
                        # Checkmark inside shield
                        dc1 = _dist_to_segment(nx, ny, 0.64, 0.72, 0.70, 0.78)
                        dc2 = _dist_to_segment(nx, ny, 0.70, 0.78, 0.81, 0.65)
                        if min(dc1, dc2) <= max(0.025, 0.85 / sz):
                            r, g, b = 0.0, 229.0, 153.0
                        elif not _in_shield(0.72 + (nx - 0.72) * 1.16, 0.50 + (ny - 0.50) * 1.10 - 0.03):
                            r, g, b = 230.0, 194.0, 82.0

                    acc_r += r
                    acc_g += g
                    acc_b += b
                    acc_a += a

            samples = float(ss * ss)
            if acc_a <= 0.0:
                raw.extend((0, 0, 0, 0))
            else:
                alpha_sum = acc_a
                raw.append(max(0, min(255, int(round(acc_r / (alpha_sum / 255.0))))))
                raw.append(max(0, min(255, int(round(acc_g / (alpha_sum / 255.0))))))
                raw.append(max(0, min(255, int(round(acc_b / (alpha_sum / 255.0))))))
                raw.append(max(0, min(255, int(round(acc_a / samples)))))

    ihdr = struct.pack(">IIBBBBB", sz, sz, 8, 6, 0, 0, 0)
    idat = zlib.compress(bytes(raw), level=9)
    return (
        b"\x89PNG\r\n\x1a\n"
        + _chunk(b"IHDR", ihdr)
        + _chunk(b"IDAT", idat)
        + _chunk(b"IEND", b"")
    )


def build_x_guard_ext_i18n_js() -> str:
    """Return strict MV3 CSP-compliant 7-language i18n helper (zero inline code)."""
    return """// Generated by Miqat Guard (Miqat Layer 3 — 7-Language i18n)
(function (global) {
  "use strict";

  const SUPPORTED = ["en", "ar", "de", "tr", "fr", "id", "ur"];
  const RTL = { ar: true, ur: true };
  const DICTS = {
  "en": {
    "brand": "Miqat Guard",
    "urges_badge": "🛡️ Urges: {count}",
    "update_ready": "Update ready",
    "update_apply": "↻ Apply v{ver} Update",
    "update_synced": "Desktop synced v{ver}",
    "update_reload": "↻ Reload Extension for v{ver}",
    "status_active": "🛡️ Protection Active",
    "status_sub_default": "Sensitive media warnings are locked",
    "status_sub_hide": "Sensitive posts are completely hidden",
    "status_sub_shield": "Sensitive media replaced with shield badge",
    "status_paused": "⏳ Guard Paused",
    "status_paused_until": "⏳ Paused until {time}",
    "status_paused_sub": "Tap below to resume protection immediately",
    "strict_locked_until": "🔒 Locked by Desktop Strict Cooldown until {time}",
    "strict_pause_locked": "🔒 Pause Locked (Cooldown)",
    "strict_locked_cooldown_btn": "🔒 Locked (Strict Cooldown)",
    "strict_locked_curfew_btn": "🔒 Locked (Curfew Active)",
    "strict_curfew_msg": "🔒 Short-form extensions are disabled during active Focus or Pre-Prayer curfew.",
    "sync_title": "Desktop App Sync",
    "sync_connected": "🟢 Connected",
    "sync_standalone": "⚪ Standalone",
    "sync_pair": "Pair Desktop App",
    "sync_port_lbl": "Local Port",
    "sync_token_lbl": "Pairing Token",
    "sync_token_ph": "Paste token from Desktop App",
    "sync_connect": "Connect",
    "sync_disconnect": "Disconnect",
    "sync_focus_active": "🎯 Focus Lock active • {dur}",
    "sync_verifying": "Verifying desktop bridge...",
    "sync_ok": "Connected to Desktop App.",
    "sync_disconnected": "Disconnected — running in Standalone mode.",
    "sync_err_token": "Enter the pairing token from Content Guard tab.",
    "sync_err_port": "Port must be between 1024 and 65535.",
    "sync_err_perm": "Browser permission denied",
    "sync_err_401": "Invalid token (401)",
    "sync_err_403": "Blocked by CORS/Host (403)",
    "sync_err_http": "Desktop bridge returned HTTP {status}",
    "sync_err_reach": "Cannot reach 127.0.0.1:{port} — is Miqat running?",
    "block_free": "Block: Open / Free time",
    "block_now": "Now: {title}",
    "block_now_left": "Now: {title} ({left} left)",
    "prayer_next": "Next: {name}{time}",
    "prayer_next_in": "Next: {name} in {eta}{time}",
    "mode_lbl": "Blocking Mode",
    "mode_hide_opt": "Hide Entire Post (Stricter)",
    "mode_shield_opt": "Shield Badge (Replace Media)",
    "levels_lbl": "Calm Gate Levels",
    "levels_3": "3 Levels (Quick)",
    "levels_4": "4 Levels",
    "levels_5": "5 Levels (Recommended)",
    "levels_6": "6 Levels",
    "levels_7": "7 Levels (Deep Reset)",
    "shorts_title": "Short-Form Regulator",
    "shorts_hide_active": "Hide Active • {count} blocked",
    "shorts_budget_pill": "{used} used • {left} left",
    "shorts_off": "Regulator Off",
    "shorts_budget_lbl": "Daily Budget",
    "shorts_opt_hide": "Hide",
    "shorts_opt_budget": "Budget",
    "shorts_opt_off": "Off",
    "btn_pause_guard": "Pause / Disable Guard",
    "btn_resume_guard": "🛡️ Resume Protection Now",
    "btn_test_cg": "Test Calm Gate",
    "footer_app": "Miqat Desktop App — Free & Open Source",
    "notice_hide": "Switched to Hide Entire Post.",
    "notice_levels": "Calm Gate set to {n} levels.",
    "notice_budget": "Short-form daily budget set to {n} min.",
    "notice_platform": "{platform} set to {mode}.",
    "notice_resumed": "Protection resumed.",
    "block_action_lbl": "Block Action",
    "block_action_close": "Close Tab",
    "block_action_calm": "Show Calm Gate Page",
    "notice_block_action_close": "Blocked tabs will close safely (last tab stays open).",
    "notice_block_action_calm": "Blocked tabs will open the Calm Gate page.",
    "cg_page_title": "Miqat Calm Gate — Take a Moment",
    "cg_topbar": "Miqat Calm Gate — Cool-Down",
    "cg_sound_on": "Sound On",
    "cg_muted": "Muted",
    "cg_intro_h1": "Pause before changing protection",
    "cg_intro_default": "Take two slow breaths and complete a gentle color-and-sound echo before deciding.",
    "cg_intro_mode": "Before switching to Shield Badge mode, take two calm breaths and complete the color-and-sound echo.",
    "cg_intro_levels": "Before lowering Calm Gate levels, take two calm breaths and complete the current echo.",
    "cg_intro_shorts_mode": "Before switching {platform} to {mode} mode, take two calm breaths and complete the echo.",
    "cg_intro_shorts_budget": "Before raising your daily short-form budget to {mins} min, take two calm breaths and complete the echo.",
    "cg_intro_shorts_extend": "Before adding a +{mins} min short-form extension today, take two calm breaths and complete the echo.",
    "cg_intro_preview": "Preview mode: experience the breathing anchor and color-and-sound echo without changing protection.",
    "cg_begin": "Begin Cool-Down",
    "cg_breath_hint": "Follow the glowing circle gently",
    "cg_inhale": "Inhale",
    "cg_hold": "Hold",
    "cg_exhale": "Exhale",
    "cg_breath_meta": "{left}s • Breath {idx} of {total}",
    "cg_paused_tab": "Paused while this tab is hidden — return here to continue.",
    "cg_paused_short": "Paused while this tab is hidden.",
    "cg_level": "Level {cur} of {total}",
    "cg_watch": "Watch and listen carefully...",
    "cg_your_turn": "Your turn — repeat all {count} tones slowly.",
    "cg_try_again": "Take a breath — let's try this level again",
    "cg_pad_0": "Ocean Teal",
    "cg_pad_1": "Sage Green",
    "cg_pad_2": "Twilight Indigo",
    "cg_pad_3": "Warm Amber",
    "cg_pad_4": "Dusty Plum",
    "cg_done_h1": "Your mind is clear. You're back in control.",
    "cg_done_sub": "You paused, breathed, and stayed intentional. What do you want to do next?",
    "cg_keep": "🛡️ Keep Guard On — I'm Good",
    "cg_pause_15": "Pause Guard for 15 min",
    "cg_pause_15_wait": "Pause Guard for 15 min ({sec}s)",
    "cg_close_preview": "Close Preview",
    "cg_close_preview_wait": "Close Preview ({sec}s)",
    "cg_cancel": "Close tab & keep guard active",
    "cg_apply_mode": "Apply Shield Badge Mode",
    "cg_apply_levels": "Set Calm Gate to {n} Levels",
    "cg_apply_shorts_mode": "Set {platform} to {mode}",
    "cg_apply_shorts_budget": "Set Daily Budget to {mins} min",
    "cg_apply_shorts_extend": "Add +{mins} min Extension",
    "cg_apply_default": "Apply Requested Change",
    "fb_page_title": "Return to Focus — Miqat Guard",
    "fb_badge": "🎯 Miqat Focus Lock Active",
    "fb_h1": "Return to Focus",
    "fb_sub": "This tab is paused while your scheduled focus session is running. When the session ends, you will return automatically.",
    "fb_time_lbl": "Time Remaining",
    "fb_allowed_lbl": "Allowed Working Places",
    "fb_allowed_default": "Your assigned focus window",
    "fb_paused_page": "Paused page:",
    "fb_ended_return": "Focus Lock ended — returning you to your page...",
    "fb_ended_close": "Focus Lock ended. You may safely close this tab.",
    "fb_back": "Go Back",
    "fb_return": "Return to Page",
    "cb_page_title": "Blocked by Content Guard — Miqat Guard",
    "cb_badge": "🛡️ Miqat Content Guard Active",
    "cb_h1": "Content Blocked",
    "cb_sub": "This page or search query matched Miqat's adult/NSFW protection rules.",
    "cb_reason_lbl": "Matched Rule",
    "x_shield_search": "🛡️ Explicit Search Blocked by Miqat Guard",
    "sb_page_title": "Short-Form Video Paused — Miqat Guard",
    "sb_badge_default": "Short-Form Guard",
    "sb_paused_heading": "{platform} Paused",
    "sb_used_lbl": "Used Today",
    "sb_rem_lbl": "Remaining",
    "sb_extend_btn": "+10 min Extension",
    "sb_hard_badge": "Hard Block",
    "sb_hard_desc": "This platform is set to Hide mode in your Short-Form Regulator.",
    "sb_budget_badge": "Daily Budget Used",
    "sb_budget_desc": "You have used your short-form video budget for today. Take a restful break.",
    "sb_focus_badge": "Focus Lock Curfew",
    "sb_focus_desc": "Short-form video is locked during your active Focus session.",
    "sb_prayer_badge": "Pre-Prayer Curfew",
    "sb_prayer_desc": "Short-form video is paused as the next prayer approaches.",
    "sb_msg_curfew": "Extensions are disabled during an active Focus or Pre-Prayer curfew.",
    "sb_msg_strict": "Extensions are locked by Desktop Strict Cooldown.",
    "sb_msg_tip": "Tip: switch this platform to Budget mode in the popup to use extensions.",
    "pill_left": "⏱ {time} left",
    "x_shield_media": "🛡️ Adult / Sensitive Media Blocked by Miqat Guard",
    "x_shield_profile": "🛡️ Adult / Sensitive Profile Blocked by Miqat Guard",
    "x_setting_locked": "Locked OFF by Miqat Guard",
    "min_unit": "{n} min",
    "prayer_Fajr": "Fajr",
    "prayer_Sunrise": "Sunrise",
    "prayer_Dhuhr": "Dhuhr",
    "prayer_Asr": "Asr",
    "prayer_Maghrib": "Maghrib",
    "prayer_Isha": "Isha",
    "theme_lbl": "Theme",
    "theme_nocturnal_emerald": "Nocturnal Emerald",
    "theme_warm_daylight": "Warm Daylight",
    "theme_frosted_aurora": "Frosted Aurora",
    "theme_desert_dusk": "Desert Dusk",
    "theme_andalusian_cobalt": "Andalusian Cobalt",
    "theme_oled_stealth": "OLED Stealth",
    "anchor_Sunrise": "Sunrise",
    "anchor_Solar Noon": "Solar Noon",
    "anchor_Afternoon Dip": "Afternoon Dip",
    "anchor_Sunset": "Sunset",
    "anchor_Wind-Down": "Wind-Down",
    "anchor_Morning": "Morning",
    "anchor_Midday": "Midday",
    "anchor_Afternoon": "Afternoon",
    "anchor_Evening": "Evening",
    "anchor_next": "Next: {name}{time}",
    "anchor_next_in": "Next: {name} in {eta}{time}",
    "sb_anchor_badge": "Pre-Anchor Buffer",
    "sb_anchor_desc": "Short-form video is paused as the next daily anchor approaches.",
    "strict_curfew_anchor_msg": "🔒 Short-form extensions are disabled during active Focus or Pre-Anchor buffer."
  },
  "ar": {
    "brand": "حارس ميقات",
    "urges_badge": "🛡️ رغبات متغلَّب عليها: {count}",
    "update_ready": "تحديث جاهز",
    "update_apply": "↻ تطبيق التحديث v{ver}",
    "update_synced": "متزامن مع سطح المكتب v{ver}",
    "update_reload": "↻ إعادة تحميل الإضافة v{ver}",
    "status_active": "🛡️ الحماية نشطة",
    "status_sub_default": "تحذيرات المحتوى الحساس مقفلة",
    "status_sub_hide": "يتم إخفاء المنشورات الحساسة بالكامل",
    "status_sub_shield": "يتم استبدال الوسائط الحساسة بشارة درع",
    "status_paused": "⏳ الحارس متوقف مؤقتًا",
    "status_paused_until": "⏳ متوقف مؤقتًا حتى {time}",
    "status_paused_sub": "اضغط أدناه لاستئناف الحماية فورًا",
    "strict_locked_until": "🔒 مقفل بانتظار سطح المكتب الصارم حتى {time}",
    "strict_pause_locked": "🔒 الإيقاف مقفل (فترة انتظار)",
    "strict_locked_cooldown_btn": "🔒 مقفل (انتظار صارم)",
    "strict_locked_curfew_btn": "🔒 مقفل (حظر نشط)",
    "strict_curfew_msg": "🔒 التمديدات معطلة أثناء التركيز النشط أو حظر ما قبل الصلاة.",
    "sync_title": "مزامنة تطبيق سطح المكتب",
    "sync_connected": "🟢 متصل",
    "sync_standalone": "⚪ مستقل",
    "sync_pair": "ربط تطبيق سطح المكتب",
    "sync_port_lbl": "المنفذ المحلي",
    "sync_token_lbl": "رمز الاقتران",
    "sync_token_ph": "الصق الرمز من تطبيق سطح المكتب",
    "sync_connect": "اتصال",
    "sync_disconnect": "قطع الاتصال",
    "sync_focus_active": "🎯 قفل التركيز نشط • {dur}",
    "sync_verifying": "جارٍ التحقق من الجسر المحلي...",
    "sync_ok": "تم الاتصال بتطبيق سطح المكتب.",
    "sync_disconnected": "تم قطع الاتصال — يعمل بالوضع المستقل.",
    "sync_err_token": "أدخل رمز الاقتران من تبويب حارس المحتوى.",
    "sync_err_port": "يجب أن يكون المنفذ بين 1024 و65535.",
    "sync_err_perm": "تم رفض إذن المتصفح",
    "sync_err_401": "رمز غير صالح (401)",
    "sync_err_403": "محظور بواسطة CORS/Host (403)",
    "sync_err_http": "أرجع الجسر المحلي حالة HTTP {status}",
    "sync_err_reach": "تعذر الوصول إلى 127.0.0.1:{port} — هل يعمل ميقات؟",
    "block_free": "الفترة: وقت حر",
    "block_now": "الآن: {title}",
    "block_now_left": "الآن: {title} (متبقٍ {left})",
    "prayer_next": "القادم: {name}{time}",
    "prayer_next_in": "القادم: {name} بعد {eta}{time}",
    "mode_lbl": "وضع الحجب",
    "mode_hide_opt": "إخفاء المنشور بالكامل (أكثر صرامة)",
    "mode_shield_opt": "شارة درع (استبدال الوسائط)",
    "levels_lbl": "مستويات بوابة الهدوء",
    "levels_3": "3 مستويات (سريع)",
    "levels_4": "4 مستويات",
    "levels_5": "5 مستويات (موصى به)",
    "levels_6": "6 مستويات",
    "levels_7": "7 مستويات (تهدئة عميقة)",
    "shorts_title": "منظم المقاطع القصيرة",
    "shorts_hide_active": "الإخفاء نشط • تم حجب {count}",
    "shorts_budget_pill": "{used} مستخدم • {left} متبقٍ",
    "shorts_off": "المنظم متوقف",
    "shorts_budget_lbl": "الميزانية اليومية",
    "shorts_opt_hide": "إخفاء",
    "shorts_opt_budget": "ميزانية",
    "shorts_opt_off": "إيقاف",
    "btn_pause_guard": "إيقاف مؤقت / تعطيل الحارس",
    "btn_resume_guard": "🛡️ استئناف الحماية الآن",
    "btn_test_cg": "تجربة بوابة الهدوء",
    "footer_app": "تطبيق ميقات لسطح المكتب — مجاني ومفتوح المصدر",
    "notice_hide": "تم التبديل إلى إخفاء المنشور بالكامل.",
    "notice_levels": "تم ضبط بوابة الهدوء على {n} مستويات.",
    "notice_budget": "تم ضبط ميزانية المقاطع القصيرة اليومية على {n} د.",
    "notice_platform": "تم ضبط {platform} على {mode}.",
    "notice_resumed": "تم استئناف الحماية.",
    "block_action_lbl": "إجراء الحظر",
    "block_action_close": "إغلاق التبويب",
    "block_action_calm": "عرض صفحة بوابة الهدوء",
    "notice_block_action_close": "سيتم إغلاق التبويب المحظور فقط (آخر تبويب يبقى مفتوحًا).",
    "notice_block_action_calm": "سيتم عرض صفحة بوابة الهدوء بدلًا من الإغلاق.",
    "cg_page_title": "بوابة هدوء ميقات — خذ لحظة",
    "cg_topbar": "بوابة هدوء ميقات — تهدئة",
    "cg_sound_on": "الصوت مفعّل",
    "cg_muted": "مكتوم",
    "cg_intro_h1": "تمهّل قبل تغيير الحماية",
    "cg_intro_default": "خذ نفَسين هادئين وأكمل تمرين الصدى الصوتي واللوني قبل اتخاذ القرار.",
    "cg_intro_mode": "قبل التبديل إلى وضع شارة الدرع، خذ نفَسين هادئين وأكمل تمرين الصدى.",
    "cg_intro_levels": "قبل خفض مستويات بوابة الهدوء، خذ نفَسين هادئين وأكمل التمرين.",
    "cg_intro_shorts_mode": "قبل تحويل {platform} إلى وضع {mode}، خذ نفَسين هادئين وأكمل التمرين.",
    "cg_intro_shorts_budget": "قبل رفع الميزانية اليومية للمقاطع القصيرة إلى {mins} دقيقة، خذ نفَسين هادئين وأكمل التمرين.",
    "cg_intro_shorts_extend": "قبل إضافة تمديد +{mins} دقيقة اليوم، خذ نفَسين هادئين وأكمل التمرين.",
    "cg_intro_preview": "وضع المعاينة: جرّب التنفس وتمرين الصدى دون تغيير الحماية.",
    "cg_begin": "بدء التهدئة",
    "cg_breath_hint": "اتبع الدائرة المتوهجة بلطف",
    "cg_inhale": "شهيق",
    "cg_hold": "احبس",
    "cg_exhale": "زفير",
    "cg_breath_meta": "{left}ث • نفَس {idx} من {total}",
    "cg_paused_tab": "متوقف مؤقتًا أثناء إخفاء التبويب — عُد هنا للمتابعة.",
    "cg_paused_short": "متوقف مؤقتًا أثناء إخفاء التبويب.",
    "cg_level": "المستوى {cur} من {total}",
    "cg_watch": "راقب واستمع بهدوء...",
    "cg_your_turn": "دورك — كرّر النغمات الـ {count} ببطء.",
    "cg_try_again": "خذ نفَسًا — لنحاول هذا المستوى مجددًا",
    "cg_pad_0": "أزرق محيطي",
    "cg_pad_1": "أخضر هادئ",
    "cg_pad_2": "نيلي مسائي",
    "cg_pad_3": "عنبر دافئ",
    "cg_pad_4": "بنفسجي هادئ",
    "cg_done_h1": "ذهنك صافٍ. أنت في موضع التحكم مجددًا.",
    "cg_done_sub": "لقد توقفت وتنفست واخترت بوعي. ماذا تود أن تفعل الآن؟",
    "cg_keep": "🛡️ إبقاء الحارس مفعّلًا — أنا بخير",
    "cg_pause_15": "إيقاف الحارس مؤقتًا 15 دقيقة",
    "cg_pause_15_wait": "إيقاف الحارس مؤقتًا 15 دقيقة ({sec}ث)",
    "cg_close_preview": "إغلاق المعاينة",
    "cg_close_preview_wait": "إغلاق المعاينة ({sec}ث)",
    "cg_cancel": "إغلاق التبويب وإبقاء الحماية نشطة",
    "cg_apply_mode": "تطبيق وضع شارة الدرع",
    "cg_apply_levels": "ضبط بوابة الهدوء على {n} مستويات",
    "cg_apply_shorts_mode": "ضبط {platform} على {mode}",
    "cg_apply_shorts_budget": "ضبط الميزانية اليومية على {mins} د",
    "cg_apply_shorts_extend": "إضافة تمديد +{mins} د",
    "cg_apply_default": "تطبيق التغيير المطلوب",
    "fb_page_title": "العودة إلى التركيز — حارس ميقات",
    "fb_badge": "🎯 قفل تركيز ميقات نشط",
    "fb_h1": "عُد إلى التركيز",
    "fb_sub": "تم إيقاف هذا التبويب مؤقتًا أثناء جلسة التركيز المجدولة. ستعود تلقائيًا فور انتهاء الجلسة.",
    "fb_time_lbl": "الوقت المتبقي",
    "fb_allowed_lbl": "أماكن العمل المسموح بها",
    "fb_allowed_default": "نافذة التركيز المحددة لك",
    "fb_paused_page": "الصفحة الموقوفة:",
    "fb_ended_return": "انتهى قفل التركيز — جارٍ إعادتك إلى صفحتك...",
    "fb_ended_close": "انتهى قفل التركيز. يمكنك إغلاق هذا التبويب بأمان.",
    "fb_back": "رجوع",
    "fb_return": "العودة إلى الصفحة",
    "cb_page_title": "محظور بواسطة حارس المحتوى — حارس ميقات",
    "cb_badge": "🛡️ حارس المحتوى في ميقات نشط",
    "cb_h1": "تم حظر المحتوى",
    "cb_sub": "طابقت هذه الصفحة أو عبارة البحث قواعد الحماية من المحتوى غير اللائق.",
    "cb_reason_lbl": "القاعدة المطابقة",
    "x_shield_search": "🛡️ تم حظر بحث غير لائق بواسطة حارس ميقات",
    "sb_page_title": "المقاطع القصيرة متوقفة — حارس ميقات",
    "sb_badge_default": "حارس المقاطع القصيرة",
    "sb_paused_heading": "تم إيقاف {platform} مؤقتًا",
    "sb_used_lbl": "المستخدم اليوم",
    "sb_rem_lbl": "المتبقي",
    "sb_extend_btn": "تمديد +10 د",
    "sb_hard_badge": "حظر صارم",
    "sb_hard_desc": "هذه المنصة مضبوطة على وضع الإخفاء في منظم المقاطع القصيرة.",
    "sb_budget_badge": "انتهت الميزانية اليومية",
    "sb_budget_desc": "استنفدت ميزانيتك اليومية للمقاطع القصيرة. خذ استراحة مريحة.",
    "sb_focus_badge": "حظر قفل التركيز",
    "sb_focus_desc": "المقاطع القصيرة مقفلة أثناء جلسة التركيز النشطة.",
    "sb_prayer_badge": "حظر ما قبل الصلاة",
    "sb_prayer_desc": "المقاطع القصيرة متوقفة مؤقتًا مع اقتراب موعد الصلاة.",
    "sb_msg_curfew": "التمديدات معطلة أثناء حظر التركيز أو ما قبل الصلاة.",
    "sb_msg_strict": "التمديدات مقفلة بواسطة فترة الانتظار الصارمة.",
    "sb_msg_tip": "تلميح: حوّل هذه المنصة إلى وضع الميزانية في النافذة المنبثقة لاستخدام التمديدات.",
    "pill_left": "⏱ متبقٍ {time}",
    "x_shield_media": "🛡️ تم حجب وسائط البالغين / الحساسة بواسطة حارس ميقات",
    "x_shield_profile": "🛡️ تم حجب ملف حساس / للبالغين بواسطة حارس ميقات",
    "x_setting_locked": "مقفل على الإيقاف بواسطة حارس ميقات",
    "min_unit": "{n} د",
    "prayer_Fajr": "الفجر",
    "prayer_Sunrise": "الشروق",
    "prayer_Dhuhr": "الظهر",
    "prayer_Asr": "العصر",
    "prayer_Maghrib": "المغرب",
    "prayer_Isha": "العشاء",
    "theme_lbl": "السمة",
    "theme_nocturnal_emerald": "الزمرد الليلي",
    "theme_warm_daylight": "ضوء النهار الدافئ",
    "theme_frosted_aurora": "الشفق الجليدي",
    "theme_desert_dusk": "غسق الصحراء",
    "theme_andalusian_cobalt": "الكوبالت الأندلسي",
    "theme_oled_stealth": "أسود OLED",
    "anchor_Sunrise": "الشروق",
    "anchor_Solar Noon": "الزوال الشمسي",
    "anchor_Afternoon Dip": "هبوط العصر",
    "anchor_Sunset": "الغروب",
    "anchor_Wind-Down": "الاسترخاء المسائي",
    "anchor_Morning": "الصباح",
    "anchor_Midday": "الظهيرة",
    "anchor_Afternoon": "بعد الظهر",
    "anchor_Evening": "المساء",
    "anchor_next": "القادم: {name}{time}",
    "anchor_next_in": "القادم: {name} بعد {eta}{time}",
    "sb_anchor_badge": "فترة ما قبل المرسى",
    "sb_anchor_desc": "المقاطع القصيرة متوقفة مؤقتًا مع اقتراب المرسى اليومي القادم.",
    "strict_curfew_anchor_msg": "🔒 التمديدات معطلة أثناء التركيز النشط أو فترة ما قبل المرسى."
  },
  "de": {
    "brand": "Miqat Guard",
    "urges_badge": "🛡️ Impulse: {count}",
    "update_ready": "Update bereit",
    "update_apply": "↻ Update v{ver} anwenden",
    "update_synced": "Desktop sync v{ver}",
    "update_reload": "↻ Erweiterung neu laden v{ver}",
    "status_active": "🛡️ Schutz aktiv",
    "status_sub_default": "Warnungen vor sensiblen Medien gesperrt",
    "status_sub_hide": "Sensible Beiträge werden ausgeblendet",
    "status_sub_shield": "Sensible Medien durch Schutzschild ersetzt",
    "status_paused": "⏳ Schutz pausiert",
    "status_paused_until": "⏳ Pausiert bis {time}",
    "status_paused_sub": "Unten tippen, um den Schutz sofort fortzusetzen",
    "strict_locked_until": "🔒 Gesperrt durch Desktop-Sperre bis {time}",
    "strict_pause_locked": "🔒 Pause gesperrt (Sperrzeit)",
    "strict_locked_cooldown_btn": "🔒 Gesperrt (Sperrzeit)",
    "strict_locked_curfew_btn": "🔒 Gesperrt (Sperre aktiv)",
    "strict_curfew_msg": "🔒 Verlängerungen sind während Fokus oder Gebetszeit gesperrt.",
    "sync_title": "Desktop-App-Sync",
    "sync_connected": "🟢 Verbunden",
    "sync_standalone": "⚪ Eigenständig",
    "sync_pair": "Desktop-App koppeln",
    "sync_port_lbl": "Lokaler Port",
    "sync_token_lbl": "Kopplungs-Token",
    "sync_token_ph": "Token aus der Desktop-App einfügen",
    "sync_connect": "Verbinden",
    "sync_disconnect": "Trennen",
    "sync_focus_active": "🎯 Fokus-Sperre aktiv • {dur}",
    "sync_verifying": "Desktop-Brücke wird geprüft...",
    "sync_ok": "Mit Desktop-App verbunden.",
    "sync_disconnected": "Getrennt — Eigenständiger Modus.",
    "sync_err_token": "Bitte Token aus dem Tab Inhaltswächter eingeben.",
    "sync_err_port": "Port muss zwischen 1024 und 65535 liegen.",
    "sync_err_perm": "Browser-Berechtigung verweigert",
    "sync_err_401": "Ungültiges Token (401)",
    "sync_err_403": "Blockiert durch CORS/Host (403)",
    "sync_err_http": "Desktop-Brücke meldete HTTP {status}",
    "sync_err_reach": "127.0.0.1:{port} nicht erreichbar — läuft Miqat?",
    "block_free": "Block: Freie Zeit",
    "block_now": "Jetzt: {title}",
    "block_now_left": "Jetzt: {title} (noch {left})",
    "prayer_next": "Als Nächstes: {name}{time}",
    "prayer_next_in": "Als Nächstes: {name} in {eta}{time}",
    "mode_lbl": "Blockiermodus",
    "mode_hide_opt": "Ganzen Beitrag ausblenden (Strenger)",
    "mode_shield_opt": "Schild-Badge (Medien ersetzen)",
    "levels_lbl": "Ruhe-Tor Stufen",
    "levels_3": "3 Stufen (Schnell)",
    "levels_4": "4 Stufen",
    "levels_5": "5 Stufen (Empfohlen)",
    "levels_6": "6 Stufen",
    "levels_7": "7 Stufen (Tiefe Ruhe)",
    "shorts_title": "Kurzvideo-Regler",
    "shorts_hide_active": "Ausblenden aktiv • {count} blockiert",
    "shorts_budget_pill": "{used} genutzt • {left} übrig",
    "shorts_off": "Regler aus",
    "shorts_budget_lbl": "Tagesbudget",
    "shorts_opt_hide": "Ausblenden",
    "shorts_opt_budget": "Budget",
    "shorts_opt_off": "Aus",
    "btn_pause_guard": "Schutz pausieren / deaktivieren",
    "btn_resume_guard": "🛡️ Schutz jetzt fortsetzen",
    "btn_test_cg": "Ruhe-Tor testen",
    "footer_app": "Miqat Desktop-App — Frei & Open Source",
    "notice_hide": "Auf Beitrag ausblenden umgestellt.",
    "notice_levels": "Ruhe-Tor auf {n} Stufen gesetzt.",
    "notice_budget": "Kurzvideo-Tagesbudget auf {n} Min. gesetzt.",
    "notice_platform": "{platform} auf {mode} gesetzt.",
    "notice_resumed": "Schutz fortgesetzt.",
    "block_action_lbl": "Blockier-Aktion",
    "block_action_close": "Tab schließen",
    "block_action_calm": "Calm-Gate-Seite anzeigen",
    "notice_block_action_close": "Blockierte Tabs werden sicher geschlossen (letzter Tab bleibt offen).",
    "notice_block_action_calm": "Blockierte Tabs zeigen die Calm-Gate-Seite.",
    "cg_page_title": "Miqat Ruhe-Tor — Einen Moment innehalten",
    "cg_topbar": "Miqat Ruhe-Tor — Abkühlung",
    "cg_sound_on": "Ton an",
    "cg_muted": "Stumm",
    "cg_intro_h1": "Innehalten vor Schutzänderung",
    "cg_intro_default": "Nimm zwei ruhige Atemzüge und schließe das sanfte Farb-Ton-Echo ab.",
    "cg_intro_mode": "Nimm vor dem Wechsel zu Schild-Badge zwei ruhige Atemzüge und löse das Echo.",
    "cg_intro_levels": "Nimm vor dem Senken der Ruhe-Tor-Stufen zwei ruhige Atemzüge.",
    "cg_intro_shorts_mode": "Nimm vor dem Umstellen von {platform} auf {mode} zwei ruhige Atemzüge.",
    "cg_intro_shorts_budget": "Nimm vor dem Erhöhen des Tagesbudgets auf {mins} Min. zwei ruhige Atemzüge.",
    "cg_intro_shorts_extend": "Nimm vor einer +{mins} Min. Verlängerung zwei ruhige Atemzüge.",
    "cg_intro_preview": "Vorschau: Erlebe Atmung und Echo, ohne den Schutz zu ändern.",
    "cg_begin": "Abkühlung starten",
    "cg_breath_hint": "Folge dem leuchtenden Kreis sanft",
    "cg_inhale": "Einatmen",
    "cg_hold": "Halten",
    "cg_exhale": "Ausatmen",
    "cg_breath_meta": "{left}s • Atemzug {idx} von {total}",
    "cg_paused_tab": "Pausiert, während dieser Tab verborgen ist — kehre zurück zum Fortfahren.",
    "cg_paused_short": "Pausiert, während Tab verborgen ist.",
    "cg_level": "Stufe {cur} von {total}",
    "cg_watch": "Schau und hör aufmerksam zu...",
    "cg_your_turn": "Du bist dran — wiederhole alle {count} Töne langsam.",
    "cg_try_again": "Atme durch — versuchen wir diese Stufe nochmal",
    "cg_pad_0": "Ozeantürkis",
    "cg_pad_1": "Salbeigrün",
    "cg_pad_2": "Abendindigo",
    "cg_pad_3": "Warmer Bernstein",
    "cg_pad_4": "Mattpflaume",
    "cg_done_h1": "Dein Geist ist klar. Du hast wieder die Kontrolle.",
    "cg_done_sub": "Du hast innegehalten und geatmet. Wie möchtest du weitergehen?",
    "cg_keep": "🛡️ Schutz anlassen — mir geht es gut",
    "cg_pause_15": "Schutz 15 Min. pausieren",
    "cg_pause_15_wait": "Schutz 15 Min. pausieren ({sec}s)",
    "cg_close_preview": "Vorschau schließen",
    "cg_close_preview_wait": "Vorschau schließen ({sec}s)",
    "cg_cancel": "Tab schließen & Schutz aktiv lassen",
    "cg_apply_mode": "Schild-Badge-Modus anwenden",
    "cg_apply_levels": "Ruhe-Tor auf {n} Stufen setzen",
    "cg_apply_shorts_mode": "{platform} auf {mode} setzen",
    "cg_apply_shorts_budget": "Tagesbudget auf {mins} Min. setzen",
    "cg_apply_shorts_extend": "+{mins} Min. Verlängerung hinzufügen",
    "cg_apply_default": "Änderung anwenden",
    "fb_page_title": "Zurück zum Fokus — Miqat Guard",
    "fb_badge": "🎯 Miqat Fokus-Sperre aktiv",
    "fb_h1": "Zurück zum Fokus",
    "fb_sub": "Dieser Tab ist während deiner geplanten Fokus-Sitzung pausiert. Danach geht es automatisch weiter.",
    "fb_time_lbl": "Verbleibende Zeit",
    "fb_allowed_lbl": "Erlaubte Arbeitsbereiche",
    "fb_allowed_default": "Dein zugewiesenes Fokus-Fenster",
    "fb_paused_page": "Pausierte Seite:",
    "fb_ended_return": "Fokus-Sperre beendet — Rückkehr zu deiner Seite...",
    "fb_ended_close": "Fokus-Sperre beendet. Du kannst diesen Tab schließen.",
    "fb_back": "Zurück",
    "fb_return": "Zur Seite",
    "cb_page_title": "Durch Inhaltsschutz blockiert — Miqat Guard",
    "cb_badge": "🛡️ Miqat Inhaltsschutz aktiv",
    "cb_h1": "Inhalt blockiert",
    "cb_sub": "Diese Seite oder Suchanfrage entspricht den NSFW-Schutzregeln von Miqat.",
    "cb_reason_lbl": "Ausgelöste Regel",
    "x_shield_search": "🛡️ Explizite Suche durch Miqat Guard blockiert",
    "sb_page_title": "Kurzvideos pausiert — Miqat Guard",
    "sb_badge_default": "Kurzvideo-Schutz",
    "sb_paused_heading": "{platform} pausiert",
    "sb_used_lbl": "Heute genutzt",
    "sb_rem_lbl": "Verbleibend",
    "sb_extend_btn": "+10 Min. Verlängerung",
    "sb_hard_badge": "Harte Sperre",
    "sb_hard_desc": "Diese Plattform ist im Kurzvideo-Regler auf Ausblenden gestellt.",
    "sb_budget_badge": "Tagesbudget verbraucht",
    "sb_budget_desc": "Du hast dein heutiges Kurzvideo-Budget genutzt. Gönn dir eine Pause.",
    "sb_focus_badge": "Fokus-Sperrzeit",
    "sb_focus_desc": "Kurzvideos sind während deiner aktiven Fokus-Sitzung gesperrt.",
    "sb_prayer_badge": "Gebets-Sperrzeit",
    "sb_prayer_desc": "Kurzvideos sind kurz vor dem nächsten Gebet pausiert.",
    "sb_msg_curfew": "Verlängerungen sind während Fokus- oder Gebetssperre deaktiviert.",
    "sb_msg_strict": "Verlängerungen sind durch die Desktop-Sperrzeit gesperrt.",
    "sb_msg_tip": "Tipp: Stelle diese Plattform im Popup auf Budget um, um Verlängerungen zu nutzen.",
    "pill_left": "⏱ {time} übrig",
    "x_shield_media": "🛡️ Sensible Medien von Miqat Guard blockiert",
    "x_shield_profile": "🛡️ Sensibles Profil von Miqat Guard blockiert",
    "x_setting_locked": "Von Miqat Guard auf AUS gesperrt",
    "min_unit": "{n} Min.",
    "prayer_Fajr": "Fadschr",
    "prayer_Sunrise": "Sonnenaufgang",
    "prayer_Dhuhr": "Dhuhr",
    "prayer_Asr": "Asr",
    "prayer_Maghrib": "Maghrib",
    "prayer_Isha": "Ischa",
    "theme_lbl": "Design",
    "theme_nocturnal_emerald": "Nachtsmaragd",
    "theme_warm_daylight": "Warmes Tageslicht",
    "theme_frosted_aurora": "Frost-Aurora",
    "theme_desert_dusk": "Wüstendämmerung",
    "theme_andalusian_cobalt": "Andalusisches Kobalt",
    "theme_oled_stealth": "OLED Stealth",
    "anchor_Sunrise": "Sonnenaufgang",
    "anchor_Solar Noon": "Sonnenmittag",
    "anchor_Afternoon Dip": "Nachmittagstief",
    "anchor_Sunset": "Sonnenuntergang",
    "anchor_Wind-Down": "Abendruhe",
    "anchor_Morning": "Morgen",
    "anchor_Midday": "Mittag",
    "anchor_Afternoon": "Nachmittag",
    "anchor_Evening": "Abend",
    "anchor_next": "Nächster Anker: {name}{time}",
    "anchor_next_in": "Nächster Anker: {name} in {eta}{time}",
    "sb_anchor_badge": "Vor-Anker-Puffer",
    "sb_anchor_desc": "Kurzvideos sind pausiert, da der nächste Tagesanker naht.",
    "strict_curfew_anchor_msg": "🔒 Verlängerungen sind während Fokus oder Vor-Anker-Puffer gesperrt."
  },
  "tr": {
    "brand": "Miqat Guard",
    "urges_badge": "🛡️ İrade: {count}",
    "update_ready": "Güncelleme hazır",
    "update_apply": "↻ v{ver} Güncellemesini Uygula",
    "update_synced": "Masaüstü eşitlemesi v{ver}",
    "update_reload": "↻ v{ver} için Yenile",
    "status_active": "🛡️ Koruma Aktif",
    "status_sub_default": "Hassas medya uyarıları kilitli",
    "status_sub_hide": "Hassas gönderiler tamamen gizleniyor",
    "status_sub_shield": "Hassas medya kalkan rozetiyle değiştiriliyor",
    "status_paused": "⏳ Koruma Duraklatıldı",
    "status_paused_until": "⏳ {time} saatine kadar duraklatıldı",
    "status_paused_sub": "Korumayı hemen sürdürmek için aşağı dokunun",
    "strict_locked_until": "🔒 Masaüstü Sıkı Bekleme kilidi: {time}",
    "strict_pause_locked": "🔒 Duraklatma Kilitli (Bekleme)",
    "strict_locked_cooldown_btn": "🔒 Kilitli (Sıkı Bekleme)",
    "strict_locked_curfew_btn": "🔒 Kilitli (Yasak Aktif)",
    "strict_curfew_msg": "🔒 Uzatmalar Odak veya Namaz öncesi yasağında kapalıdır.",
    "sync_title": "Masaüstü Uygulama Eşitlemesi",
    "sync_connected": "🟢 Bağlı",
    "sync_standalone": "⚪ Bağımsız",
    "sync_pair": "Masaüstü Uygulamasını Eşle",
    "sync_port_lbl": "Yerel Port",
    "sync_token_lbl": "Eşleştirme Anahtarı",
    "sync_token_ph": "Masaüstü uygulamasından anahtarı yapıştırın",
    "sync_connect": "Bağlan",
    "sync_disconnect": "Bağlantıyı Kes",
    "sync_focus_active": "🎯 Odak Kilidi aktif • {dur}",
    "sync_verifying": "Masaüstü köprüsü doğrulanıyor...",
    "sync_ok": "Masaüstü uygulamasına bağlandı.",
    "sync_disconnected": "Bağlantı kesildi — Bağımsız mod.",
    "sync_err_token": "İçerik Koruması sekmesinden anahtarı girin.",
    "sync_err_port": "Port 1024 ile 65535 arasında olmalıdır.",
    "sync_err_perm": "Tarayıcı izni reddedildi",
    "sync_err_401": "Geçersiz anahtar (401)",
    "sync_err_403": "CORS/Host tarafından engellendi (403)",
    "sync_err_http": "Köprü HTTP {status} döndürdü",
    "sync_err_reach": "127.0.0.1:{port} ulaşılamıyor — Miqat açık mı?",
    "block_free": "Blok: Serbest zaman",
    "block_now": "Şimdi: {title}",
    "block_now_left": "Şimdi: {title} ({left} kaldı)",
    "prayer_next": "Sıradaki: {name}{time}",
    "prayer_next_in": "Sıradaki: {name} ({eta} sonra){time}",
    "mode_lbl": "Engelleme Modu",
    "mode_hide_opt": "Tüm Gönderiyi Gizle (Daha Sıkı)",
    "mode_shield_opt": "Kalkan Rozeti (Medyayı Değiştir)",
    "levels_lbl": "Sakin Kapı Seviyeleri",
    "levels_3": "3 Seviye (Hızlı)",
    "levels_4": "4 Seviye",
    "levels_5": "5 Seviye (Önerilen)",
    "levels_6": "6 Seviye",
    "levels_7": "7 Seviye (Derin Sıfırlama)",
    "shorts_title": "Kısa Video Düzenleyici",
    "shorts_hide_active": "Gizleme Aktif • {count} engellendi",
    "shorts_budget_pill": "{used} kullanıldı • {left} kaldı",
    "shorts_off": "Düzenleyici Kapalı",
    "shorts_budget_lbl": "Günlük Bütçe",
    "shorts_opt_hide": "Gizle",
    "shorts_opt_budget": "Bütçe",
    "shorts_opt_off": "Kapalı",
    "btn_pause_guard": "Korumayı Duraklat / Kapat",
    "btn_resume_guard": "🛡️ Korumayı Hemen Sürdür",
    "btn_test_cg": "Sakin Kapıyı Dene",
    "footer_app": "Miqat Masaüstü Uygulaması — Özgür ve Açık Kaynak",
    "notice_hide": "Tüm Gönderiyi Gizle moduna geçildi.",
    "notice_levels": "Sakin Kapı {n} seviyeye ayarlandı.",
    "notice_budget": "Günlük kısa video bütçesi {n} dk yapıldı.",
    "notice_platform": "{platform}, {mode} olarak ayarlandı.",
    "notice_resumed": "Koruma sürdürüldü.",
    "block_action_lbl": "Engelleme Eylemi",
    "block_action_close": "Sekmeyi Kapat",
    "block_action_calm": "Sakin Kapı Sayfasını Göster",
    "notice_block_action_close": "Engellenen sekmeler güvenle kapatılır (son sekme açık kalır).",
    "notice_block_action_calm": "Engellenen sekmelerde Sakin Kapı sayfası açılır.",
    "cg_page_title": "Miqat Sakin Kapı — Bir An Dur",
    "cg_topbar": "Miqat Sakin Kapı — Sakinleşme",
    "cg_sound_on": "Ses Açık",
    "cg_muted": "Sessiz",
    "cg_intro_h1": "Korumayı değiştirmeden önce dur",
    "cg_intro_default": "Karar vermeden önce iki sakin nefes al ve renk-ses yankısını tamamla.",
    "cg_intro_mode": "Kalkan Rozeti moduna geçmeden önce iki sakin nefes al.",
    "cg_intro_levels": "Sakin Kapı seviyelerini düşürmeden önce iki sakin nefes al.",
    "cg_intro_shorts_mode": "{platform} modunu {mode} yapmadan önce iki sakin nefes al.",
    "cg_intro_shorts_budget": "Günlük bütçeyi {mins} dk yapmadan önce iki sakin nefes al.",
    "cg_intro_shorts_extend": "Bugün +{mins} dk uzatma eklemeden önce iki sakin nefes al.",
    "cg_intro_preview": "Önizleme: korumayı değiştirmeden nefes ve yankıyı deneyimleyin.",
    "cg_begin": "Sakinleşmeye Başla",
    "cg_breath_hint": "Parlayan daireyi yumuşakça takip et",
    "cg_inhale": "Nefes Al",
    "cg_hold": "Tut",
    "cg_exhale": "Nefes Ver",
    "cg_breath_meta": "{left}sn • Nefes {idx} / {total}",
    "cg_paused_tab": "Bu sekme gizliyken duraklatıldı — devam etmek için dönün.",
    "cg_paused_short": "Sekme gizliyken duraklatıldı.",
    "cg_level": "Seviye {cur} / {total}",
    "cg_watch": "Dikkatle izle ve dinle...",
    "cg_your_turn": "Sıra sende — {count} tonu yavaşça tekrarla.",
    "cg_try_again": "Bir nefes al — bu seviyeyi tekrar deneyelim",
    "cg_pad_0": "Okyanus Turkuazı",
    "cg_pad_1": "Adaçayı Yeşili",
    "cg_pad_2": "Alacakaranlık Çivit",
    "cg_pad_3": "Sıcak Kehribar",
    "cg_pad_4": "Koyu Erik",
    "cg_done_h1": "Zihnin berrak. Kontrol yeniden sende.",
    "cg_done_sub": "Durdun, nefes aldın ve bilinçli kaldın. Şimdi ne yapmak istersin?",
    "cg_keep": "🛡️ Korumayı Açık Tut — İyiyim",
    "cg_pause_15": "Korumayı 15 dk duraklat",
    "cg_pause_15_wait": "Korumayı 15 dk duraklat ({sec}sn)",
    "cg_close_preview": "Önizlemeyi Kapat",
    "cg_close_preview_wait": "Önizlemeyi Kapat ({sec}sn)",
    "cg_cancel": "Sekmeyi kapat ve korumayı açık tut",
    "cg_apply_mode": "Kalkan Rozeti Modunu Uygula",
    "cg_apply_levels": "Sakin Kapıyı {n} Seviye Yap",
    "cg_apply_shorts_mode": "{platform}: {mode}",
    "cg_apply_shorts_budget": "Günlük Bütçeyi {mins} dk Yap",
    "cg_apply_shorts_extend": "+{mins} dk Uzatma Ekle",
    "cg_apply_default": "İstenen Değişikliği Uygula",
    "fb_page_title": "Odağa Dön — Miqat Guard",
    "fb_badge": "🎯 Miqat Odak Kilidi Aktif",
    "fb_h1": "Odağa Dön",
    "fb_sub": "Planlı odak oturumun sürerken bu sekme duraklatıldı. Oturum bitince otomatik dönersin.",
    "fb_time_lbl": "Kalan Süre",
    "fb_allowed_lbl": "İzin Verilen Çalışma Alanları",
    "fb_allowed_default": "Atanan odak pencereniz",
    "fb_paused_page": "Duraklatılan sayfa:",
    "fb_ended_return": "Odak Kilidi bitti — sayfanıza dönülüyor...",
    "fb_ended_close": "Odak Kilidi bitti. Bu sekmeyi kapatabilirsiniz.",
    "fb_back": "Geri Dön",
    "fb_return": "Sayfaya Dön",
    "cb_page_title": "İçerik Koruyucu Tarafından Engellendi — Miqat Guard",
    "cb_badge": "🛡️ Miqat İçerik Koruyucu Etkin",
    "cb_h1": "İçerik Engellendi",
    "cb_sub": "Bu sayfa veya arama sorgusu Miqat yetişkin içerik koruma kurallarıyla eşleşti.",
    "cb_reason_lbl": "Eşleşen Kural",
    "x_shield_search": "🛡️ Açık arama Miqat Guard tarafından engellendi",
    "sb_page_title": "Kısa Video Duraklatıldı — Miqat Guard",
    "sb_badge_default": "Kısa Video Koruması",
    "sb_paused_heading": "{platform} Duraklatıldı",
    "sb_used_lbl": "Bugün Kullanılan",
    "sb_rem_lbl": "Kalan",
    "sb_extend_btn": "+10 dk Uzatma",
    "sb_hard_badge": "Sıkı Engel",
    "sb_hard_desc": "Bu platform kısa video düzenleyicide Gizle modunda.",
    "sb_budget_badge": "Günlük Bütçe Doldu",
    "sb_budget_desc": "Bugünkü kısa video bütçeni kullandın. Kısa bir mola ver.",
    "sb_focus_badge": "Odak Kilidi Yasağı",
    "sb_focus_desc": "Aktif Odak oturumu sırasında kısa videolar kilitlidir.",
    "sb_prayer_badge": "Namaz Öncesi Yasak",
    "sb_prayer_desc": "Sonraki namaz yaklaşırken kısa videolar duraklatıldı.",
    "sb_msg_curfew": "Odak veya Namaz öncesi yasağında uzatmalar kapalıdır.",
    "sb_msg_strict": "Uzatmalar Masaüstü Sıkı Bekleme kilidiyle kapalıdır.",
    "sb_msg_tip": "İpucu: uzatma kullanmak için açılır pencerede Bütçe moduna geçin.",
    "pill_left": "⏱ {time} kaldı",
    "x_shield_media": "🛡️ Hassas Medya Miqat Guard ile Engellendi",
    "x_shield_profile": "🛡️ Hassas Profil Miqat Guard ile Engellendi",
    "x_setting_locked": "Miqat Guard tarafından KAPALI kilitlendi",
    "min_unit": "{n} dk",
    "prayer_Fajr": "İmsak",
    "prayer_Sunrise": "Güneş",
    "prayer_Dhuhr": "Öğle",
    "prayer_Asr": "İkindi",
    "prayer_Maghrib": "Akşam",
    "prayer_Isha": "Yatsı",
    "theme_lbl": "Tema",
    "theme_nocturnal_emerald": "Gece Zümrüdü",
    "theme_warm_daylight": "Sıcak Gün Işığı",
    "theme_frosted_aurora": "Buzlu Aurora",
    "theme_desert_dusk": "Çöl Alacakaranlığı",
    "theme_andalusian_cobalt": "Endülüs Kobaltı",
    "theme_oled_stealth": "OLED Stealth",
    "anchor_Sunrise": "Gün Doğumu",
    "anchor_Solar Noon": "Güneş Öğlesi",
    "anchor_Afternoon Dip": "Öğleden Sonra Düşüşü",
    "anchor_Sunset": "Gün Batımı",
    "anchor_Wind-Down": "Geceye Geçiş",
    "anchor_Morning": "Sabah",
    "anchor_Midday": "Öğle",
    "anchor_Afternoon": "Öğleden Sonra",
    "anchor_Evening": "Akşam",
    "anchor_next": "Sıradaki çapa: {name}{time}",
    "anchor_next_in": "Sıradaki çapa: {name} ({eta} sonra){time}",
    "sb_anchor_badge": "Çapa Öncesi Tampon",
    "sb_anchor_desc": "Bir sonraki günlük çapa yaklaşırken kısa videolar duraklatıldı.",
    "strict_curfew_anchor_msg": "🔒 Uzatmalar Odak veya Çapa Öncesi tampon sırasında kapalıdır."
  },
  "fr": {
    "brand": "Miqat Guard",
    "urges_badge": "🛡️ Pulsions : {count}",
    "update_ready": "Mise à jour prête",
    "update_apply": "↻ Appliquer v{ver}",
    "update_synced": "Synchro bureau v{ver}",
    "update_reload": "↻ Recharger pour v{ver}",
    "status_active": "🛡️ Protection active",
    "status_sub_default": "Avertissements sensibles verrouillés",
    "status_sub_hide": "Les publications sensibles sont masquées",
    "status_sub_shield": "Médias sensibles remplacés par un bouclier",
    "status_paused": "⏳ Garde en pause",
    "status_paused_until": "⏳ En pause jusqu'à {time}",
    "status_paused_sub": "Appuyez ci-dessous pour reprendre immédiatement",
    "strict_locked_until": "🔒 Verrouillé par le délai strict jusqu'à {time}",
    "strict_pause_locked": "🔒 Pause verrouillée (Délai)",
    "strict_locked_cooldown_btn": "🔒 Verrouillé (Délai strict)",
    "strict_locked_curfew_btn": "🔒 Verrouillé (Couvre-feu)",
    "strict_curfew_msg": "🔒 Extensions désactivées pendant le Focus ou avant la prière.",
    "sync_title": "Synchro application bureau",
    "sync_connected": "🟢 Connecté",
    "sync_standalone": "⚪ Autonome",
    "sync_pair": "Associer l'application",
    "sync_port_lbl": "Port local",
    "sync_token_lbl": "Jeton d'association",
    "sync_token_ph": "Collez le jeton depuis l'application",
    "sync_connect": "Connecter",
    "sync_disconnect": "Déconnecter",
    "sync_focus_active": "🎯 Focus actif • {dur}",
    "sync_verifying": "Vérification du pont local...",
    "sync_ok": "Connecté à l'application bureau.",
    "sync_disconnected": "Déconnecté — mode autonome.",
    "sync_err_token": "Entrez le jeton depuis l'onglet Garde de contenu.",
    "sync_err_port": "Le port doit être compris entre 1024 et 65535.",
    "sync_err_perm": "Autorisation du navigateur refusée",
    "sync_err_401": "Jeton invalide (401)",
    "sync_err_403": "Bloqué par CORS/Host (403)",
    "sync_err_http": "Le pont a renvoyé HTTP {status}",
    "sync_err_reach": "Impossible de joindre 127.0.0.1:{port} — Miqat est-il lancé ?",
    "block_free": "Bloc : Temps libre",
    "block_now": "Actuel : {title}",
    "block_now_left": "Actuel : {title} ({left} restant)",
    "prayer_next": "Suivant : {name}{time}",
    "prayer_next_in": "Suivant : {name} dans {eta}{time}",
    "mode_lbl": "Mode de blocage",
    "mode_hide_opt": "Masquer tout le post (Strict)",
    "mode_shield_opt": "Badge bouclier (Remplacer)",
    "levels_lbl": "Niveaux Portail Calme",
    "levels_3": "3 niveaux (Rapide)",
    "levels_4": "4 niveaux",
    "levels_5": "5 niveaux (Recommandé)",
    "levels_6": "6 niveaux",
    "levels_7": "7 niveaux (Profond)",
    "shorts_title": "Régulateur formats courts",
    "shorts_hide_active": "Masquage actif • {count} bloqués",
    "shorts_budget_pill": "{used} utilisés • {left} restants",
    "shorts_off": "Régulateur inactif",
    "shorts_budget_lbl": "Budget quotidien",
    "shorts_opt_hide": "Masquer",
    "shorts_opt_budget": "Budget",
    "shorts_opt_off": "Inactif",
    "btn_pause_guard": "Mettre en pause / désactiver",
    "btn_resume_guard": "🛡️ Reprendre la protection",
    "btn_test_cg": "Tester Portail Calme",
    "footer_app": "Miqat Bureau — Gratuit & Open Source",
    "notice_hide": "Passé en mode masquer tout le post.",
    "notice_levels": "Portail Calme réglé sur {n} niveaux.",
    "notice_budget": "Budget quotidien réglé sur {n} min.",
    "notice_platform": "{platform} réglé sur {mode}.",
    "notice_resumed": "Protection reprise.",
    "block_action_lbl": "Action de blocage",
    "block_action_close": "Fermer l'onglet",
    "block_action_calm": "Afficher le Sas calme",
    "notice_block_action_close": "Les onglets bloqués sont fermés (le dernier onglet reste ouvert).",
    "notice_block_action_calm": "Les onglets bloqués ouvrent le Sas calme.",
    "cg_page_title": "Portail Calme Miqat — Prenez un instant",
    "cg_topbar": "Portail Calme Miqat — Apaisement",
    "cg_sound_on": "Son activé",
    "cg_muted": "Muet",
    "cg_intro_h1": "Pause avant de modifier la protection",
    "cg_intro_default": "Prenez deux respirations lentes et complétez l'écho couleur-son avant de décider.",
    "cg_intro_mode": "Avant de passer en badge bouclier, prenez deux respirations lentes.",
    "cg_intro_levels": "Avant de réduire les niveaux du Portail Calme, prenez deux respirations lentes.",
    "cg_intro_shorts_mode": "Avant de passer {platform} en {mode}, prenez deux respirations lentes.",
    "cg_intro_shorts_budget": "Avant d'augmenter le budget à {mins} min, prenez deux respirations lentes.",
    "cg_intro_shorts_extend": "Avant d'ajouter +{mins} min aujourd'hui, prenez deux respirations lentes.",
    "cg_intro_preview": "Aperçu : découvrez la respiration et l'écho sans modifier la protection.",
    "cg_begin": "Commencer l'apaisement",
    "cg_breath_hint": "Suivez doucement le cercle lumineux",
    "cg_inhale": "Inspirer",
    "cg_hold": "Retenir",
    "cg_exhale": "Expirer",
    "cg_breath_meta": "{left}s • Respiration {idx} sur {total}",
    "cg_paused_tab": "En pause lorsque cet onglet est masqué — revenez pour continuer.",
    "cg_paused_short": "En pause (onglet masqué).",
    "cg_level": "Niveau {cur} sur {total}",
    "cg_watch": "Observez et écoutez attentivement...",
    "cg_your_turn": "À vous — répétez les {count} notes lentement.",
    "cg_try_again": "Respirez — réessayons ce niveau",
    "cg_pad_0": "Sarcelle océan",
    "cg_pad_1": "Vert sauge",
    "cg_pad_2": "Indigo crépuscule",
    "cg_pad_3": "Ambre doux",
    "cg_pad_4": "Prune poudrée",
    "cg_done_h1": "Votre esprit est clair. Vous gardez le contrôle.",
    "cg_done_sub": "Vous avez pris une pause consciente. Que souhaitez-vous faire maintenant ?",
    "cg_keep": "🛡️ Garder la protection — tout va bien",
    "cg_pause_15": "Mettre en pause 15 min",
    "cg_pause_15_wait": "Mettre en pause 15 min ({sec}s)",
    "cg_close_preview": "Fermer l'aperçu",
    "cg_close_preview_wait": "Fermer l'aperçu ({sec}s)",
    "cg_cancel": "Fermer l'onglet et garder la protection",
    "cg_apply_mode": "Appliquer le mode badge bouclier",
    "cg_apply_levels": "Régler le Portail sur {n} niveaux",
    "cg_apply_shorts_mode": "Régler {platform} sur {mode}",
    "cg_apply_shorts_budget": "Régler le budget sur {mins} min",
    "cg_apply_shorts_extend": "Ajouter +{mins} min",
    "cg_apply_default": "Appliquer le changement",
    "fb_page_title": "Retour au Focus — Miqat Guard",
    "fb_badge": "🎯 Verrou Focus Miqat actif",
    "fb_h1": "Retour au Focus",
    "fb_sub": "Cet onglet est en pause pendant votre session de focus. Vous y reviendrez automatiquement ensuite.",
    "fb_time_lbl": "Temps restant",
    "fb_allowed_lbl": "Espaces de travail autorisés",
    "fb_allowed_default": "Votre fenêtre de focus assignée",
    "fb_paused_page": "Page en pause :",
    "fb_ended_return": "Session terminée — retour à votre page...",
    "fb_ended_close": "Session terminée. Vous pouvez fermer cet onglet.",
    "fb_back": "Retour",
    "fb_return": "Revenir à la page",
    "cb_page_title": "Bloqué par la Garde de contenu — Miqat Guard",
    "cb_badge": "🛡️ Garde de contenu Miqat active",
    "cb_h1": "Contenu bloqué",
    "cb_sub": "Cette page ou recherche correspond aux règles de protection NSFW de Miqat.",
    "cb_reason_lbl": "Règle correspondante",
    "x_shield_search": "🛡️ Recherche explicite bloquée par Miqat Guard",
    "sb_page_title": "Vidéos courtes en pause — Miqat Guard",
    "sb_badge_default": "Garde formats courts",
    "sb_paused_heading": "{platform} en pause",
    "sb_used_lbl": "Utilisé aujourd'hui",
    "sb_rem_lbl": "Restant",
    "sb_extend_btn": "Extension +10 min",
    "sb_hard_badge": "Blocage strict",
    "sb_hard_desc": "Cette plateforme est en mode Masquer dans votre régulateur.",
    "sb_budget_badge": "Budget quotidien atteint",
    "sb_budget_desc": "Vous avez utilisé votre budget quotidien de vidéos courtes.",
    "sb_focus_badge": "Couvre-feu Focus",
    "sb_focus_desc": "Les vidéos courtes sont verrouillées pendant votre session Focus.",
    "sb_prayer_badge": "Couvre-feu prière",
    "sb_prayer_desc": "Les vidéos courtes sont en pause à l'approche de la prière.",
    "sb_msg_curfew": "Extensions désactivées pendant un couvre-feu Focus ou prière.",
    "sb_msg_strict": "Extensions verrouillées par le délai strict du bureau.",
    "sb_msg_tip": "Astuce : passez cette plateforme en mode Budget dans la popup pour prolonger.",
    "pill_left": "⏱ {time} restant",
    "x_shield_media": "🛡️ Média sensible bloqué par Miqat Guard",
    "x_shield_profile": "🛡️ Profil sensible bloqué par Miqat Guard",
    "x_setting_locked": "Verrouillé DÉSACTIVÉ par Miqat Guard",
    "min_unit": "{n} min",
    "prayer_Fajr": "Fajr",
    "prayer_Sunrise": "Lever du soleil",
    "prayer_Dhuhr": "Dhuhr",
    "prayer_Asr": "Asr",
    "prayer_Maghrib": "Maghrib",
    "prayer_Isha": "Isha",
    "theme_lbl": "Thème",
    "theme_nocturnal_emerald": "Émeraude nocturne",
    "theme_warm_daylight": "Lumière du jour",
    "theme_frosted_aurora": "Aurore givrée",
    "theme_desert_dusk": "Crépuscule du désert",
    "theme_andalusian_cobalt": "Cobalt andalou",
    "theme_oled_stealth": "OLED Stealth",
    "anchor_Sunrise": "Lever du soleil",
    "anchor_Solar Noon": "Midi solaire",
    "anchor_Afternoon Dip": "Creux d'après-midi",
    "anchor_Sunset": "Coucher du soleil",
    "anchor_Wind-Down": "Détente",
    "anchor_Morning": "Matin",
    "anchor_Midday": "Midi",
    "anchor_Afternoon": "Après-midi",
    "anchor_Evening": "Soir",
    "anchor_next": "Prochain repère : {name}{time}",
    "anchor_next_in": "Prochain repère : {name} dans {eta}{time}",
    "sb_anchor_badge": "Tampon pré-repère",
    "sb_anchor_desc": "Les vidéos courtes sont en pause à l'approche du prochain repère.",
    "strict_curfew_anchor_msg": "🔒 Extensions désactivées pendant le Focus ou le tampon pré-repère."
  },
  "id": {
    "brand": "Miqat Guard",
    "urges_badge": "🛡️ Dorongan: {count}",
    "update_ready": "Pembaruan siap",
    "update_apply": "↻ Terapkan v{ver}",
    "update_synced": "Sinkron desktop v{ver}",
    "update_reload": "↻ Muat ulang v{ver}",
    "status_active": "🛡️ Perlindungan Aktif",
    "status_sub_default": "Peringatan media sensitif dikunci",
    "status_sub_hide": "Postingan sensitif disembunyikan sepenuhnya",
    "status_sub_shield": "Media sensitif diganti lencana perisai",
    "status_paused": "⏳ Penjaga Dijeda",
    "status_paused_until": "⏳ Dijeda hingga {time}",
    "status_paused_sub": "Ketuk di bawah untuk melanjutkan perlindungan",
    "strict_locked_until": "🔒 Dikunci oleh Pendinginan Ketat hingga {time}",
    "strict_pause_locked": "🔒 Jeda Dikunci (Pendinginan)",
    "strict_locked_cooldown_btn": "🔒 Dikunci (Ketat)",
    "strict_locked_curfew_btn": "🔒 Dikunci (Jam Malam)",
    "strict_curfew_msg": "🔒 Perpanjangan dinonaktifkan selama Fokus atau menjelang salat.",
    "sync_title": "Sinkron Aplikasi Desktop",
    "sync_connected": "🟢 Terhubung",
    "sync_standalone": "⚪ Mandiri",
    "sync_pair": "Pasangkan Aplikasi Desktop",
    "sync_port_lbl": "Port Lokal",
    "sync_token_lbl": "Token Pasangan",
    "sync_token_ph": "Tempel token dari Aplikasi Desktop",
    "sync_connect": "Hubungkan",
    "sync_disconnect": "Putuskan",
    "sync_focus_active": "🎯 Kunci Fokus aktif • {dur}",
    "sync_verifying": "Memverifikasi jembatan desktop...",
    "sync_ok": "Terhubung ke Aplikasi Desktop.",
    "sync_disconnected": "Terputus — berjalan dalam mode Mandiri.",
    "sync_err_token": "Masukkan token dari tab Penjaga Konten.",
    "sync_err_port": "Port harus di antara 1024 dan 65535.",
    "sync_err_perm": "Izin peramban ditolak",
    "sync_err_401": "Token tidak valid (401)",
    "sync_err_403": "Diblokir oleh CORS/Host (403)",
    "sync_err_http": "Jembatan mengembalikan HTTP {status}",
    "sync_err_reach": "Tidak dapat menjangkau 127.0.0.1:{port} — apakah Miqat aktif?",
    "block_free": "Blok: Waktu luang",
    "block_now": "Sekarang: {title}",
    "block_now_left": "Sekarang: {title} ({left} tersisa)",
    "prayer_next": "Berikutnya: {name}{time}",
    "prayer_next_in": "Berikutnya: {name} dalam {eta}{time}",
    "mode_lbl": "Mode Blokir",
    "mode_hide_opt": "Sembunyikan Postingan (Ketat)",
    "mode_shield_opt": "Lencana Perisai (Ganti Media)",
    "levels_lbl": "Level Gerbang Tenang",
    "levels_3": "3 Level (Cepat)",
    "levels_4": "4 Level",
    "levels_5": "5 Level (Disarankan)",
    "levels_6": "6 Level",
    "levels_7": "7 Level (Tenang Dalam)",
    "shorts_title": "Pengatur Video Pendek",
    "shorts_hide_active": "Sembunyikan Aktif • {count} diblokir",
    "shorts_budget_pill": "{used} dipakai • {left} sisa",
    "shorts_off": "Pengatur Mati",
    "shorts_budget_lbl": "Kuota Harian",
    "shorts_opt_hide": "Sembunyikan",
    "shorts_opt_budget": "Kuota",
    "shorts_opt_off": "Mati",
    "btn_pause_guard": "Jeda / Nonaktifkan Penjaga",
    "btn_resume_guard": "🛡️ Lanjutkan Perlindungan",
    "btn_test_cg": "Uji Gerbang Tenang",
    "footer_app": "Miqat Desktop — Gratis & Sumber Terbuka",
    "notice_hide": "Beralih ke Sembunyikan Postingan.",
    "notice_levels": "Gerbang Tenang diatur ke {n} level.",
    "notice_budget": "Kuota harian video pendek diatur ke {n} mnt.",
    "notice_platform": "{platform} diatur ke {mode}.",
    "notice_resumed": "Perlindungan dilanjutkan.",
    "block_action_lbl": "Tindakan Blokir",
    "block_action_close": "Tutup Tab",
    "block_action_calm": "Tampilkan Halaman Gerbang Tenang",
    "notice_block_action_close": "Tab yang diblokir ditutup dengan aman (tab terakhir tetap terbuka).",
    "notice_block_action_calm": "Tab yang diblokir menampilkan halaman Gerbang Tenang.",
    "cg_page_title": "Gerbang Tenang Miqat — Ambil Jeda",
    "cg_topbar": "Gerbang Tenang Miqat — Pendinginan",
    "cg_sound_on": "Suara Aktif",
    "cg_muted": "Bisu",
    "cg_intro_h1": "Berhenti sejenak sebelum mengubah perlindungan",
    "cg_intro_default": "Tarik napas dua kali perlahan dan selesaikan gema warna-suara sebelum memutuskan.",
    "cg_intro_mode": "Sebelum beralih ke Lencana Perisai, tarik napas dua kali perlahan.",
    "cg_intro_levels": "Sebelum menurunkan level Gerbang Tenang, tarik napas dua kali perlahan.",
    "cg_intro_shorts_mode": "Sebelum mengubah {platform} ke {mode}, tarik napas dua kali perlahan.",
    "cg_intro_shorts_budget": "Sebelum menaikkan kuota harian ke {mins} mnt, tarik napas dua kali perlahan.",
    "cg_intro_shorts_extend": "Sebelum menambah +{mins} mnt hari ini, tarik napas dua kali perlahan.",
    "cg_intro_preview": "Mode pratinjau: rasakan napas dan gema tanpa mengubah perlindungan.",
    "cg_begin": "Mulai Pendinginan",
    "cg_breath_hint": "Ikuti lingkaran bercahaya dengan lembut",
    "cg_inhale": "Tarik Napas",
    "cg_hold": "Tahan",
    "cg_exhale": "Hembuskan",
    "cg_breath_meta": "{left}d • Napas {idx} dari {total}",
    "cg_paused_tab": "Dijeda saat tab ini tersembunyi — kembali untuk melanjutkan.",
    "cg_paused_short": "Dijeda saat tab tersembunyi.",
    "cg_level": "Level {cur} dari {total}",
    "cg_watch": "Lihat dan dengarkan baik-baik...",
    "cg_your_turn": "Giliranmu — ulangi {count} nada perlahan.",
    "cg_try_again": "Tarik napas — mari coba level ini lagi",
    "cg_pad_0": "Toska Laut",
    "cg_pad_1": "Hijau Sage",
    "cg_pad_2": "Nila Senja",
    "cg_pad_3": "Amber Hangat",
    "cg_pad_4": "Plum Lembut",
    "cg_done_h1": "Pikiranmu jernih. Kamu kembali memegang kendali.",
    "cg_done_sub": "Kamu sudah berhenti sejenak dan bernapas. Apa langkah berikutnya?",
    "cg_keep": "🛡️ Tetap Aktifkan Penjaga — Saya Baik",
    "cg_pause_15": "Jeda Penjaga 15 mnt",
    "cg_pause_15_wait": "Jeda Penjaga 15 mnt ({sec}d)",
    "cg_close_preview": "Tutup Pratinjau",
    "cg_close_preview_wait": "Tutup Pratinjau ({sec}d)",
    "cg_cancel": "Tutup tab & biarkan penjaga aktif",
    "cg_apply_mode": "Terapkan Mode Lencana Perisai",
    "cg_apply_levels": "Atur Gerbang Tenang ke {n} Level",
    "cg_apply_shorts_mode": "Atur {platform} ke {mode}",
    "cg_apply_shorts_budget": "Atur Kuota Harian ke {mins} mnt",
    "cg_apply_shorts_extend": "Tambah Perpanjangan +{mins} mnt",
    "cg_apply_default": "Terapkan Perubahan",
    "fb_page_title": "Kembali ke Fokus — Miqat Guard",
    "fb_badge": "🎯 Kunci Fokus Miqat Aktif",
    "fb_h1": "Kembali ke Fokus",
    "fb_sub": "Tab ini dijeda selama sesi fokus terjadwalmu. Kamu akan kembali otomatis setelah selesai.",
    "fb_time_lbl": "Sisa Waktu",
    "fb_allowed_lbl": "Ruang Kerja Diizinkan",
    "fb_allowed_default": "Jendela fokus yang ditetapkan",
    "fb_paused_page": "Halaman dijeda:",
    "fb_ended_return": "Kunci Fokus selesai — mengembalikan ke halamanmu...",
    "fb_ended_close": "Kunci Fokus selesai. Kamu boleh menutup tab ini.",
    "fb_back": "Kembali",
    "fb_return": "Kembali ke Halaman",
    "cb_page_title": "Diblokir oleh Penjaga Konten — Miqat Guard",
    "cb_badge": "🛡️ Penjaga Konten Miqat Aktif",
    "cb_h1": "Konten Diblokir",
    "cb_sub": "Halaman atau pencarian ini cocok dengan aturan perlindungan konten dewasa Miqat.",
    "cb_reason_lbl": "Aturan yang Cocok",
    "x_shield_search": "🛡️ Pencarian eksplisit diblokir oleh Miqat Guard",
    "sb_page_title": "Video Pendek Dijeda — Miqat Guard",
    "sb_badge_default": "Penjaga Video Pendek",
    "sb_paused_heading": "{platform} Dijeda",
    "sb_used_lbl": "Dipakai Hari Ini",
    "sb_rem_lbl": "Sisa",
    "sb_extend_btn": "Perpanjang +10 mnt",
    "sb_hard_badge": "Blokir Keras",
    "sb_hard_desc": "Platform ini disetel ke mode Sembunyikan di Pengatur Video Pendek.",
    "sb_budget_badge": "Kuota Harian Habis",
    "sb_budget_desc": "Kuota video pendekmu hari ini sudah habis. Ambil jeda istirahat.",
    "sb_focus_badge": "Jam Malam Fokus",
    "sb_focus_desc": "Video pendek dikunci selama sesi Fokus aktif.",
    "sb_prayer_badge": "Jam Malam Menjelang Salat",
    "sb_prayer_desc": "Video pendek dijeda saat waktu salat mendekat.",
    "sb_msg_curfew": "Perpanjangan dinonaktifkan selama jam malam Fokus atau Salat.",
    "sb_msg_strict": "Perpanjangan dikunci oleh Pendinginan Ketat desktop.",
    "sb_msg_tip": "Tips: ubah platform ini ke mode Kuota di popup untuk memperpanjang.",
    "pill_left": "⏱ {time} tersisa",
    "x_shield_media": "🛡️ Media Sensitif Diblokir oleh Miqat Guard",
    "x_shield_profile": "🛡️ Profil Sensitif Diblokir oleh Miqat Guard",
    "x_setting_locked": "Dikunci MATI oleh Miqat Guard",
    "min_unit": "{n} mnt",
    "prayer_Fajr": "Subuh",
    "prayer_Sunrise": "Syuruq",
    "prayer_Dhuhr": "Dzuhur",
    "prayer_Asr": "Ashar",
    "prayer_Maghrib": "Maghrib",
    "prayer_Isha": "Isya",
    "theme_lbl": "Tema",
    "theme_nocturnal_emerald": "Zamrud Malam",
    "theme_warm_daylight": "Siang Hangat",
    "theme_frosted_aurora": "Aurora Beku",
    "theme_desert_dusk": "Senja Gurun",
    "theme_andalusian_cobalt": "Kobalt Andalusia",
    "theme_oled_stealth": "OLED Stealth",
    "anchor_Sunrise": "Matahari Terbit",
    "anchor_Solar Noon": "Tengah Hari Matahari",
    "anchor_Afternoon Dip": "Penurunan Sore",
    "anchor_Sunset": "Matahari Terbenam",
    "anchor_Wind-Down": "Waktu Tenang",
    "anchor_Morning": "Pagi",
    "anchor_Midday": "Siang",
    "anchor_Afternoon": "Sore",
    "anchor_Evening": "Petang",
    "anchor_next": "Jangkar berikutnya: {name}{time}",
    "anchor_next_in": "Jangkar berikutnya: {name} dalam {eta}{time}",
    "sb_anchor_badge": "Jeda Pra-Jangkar",
    "sb_anchor_desc": "Video pendek dijeda saat jangkar harian berikutnya mendekat.",
    "strict_curfew_anchor_msg": "🔒 Perpanjangan dinonaktifkan selama Fokus atau jeda pra-jangkar."
  },
  "ur": {
    "brand": "میقات گارڈ",
    "urges_badge": "🛡️ قابو شدہ خواہشات: {count}",
    "update_ready": "اپڈیٹ تیار",
    "update_apply": "↻ v{ver} اپڈیٹ لگائیں",
    "update_synced": "ڈیسک ٹاپ ہم آہنگ v{ver}",
    "update_reload": "↻ v{ver} کے لیے ری لوڈ کریں",
    "status_active": "🛡️ تحفظ فعال ہے",
    "status_sub_default": "حساس میڈیا وارننگز مقفل ہیں",
    "status_sub_hide": "حساس پوسٹس مکمل طور پر چھپائی جاتی ہیں",
    "status_sub_shield": "حساس میڈیا شیلڈ بیج سے بدلا جاتا ہے",
    "status_paused": "⏳ گارڈ رکا ہوا ہے",
    "status_paused_until": "⏳ {time} تک رکا ہوا ہے",
    "status_paused_sub": "تحفظ فوراً بحال کرنے کے لیے نیچے دبائیں",
    "strict_locked_until": "🔒 ڈیسک ٹاپ سخت قفل {time} تک فعال",
    "strict_pause_locked": "🔒 توقف مقفل ہے (انتظار)",
    "strict_locked_cooldown_btn": "🔒 مقفل (سخت انتظار)",
    "strict_locked_curfew_btn": "🔒 مقفل (پابندی فعال)",
    "strict_curfew_msg": "🔒 توجہ یا نماز سے پہلے کی پابندی میں توسیع بند ہے۔",
    "sync_title": "ڈیسک ٹاپ ایپ ہم آہنگی",
    "sync_connected": "🟢 منسلک",
    "sync_standalone": "⚪ آزاد",
    "sync_pair": "ڈیسک ٹاپ ایپ جوڑیں",
    "sync_port_lbl": "مقامی پورٹ",
    "sync_token_lbl": "پیئرنگ ٹوکن",
    "sync_token_ph": "ڈیسک ٹاپ ایپ سے ٹوکن چسپاں کریں",
    "sync_connect": "منسلک کریں",
    "sync_disconnect": "منقطع کریں",
    "sync_focus_active": "🎯 فوکس لاک فعال • {dur}",
    "sync_verifying": "ڈیسک ٹاپ برج کی تصدیق جاری...",
    "sync_ok": "ڈیسک ٹاپ ایپ سے منسلک ہو گیا۔",
    "sync_disconnected": "منقطع — آزاد موڈ میں چل رہا ہے۔",
    "sync_err_token": "مواد گارڈ ٹیب سے پیئرنگ ٹوکن درج کریں۔",
    "sync_err_port": "پورٹ 1024 اور 65535 کے درمیان ہونا چاہیے۔",
    "sync_err_perm": "براؤزر کی اجازت مسترد کر دی گئی",
    "sync_err_401": "غلط ٹوکن (401)",
    "sync_err_403": "CORS/Host کی وجہ سے بلاک (403)",
    "sync_err_http": "ڈیسک ٹاپ برج نے HTTP {status} لوٹایا",
    "sync_err_reach": "127.0.0.1:{port} تک رسائی نہیں — کیا میقات چل رہا ہے؟",
    "block_free": "وقفہ: فارغ وقت",
    "block_now": "ابھی: {title}",
    "block_now_left": "ابھی: {title} ({left} باقی)",
    "prayer_next": "اگلی نماز: {name}{time}",
    "prayer_next_in": "اگلی نماز: {name}، {eta} بعد{time}",
    "mode_lbl": "بلاکنگ موڈ",
    "mode_hide_opt": "پوری پوسٹ چھپائیں (سخت)",
    "mode_shield_opt": "شیلڈ بیج (میڈیا بدلیں)",
    "levels_lbl": "پُرسکون دروازہ درجے",
    "levels_3": "3 درجے (تیز)",
    "levels_4": "4 درجے",
    "levels_5": "5 درجے (تجویز کردہ)",
    "levels_6": "6 درجے",
    "levels_7": "7 درجے (گہرا سکون)",
    "shorts_title": "مختصر ویڈیو منظم کار",
    "shorts_hide_active": "چھپانا فعال • {count} بلاک",
    "shorts_budget_pill": "{used} استعمال • {left} باقی",
    "shorts_off": "منظم کار بند",
    "shorts_budget_lbl": "روزانہ بجٹ",
    "shorts_opt_hide": "چھپائیں",
    "shorts_opt_budget": "بجٹ",
    "shorts_opt_off": "بند",
    "btn_pause_guard": "گارڈ روکیں / بند کریں",
    "btn_resume_guard": "🛡️ تحفظ فوراً بحال کریں",
    "btn_test_cg": "پُرسکون دروازہ آزمائیں",
    "footer_app": "میقات ڈیسک ٹاپ — مفت اور اوپن سورس",
    "notice_hide": "پوری پوسٹ چھپانے کے موڈ پر منتقل۔",
    "notice_levels": "پُرسکون دروازہ {n} درجوں پر سیٹ کیا گیا۔",
    "notice_budget": "روزانہ مختصر ویڈیو بجٹ {n} منٹ مقرر ہوا۔",
    "notice_platform": "{platform} کو {mode} پر سیٹ کیا گیا۔",
    "notice_resumed": "تحفظ بحال کر دیا گیا۔",
    "block_action_lbl": "بلاک کرنے کا عمل",
    "block_action_close": "ٹیب بند کریں",
    "block_action_calm": "پرسکون گیٹ صفحہ دکھائیں",
    "notice_block_action_close": "بلاک شدہ ٹیب محفوظ طریقے سے بند ہو گا (آخری ٹیب کھلا رہے گا)۔",
    "notice_block_action_calm": "بلاک شدہ ٹیب پر پرسکون گیٹ صفحہ کھلے گا۔",
    "cg_page_title": "میقات پُرسکون دروازہ — ایک لمحہ ٹھہریں",
    "cg_topbar": "میقات پُرسکون دروازہ — سکون",
    "cg_sound_on": "آواز آن",
    "cg_muted": "خاموش",
    "cg_intro_h1": "تحفظ بدلنے سے پہلے ٹھہریں",
    "cg_intro_default": "فیصلے سے پہلے دو آہستہ سانس لیں اور رنگ و آواز کی مشق مکمل کریں۔",
    "cg_intro_mode": "شیلڈ بیج موڈ پر جانے سے پہلے دو آہستہ سانس لیں۔",
    "cg_intro_levels": "درجے کم کرنے سے پہلے دو آہستہ سانس لیں۔",
    "cg_intro_shorts_mode": "{platform} کو {mode} کرنے سے پہلے دو آہستہ سانس لیں۔",
    "cg_intro_shorts_budget": "روزانہ بجٹ {mins} منٹ کرنے سے پہلے دو آہستہ سانس لیں۔",
    "cg_intro_shorts_extend": "آج +{mins} منٹ توسیع سے پہلے دو آہستہ سانس لیں۔",
    "cg_intro_preview": "پیش نظارہ: تحفظ بدلے بغیر سانس اور رنگ کی مشق دیکھیں۔",
    "cg_begin": "سکون شروع کریں",
    "cg_breath_hint": "چمکتے دائرے کو نرمی سے فالو کریں",
    "cg_inhale": "سانس اندر",
    "cg_hold": "روکیں",
    "cg_exhale": "سانس باہر",
    "cg_breath_meta": "{left}س • سانس {idx} از {total}",
    "cg_paused_tab": "اس ٹیب کے چھپنے پر رکا ہوا ہے — جاری رکھنے کے لیے واپس آئیں۔",
    "cg_paused_short": "ٹیب چھپنے پر رکا ہوا ہے۔",
    "cg_level": "درجہ {cur} از {total}",
    "cg_watch": "غور سے دیکھیں اور سنیں...",
    "cg_your_turn": "آپ کی باری — تمام {count} سُر آہستہ دہرائیں۔",
    "cg_try_again": "ایک سانس لیں — یہ درجہ دوبارہ آزمائیں",
    "cg_pad_0": "سمندری فیروزی",
    "cg_pad_1": "سیج سبز",
    "cg_pad_2": "شامی نیلا",
    "cg_pad_3": "گرم عنبر",
    "cg_pad_4": "ہلکا آلوچہ",
    "cg_done_h1": "آپ کا ذہن صاف ہے۔ اب اختیار آپ کے پاس ہے۔",
    "cg_done_sub": "آپ ٹھہرے، سانس لی اور شعوری رہے۔ اب آپ کیا کرنا چاہتے ہیں؟",
    "cg_keep": "🛡️ گارڈ آن رکھیں — میں ٹھیک ہوں",
    "cg_pause_15": "گارڈ 15 منٹ روکیں",
    "cg_pause_15_wait": "گارڈ 15 منٹ روکیں ({sec}س)",
    "cg_close_preview": "پیش نظارہ بند کریں",
    "cg_close_preview_wait": "پیش نظارہ بند کریں ({sec}س)",
    "cg_cancel": "ٹیب بند کریں اور گارڈ فعال رکھیں",
    "cg_apply_mode": "شیلڈ بیج موڈ لگائیں",
    "cg_apply_levels": "درجے {n} مقرر کریں",
    "cg_apply_shorts_mode": "{platform}: {mode}",
    "cg_apply_shorts_budget": "روزانہ بجٹ {mins} منٹ کریں",
    "cg_apply_shorts_extend": "+{mins} منٹ توسیع شامل کریں",
    "cg_apply_default": "درخواست کردہ تبدیلی لگائیں",
    "fb_page_title": "توجہ پر واپس — میقات گارڈ",
    "fb_badge": "🎯 میقات فوکس لاک فعال",
    "fb_h1": "توجہ پر واپس آئیں",
    "fb_sub": "آپ کے طے شدہ فوکس سیشن کے دوران یہ ٹیب رکا ہوا ہے۔ ختم ہونے پر آپ خودبخود واپس آ جائیں گے۔",
    "fb_time_lbl": "باقی وقت",
    "fb_allowed_lbl": "اجازت شدہ کام کی جگہیں",
    "fb_allowed_default": "آپ کا مقرر کردہ فوکس وقفہ",
    "fb_paused_page": "رکا ہوا صفحہ:",
    "fb_ended_return": "فوکس لاک ختم — آپ کے صفحے پر واپس جا رہے ہیں...",
    "fb_ended_close": "فوکس لاک ختم۔ آپ یہ ٹیب بند کر سکتے ہیں۔",
    "fb_back": "واپس",
    "fb_return": "صفحے پر واپس جائیں",
    "cb_page_title": "کانٹینٹ گارڈ نے بلاک کر دیا — میقات گارڈ",
    "cb_badge": "🛡️ میقات کانٹینٹ گارڈ فعال ہے",
    "cb_h1": "مواد بلاک کر دیا گیا",
    "cb_sub": "یہ صفحہ یا تلاش کی اصطلاح میقات کے حفاظتی اصولوں سے مماثل تھی۔",
    "cb_reason_lbl": "مماثل اصول",
    "x_shield_search": "🛡️ غیر مناسب تلاش میقات گارڈ نے بلاک کر دی",
    "sb_page_title": "مختصر ویڈیو رکی ہوئی — میقات گارڈ",
    "sb_badge_default": "مختصر ویڈیو گارڈ",
    "sb_paused_heading": "{platform} روک دیا گیا",
    "sb_used_lbl": "آج استعمال",
    "sb_rem_lbl": "باقی",
    "sb_extend_btn": "+10 منٹ توسیع",
    "sb_hard_badge": "سخت بلاک",
    "sb_hard_desc": "یہ پلیٹ فارم مختصر ویڈیو منظم کار میں چھپانے کے موڈ پر ہے۔",
    "sb_budget_badge": "روزانہ بجٹ ختم",
    "sb_budget_desc": "آج کا مختصر ویڈیو بجٹ پورا ہو گیا۔ آرام سے وقفہ لیں۔",
    "sb_focus_badge": "فوکس لاک پابندی",
    "sb_focus_desc": "فعال فوکس سیشن کے دوران مختصر ویڈیو مقفل ہے۔",
    "sb_prayer_badge": "نماز سے پہلے پابندی",
    "sb_prayer_desc": "اگلی نماز قریب آنے پر مختصر ویڈیو روک دی گئی ہے۔",
    "sb_msg_curfew": "فوکس یا نماز سے پہلے کی پابندی میں توسیع بند ہے۔",
    "sb_msg_strict": "ڈیسک ٹاپ سخت انتظار کی وجہ سے توسیع مقفل ہے۔",
    "sb_msg_tip": "مشورہ: توسیع کے لیے پاپ اپ میں اس پلیٹ فارم کو بجٹ موڈ میں رکھیں۔",
    "pill_left": "⏱ {time} باقی",
    "x_shield_media": "🛡️ حساس میڈیا میقات گارڈ نے بلاک کر دیا",
    "x_shield_profile": "🛡️ حساس پروفائل میقات گارڈ نے بلاک کر دیا",
    "x_setting_locked": "میقات گارڈ نے بند کر کے مقفل کر دیا",
    "min_unit": "{n} منٹ",
    "prayer_Fajr": "فجر",
    "prayer_Sunrise": "طلوع آفتاب",
    "prayer_Dhuhr": "ظہر",
    "prayer_Asr": "عصر",
    "prayer_Maghrib": "مغرب",
    "prayer_Isha": "عشاء",
    "theme_lbl": "تھیم",
    "theme_nocturnal_emerald": "رات کا زمرد",
    "theme_warm_daylight": "گرم دن کی روشنی",
    "theme_frosted_aurora": "یخ بستہ شفق",
    "theme_desert_dusk": "صحرائی شام",
    "theme_andalusian_cobalt": "اندلسی کوبالٹ",
    "theme_oled_stealth": "OLED اسٹیلتھ",
    "anchor_Sunrise": "طلوع آفتاب",
    "anchor_Solar Noon": "شمسی دوپہر",
    "anchor_Afternoon Dip": "سہ پہر کی سستی",
    "anchor_Sunset": "غروب آفتاب",
    "anchor_Wind-Down": "آرام کا وقت",
    "anchor_Morning": "صبح",
    "anchor_Midday": "دوپہر",
    "anchor_Afternoon": "سہ پہر",
    "anchor_Evening": "شام",
    "anchor_next": "اگلا اینکر: {name}{time}",
    "anchor_next_in": "اگلا اینکر: {name}، {eta} بعد{time}",
    "sb_anchor_badge": "قبل از اینکر وقفہ",
    "sb_anchor_desc": "اگلا روزانہ اینکر قریب آنے پر مختصر ویڈیو روک دی گئی ہے۔",
    "strict_curfew_anchor_msg": "🔒 توجہ یا قبل از اینکر وقفے میں توسیع بند ہے۔"
  }
};

  let currentLang = "en";

  function normalize(code) {
    if (!code || typeof code !== "string") return "";
    const base = code.trim().toLowerCase().split(/[-_]/)[0];
    return SUPPORTED.indexOf(base) !== -1 ? base : "";
  }

  function resolveLang(desktopStatus) {
    if (desktopStatus && typeof desktopStatus === "object" && desktopStatus.lang) {
      const d = normalize(String(desktopStatus.lang));
      if (d) return d;
    }
    if (typeof navigator !== "undefined" && navigator.language) {
      const n = normalize(navigator.language);
      if (n) return n;
    }
    return "en";
  }

  function isRtl(lang) {
    const l = normalize(lang) || currentLang;
    return Boolean(RTL[l]);
  }

  function setLang(lang, applyDir) {
    const next = normalize(lang) || "en";
    currentLang = next;
    if (applyDir && typeof document !== "undefined" && document.documentElement) {
      document.documentElement.lang = next;
      document.documentElement.dir = RTL[next] ? "rtl" : "ltr";
    }
    return currentLang;
  }

  function t(key, vars) {
    const dict = DICTS[currentLang] || DICTS.en;
    let out = Object.prototype.hasOwnProperty.call(dict, key)
      ? dict[key]
      : (DICTS.en[key] !== undefined ? DICTS.en[key] : key);
    if (vars && typeof vars === "object") {
      Object.keys(vars).forEach((k) => {
        out = out.split("{" + k + "}").join(String(vars[k]));
      });
    }
    return out;
  }

  function prayerName(raw) {
    if (!raw) return "";
    const pKey = "prayer_" + String(raw);
    if (Object.prototype.hasOwnProperty.call(DICTS.en, pKey)) return t(pKey);
    const aKey = "anchor_" + String(raw);
    if (Object.prototype.hasOwnProperty.call(DICTS.en, aKey)) return t(aKey);
    return String(raw);
  }

  function applyDom(root) {
    const scope = root || (typeof document !== "undefined" ? document : null);
    if (!scope || !scope.querySelectorAll) return;
    scope.querySelectorAll("[data-i18n]").forEach((el) => {
      const key = el.getAttribute("data-i18n");
      if (key) el.textContent = t(key);
    });
    scope.querySelectorAll("[data-i18n-placeholder]").forEach((el) => {
      const key = el.getAttribute("data-i18n-placeholder");
      if (key) el.setAttribute("placeholder", t(key));
    });
    scope.querySelectorAll("[data-i18n-title]").forEach((el) => {
      const key = el.getAttribute("data-i18n-title");
      if (key) el.setAttribute("title", t(key));
    });
  }

  global.MiqatI18n = {
    SUPPORTED,
    DICTS,
    resolveLang,
    setLang,
    getLang: () => currentLang,
    isRtl,
    t,
    prayerName,
    applyDom,
  };

  const VALID_THEMES = [
    "nocturnal_emerald",
    "warm_daylight",
    "frosted_aurora",
    "desert_dusk",
    "andalusian_cobalt",
    "oled_stealth",
  ];

  const PILL_THEMES = {
    nocturnal_emerald: { bg: "rgba(9, 54, 36, 0.94)", border: "#00E599", color: "#E6C252" },
    warm_daylight: { bg: "rgba(255, 253, 249, 0.96)", border: "#4F7D63", color: "#20231E" },
    frosted_aurora: { bg: "rgba(22, 27, 54, 0.94)", border: "#00E5FF", color: "#F1F5FF" },
    desert_dusk: { bg: "rgba(34, 23, 18, 0.94)", border: "#D97724", color: "#F5E9DC" },
    andalusian_cobalt: { bg: "rgba(16, 43, 107, 0.94)", border: "#0D9488", color: "#F8FAFC" },
    oled_stealth: { bg: "rgba(12, 13, 16, 0.95)", border: "#38BDF8", color: "#F4F4F5" },
  };

  function resolveTheme(desktopStatus, savedTheme) {
    if (desktopStatus && typeof desktopStatus === "object" && typeof desktopStatus.theme === "string") {
      if (VALID_THEMES.indexOf(desktopStatus.theme) !== -1) return desktopStatus.theme;
    }
    if (typeof savedTheme === "string" && VALID_THEMES.indexOf(savedTheme) !== -1) {
      return savedTheme;
    }
    return "nocturnal_emerald";
  }

  function applyTheme(themeId) {
    const tid = VALID_THEMES.indexOf(themeId) !== -1 ? themeId : "nocturnal_emerald";
    if (typeof document !== "undefined" && document.documentElement) {
      document.documentElement.setAttribute("data-theme", tid);
    }
    return tid;
  }

  function getPillStyle(themeId, isWarn) {
    const tid = VALID_THEMES.indexOf(themeId) !== -1 ? themeId : "nocturnal_emerald";
    if (isWarn) {
      const light = tid === "warm_daylight";
      return light
        ? { bg: "rgba(255, 247, 237, 0.96)", border: "#D97706", color: "#92400E" }
        : { bg: "rgba(51, 33, 9, 0.94)", border: "#F59E0B", color: "#FDE68A" };
    }
    return PILL_THEMES[tid] || PILL_THEMES.nocturnal_emerald;
  }

  global.MiqatTheme = {
    VALID_THEMES,
    PILL_THEMES,
    resolveTheme,
    applyTheme,
    getPillStyle,
  };
})(typeof globalThis !== "undefined" ? globalThis : window);
"""


def build_x_guard_theme_vars_css() -> str:
    """Return CSS custom properties for all 6 Miqat themes."""
    return """/* Miqat 6-Theme Design Tokens */
:root,
[data-theme="nocturnal_emerald"] {
  --mq-sidebar: #093624;
  --mq-sidebar-active: #124E35;
  --mq-sidebar-text: #F8FAFC;
  --mq-bg: #111622;
  --mq-card: #1A2130;
  --mq-surface: #212A3C;
  --mq-input: #141A27;
  --mq-border: rgba(255, 255, 255, 0.08);
  --mq-border-strong: rgba(255, 255, 255, 0.16);
  --mq-primary: #E6C252;
  --mq-on-primary: #0B1018;
  --mq-primary-soft: rgba(230, 194, 82, 0.16);
  --mq-primary-border: rgba(230, 194, 82, 0.45);
  --mq-accent: #00E599;
  --mq-accent-soft: rgba(0, 229, 153, 0.14);
  --mq-accent-border: rgba(0, 229, 153, 0.45);
  --mq-info-text: #00E599;
  --mq-float-bg: #124E35;
  --mq-warn: #F59E0B;
  --mq-warn-soft: rgba(245, 158, 11, 0.12);
  --mq-warn-text: #FCD34D;
  --mq-danger: #EF4444;
  --mq-danger-soft: rgba(239, 68, 68, 0.14);
  --mq-danger-text: #FCA5A5;
  --mq-text: #F8FAFC;
  --mq-text-sec: #94A3B8;
  --mq-text-muted: #64748B;
  --mq-shadow: rgba(0, 0, 0, 0.38);
}

[data-theme="warm_daylight"] {
  --mq-sidebar: #EAE0CE;
  --mq-sidebar-active: #DFD1B8;
  --mq-sidebar-text: #23201C;
  --mq-bg: #F7F2E8;
  --mq-card: #FFFDF9;
  --mq-surface: #F2EADF;
  --mq-input: #FFFDF9;
  --mq-border: rgba(35, 32, 28, 0.12);
  --mq-border-strong: rgba(35, 32, 28, 0.22);
  --mq-primary: #C85A32;
  --mq-on-primary: #FFFFFF;
  --mq-primary-soft: rgba(200, 90, 50, 0.14);
  --mq-primary-border: rgba(200, 90, 50, 0.45);
  --mq-accent: #4F7D63;
  --mq-accent-soft: rgba(79, 125, 99, 0.14);
  --mq-accent-border: rgba(79, 125, 99, 0.45);
  --mq-info-text: #355844;
  --mq-float-bg: #E4EFE7;
  --mq-warn: #D97706;
  --mq-warn-soft: rgba(217, 119, 6, 0.12);
  --mq-warn-text: #B45309;
  --mq-danger: #DC2626;
  --mq-danger-soft: rgba(220, 38, 38, 0.10);
  --mq-danger-text: #B91C1C;
  --mq-text: #20231E;
  --mq-text-sec: #57534E;
  --mq-text-muted: #78716C;
  --mq-shadow: rgba(35, 32, 28, 0.12);
}

[data-theme="frosted_aurora"] {
  --mq-sidebar: #10132A;
  --mq-sidebar-active: #1E244D;
  --mq-sidebar-text: #F1F5FF;
  --mq-bg: #0C0F22;
  --mq-card: #161B36;
  --mq-surface: #20274A;
  --mq-input: #11152D;
  --mq-border: rgba(148, 163, 255, 0.16);
  --mq-border-strong: rgba(148, 163, 255, 0.28);
  --mq-primary: #00E5FF;
  --mq-on-primary: #0B1018;
  --mq-primary-soft: rgba(0, 229, 255, 0.14);
  --mq-primary-border: rgba(0, 229, 255, 0.45);
  --mq-accent: #00FF94;
  --mq-accent-soft: rgba(0, 255, 148, 0.14);
  --mq-accent-border: rgba(0, 255, 148, 0.45);
  --mq-info-text: #00FF94;
  --mq-float-bg: #142F3B;
  --mq-warn: #FBBF24;
  --mq-warn-soft: rgba(251, 191, 36, 0.12);
  --mq-warn-text: #FDE68A;
  --mq-danger: #F43F5E;
  --mq-danger-soft: rgba(244, 63, 94, 0.14);
  --mq-danger-text: #FDA4AF;
  --mq-text: #F1F5FF;
  --mq-text-sec: #A5B4FC;
  --mq-text-muted: #6D78A8;
  --mq-shadow: rgba(0, 0, 0, 0.48);
}

[data-theme="desert_dusk"] {
  --mq-sidebar: #221712;
  --mq-sidebar-active: #332219;
  --mq-sidebar-text: #F7EDE2;
  --mq-bg: #16110E;
  --mq-card: #201814;
  --mq-surface: #2B201A;
  --mq-input: #1A1410;
  --mq-border: rgba(245, 211, 162, 0.10);
  --mq-border-strong: rgba(245, 211, 162, 0.20);
  --mq-primary: #D97724;
  --mq-on-primary: #0B1018;
  --mq-primary-soft: rgba(217, 119, 36, 0.16);
  --mq-primary-border: rgba(217, 119, 36, 0.48);
  --mq-accent: #688E6B;
  --mq-accent-soft: rgba(104, 142, 107, 0.16);
  --mq-accent-border: rgba(104, 142, 107, 0.48);
  --mq-info-text: #86B389;
  --mq-float-bg: #212E22;
  --mq-warn: #E59F3C;
  --mq-warn-soft: rgba(229, 159, 60, 0.13);
  --mq-warn-text: #F5D3A2;
  --mq-danger: #E05252;
  --mq-danger-soft: rgba(224, 82, 82, 0.14);
  --mq-danger-text: #FCA5A5;
  --mq-text: #F5E9DC;
  --mq-text-sec: #C4AC96;
  --mq-text-muted: #8C7664;
  --mq-shadow: rgba(0, 0, 0, 0.42);
}

[data-theme="andalusian_cobalt"] {
  --mq-sidebar: #102B6B;
  --mq-sidebar-active: #1C3F8F;
  --mq-sidebar-text: #F8FAFC;
  --mq-bg: #F4F7FA;
  --mq-card: #FFFFFF;
  --mq-surface: #EDF2F7;
  --mq-input: #FFFFFF;
  --mq-border: rgba(16, 43, 107, 0.12);
  --mq-border-strong: rgba(16, 43, 107, 0.22);
  --mq-primary: #0D9488;
  --mq-on-primary: #FFFFFF;
  --mq-primary-soft: rgba(13, 148, 136, 0.14);
  --mq-primary-border: rgba(13, 148, 136, 0.45);
  --mq-accent: #C89A2E;
  --mq-accent-soft: rgba(200, 154, 46, 0.14);
  --mq-accent-border: rgba(200, 154, 46, 0.48);
  --mq-info-text: #0F766E;
  --mq-float-bg: #E6F6F4;
  --mq-warn: #D97706;
  --mq-warn-soft: rgba(217, 119, 6, 0.12);
  --mq-warn-text: #B45309;
  --mq-danger: #DC2626;
  --mq-danger-soft: rgba(220, 38, 38, 0.10);
  --mq-danger-text: #B91C1C;
  --mq-text: #0F172A;
  --mq-text-sec: #475569;
  --mq-text-muted: #64748B;
  --mq-shadow: rgba(16, 43, 107, 0.10);
}

[data-theme="oled_stealth"] {
  --mq-sidebar: #000000;
  --mq-sidebar-active: #14161B;
  --mq-sidebar-text: #F4F4F5;
  --mq-bg: #000000;
  --mq-card: #0C0D10;
  --mq-surface: #14161B;
  --mq-input: #08090C;
  --mq-border: #22252A;
  --mq-border-strong: #32363E;
  --mq-primary: #E4E4E7;
  --mq-on-primary: #09090B;
  --mq-primary-soft: rgba(228, 228, 231, 0.14);
  --mq-primary-border: rgba(228, 228, 231, 0.42);
  --mq-accent: #38BDF8;
  --mq-accent-soft: rgba(56, 189, 248, 0.14);
  --mq-accent-border: rgba(56, 189, 248, 0.45);
  --mq-info-text: #38BDF8;
  --mq-float-bg: #0A1A24;
  --mq-warn: #F59E0B;
  --mq-warn-soft: rgba(245, 158, 11, 0.12);
  --mq-warn-text: #FCD34D;
  --mq-danger: #EF4444;
  --mq-danger-soft: rgba(239, 68, 68, 0.14);
  --mq-danger-text: #FCA5A5;
  --mq-text: #F4F4F5;
  --mq-text-sec: #A1A1AA;
  --mq-text-muted: #71717A;
  --mq-shadow: rgba(0, 0, 0, 0.65);
}
"""


X_GUARD_REQUIRED_FILES: tuple[str, ...] = (
    "manifest.json",
    "ext_i18n.js",
    "background.js",
    "content.js",
    "shorts_regulator.js",
    "popup.html",
    "popup.css",
    "popup.js",
    "calm_gate.html",
    "calm_gate.css",
    "calm_gate.js",
    "focus_blocked.html",
    "focus_blocked.css",
    "focus_blocked.js",
    "shorts_blocked.html",
    "shorts_blocked.css",
    "shorts_blocked.js",
    "icons/icon16.png",
    "icons/icon48.png",
    "icons/icon128.png",
)


def build_x_guard_manifest() -> dict:
    """Return a Manifest V3 dict compatible with Chromium-family browsers and Firefox."""
    icons = {
        "16": "icons/icon16.png",
        "48": "icons/icon48.png",
        "128": "icons/icon128.png",
    }
    return {
        "manifest_version": 3,
        "name": "Miqat Guard — X Sensitive Media Blocker & Calm Gate",
        "version": X_GUARD_EXT_VERSION,
        "description": (
            "Blocks sensitive/adult media warnings and 'Show' buttons on X (Twitter), "
            "adds a toolbar popup and Web Audio Calm Gate cool-down challenge before "
            "pausing or weakening protection, and optionally syncs Focus Lock and "
            "Strict Cooldown with the Miqat desktop app."
        ),
        "icons": dict(icons),
        "permissions": ["storage", "alarms"],
        "optional_permissions": ["tabs"],
        "optional_host_permissions": ["http://127.0.0.1/*"],
        "action": {
            "default_popup": "popup.html",
            "default_title": "Miqat Guard",
            "default_icon": dict(icons),
        },
        "background": {
            "service_worker": "background.js",
            "scripts": ["background.js"],
        },
        "content_scripts": [
            {
                "matches": ["https://x.com/*", "https://twitter.com/*"],
                "js": ["ext_i18n.js", "content.js"],
                "run_at": "document_start",
                "all_frames": False,
            },
            {
                "matches": [
                    "https://*.youtube.com/*",
                    "https://*.instagram.com/*",
                    "https://*.tiktok.com/*",
                    "https://*.facebook.com/*",
                ],
                "js": ["ext_i18n.js", "shorts_regulator.js"],
                "run_at": "document_start",
                "all_frames": False,
            },
        ],
        "web_accessible_resources": [
            {
                "resources": [
                    "ext_i18n.js",
                    "shorts_blocked.html",
                    "shorts_blocked.css",
                    "shorts_blocked.js",
                ],
                "matches": [
                    "https://*.youtube.com/*",
                    "https://*.instagram.com/*",
                    "https://*.tiktok.com/*",
                    "https://*.facebook.com/*",
                ],
            }
        ],
        "browser_specific_settings": {
            "gecko": {
                "id": "miqat-guard@033a.github.io",
                "strict_min_version": "121.0",
                "data_collection_permissions": {"required": ["none"]},
            }
        },
    }


def build_x_guard_background_js(default_mode: str = "hide_post", calm_levels: int = 5) -> str:
    """Generate MV3 background service worker / script with desktop sync & Focus Lock tab guard."""
    mode = default_mode if default_mode in X_GUARD_MODES else "hide_post"
    levels = max(3, min(7, int(calm_levels)))
    return f"""// Generated by Miqat Guard (Miqat Layer 3)
"use strict";

const DEFAULT_STATE = {{
  enabled: true,
  mode: {json.dumps(mode)},
  blockAction: "close_tab",
  calmLevels: {levels},
  urgesOvercome: 0,
  pausedUntil: 0,
  bridgeConnected: false,
  bridgeToken: "",
  bridgePort: 48731,
  desktopStatus: null,
  desktopConnected: false,
  uiTheme: "nocturnal_emerald",
  pendingUpdateVersion: "",
  shortsConfig: {{
    youtube_shorts: "hide",
    instagram_reels: "hide",
    tiktok: "hide",
    facebook_reels: "hide",
    dailyBudgetMin: 15,
  }},
  shortsUsage: {{
    date: "",
    youtube_shorts: 0,
    instagram_reels: 0,
    tiktok: 0,
    facebook_reels: 0,
    bonusMin: 0,
    blockedToday: 0,
  }},
}};

const RESUME_ALARM = "resume_x_guard";
const BRIDGE_ALARM = "bridge_poll_x_guard";
const ROLLOVER_ALARM = "shorts_daily_rollover";
const DEFAULT_ADULT_DOMAINS = {json.dumps(DEFAULT_ADULT_DOMAINS)};
const DEFAULT_NSFW_KEYWORDS = {json.dumps(DEFAULT_NSFW_KEYWORDS)};
const SEARCH_QUERY_PARAMS = {json.dumps(list(SEARCH_QUERY_PARAMS))};
let pollTimer = null;
let tabListenersAttached = false;
let currentDesktopStatus = null;
let currentBlockAction = "close_tab";
let lastShortsSyncTs = 0;
let shortsSyncInFlight = false;
const lastBlockedTabTs = {{}};

function getLocalDateKey() {{
  const d = new Date();
  return `${{d.getFullYear()}}-${{String(d.getMonth() + 1).padStart(2, "0")}}-${{String(d.getDate()).padStart(2, "0")}}`;
}}

function normalizeShortsConfig(raw) {{
  const src = raw && typeof raw === "object" ? raw : {{}};
  const out = Object.assign({{}}, DEFAULT_STATE.shortsConfig);
  ["youtube_shorts", "instagram_reels", "tiktok", "facebook_reels"].forEach((k) => {{
    if (src[k] === "hide" || src[k] === "budget" || src[k] === "off") out[k] = src[k];
  }});
  const b = Number(src.dailyBudgetMin);
  out.dailyBudgetMin = Number.isFinite(b) && b >= 5 && b <= 60 ? Math.round(b) : 15;
  return out;
}}

function normalizeUsageForToday(usage) {{
  const today = getLocalDateKey();
  if (!usage || typeof usage !== "object" || usage.date !== today) {{
    return {{
      date: today,
      youtube_shorts: 0,
      instagram_reels: 0,
      tiktok: 0,
      facebook_reels: 0,
      bonusMin: 0,
      blockedToday: 0,
    }};
  }}
  return {{
    date: today,
    youtube_shorts: Math.max(0, Math.floor(Number(usage.youtube_shorts || 0) || 0)),
    instagram_reels: Math.max(0, Math.floor(Number(usage.instagram_reels || 0) || 0)),
    tiktok: Math.max(0, Math.floor(Number(usage.tiktok || 0) || 0)),
    facebook_reels: Math.max(0, Math.floor(Number(usage.facebook_reels || 0) || 0)),
    bonusMin: Math.max(0, Math.floor(Number(usage.bonusMin || 0) || 0)),
    blockedToday: Math.max(0, Math.floor(Number(usage.blockedToday || 0) || 0)),
  }};
}}

function normalizeShortsUsage(raw) {{
  return normalizeUsageForToday(raw);
}}

function ensureRolloverAlarm() {{
  try {{
    chrome.alarms.create(ROLLOVER_ALARM, {{ periodInMinutes: 15 }});
  }} catch (_err) {{
    // Ignore alarm errors in restricted environments
  }}
}}

function resetStaleShortsUsageIfNeeded(callback) {{
  const today = getLocalDateKey();
  chrome.storage.local.get(["shortsUsage"], (items) => {{
    const raw = items && items.shortsUsage;
    if (!raw || typeof raw !== "object" || raw.date !== today) {{
      const fresh = normalizeUsageForToday(null);
      chrome.storage.local.set({{ shortsUsage: fresh }}, () => {{
        syncShortsUsageToDesktopBridge(fresh);
        if (typeof callback === "function") callback(fresh, true);
      }});
      return;
    }}
    if (typeof callback === "function") callback(normalizeUsageForToday(raw), false);
  }});
}}

function classifyShortFormUrl(rawUrl) {{
  if (!rawUrl || typeof rawUrl !== "string") return "";
  let parsed;
  try {{
    parsed = new URL(rawUrl);
  }} catch (_err) {{
    return "";
  }}
  if (parsed.protocol !== "http:" && parsed.protocol !== "https:") return "";
  const host = String(parsed.hostname || "").toLowerCase();
  const path = String(parsed.pathname || "").toLowerCase();
  if (host === "youtube.com" || host.endsWith(".youtube.com")) {{
    return /^\\/shorts(\\/|$)/.test(path) ? "youtube_shorts" : "";
  }}
  if (host === "instagram.com" || host.endsWith(".instagram.com")) {{
    return /^\\/reels?(\\/|$)/.test(path) ? "instagram_reels" : "";
  }}
  if (host === "tiktok.com" || host.endsWith(".tiktok.com")) {{
    return "tiktok";
  }}
  if (host === "facebook.com" || host.endsWith(".facebook.com")) {{
    return /^\\/reels?(\\/|$)/.test(path) || /^\\/share\\/r(\\/|$)/.test(path) ? "facebook_reels" : "";
  }}
  return "";
}}

function getDesktopCurfewReason(ds) {{
  if (!ds || typeof ds !== "object") return "";
  const policy = ds.shorts_policy || {{}};
  const focusActive = ds.focus_lock && ds.focus_lock.active === true;
  if (focusActive && policy.block_during_focus !== false) {{
    return "focus";
  }}
  if (ds.prayer_curfew_active === true && policy.block_before_prayer !== false) {{
    return "prayer";
  }}
  return "";
}}

function normalizeBlockAction(val) {{
  return val === "calm_gate" ? "calm_gate" : "close_tab";
}}

function closeBlockedTabSafely(tabId, windowId, fallbackUrl) {{
  if (tabId === undefined || tabId === null || !chrome.tabs) return;
  const safeFallback =
    typeof fallbackUrl === "string" && fallbackUrl
      ? fallbackUrl
      : chrome.runtime.getURL("calm_gate.html?action=preview");
  const navigateFallback = () => {{
    try {{
      if (typeof chrome.tabs.update === "function") {{
        chrome.tabs.update(tabId, {{ url: safeFallback }});
      }}
    }} catch (_err) {{
      // Tab may already be closed
    }}
  }};
  if (typeof chrome.tabs.query !== "function") {{
    navigateFallback();
    return;
  }}
  const queryInfo =
    windowId !== undefined && windowId !== null
      ? {{ windowId }}
      : {{ currentWindow: true }};
  try {{
    chrome.tabs.query(queryInfo, (tabs) => {{
      if (
        (chrome.runtime && chrome.runtime.lastError) ||
        !Array.isArray(tabs) ||
        tabs.length <= 1
      ) {{
        navigateFallback();
        return;
      }}
      try {{
        const maybePromise = chrome.tabs.remove(tabId);
        if (maybePromise && typeof maybePromise.catch === "function") {{
          maybePromise.catch(() => {{}});
        }}
      }} catch (_err) {{
        navigateFallback();
      }}
    }});
  }} catch (_err) {{
    navigateFallback();
  }}
}}

function recordContentBlockStats(tabId, countUrge, done) {{
  const key = String(tabId === undefined || tabId === null ? "global" : tabId);
  const now = Date.now();
  if (lastBlockedTabTs[key] && now - lastBlockedTabTs[key] < 1500) {{
    if (typeof done === "function") done();
    return;
  }}
  lastBlockedTabTs[key] = now;
  chrome.storage.local.get(["shortsUsage", "urgesOvercome"], (items) => {{
    const usage = normalizeUsageForToday(items && items.shortsUsage);
    usage.blockedToday = Math.max(0, Number(usage.blockedToday || 0)) + 1;
    const next = {{ shortsUsage: usage }};
    if (countUrge) {{
      next.urgesOvercome = Math.max(0, Number((items && items.urgesOvercome) || 0)) + 1;
    }}
    chrome.storage.local.set(next, () => {{
      if (typeof done === "function") done();
    }});
  }});
}}

function recordBlockedIncrement(tabId, done) {{
  recordContentBlockStats(tabId, false, done);
}}

function handleShortsSpaNavigation(tabId, rawUrl, windowId) {{
  const platform = classifyShortFormUrl(rawUrl);
  if (!platform) return;
  if (typeof rawUrl === "string" && rawUrl.indexOf("shorts_blocked.html") !== -1) return;

  chrome.storage.local.get(["shortsConfig", "shortsUsage", "desktopStatus", "blockAction"], (items) => {{
    const cfg = normalizeShortsConfig(items && items.shortsConfig);
    const usage = normalizeShortsUsage(items && items.shortsUsage);
    const ds = (items && items.desktopStatus) || null;
    const action = normalizeBlockAction((items && items.blockAction) || currentBlockAction);
    const curfewReason = getDesktopCurfewReason(ds);
    const mode = cfg[platform] || "hide";
    const usedSec =
      usage.youtube_shorts + usage.instagram_reels + usage.tiktok + usage.facebook_reels;
    const totalBudgetSec = (cfg.dailyBudgetMin + usage.bonusMin) * 60;

    let blockReason = "";
    if (curfewReason) {{
      blockReason = curfewReason;
    }} else if (mode === "hide") {{
      blockReason = "hard_block";
    }} else if (mode === "budget" && usedSec >= totalBudgetSec) {{
      blockReason = "budget";
    }}

    if (blockReason) {{
      const blockedUrl =
        chrome.runtime.getURL("shorts_blocked.html") +
        "?platform=" +
        encodeURIComponent(platform) +
        "&reason=" +
        encodeURIComponent(blockReason);
      recordBlockedIncrement(tabId, () => {{
        if (action === "close_tab") {{
          closeBlockedTabSafely(tabId, windowId, blockedUrl);
        }} else {{
          try {{
            chrome.tabs.update(tabId, {{ url: blockedUrl }});
          }} catch (_err) {{
            // Tab may already be closed
          }}
        }}
      }});
      return;
    }}

    if (mode === "budget" && chrome.tabs && typeof chrome.tabs.sendMessage === "function") {{
      try {{
        const maybePromise = chrome.tabs.sendMessage(tabId, {{
          type: "SPA_URL_CHANGED",
          url: rawUrl,
        }});
        if (maybePromise && typeof maybePromise.catch === "function") {{
          maybePromise.catch(() => {{}});
        }}
      }} catch (_err) {{
        // Content script may still be initializing
      }}
    }}
  }});
}}

function ensureDefaultsAndResume() {{
  chrome.storage.local.get(Object.keys(DEFAULT_STATE), (items) => {{
    const updates = {{}};
    for (const [key, fallback] of Object.entries(DEFAULT_STATE)) {{
      if (items[key] === undefined) {{
        updates[key] = fallback;
      }}
    }}
    const pausedUntil = Number(items.pausedUntil || 0);
    if (pausedUntil > 0 && Date.now() >= pausedUntil) {{
      updates.enabled = true;
      updates.pausedUntil = 0;
    }} else if (pausedUntil > Date.now()) {{
      chrome.alarms.create(RESUME_ALARM, {{ when: pausedUntil }});
    }}

    const today = getLocalDateKey();
    if (!items.shortsUsage || typeof items.shortsUsage !== "object" || items.shortsUsage.date !== today) {{
      updates.shortsUsage = normalizeUsageForToday(null);
    }}
    const mergedToken = String(items.bridgeToken || "");
    const mergedPort = Number(items.bridgePort || 48731) || 48731;
    currentDesktopStatus = items.desktopStatus || null;
    currentBlockAction = normalizeBlockAction(items.blockAction);

    const finalize = () => {{
      if (Object.keys(updates).length > 0) {{
        chrome.storage.local.set(updates, () => {{
          ensureTabListeners();
          scheduleBridgePoll(250);
        }});
      }} else {{
        ensureTabListeners();
        scheduleBridgePoll(250);
      }}
    }};

    loadLocalConfigIfPresent(updates, items, mergedPort, finalize);
  }});
}}

function loadLocalConfigIfPresent(updates, items, fallbackPort, done) {{
  try {{
    const cfgUrl = chrome.runtime.getURL("local_config.json");
    fetch(cfgUrl)
      .then((res) => (res && res.ok ? res.json() : null))
      .then((cfg) => {{
        if (cfg && typeof cfg.bridge_token === "string" && cfg.bridge_token.trim()) {{
          const localTok = cfg.bridge_token.trim();
          const p = Number(cfg.bridge_port || fallbackPort || 48731);
          const localPort = p >= 1024 && p <= 65535 ? p : 48731;
          const storedTok = String((items && items.bridgeToken) || "").trim();
          const storedPort = Number((items && items.bridgePort) || 0);
          if (!storedTok || storedTok !== localTok || storedPort !== localPort) {{
            updates.bridgeToken = localTok;
            updates.bridgePort = localPort;
            updates.bridgeConnected = true;
          }}
        }}
      }})
      .catch(() => {{
        // Absent in store builds — preserve manual user token silently
      }})
      .finally(done);
  }} catch (_err) {{
    done();
  }}
}}

function scheduleBridgePoll(delayMs) {{
  if (pollTimer) {{
    clearTimeout(pollTimer);
    pollTimer = null;
  }}
  const ms = Math.max(100, Number(delayMs || 15000));
  pollTimer = setTimeout(pollDesktopBridge, ms);
}}

function ensureBridgeAlarm() {{
  try {{
    chrome.alarms.create(BRIDGE_ALARM, {{ periodInMinutes: 0.5 }});
  }} catch (_err) {{
    try {{
      chrome.alarms.create(BRIDGE_ALARM, {{ periodInMinutes: 1 }});
    }} catch (_err2) {{
      // Ignore alarm errors in restricted environments
    }}
  }}
}}

function pollDesktopBridge() {{
  chrome.storage.local.get(
    ["bridgeConnected", "bridgeToken", "bridgePort", "desktopStatus"],
    (items) => {{
      const connected = Boolean(items && items.bridgeConnected);
      const token = String((items && items.bridgeToken) || "").trim();
      const port = Number((items && items.bridgePort) || 48731) || 48731;
      currentDesktopStatus = (items && items.desktopStatus) || null;

      if (!connected || !token) {{
        if (items && items.desktopStatus !== null) {{
          chrome.storage.local.set({{ desktopConnected: false }});
        }}
        return;
      }}

      const doFetch = () => {{
        const controller = new AbortController();
        const timeoutId = setTimeout(() => controller.abort(), 3500);
        fetch("http://127.0.0.1:" + port + "/api/v1/status", {{
          method: "GET",
          headers: {{ "X-Bridge-Token": token }},
          signal: controller.signal,
        }})
          .then((res) => {{
            if (!res.ok) throw new Error("http_" + res.status);
            return res.json();
          }})
          .then((data) => {{
          currentDesktopStatus = data;
          const payload = {{
            desktopStatus: data,
            desktopConnected: true,
          }};
          if (data && typeof data.theme === "string" && data.theme) {{
            payload.uiTheme = data.theme;
          }}
          chrome.storage.local.set(payload);
          const focusActive = Boolean(data && data.focus_lock && data.focus_lock.active);
          if (focusActive) {{
            enforceFocusLockOnActiveTab();
          }}
          scheduleBridgePoll(focusActive ? 5000 : 15000);
        }})
        .catch(() => {{
          chrome.storage.local.set({{ desktopConnected: false }});
          scheduleBridgePoll(15000);
        }})
        .finally(() => {{
          clearTimeout(timeoutId);
        }});
      }};

      if (chrome.permissions && typeof chrome.permissions.contains === "function") {{
        try {{
          chrome.permissions.contains({{ origins: ["http://127.0.0.1/*"] }}, (granted) => {{
            if (chrome.runtime && chrome.runtime.lastError) {{
              chrome.storage.local.set({{ desktopConnected: false }});
              return;
            }}
            if (!granted) {{
              chrome.storage.local.set({{ desktopConnected: false }});
              return;
            }}
            doFetch();
          }});
        }} catch (_err) {{
          chrome.storage.local.set({{ desktopConnected: false }});
        }}
      }} else {{
        doFetch();
      }}
    }}
  );
}}

function isGuardableHttpUrl(rawUrl) {{
  if (typeof rawUrl !== "string" || !rawUrl) return false;
  let parsed;
  try {{
    parsed = new URL(rawUrl);
  }} catch (_err) {{
    return false;
  }}
  if (parsed.protocol !== "http:" && parsed.protocol !== "https:") return false;
  return true;
}}

function isIgnoredSpecialUrl(rawUrl) {{
  if (!rawUrl || typeof rawUrl !== "string") return true;
  const low = rawUrl.toLowerCase();
  if (
    low.startsWith("about:") ||
    low.startsWith("chrome:") ||
    low.startsWith("chrome-extension:") ||
    low.startsWith("moz-extension:") ||
    low.startsWith("edge:") ||
    low.indexOf("newtab") !== -1 ||
    low.indexOf("focus_blocked.html") !== -1 ||
    low.indexOf("shorts_blocked.html") !== -1 ||
    low.indexOf("calm_gate.html") !== -1
  ) {{
    return true;
  }}
  return false;
}}

function evaluateTabForFocusLock(tab) {{
  if (!tab || tab.id === undefined || tab.id === null) return;
  const status = currentDesktopStatus;
  if (!status || !status.focus_lock || !status.focus_lock.active) return;
  const allowedRaw = status.focus_lock.allowed_titles;
  if (!Array.isArray(allowedRaw) || allowedRaw.length === 0) return;
  const keywords = allowedRaw
    .map((s) => String(s || "").trim().toLowerCase())
    .filter((s) => s.length > 0);
  if (keywords.length === 0) return;

  const tabUrl = String(tab.url || "");
  if (isIgnoredSpecialUrl(tabUrl) || !isGuardableHttpUrl(tabUrl)) return;

  const titleLow = String(tab.title || "").toLowerCase();
  const urlLow = tabUrl.toLowerCase();
  const matched = keywords.some(
    (kw) => titleLow.indexOf(kw) !== -1 || urlLow.indexOf(kw) !== -1
  );
  if (matched) return;

  const labels = allowedRaw.map((s) => String(s || "").trim()).filter(Boolean).join(", ");
  const redirectUrl = chrome.runtime.getURL(
    "focus_blocked.html?target=" +
      encodeURIComponent(tabUrl) +
      "&label=" +
      encodeURIComponent(labels)
  );
  try {{
    chrome.tabs.update(tab.id, {{ url: redirectUrl }});
  }} catch (_err) {{
    // Tab may have been closed or restricted
  }}
}}

function normalizeHostForBlock(rawHost) {{
  let host = String(rawHost || "").trim().toLowerCase().replace(/\\.$/, "");
  if (host.startsWith("www.") && host.indexOf(".", 4) !== -1) {{
    host = host.slice(4);
  }}
  return host;
}}

function isDomainBlocked(hostname, customDomains) {{
  const host = normalizeHostForBlock(hostname);
  if (!host) return "";
  const pool = DEFAULT_ADULT_DOMAINS.slice();
  if (Array.isArray(customDomains)) {{
    customDomains.forEach((d) => {{
      const clean = normalizeHostForBlock(d);
      if (clean && pool.indexOf(clean) === -1) pool.push(clean);
    }});
  }}
  for (let i = 0; i < pool.length; i++) {{
    const dom = pool[i];
    if (host === dom || host.endsWith("." + dom)) return dom;
  }}
  return "";
}}

function keywordMatchesNormalized(kw, spaced, compact) {{
  const kwLow = String(kw || "").trim().toLowerCase();
  if (!kwLow || kwLow.length < 2) return false;
  if (kwLow.indexOf(".") !== -1) {{
    return spaced.indexOf(kwLow) !== -1;
  }}
  const kwSpaced = kwLow.replace(/[^a-z0-9]+/g, " ").trim();
  const kwCompact = kwLow.replace(/[^a-z0-9]+/g, "");
  if (!kwSpaced) return false;
  const bounded = " " + spaced + " ";
  if (bounded.indexOf(" " + kwSpaced + " ") !== -1) return true;
  if (kwCompact.length >= 5 && compact.indexOf(kwCompact) !== -1) return true;
  return false;
}}

function matchBlockedUrlOrQuery(rawUrl, customDomains, customKeywords) {{
  if (!isGuardableHttpUrl(rawUrl)) return null;
  let parsed;
  try {{
    parsed = new URL(rawUrl);
  }} catch (_err) {{
    return null;
  }}
  const matchedDom = isDomainBlocked(parsed.hostname, customDomains);
  if (matchedDom) return {{ reason: "domain", value: matchedDom }};

  const kws = DEFAULT_NSFW_KEYWORDS.slice();
  if (Array.isArray(customKeywords)) {{
    customKeywords.forEach((k) => {{
      const clean = String(k || "").trim().toLowerCase();
      if (clean.length >= 2 && kws.indexOf(clean) === -1) kws.push(clean);
    }});
  }}

  const decodeNorm = (val) => {{
    let decoded = String(val || "");
    try {{
      decoded = decodeURIComponent(decoded.replace(/\\+/g, " "));
    }} catch (_err) {{
      decoded = decoded.replace(/\\+/g, " ");
    }}
    const low = decoded.toLowerCase();
    return {{
      spaced: low.replace(/[^a-z0-9.]+/g, " ").trim(),
      compact: low.replace(/[^a-z0-9]+/g, ""),
    }};
  }};

  for (let i = 0; i < SEARCH_QUERY_PARAMS.length; i++) {{
    const pName = SEARCH_QUERY_PARAMS[i];
    const values = parsed.searchParams.getAll(pName);
    for (let j = 0; j < values.length; j++) {{
      const n = decodeNorm(values[j]);
      if (!n.spaced && !n.compact) continue;
      for (let k = 0; k < kws.length; k++) {{
        if (keywordMatchesNormalized(kws[k], n.spaced, n.compact)) {{
          return {{ reason: "search_query", value: kws[k] }};
        }}
      }}
    }}
  }}

  const pathFrag = String(parsed.pathname || "") + " " + String(parsed.hash || "");
  if (pathFrag.trim()) {{
    const n = decodeNorm(pathFrag);
    for (let k = 0; k < kws.length; k++) {{
      if (keywordMatchesNormalized(kws[k], n.spaced, n.compact)) {{
        return {{ reason: "url_keyword", value: kws[k] }};
      }}
    }}
  }}
  return null;
}}

function evaluateTabForContentBlock(tab) {{
  if (!tab || tab.id === undefined || tab.id === null) return false;
  const tabUrl = String(tab.url || "");
  if (isIgnoredSpecialUrl(tabUrl) || !isGuardableHttpUrl(tabUrl)) return false;
  const guard = (currentDesktopStatus && currentDesktopStatus.guard) || {{}};
  const hit = matchBlockedUrlOrQuery(
    tabUrl,
    guard.custom_domains || [],
    guard.custom_keywords || []
  );
  if (!hit) return false;
  const label = hit.reason === "search_query"
    ? "search: " + hit.value
    : hit.value;
  const fallbackUrl = chrome.runtime.getURL(
    "focus_blocked.html?reason=content_block&label=" + encodeURIComponent(label)
  );
  recordContentBlockStats(tab.id, true, () => {{
    chrome.storage.local.get(["blockAction"], (items) => {{
      const action = normalizeBlockAction((items && items.blockAction) || currentBlockAction);
      if (action === "close_tab") {{
        closeBlockedTabSafely(tab.id, tab.windowId, fallbackUrl);
      }} else {{
        try {{
          chrome.tabs.update(tab.id, {{ url: fallbackUrl }});
        }} catch (_err) {{
          // Tab may already be closed
        }}
      }}
    }});
  }});
  return true;
}}

function enforceFocusLockOnActiveTab() {{
  if (!chrome.permissions || !chrome.tabs) return;
  chrome.permissions.contains({{ permissions: ["tabs"] }}, (granted) => {{
    if (!granted) return;
    ensureTabListeners();
    try {{
      chrome.tabs.query({{ active: true, currentWindow: true }}, (tabs) => {{
        if (Array.isArray(tabs) && tabs[0]) {{
          if (!evaluateTabForContentBlock(tabs[0])) {{
            evaluateTabForFocusLock(tabs[0]);
          }}
        }}
      }});
    }} catch (_err) {{
      // Ignore query failures
    }}
  }});
}}

function handleTabUpdated(_tabId, changeInfo, tab) {{
  if (!tab) return;
  if (changeInfo && (changeInfo.url || changeInfo.title || changeInfo.status === "complete")) {{
    if (!evaluateTabForContentBlock(tab)) {{
      evaluateTabForFocusLock(tab);
    }}
  }}
}}

function handleTabActivated(activeInfo) {{
  if (!activeInfo || activeInfo.tabId === undefined || !chrome.tabs) return;
  try {{
    chrome.tabs.get(activeInfo.tabId, (tab) => {{
      if (chrome.runtime.lastError) return;
      if (!evaluateTabForContentBlock(tab)) {{
        evaluateTabForFocusLock(tab);
      }}
    }});
  }} catch (_err) {{
    // Ignore tab lookup errors
  }}
}}

function ensureTabListeners() {{
  if (tabListenersAttached || !chrome.permissions || !chrome.tabs) return;
  chrome.permissions.contains({{ permissions: ["tabs"] }}, (granted) => {{
    if (!granted || tabListenersAttached) return;
    if (chrome.tabs.onUpdated && chrome.tabs.onUpdated.addListener) {{
      chrome.tabs.onUpdated.addListener(handleTabUpdated);
    }}
    if (chrome.tabs.onActivated && chrome.tabs.onActivated.addListener) {{
      chrome.tabs.onActivated.addListener(handleTabActivated);
    }}
    if (chrome.tabs.onRemoved && chrome.tabs.onRemoved.addListener) {{
      chrome.tabs.onRemoved.addListener(() => maybeApplyPendingUpdate(false));
    }}
    tabListenersAttached = true;
  }});
}}

function isCalmGateOpen(callback) {{
  if (!chrome.permissions || !chrome.permissions.contains || !chrome.tabs || !chrome.tabs.query) {{
    callback(null);
    return;
  }}
  chrome.permissions.contains({{ permissions: ["tabs"] }}, (granted) => {{
    if (!granted) {{
      callback(null);
      return;
    }}
    try {{
      const pattern = chrome.runtime.getURL("calm_gate.html*");
      chrome.tabs.query({{ url: pattern }}, (tabs) => {{
        if (chrome.runtime.lastError) {{
          callback(null);
          return;
        }}
        callback(Array.isArray(tabs) && tabs.length > 0);
      }});
    }} catch (_err) {{
      callback(null);
    }}
  }});
}}

function maybeApplyPendingUpdate(forceCheckWithoutTabs) {{
  chrome.storage.local.get(["pendingUpdateVersion"], (items) => {{
    const pending = String((items && items.pendingUpdateVersion) || "").trim();
    if (!pending) return;
    isCalmGateOpen((openState) => {{
      if (openState === false || (forceCheckWithoutTabs && openState !== true)) {{
        chrome.storage.local.set({{ pendingUpdateVersion: "" }}, () => {{
          if (chrome.runtime && chrome.runtime.reload) {{
            chrome.runtime.reload();
          }}
        }});
      }}
    }});
  }});
}}

if (chrome.runtime.onUpdateAvailable && chrome.runtime.onUpdateAvailable.addListener) {{
  chrome.runtime.onUpdateAvailable.addListener((details) => {{
    const nextVer = String((details && details.version) || "").trim();
    chrome.storage.local.set({{ pendingUpdateVersion: nextVer }}, () => {{
      maybeApplyPendingUpdate(false);
    }});
  }});
}}

function syncShortsUsageToDesktopBridge(usage) {{
  if (!usage || typeof usage !== "object") return;
  const now = Date.now();
  if (shortsSyncInFlight || now < lastShortsSyncTs + 5000) return;
  const safeUsage = normalizeUsageForToday(usage);

  chrome.storage.local.get(["bridgeConnected", "bridgeToken", "bridgePort"], (items) => {{
    const connected = Boolean(items && items.bridgeConnected);
    const token = String((items && items.bridgeToken) || "").trim();
    const port = Number((items && items.bridgePort) || 48731) || 48731;
    if (!connected || !token) return;

    const payload = {{
      date: safeUsage.date,
      youtube_shorts: safeUsage.youtube_shorts,
      instagram_reels: safeUsage.instagram_reels,
      tiktok: safeUsage.tiktok,
      facebook_reels: safeUsage.facebook_reels,
      bonusMin: safeUsage.bonusMin,
      blockedToday: safeUsage.blockedToday,
    }};

    lastShortsSyncTs = Date.now();
    shortsSyncInFlight = true;
    const controller = new AbortController();
    const timeoutId = setTimeout(() => controller.abort(), 3000);
    fetch("http://127.0.0.1:" + port + "/api/v1/shorts-usage", {{
      method: "POST",
      headers: {{
        "X-Bridge-Token": token,
        "Content-Type": "application/json",
      }},
      body: JSON.stringify(payload),
      signal: controller.signal,
    }})
      .catch(() => {{
        // Back off silently on error so offline desktop never spams
        lastShortsSyncTs = Date.now() + 20000;
      }})
      .finally(() => {{
        clearTimeout(timeoutId);
        shortsSyncInFlight = false;
      }});
  }});
}}

if (chrome.runtime.onMessage && chrome.runtime.onMessage.addListener) {{
  chrome.runtime.onMessage.addListener((msg, sender, sendResponse) => {{
    if (!msg) return;
    if (msg.type === "miqat_calm_gate_closed") {{
      setTimeout(() => maybeApplyPendingUpdate(true), 150);
    }} else if (msg.type === "miqat_shorts_usage_sync" && msg.usage) {{
      syncShortsUsageToDesktopBridge(msg.usage);
    }} else if (msg.type === "BRIDGE_POLL_NOW") {{
      ensureBridgeAlarm();
      ensureTabListeners();
      pollDesktopBridge();
    }} else if (msg.type === "CLOSE_THIS_TAB") {{
      if (sender && sender.tab && sender.tab.id !== undefined) {{
        const extOrigin = chrome.runtime.getURL("");
        const safeFallback =
          typeof msg.fallbackUrl === "string" && msg.fallbackUrl.startsWith(extOrigin)
            ? msg.fallbackUrl
            : chrome.runtime.getURL("calm_gate.html?action=preview");
        recordContentBlockStats(sender.tab.id, Boolean(msg.countUrge), () => {{
          closeBlockedTabSafely(sender.tab.id, sender.tab.windowId, safeFallback);
          sendResponse({{ ok: true }});
        }});
        return true;
      }}
      sendResponse({{ ok: false }});
    }} else if (msg.type === "SHORTS_REDIRECT" && typeof msg.url === "string") {{
      const allowedPrefix = chrome.runtime.getURL("shorts_blocked.html");
      const canRedirect =
        msg.url.startsWith(allowedPrefix) &&
        sender &&
        sender.tab &&
        sender.tab.id !== undefined &&
        chrome.tabs &&
        typeof chrome.tabs.update === "function";
      if (canRedirect) {{
        recordBlockedIncrement(sender.tab.id, () => {{
          chrome.storage.local.get(["blockAction"], (items) => {{
            const action = normalizeBlockAction((items && items.blockAction) || currentBlockAction);
            if (action === "close_tab") {{
              closeBlockedTabSafely(sender.tab.id, sender.tab.windowId, msg.url);
              sendResponse({{ ok: true, action: "close_tab" }});
              return;
            }}
            try {{
              chrome.tabs.update(sender.tab.id, {{ url: msg.url }});
              sendResponse({{ ok: true, action: "calm_gate" }});
            }} catch (_err) {{
              sendResponse({{ ok: false }});
            }}
          }});
        }});
        return true;
      }} else {{
        sendResponse({{ ok: false }});
      }}
    }}
  }});
}}

if (chrome.permissions && chrome.permissions.onAdded && chrome.permissions.onAdded.addListener) {{
  chrome.permissions.onAdded.addListener(() => {{
    ensureTabListeners();
    enforceFocusLockOnActiveTab();
    pollDesktopBridge();
  }});
}}

chrome.storage.onChanged.addListener((changes, areaName) => {{
  if (areaName !== "local") return;
  if (changes.desktopStatus) {{
    currentDesktopStatus = changes.desktopStatus.newValue || null;
  }}
  if (changes.blockAction) {{
    currentBlockAction = normalizeBlockAction(changes.blockAction.newValue);
  }}
  if (changes.bridgeConnected || changes.bridgeToken || changes.bridgePort) {{
    ensureTabListeners();
    scheduleBridgePoll(250);
  }}
}});

chrome.runtime.onInstalled.addListener(() => {{
  chrome.storage.local.set({{ pendingUpdateVersion: "" }});
  ensureDefaultsAndResume();
  ensureBridgeAlarm();
  ensureRolloverAlarm();
  resetStaleShortsUsageIfNeeded();
}});

chrome.runtime.onStartup.addListener(() => {{
  ensureDefaultsAndResume();
  ensureBridgeAlarm();
  ensureRolloverAlarm();
  resetStaleShortsUsageIfNeeded();
}});

chrome.alarms.onAlarm.addListener((alarm) => {{
  if (!alarm) return;
  if (alarm.name === RESUME_ALARM) {{
    chrome.storage.local.set({{ enabled: true, pausedUntil: 0 }});
  }} else if (alarm.name === BRIDGE_ALARM) {{
    pollDesktopBridge();
  }} else if (alarm.name === ROLLOVER_ALARM) {{
    resetStaleShortsUsageIfNeeded();
  }}
}});

if (chrome.tabs && chrome.tabs.onUpdated && chrome.tabs.onUpdated.addListener) {{
  chrome.tabs.onUpdated.addListener((tabId, changeInfo, tab) => {{
    if (changeInfo && typeof changeInfo.url === "string" && changeInfo.url) {{
      handleShortsSpaNavigation(tabId, changeInfo.url, tab && tab.windowId);
    }}
  }});
}}

ensureTabListeners();
ensureBridgeAlarm();
ensureRolloverAlarm();
resetStaleShortsUsageIfNeeded();
scheduleBridgePoll(400);
"""


def build_x_guard_content_js(mode: str = "hide_post") -> str:
    """Generate zero-dependency content.js for Layer 3 X/Twitter protection."""
    if mode not in X_GUARD_MODES:
        raise ValueError(f"Unsupported X guard mode {mode!r}. Expected one of {X_GUARD_MODES}.")

    warning_phrases = [
        "adult content",
        "potentially sensitive content",
        "age-restricted adult content",
        "content warning:",
        "may include sensitive content",
        "محتوى للبالغين",
        "محتوى حساس",
        "محتوى قد يكون حساس",
    ]
    profile_phrases = [
        "this profile may include potentially sensitive content",
        "these posts are protected",
        "قد يتضمن هذا الملف الشخصي محتوى حساس",
        "قد يحتوي هذا الملف الشخصي على محتوى حساس",
    ]
    show_labels = ["show", "view", "عرض", "إظهار"]
    profile_btn_labels = ["yes, view profile", "نعم، عرض الملف الشخصي", "نعم، عرض"]
    setting_labels = [
        "display media that may contain sensitive content",
        "عرض الوسائط التي قد تحتوي على محتوى حساس",
    ]

    return f"""// Generated by Miqat Guard (Miqat Layer 3)
// Mode: {mode}
(function () {{
  "use strict";

  const MODE = {json.dumps(mode)};
  const WARNING_PHRASES = {json.dumps(warning_phrases, ensure_ascii=False)};
  const PROFILE_PHRASES = {json.dumps(profile_phrases, ensure_ascii=False)};
  const SHOW_LABELS = {json.dumps(show_labels, ensure_ascii=False)};
  const PROFILE_BTN_LABELS = {json.dumps(profile_btn_labels, ensure_ascii=False)};
  const SETTING_LABELS = {json.dumps(setting_labels, ensure_ascii=False)};
  const X_EXPLICIT_KEYWORDS = {json.dumps(DEFAULT_NSFW_KEYWORDS, ensure_ascii=False)};
  const SHIELD_ATTR = "data-xguard-blocked";
  const HIDDEN_TWEET_ATTR = "data-xguard-hidden-tweet";

  // Fail closed immediately at document_start before async storage resolves
  const I18N = (typeof window !== "undefined" && window.MiqatI18n) || null;
  function trX(key, fallback) {{
    return I18N ? I18N.t(key) : fallback;
  }}
  function syncLang(desktopStatus) {{
    if (I18N) {{
      // Never mutate third-party page direction on x.com / twitter.com
      I18N.setLang(I18N.resolveLang(desktopStatus), false);
    }}
  }}
  syncLang(null);
  let guardEnabled = true;
  let activeMode = MODE;
  let blockAction = "close_tab";
  let pausedUntil = 0;
  let customKeywords = [];

  function combinedExplicitKeywords() {{
    const pool = X_EXPLICIT_KEYWORDS.slice();
    if (Array.isArray(customKeywords)) {{
      customKeywords.forEach((k) => {{
        const clean = String(k || "").trim().toLowerCase();
        if (clean.length >= 2 && pool.indexOf(clean) === -1) pool.push(clean);
      }});
    }}
    return pool;
  }}

  function matchExplicitKeyword(rawText) {{
    let decoded = String(rawText || "");
    try {{
      decoded = decodeURIComponent(decoded.replace(/\\+/g, " "));
    }} catch (_err) {{
      decoded = decoded.replace(/\\+/g, " ");
    }}
    const low = decoded.toLowerCase();
    const spaced = " " + low.replace(/[^a-z0-9.]+/g, " ").trim() + " ";
    const compact = low.replace(/[^a-z0-9]+/g, "");
    const kws = combinedExplicitKeywords();
    for (let i = 0; i < kws.length; i++) {{
      const kw = String(kws[i] || "").trim().toLowerCase();
      if (!kw || kw.length < 2) continue;
      if (kw.indexOf(".") !== -1) {{
        if (spaced.indexOf(kw) !== -1) return kw;
      }} else {{
        const kwSpaced = kw.replace(/[^a-z0-9]+/g, " ").trim();
        const kwCompact = kw.replace(/[^a-z0-9]+/g, "");
        if (kwSpaced && spaced.indexOf(" " + kwSpaced + " ") !== -1) return kw;
        if (kwCompact.length >= 5 && compact.indexOf(kwCompact) !== -1) return kw;
      }}
    }}
    return "";
  }}

  function isProtectionActive() {{
    if (pausedUntil > 0 && Date.now() >= pausedUntil) {{
      guardEnabled = true;
      pausedUntil = 0;
      return true;
    }}
    return Boolean(guardEnabled);
  }}

  function norm(text) {{
    return String(text || "").replace(/\\s+/g, " ").trim().toLowerCase();
  }}

  function hasAnyPhrase(text, phrases) {{
    const t = norm(text);
    if (!t) return false;
    return phrases.some((p) => t.indexOf(p.toLowerCase()) !== -1);
  }}

  function isShowButton(el) {{
    if (!el || el.nodeType !== 1) return false;
    const role = (el.getAttribute("role") || "").toLowerCase();
    const tag = (el.tagName || "").toLowerCase();
    if (tag !== "button" && role !== "button") return false;
    const label = norm(el.textContent);
    if (!label || label.length > 24) return false;
    return SHOW_LABELS.some((w) => label === w || label.startsWith(w + " "));
  }}

  function isProfileConfirmButton(el) {{
    if (!el || el.nodeType !== 1) return false;
    const role = (el.getAttribute("role") || "").toLowerCase();
    const tag = (el.tagName || "").toLowerCase();
    if (tag !== "button" && role !== "button") return false;
    const label = norm(el.textContent);
    return PROFILE_BTN_LABELS.some((w) => label.indexOf(w.toLowerCase()) !== -1);
  }}

  function createShieldElement(customText) {{
    const badge = document.createElement("div");
    badge.setAttribute(SHIELD_ATTR, "1");
    badge.setAttribute("data-xguard-shield", "1");
    badge.textContent = customText || trX("x_shield_media", "🛡️ Adult / Sensitive Media Blocked by Miqat Guard");
    if (I18N) badge.dir = I18N.isRtl() ? "rtl" : "ltr";
    badge.style.cssText = [
      "display: flex",
      "align-items: center",
      "justify-content: center",
      "min-height: 72px",
      "padding: 14px 16px",
      "margin: 6px 0",
      "border-radius: 12px",
      "background: #141c28",
      "border: 1px solid #ef4444",
      "color: #fecaca",
      "font-family: system-ui, -apple-system, sans-serif",
      "font-size: 13px",
      "font-weight: 700",
      "text-align: center",
      "user-select: none",
      "pointer-events: none",
      "cursor: not-allowed",
    ].join("; ");
    return badge;
  }}

  function stripUnderlyingMedia(container) {{
    if (!container) return;
    const mediaNodes = container.querySelectorAll(
      "img, video, picture, [data-testid='tweetPhoto'], [data-testid='videoPlayer'], [data-testid='card.wrapper']"
    );
    mediaNodes.forEach((m) => m.remove());
  }}

  function applyLiveModeVisibility() {{
    const hiddenTweets = document.querySelectorAll("[" + HIDDEN_TWEET_ATTR + "='1']");
    hiddenTweets.forEach((tweet) => {{
      if (activeMode === "hide_post" && isProtectionActive()) {{
        tweet.style.setProperty("display", "none", "important");
      }} else {{
        tweet.style.removeProperty("display");
      }}
    }});
  }}

  function blockMediaContainer(targetEl, tweetEl) {{
    if (!targetEl || targetEl.getAttribute(SHIELD_ATTR) === "1") return;
    const buttons = targetEl.querySelectorAll('button, [role="button"]');
    buttons.forEach((btn) => {{
      if (isShowButton(btn)) btn.remove();
    }});
    stripUnderlyingMedia(targetEl);

    if (tweetEl) {{
      tweetEl.setAttribute(HIDDEN_TWEET_ATTR, "1");
      if (activeMode === "hide_post") {{
        tweetEl.style.setProperty("display", "none", "important");
      }}
    }}

    if (targetEl !== tweetEl && targetEl.parentNode) {{
      targetEl.replaceWith(createShieldElement());
    }} else if (targetEl.getAttribute("data-xguard-shield") !== "1") {{
      const existing = targetEl.querySelector('[data-xguard-shield="1"]');
      if (!existing) {{
        targetEl.setAttribute(SHIELD_ATTR, "1");
        targetEl.replaceChildren(createShieldElement());
      }}
    }}
  }}

  function scanTweets() {{
    if (!isProtectionActive()) return;

    const testidNodes = document.querySelectorAll(
      '[data-testid="sensitiveMediaWarning"], [data-testid="media-interstitial"]'
    );
    testidNodes.forEach((node) => {{
      if (node.getAttribute(SHIELD_ATTR) === "1") return;
      const tweet = node.closest('article[data-testid="tweet"]');
      blockMediaContainer(node, tweet);
    }});

    const tweets = document.querySelectorAll('article[data-testid="tweet"]');
    tweets.forEach((tweet) => {{
      if (tweet.getAttribute(SHIELD_ATTR) === "1" || tweet.getAttribute(HIDDEN_TWEET_ATTR) === "1") {{
        return;
      }}
      const textNode = tweet.querySelector('[data-testid="tweetText"]');
      if (textNode && matchExplicitKeyword(textNode.textContent)) {{
        blockMediaContainer(tweet, tweet);
        return;
      }}
      if (!hasAnyPhrase(tweet.textContent, WARNING_PHRASES)) return;

      const btns = Array.from(tweet.querySelectorAll('button, [role="button"]')).filter(isShowButton);
      if (btns.length === 0) return;

      const btn = btns[0];
      let container = btn.parentElement;
      for (let i = 0; i < 4 && container && container !== tweet; i++) {{
        if (hasAnyPhrase(container.textContent, WARNING_PHRASES)) break;
        container = container.parentElement;
      }}
      blockMediaContainer(container || btn.parentElement || tweet, tweet);
    }});
  }}

  function scanSearchQuery() {{
    if (!isProtectionActive()) return;
    const path = (window.location.pathname || "").toLowerCase();
    if (path.indexOf("/search") !== 0) return;
    let params;
    try {{
      params = new URLSearchParams(window.location.search || "");
    }} catch (_err) {{
      return;
    }}
    const q = params.get("q") || "";
    if (!q || !matchExplicitKeyword(q)) return;
    const timeline = document.querySelector('[aria-label*="Timeline: Search" i], main [data-testid="primaryColumn"] section');
    if (timeline && timeline.getAttribute(SHIELD_ATTR) !== "1") {{
      timeline.setAttribute(SHIELD_ATTR, "1");
      timeline.replaceChildren(
        createShieldElement(trX("x_shield_search", "🛡️ Explicit Search Blocked by Miqat Guard"))
      );
      if (
        blockAction === "close_tab" &&
        typeof chrome !== "undefined" &&
        chrome.runtime &&
        typeof chrome.runtime.sendMessage === "function"
      ) {{
        try {{
          chrome.runtime.sendMessage({{ type: "CLOSE_THIS_TAB", countUrge: true }});
        }} catch (_err) {{
          // Ignore messaging errors
        }}
      }}
    }}
  }}

  function scanProfileWarning() {{
    if (!isProtectionActive()) return;

    const primaryCol = document.querySelector('[data-testid="primaryColumn"]') || document.body;
    if (!primaryCol) return;
    if (!hasAnyPhrase(primaryCol.textContent, PROFILE_PHRASES)) return;

    const btns = Array.from(primaryCol.querySelectorAll('button, [role="button"]')).filter(
      isProfileConfirmButton
    );
    if (btns.length === 0) return;

    btns.forEach((btn) => {{
      let box = btn.parentElement;
      for (let i = 0; i < 4 && box && box !== primaryCol; i++) {{
        if (hasAnyPhrase(box.textContent, PROFILE_PHRASES)) break;
        box = box.parentElement;
      }}
      btn.remove();
      if (box && box !== primaryCol && box.getAttribute(SHIELD_ATTR) !== "1") {{
        box.setAttribute(SHIELD_ATTR, "1");
        box.replaceChildren(
          createShieldElement(trX("x_shield_profile", "🛡️ Adult / Sensitive Profile Blocked by Miqat Guard"))
        );
      }}
    }});
  }}

  function lockSensitiveSetting() {{
    if (!isProtectionActive()) return;
    const path = (window.location.pathname || "").toLowerCase();
    if (path.indexOf("/settings/content_you_see") === -1) return;

    const labels = document.querySelectorAll("label, span, div");
    labels.forEach((el) => {{
      if (el.getAttribute(SHIELD_ATTR) === "1") return;
      if (el.children.length > 3) return;
      const txt = norm(el.textContent);
      if (!SETTING_LABELS.some((s) => txt.indexOf(s.toLowerCase()) !== -1)) return;

      const row = el.closest("label") || el.parentElement;
      if (!row || row.getAttribute(SHIELD_ATTR) === "1") return;
      row.setAttribute(SHIELD_ATTR, "1");
      row.style.setProperty("opacity", "0.45", "important");
      row.style.setProperty("pointer-events", "none", "important");

      const checkboxes = row.querySelectorAll('input[type="checkbox"]');
      checkboxes.forEach((cb) => {{
        cb.checked = false;
        cb.disabled = true;
      }});
      row.setAttribute("title", trX("x_setting_locked", "Locked OFF by Miqat Guard"));
    }});
  }}

  let scheduled = false;
  function runScan() {{
    scheduled = false;
    try {{
      applyLiveModeVisibility();
      if (!isProtectionActive()) return;
      scanSearchQuery();
      scanTweets();
      scanProfileWarning();
      lockSensitiveSetting();
    }} catch (_err) {{
      // Never break page rendering
    }}
  }}

  function scheduleScan() {{
    if (scheduled) return;
    scheduled = true;
    requestAnimationFrame(runScan);
  }}

  function syncFromStorage() {{
    if (typeof chrome === "undefined" || !chrome.storage || !chrome.storage.local) {{
      return;
    }}
    chrome.storage.local.get(["enabled", "mode", "blockAction", "pausedUntil", "desktopStatus"], (items) => {{
      if (items.enabled !== undefined) guardEnabled = Boolean(items.enabled);
      if (items.mode === "hide_post" || items.mode === "replace_badge") {{
        activeMode = items.mode;
      }}
      blockAction = items.blockAction === "calm_gate" ? "calm_gate" : "close_tab";
      pausedUntil = Number(items.pausedUntil || 0);
      const ds = items.desktopStatus || null;
      customKeywords = (ds && ds.guard && Array.isArray(ds.guard.custom_keywords)) ? ds.guard.custom_keywords : [];
      syncLang(ds);
      runScan();
    }});

    chrome.storage.onChanged.addListener((changes, areaName) => {{
      if (areaName !== "local") return;
      if (changes.enabled) guardEnabled = Boolean(changes.enabled.newValue);
      if (changes.mode && (changes.mode.newValue === "hide_post" || changes.mode.newValue === "replace_badge")) {{
        activeMode = changes.mode.newValue;
      }}
      if (changes.blockAction) {{
        blockAction = changes.blockAction.newValue === "calm_gate" ? "calm_gate" : "close_tab";
      }}
      if (changes.pausedUntil) pausedUntil = Number(changes.pausedUntil.newValue || 0);
      if (changes.desktopStatus) {{
        const ds = changes.desktopStatus.newValue || null;
        customKeywords = (ds && ds.guard && Array.isArray(ds.guard.custom_keywords)) ? ds.guard.custom_keywords : [];
        syncLang(ds);
      }}
      runScan();
    }});
  }}

  const observer = new MutationObserver(scheduleScan);
  const startObserve = () => {{
    const target = document.documentElement || document.body;
    if (target) {{
      observer.observe(target, {{ childList: true, subtree: true }});
      runScan();
    }}
  }};

  syncFromStorage();
  if (document.documentElement) {{
    startObserve();
  }} else {{
    document.addEventListener("DOMContentLoaded", startObserve, {{ once: true }});
  }}

  let lastUrl = window.location.href;
  setInterval(() => {{
    if (window.location.href !== lastUrl) {{
      lastUrl = window.location.href;
      runScan();
    }}
    if (!guardEnabled && pausedUntil > 0 && Date.now() >= pausedUntil) {{
      guardEnabled = true;
      pausedUntil = 0;
      runScan();
    }}
  }}, 800);
}})();
"""


def build_x_guard_popup_html() -> str:
    """Return strict MV3 CSP-compliant popup HTML (zero inline script or event handlers)."""
    return """<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="utf-8">
  <title>Miqat Guard</title>
  <link rel="stylesheet" href="popup.css">
</head>
<body>
  <main class="panel">
    <header class="hdr">
      <div class="brand" data-i18n="brand">Miqat Guard</div>
      <span id="urgesBadge" class="badge">Urges: 0</span>
    </header>

    <div id="updatePill" class="update-pill" hidden>
      <span id="updateText" class="update-text"></span>
      <button id="updateBtn" class="btn-update" type="button">↻ Apply Update</button>
    </div>

    <section id="statusCard" class="card status-active">
      <div id="statusLabel" class="status-title" data-i18n="status_active">Protection Active</div>
      <div id="statusSub" class="status-sub" data-i18n="status_sub_default">Sensitive media warnings are locked</div>
    </section>

    <div id="strictBanner" class="strict-banner" hidden></div>

    <section id="syncCard" class="card sync-card">
      <div class="sync-hdr">
        <span class="sync-title" data-i18n="sync_title">Desktop App Sync</span>
        <span id="bridgeBadge" class="sync-badge sync-standalone" data-i18n="sync_standalone">⚪ Standalone</span>
      </div>
      <div id="syncLive" class="sync-live" hidden>
        <div id="syncBlock" class="sync-line"></div>
        <div id="syncPrayer" class="sync-line sync-muted"></div>
        <div id="syncFocus" class="sync-focus" hidden></div>
      </div>
      <details id="pairDetails" class="pair-details">
        <summary class="pair-summary" data-i18n="sync_pair">Pair Desktop App</summary>
        <div class="pair-body">
          <label class="field-lbl" for="bridgePortInput" data-i18n="sync_port_lbl">Local Port</label>
          <input id="bridgePortInput" class="control" type="number" min="1024" max="65535" value="48731">
          <label class="field-lbl field-gap-sm" for="bridgeTokenInput" data-i18n="sync_token_lbl">Pairing Token</label>
          <input id="bridgeTokenInput" class="control" type="password" autocomplete="off" data-i18n-placeholder="sync_token_ph" placeholder="Paste token from Desktop App">
          <div class="pair-btns">
            <button id="connectBtn" class="btn btn-accent btn-sm" type="button" data-i18n="sync_connect">Connect</button>
            <button id="disconnectBtn" class="btn btn-muted btn-sm" type="button" data-i18n="sync_disconnect" hidden>Disconnect</button>
          </div>
        </div>
      </details>
      <div id="bridgeMsg" class="bridge-msg" hidden></div>
    </section>

    <section class="card">
      <label class="field-lbl" for="modeSelect" data-i18n="mode_lbl">Blocking Mode</label>
      <select id="modeSelect" class="control">
        <option value="hide_post" data-i18n="mode_hide_opt">Hide Entire Post (Stricter)</option>
        <option value="replace_badge" data-i18n="mode_shield_opt">Shield Badge (Replace Media)</option>
      </select>

      <label class="field-lbl field-gap" for="levelsSelect" data-i18n="levels_lbl">Calm Gate Levels</label>
      <select id="levelsSelect" class="control">
        <option value="3" data-i18n="levels_3">3 Levels (Quick)</option>
        <option value="4" data-i18n="levels_4">4 Levels</option>
        <option value="5" data-i18n="levels_5">5 Levels (Recommended)</option>
        <option value="6" data-i18n="levels_6">6 Levels</option>
        <option value="7" data-i18n="levels_7">7 Levels (Deep Reset)</option>
      </select>

      <label class="field-lbl field-gap" for="blockActionSelect" data-i18n="block_action_lbl">Block Action</label>
      <select id="blockActionSelect" class="control">
        <option value="close_tab" data-i18n="block_action_close">Close Tab</option>
        <option value="calm_gate" data-i18n="block_action_calm">Show Calm Gate Page</option>
      </select>
    </section>

    <section class="card shorts-card">
      <div class="shorts-hdr">
        <span class="shorts-title" data-i18n="shorts_title">Short-Form Regulator</span>
        <span id="shortsUsageBadge" class="shorts-badge">Hide Active • 0 blocked</span>
      </div>
      <div class="shorts-row shorts-row-budget">
        <label class="shorts-lbl" for="shortsBudgetSelect" data-i18n="shorts_budget_lbl">Daily Budget</label>
        <select id="shortsBudgetSelect" class="control control-sm">
          <option value="5">5 min</option>
          <option value="10">10 min</option>
          <option value="15">15 min</option>
          <option value="20">20 min</option>
          <option value="30">30 min</option>
          <option value="45">45 min</option>
          <option value="60">60 min</option>
        </select>
      </div>
      <div class="shorts-grid">
        <div class="shorts-row">
          <label class="shorts-lbl" for="shortsYtSelect">YouTube Shorts</label>
          <select id="shortsYtSelect" class="control control-sm">
            <option value="hide" data-i18n="shorts_opt_hide">Hide</option>
            <option value="budget" data-i18n="shorts_opt_budget">Budget</option>
            <option value="off" data-i18n="shorts_opt_off">Off</option>
          </select>
        </div>
        <div class="shorts-row">
          <label class="shorts-lbl" for="shortsIgSelect">Instagram Reels</label>
          <select id="shortsIgSelect" class="control control-sm">
            <option value="hide" data-i18n="shorts_opt_hide">Hide</option>
            <option value="budget" data-i18n="shorts_opt_budget">Budget</option>
            <option value="off" data-i18n="shorts_opt_off">Off</option>
          </select>
        </div>
        <div class="shorts-row">
          <label class="shorts-lbl" for="shortsTtSelect">TikTok</label>
          <select id="shortsTtSelect" class="control control-sm">
            <option value="hide" data-i18n="shorts_opt_hide">Hide</option>
            <option value="budget" data-i18n="shorts_opt_budget">Budget</option>
            <option value="off" data-i18n="shorts_opt_off">Off</option>
          </select>
        </div>
        <div class="shorts-row">
          <label class="shorts-lbl" for="shortsFbSelect">Facebook Reels</label>
          <select id="shortsFbSelect" class="control control-sm">
            <option value="hide" data-i18n="shorts_opt_hide">Hide</option>
            <option value="budget" data-i18n="shorts_opt_budget">Budget</option>
            <option value="off" data-i18n="shorts_opt_off">Off</option>
          </select>
        </div>
      </div>
    </section>

    <div class="actions">
      <button id="toggleBtn" class="btn btn-warn" type="button" data-i18n="btn_pause_guard">Pause / Disable Guard</button>
      <button id="previewBtn" class="btn btn-accent" type="button" data-i18n="btn_test_cg">Test Calm Gate</button>
    </div>

    <div id="notice" class="notice" hidden></div>

    <footer class="foot">
      <div class="theme-row">
        <label for="themeSelect" data-i18n="theme_lbl">Theme</label>
        <select id="themeSelect" class="control control-sm">
          <option value="nocturnal_emerald" data-i18n="theme_nocturnal_emerald">Nocturnal Emerald</option>
          <option value="warm_daylight" data-i18n="theme_warm_daylight">Warm Daylight</option>
          <option value="frosted_aurora" data-i18n="theme_frosted_aurora">Frosted Aurora</option>
          <option value="desert_dusk" data-i18n="theme_desert_dusk">Desert Dusk</option>
          <option value="andalusian_cobalt" data-i18n="theme_andalusian_cobalt">Andalusian Cobalt</option>
          <option value="oled_stealth" data-i18n="theme_oled_stealth">OLED Stealth</option>
        </select>
      </div>
      <a href="https://github.com/033A/miqat" target="_blank" rel="noopener noreferrer" data-i18n="footer_app">
        Miqat Desktop App — Free &amp; Open Source
      </a>
    </footer>
  </main>
  <script src="ext_i18n.js"></script>
  <script src="popup.js"></script>
</body>
</html>
"""


def build_x_guard_popup_css() -> str:
    """Return theme-aware popup stylesheet matching Miqat's 6 themes."""
    return build_x_guard_theme_vars_css() + """* {
  box-sizing: border-box;
  margin: 0;
  padding: 0;
}

body {
  width: 320px;
  background: var(--mq-bg);
  color: var(--mq-text);
  font-family: "Noto Sans", "Inter", system-ui, -apple-system, sans-serif;
  font-size: 13px;
}

.panel {
  padding: 12px;
  display: flex;
  flex-direction: column;
  gap: 9px;
}

.hdr {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
  background: var(--mq-sidebar);
  border: 1px solid var(--mq-border);
  border-radius: 12px;
  padding: 8px 10px;
}

.brand {
  font-size: 15px;
  font-weight: 800;
  color: var(--mq-primary);
  letter-spacing: 0.02em;
}

.badge {
  background: var(--mq-primary-soft);
  color: var(--mq-primary);
  border: 1px solid var(--mq-primary-border);
  border-radius: 10px;
  padding: 2px 8px;
  font-size: 11px;
  font-weight: 700;
  font-variant-numeric: tabular-nums;
}

.update-pill {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
  background: var(--mq-float-bg);
  border: 1px solid var(--mq-accent);
  border-radius: 11px;
  padding: 6px 9px;
}

.update-pill[hidden] {
  display: none;
}

.update-text {
  font-size: 11px;
  font-weight: 700;
  color: var(--mq-text);
}

.btn-update {
  background: var(--mq-accent);
  color: var(--mq-on-primary);
  border: none;
  border-radius: 7px;
  padding: 4px 8px;
  font-size: 11px;
  font-weight: 800;
  cursor: pointer;
  white-space: nowrap;
}

.btn-update:hover {
  filter: brightness(1.08);
}

.card {
  background: var(--mq-card);
  border: 1px solid var(--mq-border);
  border-radius: 14px;
  padding: 10px 12px;
}

.status-active {
  border-color: var(--mq-accent-border);
  background: var(--mq-float-bg);
}

.status-paused {
  border-color: var(--mq-warn);
  background: var(--mq-warn-soft);
}

.status-title {
  font-size: 14px;
  font-weight: 800;
  color: var(--mq-text);
}

.status-sub {
  font-size: 11.5px;
  color: var(--mq-text-sec);
  margin-top: 2px;
}

.strict-banner {
  background: var(--mq-warn-soft);
  border: 1px solid var(--mq-warn);
  color: var(--mq-warn-text);
  border-radius: 8px;
  padding: 7px 10px;
  font-size: 11.5px;
  font-weight: 700;
  line-height: 1.35;
}

.strict-banner[hidden] {
  display: none;
}

.sync-hdr {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
}

.sync-title {
  font-size: 12px;
  font-weight: 800;
  color: var(--mq-text-sec);
}

.sync-badge {
  border-radius: 999px;
  padding: 2px 8px;
  font-size: 10.5px;
  font-weight: 700;
}

.sync-connected {
  background: var(--mq-accent-soft);
  color: var(--mq-info-text);
  border: 1px solid var(--mq-accent-border);
}

.sync-standalone {
  background: var(--mq-surface);
  color: var(--mq-text-sec);
  border: 1px solid var(--mq-border);
}

.sync-live {
  margin-top: 7px;
  padding-top: 7px;
  border-top: 1px solid var(--mq-border);
  display: flex;
  flex-direction: column;
  gap: 3px;
}

.sync-line {
  font-size: 11.5px;
  color: var(--mq-text);
  font-weight: 600;
  font-variant-numeric: tabular-nums;
}

.sync-muted {
  color: var(--mq-text-sec);
  font-weight: 500;
}

.sync-focus {
  margin-top: 2px;
  background: var(--mq-float-bg);
  border: 1px solid var(--mq-accent);
  color: var(--mq-info-text);
  border-radius: 7px;
  padding: 3px 7px;
  font-size: 11px;
  font-weight: 700;
}

.pair-summary {
  cursor: pointer;
  color: var(--mq-primary);
  font-size: 11.5px;
  font-weight: 700;
  user-select: none;
  list-style: none;
}

.control {
  width: 100%;
  background: var(--mq-surface);
  color: var(--mq-text);
  border: 1px solid var(--mq-border-strong);
  border-radius: 8px;
  padding: 6px 8px;
  font-size: 12.5px;
}

.control:focus {
  outline: none;
  border-color: var(--mq-accent);
}

.control-sm {
  width: 110px;
  padding: 4px 6px;
  font-size: 11.5px;
  flex-shrink: 0;
}

.shorts-card {
  display: flex;
  flex-direction: column;
  gap: 6px;
}

.shorts-hdr {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
}

.shorts-title {
  font-size: 12px;
  font-weight: 800;
  color: var(--mq-text-sec);
}

.shorts-badge {
  background: var(--mq-accent-soft);
  color: var(--mq-info-text);
  border: 1px solid var(--mq-accent-border);
  border-radius: 999px;
  padding: 2px 7px;
  font-size: 10.5px;
  font-weight: 700;
  font-variant-numeric: tabular-nums;
}

.shorts-badge.warn {
  background: var(--mq-warn-soft);
  color: var(--mq-warn-text);
  border-color: var(--mq-warn);
}

.shorts-grid {
  display: flex;
  flex-direction: column;
  gap: 5px;
}

.shorts-row {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
}

.shorts-row-budget {
  padding-bottom: 5px;
  border-bottom: 1px solid var(--mq-border);
}

.shorts-lbl {
  font-size: 11.5px;
  color: var(--mq-text);
  font-weight: 600;
}

.actions {
  display: flex;
  flex-direction: column;
  gap: 7px;
}

.btn {
  width: 100%;
  border-radius: 8px;
  padding: 8px 12px;
  font-size: 12.5px;
  font-weight: 700;
  cursor: pointer;
  border: 1px solid var(--mq-border-strong);
  background: var(--mq-surface);
  color: var(--mq-text);
}

.btn-sm {
  padding: 6px 10px;
  font-size: 11.5px;
}

.btn:hover:enabled {
  filter: brightness(1.08);
}

.btn:disabled {
  opacity: 0.5;
  cursor: not-allowed;
}

.btn-warn {
  background: var(--mq-warn-soft);
  border-color: var(--mq-warn);
  color: var(--mq-warn-text);
}

.btn-resume {
  background: var(--mq-accent);
  border-color: var(--mq-accent);
  color: var(--mq-on-primary);
}

.btn-accent {
  background: var(--mq-primary-soft);
  border-color: var(--mq-primary-border);
  color: var(--mq-primary);
}

.btn-muted {
  background: var(--mq-surface);
  border-color: var(--mq-border-strong);
  color: var(--mq-text-sec);
}

.btn[hidden] {
  display: none;
}

.bridge-msg {
  margin-top: 4px;
  font-size: 11px;
  color: var(--mq-info-text);
}

.bridge-msg.err {
  color: var(--mq-danger-text);
}

.bridge-msg[hidden] {
  display: none;
}

.notice {
  background: var(--mq-float-bg);
  border: 1px solid var(--mq-accent-border);
  border-radius: 7px;
  padding: 6px 9px;
  color: var(--mq-text);
  font-size: 11.5px;
}

.foot {
  display: flex;
  flex-direction: column;
  gap: 6px;
  align-items: center;
  text-align: center;
  padding-top: 2px;
}

.theme-row {
  width: 100%;
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
  padding: 4px 2px;
  font-size: 11px;
  font-weight: 600;
  color: var(--mq-text-sec);
}

.theme-row .control-sm {
  width: 155px;
}

.foot a {
  color: var(--mq-text-muted);
  font-size: 11px;
  text-decoration: none;
}

.foot a:hover {
  color: var(--mq-primary);
  text-decoration: underline;
}
"""


def build_x_guard_popup_js() -> str:
    """Return popup controller implementing Calm Gate, Desktop Bridge Sync, and Strict Cooldown."""
    return """// Generated by Miqat Guard (Miqat Layer 3)
(function () {
  "use strict";

  const I18N = window.MiqatI18n;
  const THEME = window.MiqatTheme;
  const themeSelect = document.getElementById("themeSelect");
  function tr(key, vars) {
    return I18N ? I18N.t(key, vars) : key;
  }

  const statusCard = document.getElementById("statusCard");
  const statusLabel = document.getElementById("statusLabel");
  const statusSub = document.getElementById("statusSub");
  const urgesBadge = document.getElementById("urgesBadge");
  const updatePill = document.getElementById("updatePill");
  const updateText = document.getElementById("updateText");
  const updateBtn = document.getElementById("updateBtn");
  const strictBanner = document.getElementById("strictBanner");
  const bridgeBadge = document.getElementById("bridgeBadge");
  const syncLive = document.getElementById("syncLive");
  const syncBlock = document.getElementById("syncBlock");
  const syncPrayer = document.getElementById("syncPrayer");
  const syncFocus = document.getElementById("syncFocus");
  const pairDetails = document.getElementById("pairDetails");
  const bridgePortInput = document.getElementById("bridgePortInput");
  const bridgeTokenInput = document.getElementById("bridgeTokenInput");
  const connectBtn = document.getElementById("connectBtn");
  const disconnectBtn = document.getElementById("disconnectBtn");
  const bridgeMsg = document.getElementById("bridgeMsg");
  const modeSelect = document.getElementById("modeSelect");
  const levelsSelect = document.getElementById("levelsSelect");
  const blockActionSelect = document.getElementById("blockActionSelect");
  const shortsUsageBadge = document.getElementById("shortsUsageBadge");
  const shortsBudgetSelect = document.getElementById("shortsBudgetSelect");
  const shortsSelects = {
    youtube_shorts: document.getElementById("shortsYtSelect"),
    instagram_reels: document.getElementById("shortsIgSelect"),
    tiktok: document.getElementById("shortsTtSelect"),
    facebook_reels: document.getElementById("shortsFbSelect"),
  };
  const toggleBtn = document.getElementById("toggleBtn");
  const previewBtn = document.getElementById("previewBtn");
  const notice = document.getElementById("notice");

  function applyI18n(desktopStatus, savedTheme) {
    if (THEME) {
      const tid = THEME.resolveTheme(desktopStatus, savedTheme);
      THEME.applyTheme(tid);
      if (themeSelect && document.activeElement !== themeSelect) {
        themeSelect.value = tid;
      }
    }
    if (!I18N) return;
    I18N.setLang(I18N.resolveLang(desktopStatus), true);
    document.title = I18N.t("brand");
    I18N.applyDom();
    if (shortsBudgetSelect) {
      Array.from(shortsBudgetSelect.options).forEach((opt) => {
        opt.textContent = I18N.t("min_unit", { n: opt.value });
      });
    }
  }
  applyI18n(null, "nocturnal_emerald");

  const SHORTS_PLATFORM_LABELS = {
    youtube_shorts: "YouTube Shorts",
    instagram_reels: "Instagram Reels",
    tiktok: "TikTok",
    facebook_reels: "Facebook Reels",
  };
  const SHORTS_MODE_RANK = { off: 0, budget: 1, hide: 2 };
  const DEFAULT_SHORTS_CONFIG = {
    youtube_shorts: "hide",
    instagram_reels: "hide",
    tiktok: "hide",
    facebook_reels: "hide",
    dailyBudgetMin: 15,
  };
  const DEFAULT_SHORTS_USAGE = {
    date: "",
    youtube_shorts: 0,
    instagram_reels: 0,
    tiktok: 0,
    facebook_reels: 0,
    bonusMin: 0,
    blockedToday: 0,
  };

  const STORAGE_KEYS = [
    "enabled",
    "mode",
    "blockAction",
    "calmLevels",
    "urgesOvercome",
    "pausedUntil",
    "bridgeConnected",
    "bridgeToken",
    "bridgePort",
    "desktopStatus",
    "desktopConnected",
    "uiTheme",
    "pendingUpdateVersion",
    "shortsConfig",
    "shortsUsage",
  ];

  let state = {
    enabled: true,
    mode: "hide_post",
    blockAction: "close_tab",
    calmLevels: 5,
    urgesOvercome: 0,
    pausedUntil: 0,
    bridgeConnected: false,
    bridgeToken: "",
    bridgePort: 48731,
    desktopStatus: null,
    desktopConnected: false,
    uiTheme: "nocturnal_emerald",
    pendingUpdateVersion: "",
    shortsConfig: Object.assign({}, DEFAULT_SHORTS_CONFIG),
    shortsUsage: Object.assign({}, DEFAULT_SHORTS_USAGE),
  };

  function getLocalDateKey() {
    const d = new Date();
    return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`;
  }

  function normalizeShortsConfig(raw) {
    const src = raw && typeof raw === "object" ? raw : {};
    const out = Object.assign({}, DEFAULT_SHORTS_CONFIG);
    Object.keys(SHORTS_PLATFORM_LABELS).forEach((k) => {
      const v = src[k];
      if (v === "hide" || v === "budget" || v === "off") out[k] = v;
    });
    const b = Number(src.dailyBudgetMin);
    out.dailyBudgetMin = Number.isFinite(b) && b >= 5 && b <= 60 ? Math.round(b) : 15;
    return out;
  }

  function normalizeUsageForToday(usage) {
    const today = getLocalDateKey();
    if (!usage || typeof usage !== "object" || usage.date !== today) {
      return {
        date: today,
        youtube_shorts: 0,
        instagram_reels: 0,
        tiktok: 0,
        facebook_reels: 0,
        bonusMin: 0,
        blockedToday: 0,
      };
    }
    return {
      date: today,
      youtube_shorts: Math.max(0, Math.floor(Number(usage.youtube_shorts || 0) || 0)),
      instagram_reels: Math.max(0, Math.floor(Number(usage.instagram_reels || 0) || 0)),
      tiktok: Math.max(0, Math.floor(Number(usage.tiktok || 0) || 0)),
      facebook_reels: Math.max(0, Math.floor(Number(usage.facebook_reels || 0) || 0)),
      bonusMin: Math.max(0, Math.floor(Number(usage.bonusMin || 0) || 0)),
      blockedToday: Math.max(0, Math.floor(Number(usage.blockedToday || 0) || 0)),
    };
  }

  function normalizeShortsUsage(raw) {
    return normalizeUsageForToday(raw);
  }

  function formatMMSS(sec) {
    const s = Math.max(0, Math.floor(Number(sec || 0)));
    const mm = String(Math.floor(s / 60)).padStart(2, "0");
    const ss = String(s % 60).padStart(2, "0");
    return mm + ":" + ss;
  }

  function renderShortsSection(lock) {
    if (!shortsBudgetSelect || !shortsUsageBadge) return;
    const sc = normalizeShortsConfig(state.shortsConfig);
    const today = getLocalDateKey();
    const rawDate = state.shortsUsage && typeof state.shortsUsage === "object" ? state.shortsUsage.date : "";
    const su = normalizeUsageForToday(state.shortsUsage);
    if (rawDate !== today) {
      state.shortsUsage = su;
      chrome.storage.local.set({ shortsUsage: su });
    }
    const modes = [sc.youtube_shorts, sc.instagram_reels, sc.tiktok, sc.facebook_reels];
    const allHide = modes.every((m) => m === "hide");
    const anyBudget = modes.some((m) => m === "budget");
    const anyHide = modes.some((m) => m === "hide");
    const usedSec = su.youtube_shorts + su.instagram_reels + su.tiktok + su.facebook_reels;
    const totalBudgetSec = (sc.dailyBudgetMin + su.bonusMin) * 60;
    const leftSec = Math.max(0, totalBudgetSec - usedSec);

    if (allHide) {
      shortsUsageBadge.textContent = tr("shorts_hide_active", { count: su.blockedToday });
      shortsUsageBadge.className = "shorts-badge";
    } else if (anyBudget) {
      shortsUsageBadge.textContent = tr("shorts_budget_pill", { used: formatMMSS(usedSec), left: formatMMSS(leftSec) });
      if (totalBudgetSec > 0 && usedSec / totalBudgetSec >= 0.8) {
        shortsUsageBadge.className = "shorts-badge warn";
      } else {
        shortsUsageBadge.className = "shorts-badge";
      }
    } else if (anyHide) {
      shortsUsageBadge.textContent = tr("shorts_hide_active", { count: su.blockedToday });
      shortsUsageBadge.className = "shorts-badge";
    } else {
      shortsUsageBadge.textContent = tr("shorts_off");
      shortsUsageBadge.className = "shorts-badge";
    }

    shortsBudgetSelect.value = String(sc.dailyBudgetMin);
    Array.from(shortsBudgetSelect.options).forEach((opt) => {
      const val = Number(opt.value || 15);
      opt.disabled = lock.locked && val > sc.dailyBudgetMin;
    });

    Object.keys(shortsSelects).forEach((key) => {
      const sel = shortsSelects[key];
      if (!sel) return;
      const cur = sc[key] || "hide";
      sel.value = cur;
      const curRank = SHORTS_MODE_RANK[cur] !== undefined ? SHORTS_MODE_RANK[cur] : 2;
      Array.from(sel.options).forEach((opt) => {
        const optRank = SHORTS_MODE_RANK[opt.value] !== undefined ? SHORTS_MODE_RANK[opt.value] : 2;
        opt.disabled = lock.locked && optRank < curRank;
      });
    });
  }

  function parseSemverParts(ver) {
    const clean = String(ver || "").trim().replace(/^v/i, "").split("-", 1)[0];
    if (!clean) return [0, 0, 0];
    const parts = clean.split(".").map((p) => {
      const n = parseInt(p, 10);
      return Number.isFinite(n) && n >= 0 ? n : 0;
    });
    while (parts.length < 3) parts.push(0);
    return parts;
  }

  function isNewerVersion(candidate, current) {
    const a = parseSemverParts(candidate);
    const b = parseSemverParts(current);
    const len = Math.max(a.length, b.length);
    for (let i = 0; i < len; i += 1) {
      const av = a[i] || 0;
      const bv = b[i] || 0;
      if (av !== bv) return av > bv;
    }
    return false;
  }

  function renderUpdatePill() {
    if (!updatePill || !updateText || !updateBtn) return;
    const manifest = chrome.runtime && chrome.runtime.getManifest ? chrome.runtime.getManifest() : null;
    const currentVer = String((manifest && manifest.version) || "0.0.0").trim();
    const pendingVer = String(state.pendingUpdateVersion || "").trim();
    const desktopExtVer = String(
      (state.bridgeConnected && state.desktopConnected && state.desktopStatus && state.desktopStatus.extension_version) || ""
    ).trim();

    if (pendingVer) {
      updateText.textContent = tr("update_ready");
      updateBtn.textContent = tr("update_apply", { ver: pendingVer });
      updatePill.hidden = false;
      return;
    }
    if (desktopExtVer && isNewerVersion(desktopExtVer, currentVer)) {
      updateText.textContent = tr("update_synced", { ver: desktopExtVer });
      updateBtn.textContent = tr("update_reload", { ver: desktopExtVer });
      updatePill.hidden = false;
      return;
    }
    updatePill.hidden = true;
  }

  function isActiveNow() {
    if (state.pausedUntil > 0 && Date.now() >= state.pausedUntil) {
      return true;
    }
    return Boolean(state.enabled);
  }

  function formatTime(ms) {
    const d = new Date(ms);
    return d.toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" });
  }

  function formatHHMM(epochSec) {
    const d = new Date(Number(epochSec) * 1000);
    const hh = String(d.getHours()).padStart(2, "0");
    const mm = String(d.getMinutes()).padStart(2, "0");
    return hh + ":" + mm;
  }

  function formatShortDuration(sec) {
    const s = Math.max(0, Math.floor(Number(sec || 0)));
    const hrs = Math.floor(s / 3600);
    const mins = Math.floor((s % 3600) / 60);
    const rem = s % 60;
    if (hrs > 0) return hrs + "h " + mins + "m";
    if (mins > 0) return mins + "m " + rem + "s";
    return rem + "s";
  }

  function getStrictLock() {
    const g = state.desktopStatus && state.desktopStatus.guard;
    const untilEpoch = Number(g && g.strict_until_epoch ? g.strict_until_epoch : 0);
    if (g && g.strict_locked && untilEpoch > Date.now() / 1000) {
      return { locked: true, untilEpoch };
    }
    return { locked: false, untilEpoch: 0 };
  }

  function strictLockMessage(untilEpoch) {
    return tr("strict_locked_until", { time: formatHHMM(untilEpoch) });
  }

  function showNotice(msg) {
    notice.textContent = msg;
    notice.hidden = false;
  }

  function showBridgeMsg(msg, isError) {
    bridgeMsg.textContent = msg;
    bridgeMsg.className = isError ? "bridge-msg err" : "bridge-msg";
    bridgeMsg.hidden = !msg;
  }

  function describeCurrentBlock(ds) {
    if (!ds) return "";
    const blk = ds.now_block || ds.current_block;
    if (!blk) return tr("block_free");
    if (typeof blk === "string") return tr("block_now", { title: blk });
    const title = String(blk.title || blk.name || "Active block");
    if (blk.ends_in_min !== undefined) {
      return tr("block_now_left", { title, left: Math.max(0, Number(blk.ends_in_min)) + "m" });
    }
    if (blk.remaining_min !== undefined) {
      return tr("block_now_left", { title, left: Math.max(0, Number(blk.remaining_min)) + "m" });
    }
    if (blk.remaining_sec !== undefined) {
      return tr("block_now_left", { title, left: formatShortDuration(blk.remaining_sec) });
    }
    return tr("block_now", { title });
  }

  function describeNextPrayer(ds) {
    if (!ds) return "";
    const np = ds.next_anchor || ds.next_prayer;
    if (!np) return "";
    const secular = Boolean(ds.anchor_mode && ds.anchor_mode !== "prayer");
    const kBase = secular ? "anchor_next" : "prayer_next";
    const kIn = secular ? "anchor_next_in" : "prayer_next_in";
    if (typeof np === "string") return tr(kBase, { name: np, time: "" });
    const rawName = String(np.name || (secular ? "Anchor" : "Prayer"));
    const name = I18N ? I18N.prayerName(rawName) : rawName;
    const tStr = np.time ? " (" + np.time + ")" : "";
    if (np.in_min !== undefined) {
      return tr(kIn, { name, eta: Math.max(0, Number(np.in_min)) + "m", time: tStr });
    }
    if (np.eta_sec !== undefined) {
      return tr(kIn, { name, eta: formatShortDuration(np.eta_sec), time: tStr });
    }
    if (np.eta_min !== undefined) {
      return tr(kIn, { name, eta: Math.max(0, Number(np.eta_min)) + "m", time: tStr });
    }
    if (np.eta_str) {
      return tr(kIn, { name, eta: np.eta_str, time: tStr });
    }
    return tr(kBase, { name, time: tStr });
  }

  function renderDesktopSync() {
    const connected = Boolean(state.bridgeConnected && state.desktopConnected && state.desktopStatus);
    if (connected) {
      bridgeBadge.textContent = tr("sync_connected");
      bridgeBadge.className = "sync-badge sync-connected";
      syncLive.hidden = false;
      syncBlock.textContent = describeCurrentBlock(state.desktopStatus);
      const pTxt = describeNextPrayer(state.desktopStatus);
      syncPrayer.textContent = pTxt;
      syncPrayer.hidden = !pTxt;

      const fl = state.desktopStatus.focus_lock;
      if (fl && fl.active) {
        syncFocus.hidden = false;
        syncFocus.textContent = tr("sync_focus_active", { dur: formatShortDuration(fl.remaining_sec) });
      } else {
        syncFocus.hidden = true;
      }
      disconnectBtn.hidden = false;
    } else {
      bridgeBadge.textContent = tr("sync_standalone");
      bridgeBadge.className = "sync-badge sync-standalone";
      syncLive.hidden = true;
      syncFocus.hidden = true;
      disconnectBtn.hidden = !state.bridgeConnected;
    }

    if (document.activeElement !== bridgePortInput) {
      bridgePortInput.value = String(state.bridgePort || 48731);
    }
    if (document.activeElement !== bridgeTokenInput && state.bridgeToken && !bridgeTokenInput.value) {
      bridgeTokenInput.value = state.bridgeToken;
    }
  }

  function render() {
    applyI18n(state.desktopConnected ? state.desktopStatus : null, state.uiTheme);
    const active = isActiveNow();
    const lock = getStrictLock();
    const localUrges = Math.max(0, Number(state.urgesOvercome || 0));
    const desktopUrges = Number(
      state.desktopStatus && state.desktopStatus.guard && state.desktopStatus.guard.urges_defeated
        ? state.desktopStatus.guard.urges_defeated
        : 0
    );
    const displayUrges = Math.max(localUrges, desktopUrges);

    urgesBadge.textContent = tr("urges_badge", { count: displayUrges });
    modeSelect.value = state.mode;
    levelsSelect.value = String(state.calmLevels);
    if (blockActionSelect) {
      blockActionSelect.value = state.blockAction === "calm_gate" ? "calm_gate" : "close_tab";
    }

    // Disable weakening options while Desktop Strict Cooldown is active
    Array.from(modeSelect.options).forEach((opt) => {
      opt.disabled = lock.locked && state.mode === "hide_post" && opt.value === "replace_badge";
    });
    Array.from(levelsSelect.options).forEach((opt) => {
      const val = Number(opt.value || 5);
      opt.disabled = lock.locked && val < state.calmLevels;
    });

    if (lock.locked) {
      strictBanner.textContent = strictLockMessage(lock.untilEpoch);
      strictBanner.hidden = false;
    } else {
      strictBanner.hidden = true;
    }

    if (active) {
      statusCard.className = "card status-active";
      statusLabel.textContent = tr("status_active");
      statusSub.textContent =
        state.mode === "hide_post"
          ? tr("status_sub_hide")
          : tr("status_sub_shield");
      toggleBtn.className = "btn btn-warn";
      toggleBtn.textContent = lock.locked ? tr("strict_pause_locked") : tr("btn_pause_guard");
      toggleBtn.disabled = lock.locked;
    } else {
      statusCard.className = "card status-paused";
      statusLabel.textContent =
        state.pausedUntil > Date.now()
          ? tr("status_paused_until", { time: formatTime(state.pausedUntil) })
          : tr("status_paused");
      statusSub.textContent = tr("status_paused_sub");
      toggleBtn.className = "btn btn-resume";
      toggleBtn.textContent = tr("btn_resume_guard");
      toggleBtn.disabled = false;
    }

    renderShortsSection(lock);
    renderUpdatePill();
    renderDesktopSync();
  }

  function openCalmGate(params) {
    const query = new URLSearchParams(params).toString();
    const url = chrome.runtime.getURL("calm_gate.html?" + query);
    chrome.tabs.create({ url });
    window.close();
  }

  function loadState() {
    chrome.storage.local.get(STORAGE_KEYS, (items) => {
      const today = getLocalDateKey();
      const rawUsage = items.shortsUsage;
      const freshUsage = normalizeUsageForToday(rawUsage);
      const isStaleUsage = !rawUsage || typeof rawUsage !== "object" || rawUsage.date !== today;
      state = {
        enabled: items.enabled !== undefined ? Boolean(items.enabled) : true,
        mode: items.mode === "replace_badge" ? "replace_badge" : "hide_post",
        blockAction: items.blockAction === "calm_gate" ? "calm_gate" : "close_tab",
        calmLevels: Math.max(3, Math.min(7, Number(items.calmLevels || 5))),
        urgesOvercome: Math.max(0, Number(items.urgesOvercome || 0)),
        pausedUntil: Number(items.pausedUntil || 0),
        bridgeConnected: Boolean(items.bridgeConnected),
        bridgeToken: String(items.bridgeToken || ""),
        bridgePort: Number(items.bridgePort || 48731) || 48731,
        desktopStatus: items.desktopStatus || null,
        desktopConnected: Boolean(items.desktopConnected),
        uiTheme: String(items.uiTheme || "nocturnal_emerald"),
        pendingUpdateVersion: String(items.pendingUpdateVersion || "").trim(),
        shortsConfig: normalizeShortsConfig(items.shortsConfig),
        shortsUsage: freshUsage,
      };
      if (isStaleUsage) {
        chrome.storage.local.set({ shortsUsage: freshUsage });
      }
      render();
    });
  }

  function prefillFromLocalConfig() {
    try {
      const cfgUrl = chrome.runtime.getURL("local_config.json");
      fetch(cfgUrl)
        .then((res) => (res && res.ok ? res.json() : null))
        .then((cfg) => {
          if (!cfg || typeof cfg !== "object") return;
          if (!String(bridgeTokenInput.value || "").trim() && typeof cfg.bridge_token === "string" && cfg.bridge_token.trim()) {
            bridgeTokenInput.value = cfg.bridge_token.trim();
          }
          const p = Number(cfg.bridge_port || 0);
          if (Number.isInteger(p) && p >= 1024 && p <= 65535) {
            bridgePortInput.value = String(p);
          }
        })
        .catch(() => {
          // Absent in store builds — ignore silently
        });
    } catch (_err) {
      // Ignore environments without local_config.json
    }
  }

  function verifyAndSaveBridge(token, port) {
    showBridgeMsg(tr("sync_verifying"), false);
    connectBtn.disabled = true;
    const controller = new AbortController();
    const timeoutId = setTimeout(() => controller.abort(), 3500);
    fetch("http://127.0.0.1:" + port + "/api/v1/status", {
      method: "GET",
      headers: { "X-Bridge-Token": token },
      signal: controller.signal,
    })
      .then((res) => {
        if (res.status === 401) throw new Error(tr("sync_err_401"));
        if (res.status === 403) throw new Error(tr("sync_err_403"));
        if (!res.ok) throw new Error(tr("sync_err_http", { status: res.status }));
        return res.json();
      })
      .then((data) => {
        state.bridgeConnected = true;
        state.bridgeToken = token;
        state.bridgePort = port;
        state.desktopStatus = data;
        state.desktopConnected = true;
        if (data && typeof data.theme === "string" && data.theme) {
          state.uiTheme = data.theme;
        }
        pairDetails.open = false;
        showBridgeMsg(tr("sync_ok"), false);
        render();

        const syncPayload = {
          bridgeConnected: true,
          bridgeToken: token,
          bridgePort: port,
          desktopStatus: data,
          desktopConnected: true,
        };
        if (data && typeof data.theme === "string" && data.theme) {
          syncPayload.uiTheme = data.theme;
        }
        chrome.storage.local.set(
          syncPayload,
          () => {
            try {
              if (chrome.runtime && chrome.runtime.sendMessage) {
                chrome.runtime.sendMessage({ type: "BRIDGE_POLL_NOW" }, () => {
                  void chrome.runtime.lastError;
                });
              }
            } catch (_err) {
              // Ignore messaging failures if worker is restarting
            }
          }
        );
      })
      .catch((err) => {
        const rawMsg = String((err && err.message) || "");
        const isKnown =
          rawMsg === tr("sync_err_401") ||
          rawMsg === tr("sync_err_403") ||
          rawMsg.indexOf("HTTP ") !== -1;
        const msg = isKnown
          ? rawMsg
          : tr("sync_err_reach", { port });
        showBridgeMsg(msg, true);
      })
      .finally(() => {
        clearTimeout(timeoutId);
        connectBtn.disabled = false;
      });
  }

  connectBtn.addEventListener("click", () => {
    const token = String(bridgeTokenInput.value || "").trim();
    const port = Number(bridgePortInput.value || 48731);
    if (!token) {
      showBridgeMsg(tr("sync_err_token"), true);
      return;
    }
    if (!Number.isInteger(port) || port < 1024 || port > 65535) {
      showBridgeMsg(tr("sync_err_port"), true);
      return;
    }

    const reqPayload = {
      permissions: ["tabs"],
      origins: ["http://127.0.0.1/*"],
    };

    if (chrome.permissions && typeof chrome.permissions.request === "function") {
      let settled = false;
      const finishPermission = (granted, errMsg) => {
        if (settled) return;
        settled = true;
        if (errMsg) {
          showBridgeMsg(errMsg, true);
          return;
        }
        if (!granted) {
          showBridgeMsg(tr("sync_err_perm"), true);
          return;
        }
        verifyAndSaveBridge(token, port);
      };

      try {
        // Call synchronously inside click handler before any await/storage lookup to preserve user gesture.
        const maybePromise = chrome.permissions.request(reqPayload, (granted) => {
          if (chrome.runtime && chrome.runtime.lastError) {
            finishPermission(false, chrome.runtime.lastError.message || tr("sync_err_perm"));
            return;
          }
          finishPermission(Boolean(granted));
        });
        if (maybePromise && typeof maybePromise.then === "function") {
          maybePromise
            .then((granted) => finishPermission(Boolean(granted)))
            .catch(() => finishPermission(false, tr("sync_err_perm")));
        }
      } catch (_err) {
        finishPermission(false, tr("sync_err_perm"));
      }
    } else {
      verifyAndSaveBridge(token, port);
    }
  });

  disconnectBtn.addEventListener("click", () => {
    chrome.storage.local.set(
      {
        bridgeConnected: false,
        bridgeToken: "",
        desktopStatus: null,
        desktopConnected: false,
      },
      () => {
        bridgeTokenInput.value = "";
        showBridgeMsg(tr("sync_disconnected"), false);
        loadState();
      }
    );
  });

  modeSelect.addEventListener("change", () => {
    const nextMode = modeSelect.value;
    if (nextMode === state.mode) return;

    // Switching to stricter mode (replace_badge -> hide_post) takes effect immediately
    if (state.mode === "replace_badge" && nextMode === "hide_post") {
      state.mode = nextMode;
      chrome.storage.local.set({ mode: nextMode }, () => {
        render();
        showNotice(tr("notice_hide"));
      });
      return;
    }

    const lock = getStrictLock();
    if (lock.locked) {
      modeSelect.value = state.mode;
      showNotice(strictLockMessage(lock.untilEpoch));
      return;
    }

    // Weakening mode requires Calm Gate
    modeSelect.value = state.mode;
    openCalmGate({ action: "mode", value: nextMode });
  });

  levelsSelect.addEventListener("change", () => {
    const nextLevels = Math.max(3, Math.min(7, Number(levelsSelect.value || 5)));
    if (nextLevels === state.calmLevels) return;

    // Raising levels takes effect immediately
    if (nextLevels > state.calmLevels) {
      state.calmLevels = nextLevels;
      chrome.storage.local.set({ calmLevels: nextLevels }, () => {
        render();
        showNotice(tr("notice_levels", { n: nextLevels }));
      });
      return;
    }

    const lock = getStrictLock();
    if (lock.locked) {
      levelsSelect.value = String(state.calmLevels);
      showNotice(strictLockMessage(lock.untilEpoch));
      return;
    }

    // Lowering levels requires Calm Gate
    levelsSelect.value = String(state.calmLevels);
    openCalmGate({ action: "levels", value: String(nextLevels) });
  });

  if (blockActionSelect) {
    blockActionSelect.addEventListener("change", () => {
      const nextAction = blockActionSelect.value === "calm_gate" ? "calm_gate" : "close_tab";
      if (nextAction === state.blockAction) return;
      state.blockAction = nextAction;
      chrome.storage.local.set({ blockAction: nextAction }, () => {
        render();
        showNotice(
          tr(nextAction === "close_tab" ? "notice_block_action_close" : "notice_block_action_calm")
        );
      });
    });
  }

  if (shortsBudgetSelect) {
    shortsBudgetSelect.addEventListener("change", () => {
      const sc = normalizeShortsConfig(state.shortsConfig);
      const nextBudget = Math.max(5, Math.min(60, Number(shortsBudgetSelect.value || 15)));
      if (nextBudget === sc.dailyBudgetMin) return;

      // Lowering daily budget tightens protection immediately
      if (nextBudget < sc.dailyBudgetMin) {
        sc.dailyBudgetMin = nextBudget;
        state.shortsConfig = sc;
        chrome.storage.local.set({ shortsConfig: sc }, () => {
          render();
          showNotice(tr("notice_budget", { n: nextBudget }));
        });
        return;
      }

      const lock = getStrictLock();
      if (lock.locked) {
        shortsBudgetSelect.value = String(sc.dailyBudgetMin);
        showNotice(strictLockMessage(lock.untilEpoch));
        return;
      }

      shortsBudgetSelect.value = String(sc.dailyBudgetMin);
      openCalmGate({ action: "shorts_budget", value: String(nextBudget) });
    });
  }

  Object.keys(shortsSelects).forEach((platformKey) => {
    const sel = shortsSelects[platformKey];
    if (!sel) return;
    sel.addEventListener("change", () => {
      const sc = normalizeShortsConfig(state.shortsConfig);
      const curMode = sc[platformKey] || "hide";
      const nextMode = sel.value;
      if (nextMode === curMode) return;
      if (nextMode !== "hide" && nextMode !== "budget" && nextMode !== "off") return;

      const curRank = SHORTS_MODE_RANK[curMode] !== undefined ? SHORTS_MODE_RANK[curMode] : 2;
      const nextRank = SHORTS_MODE_RANK[nextMode] !== undefined ? SHORTS_MODE_RANK[nextMode] : 2;

      // Tightening (off -> budget -> hide) applies immediately
      if (nextRank > curRank) {
        sc[platformKey] = nextMode;
        state.shortsConfig = sc;
        chrome.storage.local.set({ shortsConfig: sc }, () => {
          render();
          const mTxt = tr("shorts_opt_" + nextMode);
          showNotice(tr("notice_platform", { platform: SHORTS_PLATFORM_LABELS[platformKey] || platformKey, mode: mTxt }));
        });
        return;
      }

      const lock = getStrictLock();
      if (lock.locked) {
        sel.value = curMode;
        showNotice(strictLockMessage(lock.untilEpoch));
        return;
      }

      sel.value = curMode;
      openCalmGate({ action: "shorts_mode", platform: platformKey, value: nextMode });
    });
  });

  toggleBtn.addEventListener("click", () => {
    if (!isActiveNow()) {
      chrome.alarms.clear("resume_x_guard");
      state.enabled = true;
      state.pausedUntil = 0;
      chrome.storage.local.set({ enabled: true, pausedUntil: 0 }, () => {
        render();
        showNotice(tr("notice_resumed"));
      });
      return;
    }
    const lock = getStrictLock();
    if (lock.locked) {
      showNotice(strictLockMessage(lock.untilEpoch));
      return;
    }
    openCalmGate({ action: "pause" });
  });

  if (updateBtn) {
    updateBtn.addEventListener("click", () => {
      updateBtn.disabled = true;
      chrome.storage.local.set({ pendingUpdateVersion: "" }, () => {
        if (chrome.runtime && chrome.runtime.reload) {
          chrome.runtime.reload();
        }
      });
    });
  }

  if (themeSelect) {
    themeSelect.addEventListener("change", () => {
      const nextTheme = themeSelect.value;
      state.uiTheme = nextTheme;
      if (THEME) THEME.applyTheme(nextTheme);
      chrome.storage.local.set({ uiTheme: nextTheme });
    });
  }

  previewBtn.addEventListener("click", () => {
    openCalmGate({ action: "preview" });
  });

  chrome.storage.onChanged.addListener((_changes, areaName) => {
    if (areaName !== "local") return;
    loadState();
  });

  prefillFromLocalConfig();
  loadState();
})();
"""


def build_x_guard_calm_gate_html() -> str:
    """Return strict MV3 CSP-compliant full-tab Calm Gate HTML."""
    return """<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="utf-8">
  <title data-i18n="cg_page_title">Miqat Calm Gate — Take a Moment</title>
  <link rel="stylesheet" href="calm_gate.css">
</head>
<body>
  <main class="shell">
    <header class="topbar">
      <div class="title" data-i18n="cg_topbar">Miqat Calm Gate — Cool-Down</div>
      <button id="muteBtn" class="mute-btn" type="button" data-i18n="cg_sound_on">Sound On</button>
    </header>

    <div id="strictBanner" class="strict-banner" hidden></div>

    <section id="stageIntro" class="card stage">
      <div class="intro-icon">🌿</div>
      <h1 data-i18n="cg_intro_h1">Pause before changing protection</h1>
      <p id="introDesc" class="muted" data-i18n="cg_intro_default">
        Take two slow breaths and complete a gentle color-and-sound echo before deciding.
      </p>
      <button id="beginBtn" class="btn btn-primary" type="button" data-i18n="cg_begin">Begin Cool-Down</button>
    </section>

    <section id="stageBreath" class="card stage" hidden>
      <div id="breathHint" class="stage-sub" data-i18n="cg_breath_hint">Follow the glowing circle gently</div>
      <div class="breath-wrap">
        <div id="breathOrb" class="breath-orb">
          <div class="breath-copy">
            <div id="breathPhase" class="breath-phase" data-i18n="cg_inhale">Inhale</div>
            <div id="breathMeta" class="breath-meta">4s • Breath 1 of 2</div>
          </div>
        </div>
      </div>
      <div id="pausedBanner1" class="paused-note" data-i18n="cg_paused_tab" hidden>Paused while this tab is hidden — return here to continue.</div>
    </section>

    <section id="stageEcho" class="card stage" hidden>
      <div id="levelTitle" class="level-title">Level 1 of 5</div>
      <div id="levelDots" class="level-dots"></div>
      <div id="echoStatus" class="stage-sub" data-i18n="cg_watch">Watch and listen carefully...</div>
      <div class="pad-row pad-row-top">
        <button class="pad" data-pad="0" type="button" data-i18n="cg_pad_0">Ocean Teal</button>
        <button class="pad" data-pad="1" type="button" data-i18n="cg_pad_1">Sage Green</button>
        <button class="pad" data-pad="2" type="button" data-i18n="cg_pad_2">Twilight Indigo</button>
      </div>
      <div class="pad-row pad-row-bot">
        <button class="pad" data-pad="3" type="button" data-i18n="cg_pad_3">Warm Amber</button>
        <button class="pad" data-pad="4" type="button" data-i18n="cg_pad_4">Dusty Plum</button>
      </div>
      <div id="pausedBanner2" class="paused-note" data-i18n="cg_paused_short" hidden>Paused while this tab is hidden.</div>
    </section>

    <section id="stageDone" class="card stage" hidden>
      <div class="intro-icon">🌿</div>
      <h1 data-i18n="cg_done_h1">Your mind is clear. You're back in control.</h1>
      <p class="muted" data-i18n="cg_done_sub">
        You paused, breathed, and stayed intentional. What do you want to do next?
      </p>
      <button id="keepBtn" class="btn btn-keep" type="button" data-i18n="cg_keep">🛡️ Keep Guard On — I'm Good</button>
      <div class="secondary-actions">
        <button id="unlockPauseBtn" class="btn btn-muted" type="button" disabled>Pause Guard for 15 min (5s)</button>
        <button id="applyChangeBtn" class="btn btn-muted" type="button" disabled hidden>Apply Requested Change (5s)</button>
      </div>
    </section>

    <footer class="foot">
      <button id="cancelLink" class="link-btn" type="button" data-i18n="cg_cancel">Close tab &amp; keep guard active</button>
    </footer>
  </main>
  <script src="ext_i18n.js"></script>
  <script src="calm_gate.js"></script>
</body>
</html>
"""


def build_x_guard_calm_gate_css() -> str:
    """Return theme-aware low-stimulation stylesheet for the full-tab Calm Gate."""
    return build_x_guard_theme_vars_css() + """* {
  box-sizing: border-box;
  margin: 0;
  padding: 0;
}

body {
  min-height: 100vh;
  background: radial-gradient(circle at top, var(--mq-sidebar) 0%, var(--mq-bg) 65%);
  color: var(--mq-text);
  font-family: "Noto Sans", "Inter", system-ui, -apple-system, sans-serif;
  display: flex;
  align-items: center;
  justify-content: center;
  padding: 20px;
}

.shell {
  width: 100%;
  max-width: 620px;
  display: flex;
  flex-direction: column;
  gap: 14px;
}

.topbar {
  display: flex;
  align-items: center;
  justify-content: space-between;
}

.title {
  font-size: 18px;
  font-weight: 800;
  color: var(--mq-primary);
}

.mute-btn {
  background: var(--mq-surface);
  border: 1px solid var(--mq-border-strong);
  color: var(--mq-text);
  border-radius: 8px;
  padding: 5px 12px;
  font-size: 12px;
  font-weight: 600;
  cursor: pointer;
}

.mute-btn:hover {
  filter: brightness(1.08);
}

.strict-banner {
  background: var(--mq-warn-soft);
  border: 1px solid var(--mq-warn);
  color: var(--mq-warn-text);
  border-radius: 10px;
  padding: 10px 14px;
  font-size: 13px;
  font-weight: 700;
  text-align: center;
}

.strict-banner[hidden] {
  display: none;
}

.card {
  background: var(--mq-card);
  border: 1px solid var(--mq-border);
  border-radius: 14px;
  padding: 28px 24px;
  box-shadow: 0 18px 40px var(--mq-shadow);
}

.stage {
  display: flex;
  flex-direction: column;
  align-items: center;
  text-align: center;
  gap: 16px;
}

.stage[hidden] {
  display: none;
}

.intro-icon {
  font-size: 42px;
}

h1 {
  font-size: 21px;
  font-weight: 800;
  color: var(--mq-text);
}

.muted {
  color: var(--mq-text-sec);
  font-size: 14px;
  max-width: 440px;
  line-height: 1.5;
}

.stage-sub {
  color: var(--mq-text-sec);
  font-size: 14px;
}

.breath-wrap {
  width: 260px;
  height: 260px;
  display: flex;
  align-items: center;
  justify-content: center;
}

.breath-orb {
  width: 220px;
  height: 220px;
  border-radius: 50%;
  background: radial-gradient(circle, var(--mq-accent) 0%, var(--mq-float-bg) 62%, var(--mq-sidebar) 100%);
  box-shadow: 0 0 42px var(--mq-accent-soft), 0 0 85px var(--mq-primary-soft);
  border: 1.5px solid var(--mq-accent-border);
  display: flex;
  align-items: center;
  justify-content: center;
  transform: scale(0.45);
  will-change: transform;
}

.breath-copy {
  pointer-events: none;
}

.breath-phase {
  font-size: 22px;
  font-weight: 800;
  color: var(--mq-text);
}

.breath-meta {
  font-size: 13px;
  color: var(--mq-text-sec);
  margin-top: 4px;
}

.level-title {
  font-size: 16px;
  font-weight: 700;
  color: var(--mq-primary);
}

.level-dots {
  font-size: 18px;
  letter-spacing: 8px;
  color: var(--mq-accent);
}

.pad-row {
  display: flex;
  justify-content: center;
  gap: 14px;
  width: 100%;
  flex-wrap: wrap;
}

.pad {
  flex: 1 1 140px;
  max-width: 170px;
  height: 92px;
  border-radius: 16px;
  border: 1px solid rgba(255, 255, 255, 0.14);
  color: #eef6f5;
  font-size: 13.5px;
  font-weight: 700;
  cursor: pointer;
  transition: transform 0.18s ease, box-shadow 0.2s ease, background-color 0.2s ease, border-color 0.2s ease;
}

.pad[data-pad="0"] { background: #1f6f78; }
.pad[data-pad="1"] { background: #2d6a4f; }
.pad[data-pad="2"] { background: #3b4c8b; }
.pad[data-pad="3"] { background: #9c6b30; }
.pad[data-pad="4"] { background: #6b4c7a; }

.pad[data-pad="0"].glow { background: #38b2ac; border-color: #f8fafc; color: #0e131b; box-shadow: 0 0 28px rgba(56, 178, 172, 0.72); transform: scale(1.04); }
.pad[data-pad="1"].glow { background: #52b788; border-color: #f8fafc; color: #0e131b; box-shadow: 0 0 28px rgba(82, 183, 136, 0.72); transform: scale(1.04); }
.pad[data-pad="2"].glow { background: #6c83d6; border-color: #f8fafc; color: #0e131b; box-shadow: 0 0 28px rgba(108, 131, 214, 0.72); transform: scale(1.04); }
.pad[data-pad="3"].glow { background: #e0a458; border-color: #f8fafc; color: #0e131b; box-shadow: 0 0 28px rgba(224, 164, 88, 0.72); transform: scale(1.04); }
.pad[data-pad="4"].glow { background: #a97ec2; border-color: #f8fafc; color: #0e131b; box-shadow: 0 0 28px rgba(169, 126, 194, 0.72); transform: scale(1.04); }

.pad:disabled {
  cursor: default;
}

.paused-note {
  background: var(--mq-warn-soft);
  border: 1px solid var(--mq-warn);
  color: var(--mq-warn-text);
  border-radius: 8px;
  padding: 6px 12px;
  font-size: 12px;
}

.paused-note[hidden] {
  display: none;
}

.btn {
  border-radius: 10px;
  font-weight: 800;
  cursor: pointer;
  border: none;
  padding: 12px 22px;
  font-size: 14px;
}

.btn-primary {
  background: var(--mq-primary);
  color: var(--mq-on-primary);
  border: 1px solid var(--mq-primary);
}

.btn-primary:hover {
  filter: brightness(1.06);
}

.btn-keep {
  width: 100%;
  background: var(--mq-float-bg);
  color: var(--mq-info-text);
  border: 1.5px solid var(--mq-accent);
  font-size: 15.5px;
  padding: 14px 20px;
}

.btn-keep:hover {
  filter: brightness(1.08);
}

.secondary-actions {
  display: flex;
  gap: 10px;
  flex-wrap: wrap;
  justify-content: center;
}

.btn-muted {
  background: var(--mq-surface);
  border: 1px solid var(--mq-border-strong);
  color: var(--mq-text-sec);
  font-size: 12.5px;
  font-weight: 600;
  padding: 8px 14px;
}

.btn-muted:hover:enabled {
  color: var(--mq-text);
  filter: brightness(1.06);
}

.btn-muted:disabled {
  opacity: 0.55;
  cursor: not-allowed;
}

.foot {
  text-align: center;
}

.link-btn {
  background: transparent;
  border: none;
  color: var(--mq-text-muted);
  font-size: 12px;
  cursor: pointer;
}

.link-btn:hover {
  color: var(--mq-text);
}
"""


def build_x_guard_calm_gate_js() -> str:
    """Return Web Audio API Calm Gate controller (pauses on tab blur, MV3 CSP-safe)."""
    return """// Generated by Miqat Guard (Miqat Layer 3)
(function () {
  "use strict";

  const I18N = window.MiqatI18n;
  function tr(key, vars) {
    return I18N ? I18N.t(key, vars) : key;
  }
  function updateIntroDescription() {
    if (!introDesc) return;
    if (ACTION === "mode") {
      introDesc.textContent = tr("cg_intro_mode");
    } else if (ACTION === "levels") {
      introDesc.textContent = tr("cg_intro_levels");
    } else if (ACTION === "shorts_mode") {
      const pName = SHORTS_PLATFORM_LABELS[PLATFORM] || PLATFORM || "Short-form video";
      const mName = tr("shorts_opt_" + (VALUE || "budget"));
      introDesc.textContent = tr("cg_intro_shorts_mode", { platform: pName, mode: mName });
    } else if (ACTION === "shorts_budget") {
      introDesc.textContent = tr("cg_intro_shorts_budget", { mins: VALUE });
    } else if (ACTION === "shorts_extend") {
      introDesc.textContent = tr("cg_intro_shorts_extend", { mins: MINUTES });
    } else if (ACTION === "preview") {
      introDesc.textContent = tr("cg_intro_preview");
    } else {
      introDesc.textContent = tr("cg_intro_default");
    }
  }
  const THEME = window.MiqatTheme;
  let savedUiTheme = "nocturnal_emerald";
  function applyI18n(ds) {
    if (THEME) THEME.applyTheme(THEME.resolveTheme(ds, savedUiTheme));
    if (!I18N) return;
    I18N.setLang(I18N.resolveLang(ds), true);
    document.title = I18N.t("cg_page_title");
    I18N.applyDom();
    if (muteBtn) muteBtn.textContent = muted ? tr("cg_muted") : tr("cg_sound_on");
    updateIntroDescription();
  }

  const params = new URLSearchParams(window.location.search);
  const ACTION = params.get("action") || "pause";
  const VALUE = params.get("value") || "";
  const PLATFORM = params.get("platform") || "";
  const MINUTES = Math.max(1, Math.min(60, Math.floor(Number(params.get("minutes") || 10) || 10)));

  const SHORTS_PLATFORM_LABELS = {
    youtube_shorts: "YouTube Shorts",
    instagram_reels: "Instagram Reels",
    tiktok: "TikTok",
    facebook_reels: "Facebook Reels",
  };
  const SHORTS_MODE_LABELS = {
    hide: "Hide",
    budget: "Budget",
    off: "Off",
  };
  const DEFAULT_SHORTS_CONFIG = {
    youtube_shorts: "hide",
    instagram_reels: "hide",
    tiktok: "hide",
    facebook_reels: "hide",
    dailyBudgetMin: 15,
  };
  const DEFAULT_SHORTS_USAGE = {
    date: "",
    youtube_shorts: 0,
    instagram_reels: 0,
    tiktok: 0,
    facebook_reels: 0,
    bonusMin: 0,
  };

  function isShortsAction() {
    return ACTION === "shorts_mode" || ACTION === "shorts_budget" || ACTION === "shorts_extend";
  }

  function isChangeAction() {
    return ACTION === "mode" || ACTION === "levels" || isShortsAction();
  }

  function getLocalDateKey() {
    const d = new Date();
    return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`;
  }

  function normalizeUsageForToday(usage) {
    const today = getLocalDateKey();
    if (!usage || typeof usage !== "object" || usage.date !== today) {
      return {
        date: today,
        youtube_shorts: 0,
        instagram_reels: 0,
        tiktok: 0,
        facebook_reels: 0,
        bonusMin: 0,
        blockedToday: 0,
      };
    }
    return {
      date: today,
      youtube_shorts: Math.max(0, Math.floor(Number(usage.youtube_shorts || 0) || 0)),
      instagram_reels: Math.max(0, Math.floor(Number(usage.instagram_reels || 0) || 0)),
      tiktok: Math.max(0, Math.floor(Number(usage.tiktok || 0) || 0)),
      facebook_reels: Math.max(0, Math.floor(Number(usage.facebook_reels || 0) || 0)),
      bonusMin: Math.max(0, Math.floor(Number(usage.bonusMin || 0) || 0)),
      blockedToday: Math.max(0, Math.floor(Number(usage.blockedToday || 0) || 0)),
    };
  }

  function todayKey() {
    return getLocalDateKey();
  }

  function isCurfewBlockingExtend() {
    if (ACTION !== "shorts_extend" || !desktopStatus) return false;
    const sp = desktopStatus.shorts_policy || {};
    const focusCurfew = Boolean(
      desktopStatus.focus_lock &&
        desktopStatus.focus_lock.active === true &&
        sp.block_during_focus !== false
    );
    const prayerCurfew = Boolean(
      desktopStatus.prayer_curfew_active === true &&
        sp.block_before_prayer !== false
    );
    return focusCurfew || prayerCurfew;
  }

  function getApplyActionLabel() {
    if (ACTION === "mode") return tr("cg_apply_mode");
    if (ACTION === "levels") return tr("cg_apply_levels", { n: VALUE });
    if (ACTION === "shorts_mode") {
      const pName = SHORTS_PLATFORM_LABELS[PLATFORM] || PLATFORM || "Platform";
      const mName = tr("shorts_opt_" + (VALUE || "budget"));
      return tr("cg_apply_shorts_mode", { platform: pName, mode: mName });
    }
    if (ACTION === "shorts_budget") {
      return tr("cg_apply_shorts_budget", { mins: VALUE });
    }
    if (ACTION === "shorts_extend") {
      return tr("cg_apply_shorts_extend", { mins: MINUTES });
    }
    return tr("cg_apply_default");
  }

  const PAD_FREQS = [261.63, 293.66, 329.63, 392.00, 440.00];
  const INHALE_SEC = 4.0;
  const HOLD_SEC = 2.0;
  const EXHALE_SEC = 6.0;
  const CYCLE_SEC = INHALE_SEC + HOLD_SEC + EXHALE_SEC;
  const TOTAL_CYCLES = 2;
  const PLAYBACK_GLOW_MS = 700;
  const PLAYBACK_GAP_MS = 250;
  const CHECKPOINT_WAIT_SEC = 5;

  const stageIntro = document.getElementById("stageIntro");
  const stageBreath = document.getElementById("stageBreath");
  const stageEcho = document.getElementById("stageEcho");
  const stageDone = document.getElementById("stageDone");
  const introDesc = document.getElementById("introDesc");
  const beginBtn = document.getElementById("beginBtn");
  const muteBtn = document.getElementById("muteBtn");
  const breathOrb = document.getElementById("breathOrb");
  const breathPhase = document.getElementById("breathPhase");
  const breathMeta = document.getElementById("breathMeta");
  const pausedBanner1 = document.getElementById("pausedBanner1");
  const pausedBanner2 = document.getElementById("pausedBanner2");
  const levelTitle = document.getElementById("levelTitle");
  const levelDots = document.getElementById("levelDots");
  const echoStatus = document.getElementById("echoStatus");
  const keepBtn = document.getElementById("keepBtn");
  const unlockPauseBtn = document.getElementById("unlockPauseBtn");
  const applyChangeBtn = document.getElementById("applyChangeBtn");
  const cancelLink = document.getElementById("cancelLink");
  const strictBanner = document.getElementById("strictBanner");
  const pads = Array.from(document.querySelectorAll(".pad"));

  let audioCtx = null;
  let muted = false;
  let totalLevels = 5;
  let desktopStatus = null;
  let bridgeConnected = false;
  let bridgeToken = "";
  let bridgePort = 48731;
  let currentStage = "intro";
  let currentLevel = 1;
  let sequence = [];
  let inputPos = 0;
  let inputLocked = true;

  let breathElapsed = 0;
  let breathLastTs = null;
  let breathRaf = null;

  let playbackIdx = 0;
  let playbackTimer = null;
  let checkpointLeft = CHECKPOINT_WAIT_SEC;
  let checkpointTimer = null;

  function ensureAudio() {
    if (!audioCtx) {
      const Ctx = window.AudioContext || window.webkitAudioContext;
      if (Ctx) audioCtx = new Ctx();
    }
    if (audioCtx && audioCtx.state === "suspended") {
      audioCtx.resume().catch(() => {});
    }
  }

  function playBellTone(freq) {
    if (muted || !audioCtx) return;
    const now = audioCtx.currentTime;
    const master = audioCtx.createGain();
    master.gain.setValueAtTime(0.0001, now);
    master.gain.linearRampToValueAtTime(0.24, now + 0.035);
    master.gain.exponentialRampToValueAtTime(0.0008, now + 0.935);
    master.connect(audioCtx.destination);

    // Dual slightly detuned sine oscillators for warm pad texture
    const oscA = audioCtx.createOscillator();
    oscA.type = "sine";
    oscA.frequency.setValueAtTime(freq, now);
    oscA.detune.setValueAtTime(-3, now);
    oscA.connect(master);

    const oscB = audioCtx.createOscillator();
    oscB.type = "sine";
    oscB.frequency.setValueAtTime(freq, now);
    oscB.detune.setValueAtTime(3, now);
    oscB.connect(master);

    // Subtle octave harmonic at 0.15 gain
    const oscOct = audioCtx.createOscillator();
    const octGain = audioCtx.createGain();
    oscOct.type = "sine";
    oscOct.frequency.setValueAtTime(freq * 2, now);
    octGain.gain.setValueAtTime(0.15, now);
    oscOct.connect(octGain);
    octGain.connect(master);

    oscA.start(now);
    oscB.start(now);
    oscOct.start(now);
    oscA.stop(now + 1.0);
    oscB.stop(now + 1.0);
    oscOct.stop(now + 1.0);
  }

  function playResetTone() {
    if (muted || !audioCtx) return;
    const now = audioCtx.currentTime;
    const gain = audioCtx.createGain();
    gain.gain.setValueAtTime(0.0001, now);
    gain.gain.linearRampToValueAtTime(0.2, now + 0.02);
    gain.gain.exponentialRampToValueAtTime(0.0008, now + 0.55);
    gain.connect(audioCtx.destination);

    const osc = audioCtx.createOscillator();
    osc.type = "sine";
    osc.frequency.setValueAtTime(174, now);
    osc.connect(gain);
    osc.start(now);
    osc.stop(now + 0.6);
  }

  function playCompletionChord() {
    if (muted || !audioCtx) return;
    [261.63, 329.63, 392.00].forEach((freq, idx) => {
      setTimeout(() => playBellTone(freq), idx * 140);
    });
  }

  function showStage(name) {
    currentStage = name;
    stageIntro.hidden = name !== "intro";
    stageBreath.hidden = name !== "breath";
    stageEcho.hidden = name !== "echo";
    stageDone.hidden = name !== "done";
  }

  function setPadsLocked(locked) {
    inputLocked = locked;
    pads.forEach((p) => {
      p.disabled = locked;
    });
  }

  function clearGlow() {
    pads.forEach((p) => p.classList.remove("glow"));
  }

  function isVisible() {
    return document.visibilityState === "visible";
  }

  function updatePauseBanners() {
    const hidden = !isVisible();
    pausedBanner1.hidden = !hidden;
    pausedBanner2.hidden = !hidden;
  }

  // Stage 1: Breath Anchor (2 cycles, ~24s)
  function startBreathStage() {
    showStage("breath");
    breathElapsed = 0;
    breathLastTs = null;
    breathRaf = requestAnimationFrame(stepBreath);
  }

  function stepBreath(ts) {
    if (currentStage !== "breath") return;
    if (!isVisible()) {
      breathLastTs = null;
      updatePauseBanners();
      breathRaf = requestAnimationFrame(stepBreath);
      return;
    }
    updatePauseBanners();
    if (breathLastTs !== null) {
      breathElapsed += Math.min(0.1, (ts - breathLastTs) / 1000);
    }
    breathLastTs = ts;

    const totalDur = TOTAL_CYCLES * CYCLE_SEC;
    if (breathElapsed >= totalDur) {
      startEchoStage();
      return;
    }

    const cycleIdx = Math.floor(breathElapsed / CYCLE_SEC);
    const inCycle = breathElapsed % CYCLE_SEC;
    let scale = 0.45;
    let label = "Inhale";
    let left = Math.ceil(INHALE_SEC - inCycle);

    if (inCycle < INHALE_SEC) {
      const p = inCycle / INHALE_SEC;
      scale = 0.45 + 0.52 * (0.5 * (1 - Math.cos(Math.PI * p)));
      label = tr("cg_inhale");
      left = Math.max(1, Math.ceil(INHALE_SEC - inCycle));
    } else if (inCycle < INHALE_SEC + HOLD_SEC) {
      scale = 0.97;
      label = tr("cg_hold");
      left = Math.max(1, Math.ceil(INHALE_SEC + HOLD_SEC - inCycle));
    } else {
      const ex = inCycle - (INHALE_SEC + HOLD_SEC);
      const p = ex / EXHALE_SEC;
      scale = 0.97 - 0.52 * (0.5 * (1 - Math.cos(Math.PI * p)));
      label = tr("cg_exhale");
      left = Math.max(1, Math.ceil(EXHALE_SEC - ex));
    }

    breathOrb.style.transform = "scale(" + scale.toFixed(3) + ")";
    breathPhase.textContent = label;
    breathMeta.textContent = tr("cg_breath_meta", { left, idx: cycleIdx + 1, total: TOTAL_CYCLES });
    breathRaf = requestAnimationFrame(stepBreath);
  }

  // Stage 2: Slow Color-Tone Echo
  function generateSequence(len) {
    const out = [];
    for (let i = 0; i < len; i++) {
      const choices = [0, 1, 2, 3, 4].filter(
        (c) => !(out.length >= 2 && out[out.length - 1] === c && out[out.length - 2] === c)
      );
      out.push(choices[Math.floor(Math.random() * choices.length)]);
    }
    return out;
  }

  function updateLevelUI() {
    levelTitle.textContent = tr("cg_level", { cur: currentLevel, total: totalLevels });
    const dots = [];
    for (let i = 1; i <= totalLevels; i++) {
      if (i < currentLevel) dots.push("●");
      else if (i === currentLevel) dots.push("◉");
      else dots.push("○");
    }
    levelDots.textContent = dots.join(" ");
  }

  function startEchoStage() {
    if (breathRaf) cancelAnimationFrame(breathRaf);
    showStage("echo");
    currentLevel = 1;
    startLevel(1);
  }

  function startLevel(lvl) {
    currentLevel = lvl;
    sequence = generateSequence(lvl + 2);
    inputPos = 0;
    updateLevelUI();
    beginPlayback(tr("cg_watch"));
  }

  function beginPlayback(msg) {
    clearTimeout(playbackTimer);
    clearGlow();
    setPadsLocked(true);
    playbackIdx = 0;
    inputPos = 0;
    echoStatus.style.color = "#cbd5e1";
    echoStatus.textContent = msg;
    playbackTimer = setTimeout(playbackOn, 450);
  }

  function playbackOn() {
    if (currentStage !== "echo") return;
    if (!isVisible()) {
      updatePauseBanners();
      playbackTimer = setTimeout(playbackOn, 300);
      return;
    }
    updatePauseBanners();
    if (playbackIdx >= sequence.length) {
      setPadsLocked(false);
      echoStatus.style.color = "#9bd3ce";
      echoStatus.textContent = tr("cg_your_turn", { count: sequence.length });
      return;
    }
    const padIdx = sequence[playbackIdx];
    pads[padIdx].classList.add("glow");
    playBellTone(PAD_FREQS[padIdx]);
    playbackTimer = setTimeout(playbackOff, PLAYBACK_GLOW_MS);
  }

  function playbackOff() {
    clearGlow();
    playbackIdx += 1;
    playbackTimer = setTimeout(playbackOn, PLAYBACK_GAP_MS);
  }

  pads.forEach((pad) => {
    pad.addEventListener("click", () => {
      if (inputLocked || currentStage !== "echo") return;
      const idx = Number(pad.dataset.pad);
      clearGlow();
      pad.classList.add("glow");
      playBellTone(PAD_FREQS[idx]);
      setTimeout(() => pad.classList.remove("glow"), 260);

      if (idx !== sequence[inputPos]) {
        playResetTone();
        echoStatus.style.color = "#e0a458";
        echoStatus.textContent = tr("cg_try_again");
        setPadsLocked(true);
        clearTimeout(playbackTimer);
        playbackIdx = 0;
        inputPos = 0;
        playbackTimer = setTimeout(playbackOn, 950);
        return;
      }

      inputPos += 1;
      if (inputPos < sequence.length) return;

      if (currentLevel >= totalLevels) {
        playCompletionChord();
        enterCheckpointStage();
      } else {
        setPadsLocked(true);
        setTimeout(() => startLevel(currentLevel + 1), 650);
      }
    });
  });

  function formatHHMM(epochSec) {
    const d = new Date(Number(epochSec) * 1000);
    const hh = String(d.getHours()).padStart(2, "0");
    const mm = String(d.getMinutes()).padStart(2, "0");
    return hh + ":" + mm;
  }

  function getStrictLock() {
    const g = desktopStatus && desktopStatus.guard;
    const untilEpoch = Number(g && g.strict_until_epoch ? g.strict_until_epoch : 0);
    if (g && g.strict_locked && untilEpoch > Date.now() / 1000) {
      return { locked: true, untilEpoch };
    }
    return { locked: false, untilEpoch: 0 };
  }

  function updateStrictBannerAndButtons() {
    const lock = getStrictLock();
    const curfewBlocked = isCurfewBlockingExtend();
    if ((lock.locked || curfewBlocked) && ACTION !== "preview") {
      const secularMode = Boolean(desktopStatus && desktopStatus.anchor_mode && desktopStatus.anchor_mode !== "prayer");
      const msg = lock.locked
        ? tr("strict_locked_until", { time: formatHHMM(lock.untilEpoch) })
        : tr(secularMode ? "strict_curfew_anchor_msg" : "strict_curfew_msg");
      if (strictBanner) {
        strictBanner.textContent = msg;
        strictBanner.hidden = false;
      }
      if (currentStage === "done") {
        const lockLabel = lock.locked ? tr("strict_locked_cooldown_btn") : tr("strict_locked_curfew_btn");
        unlockPauseBtn.disabled = true;
        unlockPauseBtn.textContent = lockLabel;
        if (!applyChangeBtn.hidden) {
          applyChangeBtn.disabled = true;
          applyChangeBtn.textContent = lockLabel;
        }
      }
    } else if (strictBanner) {
      strictBanner.hidden = true;
    }
    return { locked: lock.locked || curfewBlocked, untilEpoch: lock.untilEpoch };
  }

  // Stage 3: Self-Control Checkpoint
  function enterCheckpointStage() {
    clearTimeout(playbackTimer);
    showStage("done");
    checkpointLeft = CHECKPOINT_WAIT_SEC;

    const lock = updateStrictBannerAndButtons();
    if (lock.locked && ACTION !== "preview") {
      clearInterval(checkpointTimer);
      const showApply = isChangeAction();
      applyChangeBtn.hidden = !showApply;
      unlockPauseBtn.hidden = isShortsAction();
      unlockPauseBtn.disabled = true;
      applyChangeBtn.disabled = true;
      const lockLabel = isCurfewBlockingExtend()
        ? tr("strict_locked_curfew_btn")
        : tr("strict_locked_cooldown_btn");
      unlockPauseBtn.textContent = lockLabel;
      if (!applyChangeBtn.hidden) {
        applyChangeBtn.textContent = lockLabel;
      }
      return;
    }

    if (ACTION === "preview") {
      unlockPauseBtn.hidden = false;
      unlockPauseBtn.textContent = tr("cg_close_preview_wait", { sec: checkpointLeft });
      applyChangeBtn.hidden = true;
    } else if (isShortsAction()) {
      unlockPauseBtn.hidden = true;
      applyChangeBtn.hidden = false;
      applyChangeBtn.textContent = getApplyActionLabel() + " (" + checkpointLeft + "s)";
    } else if (isChangeAction()) {
      unlockPauseBtn.hidden = false;
      unlockPauseBtn.textContent = tr("cg_pause_15_wait", { sec: checkpointLeft });
      applyChangeBtn.hidden = false;
      applyChangeBtn.textContent = getApplyActionLabel() + " (" + checkpointLeft + "s)";
    } else {
      unlockPauseBtn.hidden = false;
      unlockPauseBtn.textContent = tr("cg_pause_15_wait", { sec: checkpointLeft });
      applyChangeBtn.hidden = true;
    }

    unlockPauseBtn.disabled = true;
    applyChangeBtn.disabled = true;

    clearInterval(checkpointTimer);
    checkpointTimer = setInterval(() => {
      if (!isVisible()) return;
      const curLock = updateStrictBannerAndButtons();
      if (curLock.locked && ACTION !== "preview") {
        clearInterval(checkpointTimer);
        return;
      }
      checkpointLeft -= 1;
      if (checkpointLeft <= 0) {
        clearInterval(checkpointTimer);
        unlockPauseBtn.disabled = false;
        applyChangeBtn.disabled = false;
        unlockPauseBtn.textContent =
          ACTION === "preview" ? tr("cg_close_preview") : tr("cg_pause_15");
        applyChangeBtn.textContent = getApplyActionLabel();
      } else if (ACTION === "preview") {
        unlockPauseBtn.textContent = tr("cg_close_preview_wait", { sec: checkpointLeft });
      } else {
        unlockPauseBtn.textContent = tr("cg_pause_15_wait", { sec: checkpointLeft });
        if (!applyChangeBtn.hidden) {
          applyChangeBtn.textContent = getApplyActionLabel() + " (" + checkpointLeft + "s)";
        }
      }
    }, 1000);
  }

  function notifyCalmGateClosed() {
    try {
      if (chrome.runtime && chrome.runtime.sendMessage) {
        chrome.runtime.sendMessage({ type: "miqat_calm_gate_closed" });
      }
    } catch (_err) {
      // Ignore if background worker is unavailable
    }
  }

  function closeTab() {
    notifyCalmGateClosed();
    try {
      chrome.storage.local.get(["pendingUpdateVersion"], (items) => {
        const pending = String((items && items.pendingUpdateVersion) || "").trim();
        if (pending) {
          chrome.storage.local.set({ pendingUpdateVersion: "" }, () => {
            if (chrome.runtime && chrome.runtime.reload) {
              chrome.runtime.reload();
            } else {
              window.close();
            }
          });
          return;
        }
        window.close();
      });
    } catch (_err) {
      window.close();
    }
  }

  window.addEventListener("pagehide", notifyCalmGateClosed);

  function reportUrgeToDesktopBridge() {
    if (!bridgeConnected || !bridgeToken) {
      return Promise.resolve();
    }
    const port = Number(bridgePort || 48731) || 48731;
    const controller = new AbortController();
    const timeoutId = setTimeout(() => controller.abort(), 1500);
    return fetch("http://127.0.0.1:" + port + "/api/v1/urge-defeated", {
      method: "POST",
      headers: {
        "X-Bridge-Token": bridgeToken,
        "Content-Type": "application/json",
      },
      body: "{}",
      signal: controller.signal,
    })
      .catch(() => {
        // Best-effort sync; keep local increment regardless
      })
      .finally(() => {
        clearTimeout(timeoutId);
      });
  }

  keepBtn.addEventListener("click", () => {
    keepBtn.disabled = true;
    chrome.storage.local.get(
      ["urgesOvercome", "bridgeConnected", "bridgeToken", "bridgePort"],
      (items) => {
        const next = Math.max(0, Number(items.urgesOvercome || 0)) + 1;
        bridgeConnected = Boolean(items.bridgeConnected);
        bridgeToken = String(items.bridgeToken || "").trim();
        bridgePort = Number(items.bridgePort || 48731) || 48731;
        chrome.storage.local.set({ urgesOvercome: next, enabled: true, pausedUntil: 0 }, () => {
          reportUrgeToDesktopBridge().finally(closeTab);
        });
      }
    );
  });

  unlockPauseBtn.addEventListener("click", () => {
    if (ACTION === "preview") {
      closeTab();
      return;
    }
    const lock = updateStrictBannerAndButtons();
    if (lock.locked) return;
    const resumeAt = Date.now() + 15 * 60 * 1000;
    chrome.storage.local.set({ enabled: false, pausedUntil: resumeAt }, () => {
      chrome.alarms.create("resume_x_guard", { when: resumeAt });
      closeTab();
    });
  });

  applyChangeBtn.addEventListener("click", () => {
    const lock = updateStrictBannerAndButtons();
    if (lock.locked) return;
    if (ACTION === "mode" && (VALUE === "hide_post" || VALUE === "replace_badge")) {
      chrome.storage.local.set({ mode: VALUE }, closeTab);
    } else if (ACTION === "levels") {
      const lvl = Math.max(3, Math.min(7, Number(VALUE || 5)));
      chrome.storage.local.set({ calmLevels: lvl }, closeTab);
    } else if (
      ACTION === "shorts_mode" &&
      Object.prototype.hasOwnProperty.call(SHORTS_PLATFORM_LABELS, PLATFORM) &&
      (VALUE === "hide" || VALUE === "budget" || VALUE === "off")
    ) {
      chrome.storage.local.get(["shortsConfig"], (items) => {
        const cur = Object.assign({}, DEFAULT_SHORTS_CONFIG, items.shortsConfig || {});
        cur[PLATFORM] = VALUE;
        chrome.storage.local.set({ shortsConfig: cur }, closeTab);
      });
    } else if (ACTION === "shorts_budget") {
      const budgetMin = Math.max(5, Math.min(60, Math.round(Number(VALUE || 15) || 15)));
      chrome.storage.local.get(["shortsConfig"], (items) => {
        const cur = Object.assign({}, DEFAULT_SHORTS_CONFIG, items.shortsConfig || {});
        cur.dailyBudgetMin = budgetMin;
        chrome.storage.local.set({ shortsConfig: cur }, closeTab);
      });
    } else if (ACTION === "shorts_extend") {
      chrome.storage.local.get(["shortsUsage"], (items) => {
        const cur = normalizeUsageForToday(items && items.shortsUsage);
        cur.bonusMin = Math.max(0, Math.floor(Number(cur.bonusMin || 0) || 0)) + MINUTES;
        chrome.storage.local.set({ shortsUsage: cur }, closeTab);
      });
    } else {
      closeTab();
    }
  });

  cancelLink.addEventListener("click", closeTab);

  muteBtn.addEventListener("click", () => {
    muted = !muted;
    muteBtn.textContent = muted ? tr("cg_muted") : tr("cg_sound_on");
  });

  beginBtn.addEventListener("click", () => {
    ensureAudio();
    startBreathStage();
  });

  document.addEventListener("visibilitychange", updatePauseBanners);

  applyI18n(null);

  chrome.storage.onChanged.addListener((changes, areaName) => {
    if (areaName !== "local") return;
    if (changes.desktopStatus) {
      desktopStatus = changes.desktopStatus.newValue || null;
      applyI18n(desktopStatus);
    }
    if (changes.uiTheme) {
      savedUiTheme = String(changes.uiTheme.newValue || "nocturnal_emerald");
      applyI18n(desktopStatus);
    }
    if (changes.bridgeConnected) bridgeConnected = Boolean(changes.bridgeConnected.newValue);
    if (changes.bridgeToken) bridgeToken = String(changes.bridgeToken.newValue || "").trim();
    if (changes.bridgePort) bridgePort = Number(changes.bridgePort.newValue || 48731) || 48731;
    updateStrictBannerAndButtons();
  });

  chrome.storage.local.get(
    ["calmLevels", "desktopStatus", "uiTheme", "bridgeConnected", "bridgeToken", "bridgePort"],
    (items) => {
      totalLevels = Math.max(3, Math.min(7, Number(items.calmLevels || 5)));
      desktopStatus = items.desktopStatus || null;
      savedUiTheme = String(items.uiTheme || "nocturnal_emerald");
      bridgeConnected = Boolean(items.bridgeConnected);
      bridgeToken = String(items.bridgeToken || "").trim();
      bridgePort = Number(items.bridgePort || 48731) || 48731;
      applyI18n(desktopStatus);
      levelTitle.textContent = tr("cg_level", { cur: 1, total: totalLevels });
      updateStrictBannerAndButtons();
    }
  );
})();
"""


def build_x_guard_focus_blocked_html() -> str:
    """Return strict MV3 CSP-compliant Focus Lock interstitial HTML."""
    return """<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="utf-8">
  <title data-i18n="fb_page_title">Return to Focus — Miqat Guard</title>
  <link rel="stylesheet" href="focus_blocked.css">
</head>
<body>
  <main class="shell">
    <section class="card">
      <div class="badge" data-i18n="fb_badge">🎯 Miqat Focus Lock Active</div>
      <h1 data-i18n="fb_h1">Return to Focus</h1>
      <p class="subtitle" data-i18n="fb_sub">
        This tab is paused while your scheduled focus session is running.
        When the session ends, you will return automatically.
      </p>

      <div class="countdown-box">
        <div class="countdown-label" data-i18n="fb_time_lbl">Time Remaining</div>
        <div id="countdownVal" class="countdown-val">--:--</div>
      </div>

      <div class="allowed-box">
        <div class="allowed-label" data-i18n="fb_allowed_lbl">Allowed Working Places</div>
        <div id="allowedVal" class="allowed-val" data-i18n="fb_allowed_default">Your assigned focus window</div>
      </div>

      <div id="targetRow" class="target-row" hidden>
        <span class="target-label" data-i18n="fb_paused_page">Paused page:</span>
        <span id="targetVal" class="target-val"></span>
      </div>

      <div id="statusMsg" class="status-msg"></div>

      <div class="actions">
        <button id="backBtn" class="btn btn-secondary" type="button" data-i18n="fb_back">Go Back</button>
        <a id="returnLink" class="btn btn-primary" href="#" data-i18n="fb_return" hidden>Return to Page</a>
      </div>
    </section>
  </main>
  <script src="ext_i18n.js"></script>
  <script src="focus_blocked.js"></script>
</body>
</html>
"""


def build_x_guard_focus_blocked_css() -> str:
    """Return theme-aware calming stylesheet for the Focus Lock interstitial."""
    return build_x_guard_theme_vars_css() + """* {
  box-sizing: border-box;
  margin: 0;
  padding: 0;
}

body {
  min-height: 100vh;
  background: radial-gradient(circle at top, var(--mq-sidebar) 0%, var(--mq-bg) 65%);
  color: var(--mq-text);
  font-family: "Noto Sans", "Inter", system-ui, -apple-system, sans-serif;
  display: flex;
  align-items: center;
  justify-content: center;
  padding: 20px;
}

.shell {
  width: 100%;
  max-width: 540px;
}

.card {
  background: var(--mq-card);
  border: 1px solid var(--mq-border);
  border-radius: 14px;
  padding: 32px 26px;
  box-shadow: 0 18px 42px var(--mq-shadow);
  text-align: center;
  display: flex;
  flex-direction: column;
  gap: 16px;
}

.badge {
  align-self: center;
  background: var(--mq-primary-soft);
  color: var(--mq-primary);
  border: 1px solid var(--mq-primary-border);
  border-radius: 999px;
  padding: 4px 12px;
  font-size: 12px;
  font-weight: 800;
}

h1 {
  font-size: 26px;
  font-weight: 800;
  color: var(--mq-text);
}

.subtitle {
  color: var(--mq-text-sec);
  font-size: 14px;
  line-height: 1.55;
}

.countdown-box {
  background: var(--mq-surface);
  border: 1px solid var(--mq-border);
  border-radius: 12px;
  padding: 16px;
}

.countdown-label {
  font-size: 11px;
  font-weight: 700;
  letter-spacing: 0.08em;
  text-transform: uppercase;
  color: var(--mq-text-muted);
}

.countdown-val {
  font-size: 40px;
  font-weight: 800;
  color: var(--mq-primary);
  margin-top: 4px;
  font-variant-numeric: tabular-nums;
}

.allowed-box {
  background: var(--mq-input);
  border: 1px solid var(--mq-border);
  border-radius: 10px;
  padding: 12px 14px;
}

.allowed-label {
  font-size: 11px;
  font-weight: 700;
  letter-spacing: 0.06em;
  text-transform: uppercase;
  color: var(--mq-text-sec);
  margin-bottom: 4px;
}

.allowed-val {
  font-size: 14px;
  font-weight: 700;
  color: var(--mq-text);
  line-height: 1.4;
}

.target-row {
  font-size: 12px;
  color: var(--mq-text-muted);
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.target-row[hidden] {
  display: none;
}

.target-label {
  font-weight: 700;
  margin-right: 4px;
}

.status-msg {
  font-size: 12.5px;
  color: var(--mq-info-text);
  min-height: 18px;
}

.actions {
  display: flex;
  justify-content: center;
  gap: 10px;
  margin-top: 4px;
}

.btn {
  display: inline-block;
  border-radius: 10px;
  padding: 10px 18px;
  font-size: 13px;
  font-weight: 700;
  cursor: pointer;
  text-decoration: none;
  border: 1px solid var(--mq-border-strong);
}

.btn-secondary {
  background: var(--mq-surface);
  color: var(--mq-text);
}

.btn-secondary:hover {
  filter: brightness(1.06);
}

.btn-primary {
  background: var(--mq-float-bg);
  border-color: var(--mq-accent);
  color: var(--mq-info-text);
}

.btn-primary:hover {
  filter: brightness(1.08);
}

.btn[hidden] {
  display: none;
}
"""


def build_x_guard_focus_blocked_js() -> str:
    """Return strict MV3 CSP-compliant controller for Focus Lock interstitial."""
    return """// Generated by Miqat Guard (Miqat Layer 3)
(function () {
  "use strict";

  const I18N = window.MiqatI18n;
  const THEME = window.MiqatTheme;
  let savedUiTheme = "nocturnal_emerald";
  function tr(key, vars) {
    return I18N ? I18N.t(key, vars) : key;
  }
  function applyI18n(ds) {
    if (THEME) THEME.applyTheme(THEME.resolveTheme(ds, savedUiTheme));
    if (!I18N) return;
    I18N.setLang(I18N.resolveLang(ds), true);
    if (isContentBlock) {
      document.title = I18N.t("cb_page_title");
      const badgeEl = document.querySelector(".badge");
      const h1El = document.querySelector("h1");
      const subEl = document.querySelector(".subtitle");
      const allowedLblEl = document.querySelector(".allowed-label");
      const countdownBox = document.querySelector(".countdown-box");
      if (badgeEl) badgeEl.textContent = I18N.t("cb_badge");
      if (h1El) h1El.textContent = I18N.t("cb_h1");
      if (subEl) subEl.textContent = I18N.t("cb_sub");
      if (allowedLblEl) allowedLblEl.textContent = I18N.t("cb_reason_lbl");
      if (countdownBox) countdownBox.hidden = true;
      if (rawLabel.trim()) allowedVal.textContent = rawLabel.trim();
      return;
    }
    document.title = I18N.t("fb_page_title");
    I18N.applyDom();
    if (rawLabel.trim()) allowedVal.textContent = rawLabel.trim();
  }

  const params = new URLSearchParams(window.location.search);
  const rawReason = params.get("reason") || "";
  const isContentBlock = rawReason === "content_block";
  const rawTarget = params.get("target") || "";
  const rawLabel = params.get("label") || "";

  const countdownVal = document.getElementById("countdownVal");
  const allowedVal = document.getElementById("allowedVal");
  const targetRow = document.getElementById("targetRow");
  const targetVal = document.getElementById("targetVal");
  const statusMsg = document.getElementById("statusMsg");
  const backBtn = document.getElementById("backBtn");
  const returnLink = document.getElementById("returnLink");

  function validateHttpUrl(candidate) {
    if (!candidate) return null;
    try {
      const u = new URL(candidate);
      if (u.protocol === "http:" || u.protocol === "https:") {
        return u.href;
      }
    } catch (_err) {
      return null;
    }
    return null;
  }

  const safeTarget = validateHttpUrl(rawTarget);
  let remainingSec = null;
  let redirectScheduled = false;

  if (rawLabel.trim()) {
    allowedVal.textContent = rawLabel.trim();
  }
  if (safeTarget) {
    targetVal.textContent = safeTarget;
    targetRow.hidden = false;
    returnLink.href = safeTarget;
  }

  function formatCountdown(sec) {
    if (sec === null || sec === undefined || Number.isNaN(Number(sec))) {
      return "--:--";
    }
    const s = Math.max(0, Math.floor(Number(sec)));
    const hrs = Math.floor(s / 3600);
    const mins = Math.floor((s % 3600) / 60);
    const rem = s % 60;
    const mm = String(mins).padStart(2, "0");
    const ss = String(rem).padStart(2, "0");
    if (hrs > 0) {
      return String(hrs).padStart(2, "0") + ":" + mm + ":" + ss;
    }
    return mm + ":" + ss;
  }

  function redirectBackIfAllowed() {
    if (redirectScheduled) return;
    redirectScheduled = true;
    countdownVal.textContent = "00:00";
    statusMsg.textContent = tr("fb_ended_return");
    if (safeTarget) {
      returnLink.hidden = false;
      setTimeout(() => {
        window.location.replace(safeTarget);
      }, 300);
    } else {
      statusMsg.textContent = tr("fb_ended_close");
    }
  }

  function applyDesktopStatus(ds) {
    applyI18n(ds);
    if (isContentBlock) {
      return;
    }
    if (!ds || !ds.focus_lock) {
      return;
    }
    const fl = ds.focus_lock;
    if (!fl.active) {
      redirectBackIfAllowed();
      return;
    }
    if (typeof fl.remaining_sec === "number" || typeof fl.remaining_sec === "string") {
      remainingSec = Math.max(0, Math.floor(Number(fl.remaining_sec || 0)));
      countdownVal.textContent = formatCountdown(remainingSec);
    }
    if (!rawLabel.trim() && Array.isArray(fl.allowed_titles) && fl.allowed_titles.length > 0) {
      allowedVal.textContent = fl.allowed_titles.filter(Boolean).join(", ");
    }
  }

  function pollStorage() {
    if (typeof chrome === "undefined" || !chrome.storage || !chrome.storage.local) {
      return;
    }
    chrome.storage.local.get(
      ["desktopStatus", "uiTheme", "desktopConnected", "bridgeConnected", "bridgeToken", "bridgePort"],
      (items) => {
        savedUiTheme = String(items.uiTheme || "nocturnal_emerald");
        applyDesktopStatus(items.desktopStatus || null);
      }
    );
  }

  if (typeof chrome !== "undefined" && chrome.storage && chrome.storage.onChanged) {
    chrome.storage.onChanged.addListener((changes, areaName) => {
      if (areaName !== "local") return;
      if (changes.uiTheme) {
        savedUiTheme = String(changes.uiTheme.newValue || "nocturnal_emerald");
        if (THEME) THEME.applyTheme(savedUiTheme);
      }
      if (changes.desktopStatus) {
        applyDesktopStatus(changes.desktopStatus.newValue || null);
      }
    });
  }

  backBtn.addEventListener("click", () => {
    if (window.history.length > 1) {
      window.history.back();
    } else {
      window.close();
    }
  });

  setInterval(() => {
    if (remainingSec !== null && remainingSec > 0) {
      remainingSec -= 1;
      countdownVal.textContent = formatCountdown(remainingSec);
    }
  }, 1000);

  setInterval(pollStorage, 3000);
  pollStorage();
})();
"""


def build_x_guard_shorts_regulator_js() -> str:
    """Return zero-dependency MV3 content script regulating Shorts, Reels, and TikTok."""
    return r"""// Generated by Miqat Guard (Miqat Layer 3 — Short-Form Regulator)
(function () {
  "use strict";

  const HOST = String(window.location.hostname || "").toLowerCase();
  let PLATFORM = "";
  if (HOST === "youtube.com" || HOST.endsWith(".youtube.com")) {
    PLATFORM = "youtube_shorts";
  } else if (HOST === "instagram.com" || HOST.endsWith(".instagram.com")) {
    PLATFORM = "instagram_reels";
  } else if (HOST === "tiktok.com" || HOST.endsWith(".tiktok.com")) {
    PLATFORM = "tiktok";
  } else if (HOST === "facebook.com" || HOST.endsWith(".facebook.com")) {
    PLATFORM = "facebook_reels";
  }
  if (!PLATFORM) return;

  const DEFAULT_SHORTS_CONFIG = {
    youtube_shorts: "hide",
    instagram_reels: "hide",
    tiktok: "hide",
    facebook_reels: "hide",
    dailyBudgetMin: 15,
  };
  const DEFAULT_SHORTS_USAGE = {
    date: "",
    youtube_shorts: 0,
    instagram_reels: 0,
    tiktok: 0,
    facebook_reels: 0,
    bonusMin: 0,
    blockedToday: 0,
  };
  const HIDDEN_ATTR = "data-miqat-shorts-hidden";
  const PREV_DISPLAY_ATTR = "data-miqat-prev-display";
  const PILL_ID = "miqat-shorts-pill";
  const VEIL_ID = "miqat-shorts-veil";

  let shortsConfig = Object.assign({}, DEFAULT_SHORTS_CONFIG);
  let shortsUsage = Object.assign({}, DEFAULT_SHORTS_USAGE);
  let desktopStatus = null;
  let savedUiTheme = "nocturnal_emerald";
  let storageReady = false;
  let grayscaleApplied = false;
  let redirecting = false;
  let lastUrl = window.location.href;
  let lastSyncSentTs = 0;
  let lastFlushTs = 0;
  let unsavedTicks = 0;
  let tickTimer = null;
  let scanScheduled = false;
  let pendingPillState = null;
  let pillDomListenerAdded = false;
  let lastLoggedKey = "";

  function debugLog() {
    try {
      const args = Array.prototype.slice.call(arguments);
      args.unshift("[Miqat Shorts]");
      console.debug.apply(console, args);
    } catch (_err) {
      // Ignore console errors
    }
  }

  debugLog("boot", HOST, PLATFORM, window.location.href);

  function getLocalDateKey() {
    const d = new Date();
    return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`;
  }

  function normalizeConfig(raw) {
    const src = raw && typeof raw === "object" ? raw : {};
    const out = Object.assign({}, DEFAULT_SHORTS_CONFIG);
    ["youtube_shorts", "instagram_reels", "tiktok", "facebook_reels"].forEach((k) => {
      if (src[k] === "hide" || src[k] === "budget" || src[k] === "off") out[k] = src[k];
    });
    const b = Number(src.dailyBudgetMin);
    out.dailyBudgetMin = Number.isFinite(b) && b >= 5 && b <= 60 ? Math.round(b) : 15;
    return out;
  }

  function normalizeUsageForToday(usage) {
    const today = getLocalDateKey();
    if (!usage || typeof usage !== "object" || usage.date !== today) {
      return {
        date: today,
        youtube_shorts: 0,
        instagram_reels: 0,
        tiktok: 0,
        facebook_reels: 0,
        bonusMin: 0,
        blockedToday: 0,
      };
    }
    return {
      date: today,
      youtube_shorts: Math.max(0, Math.floor(Number(usage.youtube_shorts || 0) || 0)),
      instagram_reels: Math.max(0, Math.floor(Number(usage.instagram_reels || 0) || 0)),
      tiktok: Math.max(0, Math.floor(Number(usage.tiktok || 0) || 0)),
      facebook_reels: Math.max(0, Math.floor(Number(usage.facebook_reels || 0) || 0)),
      bonusMin: Math.max(0, Math.floor(Number(usage.bonusMin || 0) || 0)),
      blockedToday: Math.max(0, Math.floor(Number(usage.blockedToday || 0) || 0)),
    };
  }

  function normalizeUsage(raw) {
    return normalizeUsageForToday(raw);
  }

  function isBlockedPage() {
    return String(window.location.href || "").indexOf("shorts_blocked.html") !== -1;
  }

  function isFacebookReelViewerActive() {
    const search = String(window.location.search || "").toLowerCase();
    if (search.indexOf("reels") !== -1) {
      return true;
    }

    const dialogs = safeQueryAll("[role='dialog'], [aria-modal='true']");
    for (let i = 0; i < dialogs.length; i += 1) {
      const dlg = dialogs[i];
      if (!dlg || dlg.nodeType !== 1) continue;
      if (
        dlg.querySelector("[aria-label*='Reel' i]") ||
        dlg.querySelector("a[href*='/reel/']") ||
        dlg.querySelector("a[href*='/reels/']")
      ) {
        return true;
      }
      const dlgVideos = dlg.querySelectorAll("video");
      for (let j = 0; j < dlgVideos.length; j += 1) {
        const v = dlgVideos[j];
        const rect = v.getBoundingClientRect ? v.getBoundingClientRect() : null;
        if (!rect || rect.width <= 0 || rect.height < 240) continue;
        if (v.videoHeight > 0 && v.videoWidth > 0 && v.videoHeight > v.videoWidth) {
          return true;
        }
        if (rect.height > rect.width * 1.15) {
          return true;
        }
      }
    }

    const reelContainers = safeQueryAll("[aria-label*='Reel' i]");
    for (let i = 0; i < reelContainers.length; i += 1) {
      const c = reelContainers[i];
      if (c && c.querySelector && c.querySelector("video")) {
        return true;
      }
    }

    const videos = safeQueryAll("video");
    for (let i = 0; i < videos.length; i += 1) {
      const v = videos[i];
      if (!v || !v.videoHeight || !v.videoWidth) continue;
      if (v.videoHeight <= v.videoWidth) continue;
      const rect = v.getBoundingClientRect ? v.getBoundingClientRect() : null;
      if (rect && rect.width > 0 && rect.height >= 240) {
        return true;
      }
    }

    return false;
  }

  function isShortFormRoute() {
    const path = String(window.location.pathname || "").toLowerCase();
    if (PLATFORM === "tiktok") return true;
    if (PLATFORM === "youtube_shorts") return /^\/shorts(\/|$)/.test(path);
    if (PLATFORM === "instagram_reels") return /^\/reels?(\/|$)/.test(path);
    if (PLATFORM === "facebook_reels") {
      if (/^\/reels?(\/|$)/.test(path) || /^\/share\/r(\/|$)/.test(path)) {
        return true;
      }
      if (/^\/(watch|videos)(\/|$)/.test(path)) {
        return isFacebookReelViewerActive();
      }
      return false;
    }
    return false;
  }

  function getActiveCurfewReason() {
    if (!desktopStatus || typeof desktopStatus !== "object") return "";
    const policy = desktopStatus.shorts_policy || {};
    const focusActive =
      desktopStatus.focus_lock && desktopStatus.focus_lock.active === true;
    if (focusActive && policy.block_during_focus !== false) {
      return "focus";
    }
    if (desktopStatus.prayer_curfew_active === true && policy.block_before_prayer !== false) {
      return "prayer";
    }
    return "";
  }

  function totalUsedSec() {
    return (
      shortsUsage.youtube_shorts +
      shortsUsage.instagram_reels +
      shortsUsage.tiktok +
      shortsUsage.facebook_reels
    );
  }

  function totalBudgetSec() {
    return (shortsConfig.dailyBudgetMin + shortsUsage.bonusMin) * 60;
  }

  function formatMMSS(sec) {
    const s = Math.max(0, Math.floor(Number(sec || 0)));
    const mm = String(Math.floor(s / 60)).padStart(2, "0");
    const ss = String(s % 60).padStart(2, "0");
    return mm + ":" + ss;
  }

  function pauseAndMuteAllVideos() {
    const videos = safeQueryAll("video");
    for (let i = 0; i < videos.length; i += 1) {
      const v = videos[i];
      if (!v) continue;
      try {
        v.muted = true;
        v.volume = 0;
        if (typeof v.pause === "function") v.pause();
      } catch (_err) {
        // Ignore restricted media elements
      }
    }
  }

  function mountBlockVeil() {
    const root = document.documentElement;
    if (!root || document.getElementById(VEIL_ID)) return;
    const veil = document.createElement("div");
    veil.id = VEIL_ID;
    veil.style.cssText = [
      "position: fixed",
      "inset: 0",
      "width: 100vw",
      "height: 100vh",
      "background: #0e131b",
      "z-index: 2147483647",
      "pointer-events: all",
    ].join("; ");
    root.appendChild(veil);
  }

  function removeBlockVeil() {
    const existing = document.getElementById(VEIL_ID);
    if (existing && existing.parentNode) {
      existing.parentNode.removeChild(existing);
    }
  }

  function redirectToBlocked(reason) {
    if (redirecting || isBlockedPage()) return;
    redirecting = true;
    pauseAndMuteAllVideos();
    mountBlockVeil();

    let blockedUrl = "";
    try {
      blockedUrl = chrome.runtime.getURL(
        "shorts_blocked.html?platform=" +
          encodeURIComponent(PLATFORM) +
          "&reason=" +
          encodeURIComponent(reason)
      );
    } catch (_err) {
      redirecting = false;
      return;
    }

    debugLog("redirect", PLATFORM, reason, blockedUrl);
    const fallbackReplace = () => {
      try {
        window.location.replace(blockedUrl);
      } catch (_err) {
        redirecting = false;
      }
    };

    try {
      if (chrome.runtime && typeof chrome.runtime.sendMessage === "function") {
        chrome.runtime.sendMessage(
          { type: "SHORTS_REDIRECT", url: blockedUrl },
          (resp) => {
            if (chrome.runtime.lastError || !resp || !resp.ok) {
              fallbackReplace();
            }
          }
        );
      } else {
        fallbackReplace();
      }
    } catch (_err) {
      fallbackReplace();
    }
  }

  function setGrayscale(on) {
    const root = document.documentElement;
    if (!root) return;
    if (on) {
      root.style.filter = "grayscale(85%)";
      grayscaleApplied = true;
    } else if (grayscaleApplied) {
      root.style.removeProperty("filter");
      grayscaleApplied = false;
    }
  }

  function removePill() {
    pendingPillState = null;
    const existing = document.getElementById(PILL_ID);
    if (existing && existing.parentNode) {
      existing.parentNode.removeChild(existing);
    }
  }

  function updatePill(leftSec, usedRatio) {
    if (!document.body) {
      pendingPillState = { leftSec, usedRatio };
      if (!pillDomListenerAdded) {
        pillDomListenerAdded = true;
        document.addEventListener(
          "DOMContentLoaded",
          () => {
            pillDomListenerAdded = false;
            if (pendingPillState) {
              const s = pendingPillState;
              pendingPillState = null;
              updatePill(s.leftSec, s.usedRatio);
            }
          },
          { once: true }
        );
      }
      return;
    }
    pendingPillState = null;
    let pill = document.getElementById(PILL_ID);
    if (!pill) {
      pill = document.createElement("div");
      pill.id = PILL_ID;
      pill.style.cssText = [
        "position: fixed",
        "right: 16px",
        "bottom: 16px",
        "z-index: 2147483647",
        "padding: 6px 11px",
        "border-radius: 999px",
        "font-family: system-ui, -apple-system, sans-serif",
        "font-size: 12px",
        "font-weight: 700",
        "font-variant-numeric: tabular-nums",
        "pointer-events: none",
        "user-select: none",
        "box-shadow: 0 6px 18px rgba(0, 0, 0, 0.35)",
      ].join("; ");
      document.body.appendChild(pill);
    }
    const themeHelper = (typeof window !== "undefined" && window.MiqatTheme) || null;
    if (themeHelper && typeof themeHelper.getPillStyle === "function") {
      const tid = themeHelper.resolveTheme(desktopStatus, savedUiTheme);
      const st = themeHelper.getPillStyle(tid, usedRatio >= 0.8);
      pill.style.background = st.bg;
      pill.style.border = "1px solid " + st.border;
      pill.style.color = st.color;
    } else if (usedRatio >= 0.8) {
      pill.style.background = "rgba(51, 33, 9, 0.94)";
      pill.style.border = "1px solid #f59e0b";
      pill.style.color = "#fde68a";
    } else {
      pill.style.background = "rgba(14, 19, 27, 0.92)";
      pill.style.border = "1px solid #14b8a6";
      pill.style.color = "#99f6e4";
    }
    const i18n = (typeof window !== "undefined" && window.MiqatI18n) || null;
    if (i18n) {
      i18n.setLang(i18n.resolveLang(desktopStatus), false);
      pill.dir = i18n.isRtl() ? "rtl" : "ltr";
      pill.textContent = i18n.t("pill_left", { time: formatMMSS(leftSec) });
    } else {
      pill.textContent = "⏱ " + formatMMSS(leftSec) + " left";
    }
  }

  function hideElement(el) {
    if (!el || el.nodeType !== 1 || el.getAttribute(HIDDEN_ATTR) === "1") return;
    el.setAttribute(PREV_DISPLAY_ATTR, el.style.display || "");
    el.setAttribute(HIDDEN_ATTR, "1");
    el.style.setProperty("display", "none", "important");
  }

  function restoreHiddenElements() {
    const nodes = document.querySelectorAll("[" + HIDDEN_ATTR + "='1']");
    nodes.forEach((el) => {
      const prev = el.getAttribute(PREV_DISPLAY_ATTR) || "";
      if (prev) {
        el.style.display = prev;
      } else {
        el.style.removeProperty("display");
      }
      el.removeAttribute(HIDDEN_ATTR);
      el.removeAttribute(PREV_DISPLAY_ATTR);
    });
  }

  function safeQueryAll(selector) {
    try {
      return document.querySelectorAll(selector);
    } catch (_err) {
      return [];
    }
  }

  function hideShortFormDom() {
    if (PLATFORM === "youtube_shorts") {
      const directSelectors = [
        "ytd-reel-shelf-renderer",
        "ytm-reel-shelf-renderer",
        "ytd-rich-shelf-renderer[is-shorts]",
        "ytd-rich-section-renderer:has(ytd-rich-shelf-renderer[is-shorts])",
        "ytd-rich-section-renderer:has(ytd-reel-shelf-renderer)",
        "ytd-guide-entry-renderer:has(a[title='Shorts'])",
        "ytd-guide-entry-renderer:has(a[href^='/shorts'])",
        "ytd-mini-guide-entry-renderer:has(a[href^='/shorts'])",
        "ytm-pivot-bar-item-renderer:has(a[href^='/shorts'])",
        "ytd-rich-item-renderer:has(a[href^='/shorts/'])",
        "ytd-video-renderer:has(a[href^='/shorts/'])",
        "ytd-grid-video-renderer:has(a[href^='/shorts/'])",
        "ytm-video-with-context-renderer:has(a[href^='/shorts/'])",
      ];
      directSelectors.forEach((sel) => {
        safeQueryAll(sel).forEach(hideElement);
      });
      safeQueryAll("a[href^='/shorts']").forEach((a) => {
        const nav = a.closest(
          "ytd-guide-entry-renderer, ytd-mini-guide-entry-renderer, ytm-pivot-bar-item-renderer"
        );
        if (nav) {
          hideElement(nav);
        }
      });
      safeQueryAll("yt-chip-cloud-chip-renderer").forEach((chip) => {
        if (String(chip.textContent || "").trim().toLowerCase() === "shorts") {
          hideElement(chip);
        }
      });
    } else if (PLATFORM === "instagram_reels") {
      safeQueryAll("a[href='/reels/'], a[href='/reels'], a[href^='/reels/']").forEach((a) => {
        hideElement(a);
      });
      safeQueryAll("nav a[href^='/reel/'], [role='navigation'] a[href^='/reel/']").forEach((a) => {
        hideElement(a);
      });
    } else if (PLATFORM === "facebook_reels") {
      safeQueryAll(
        "div[data-pagelet*='Reels' i], div[data-pagelet*='reel' i], div[aria-label*='Reels' i]"
      ).forEach((el) => {
        if (el.tagName !== "MAIN" && el.getAttribute("role") !== "main") {
          hideElement(el);
        }
      });
      safeQueryAll(
        "[role='navigation'] a[href^='/reel'], [role='banner'] a[href^='/reel'], header a[href^='/reel'], " +
        "[role='navigation'] a[href^='/share/r/'], [role='banner'] a[href^='/share/r/'], header a[href^='/share/r/']"
      ).forEach((a) => {
        hideElement(a);
      });

      const isProtectedContainer = (el) => {
        if (!el || el.nodeType !== 1) return true;
        const tag = String(el.tagName || "").toUpperCase();
        const role = String(el.getAttribute("role") || "").toLowerCase();
        if (tag === "MAIN" || tag === "BODY" || tag === "HTML" || tag === "ARTICLE") return true;
        if (role === "main" || role === "feed") return true;
        const txt = String(el.textContent || "").toLowerCase();
        if (
          txt.indexOf("create story") !== -1 ||
          txt.indexOf("what's on your mind") !== -1 ||
          txt.indexOf("stories") !== -1
        ) {
          return true;
        }
        if (el.querySelector && el.querySelector("textarea, [contenteditable='true']")) {
          return true;
        }
        return false;
      };

      // Home Reels / Short videos tile (next to Stories)
      safeQueryAll("a, [role='link'], [role='button'], [role='tab']").forEach((el) => {
        if (!el || el.getAttribute(HIDDEN_ATTR) === "1") return;
        const txt = String(el.textContent || "").replace(/\s+/g, " ").trim().toLowerCase();
        const href = String(el.getAttribute("href") || "").toLowerCase();
        const isReelsTile =
          (txt.indexOf("reels") !== -1 && txt.indexOf("short videos") !== -1) ||
          (txt === "reels" && (href.indexOf("/reel") !== -1 || href.indexOf("/reels") !== -1));
        if (!isReelsTile) return;

        let target = el;
        let cur = el.parentElement;
        for (let i = 0; i < 4 && cur; i += 1) {
          const curTxt = String(cur.textContent || "").replace(/\s+/g, " ").trim();
          if (curTxt.length >= 220 || isProtectedContainer(cur)) break;
          target = cur;
          cur = cur.parentElement;
        }
        if (!isProtectedContainer(target)) {
          hideElement(target);
        }
      });

      // In-feed Reels shelves containing a Reels heading and /reel/ links
      safeQueryAll("h2, h3, h4, span").forEach((el) => {
        if (!el || el.children.length > 1) return;
        const txt = String(el.textContent || "").replace(/\s+/g, " ").trim().toLowerCase();
        if (txt !== "reels" && txt !== "reels and short videos") return;
        let cur = el.parentElement;
        for (let i = 0; i < 6 && cur; i += 1) {
          if (cur.tagName === "MAIN" || cur.getAttribute("role") === "main" || cur.getAttribute("role") === "feed") {
            break;
          }
          const curTxt = String(cur.textContent || "").toLowerCase();
          if (curTxt.indexOf("create story") !== -1 || curTxt.indexOf("what's on your mind") !== -1) {
            break;
          }
          if (cur.querySelector && cur.querySelector("a[href*='/reel/'], a[href*='/reels/']")) {
            hideElement(cur);
            break;
          }
          cur = cur.parentElement;
        }
      });
    }
  }

  function flushUsageToStorage(forceSync) {
    shortsUsage = normalizeUsageForToday(shortsUsage);
    const snapshot = Object.assign({}, shortsUsage);
    try {
      chrome.storage.local.set({ shortsUsage: snapshot });
      unsavedTicks = 0;
      lastFlushTs = Date.now();
    } catch (_err) {
      return;
    }
    const now = Date.now();
    if (forceSync || now - lastSyncSentTs >= 10000) {
      lastSyncSentTs = now;
      try {
        chrome.runtime.sendMessage({
          type: "miqat_shorts_usage_sync",
          usage: snapshot,
        });
      } catch (_err) {
        // Ignore if background service worker is asleep
      }
    }
  }

  function saveUsageAndMaybeSync(forceSync) {
    flushUsageToStorage(forceSync);
  }

  function enforceState() {
    if (!storageReady || isBlockedPage()) return;

    const prevDate = shortsUsage && shortsUsage.date;
    shortsUsage = normalizeUsageForToday(shortsUsage);
    if (prevDate !== shortsUsage.date) {
      saveUsageAndMaybeSync(true);
    }

    const curfewReason = getActiveCurfewReason();
    const mode = shortsConfig[PLATFORM] || "hide";
    const onShortRoute = isShortFormRoute();
    const stateKey = PLATFORM + "|" + mode + "|" + curfewReason + "|" + onShortRoute + "|" + window.location.pathname;
    if (stateKey !== lastLoggedKey) {
      lastLoggedKey = stateKey;
      debugLog("eval", {
        platform: PLATFORM,
        mode,
        curfewReason,
        onShortRoute,
        path: window.location.pathname,
      });
    }

    if (curfewReason) {
      removePill();
      setGrayscale(false);
      hideShortFormDom();
      if (onShortRoute) {
        redirectToBlocked(curfewReason);
      } else {
        removeBlockVeil();
      }
      return;
    }

    if (mode === "hide") {
      removePill();
      setGrayscale(false);
      hideShortFormDom();
      if (onShortRoute) {
        redirectToBlocked("hard_block");
      } else {
        removeBlockVeil();
      }
      return;
    }

    // In "budget" or "off" mode, restore previously hidden shelves/tabs
    restoreHiddenElements();

    if (mode === "off") {
      removeBlockVeil();
      removePill();
      setGrayscale(false);
      return;
    }

    // "budget" mode
    const budgetSec = totalBudgetSec();
    const usedSec = totalUsedSec();
    const leftSec = Math.max(0, budgetSec - usedSec);
    const usedRatio = budgetSec > 0 ? usedSec / budgetSec : 1;

    if (!onShortRoute) {
      removeBlockVeil();
      removePill();
      setGrayscale(false);
      return;
    }

    if (leftSec <= 0) {
      removePill();
      setGrayscale(true);
      redirectToBlocked("budget");
      return;
    }

    removeBlockVeil();
    updatePill(leftSec, usedRatio);
    setGrayscale(usedRatio >= 0.8);
  }

  function tickBudget() {
    if (!storageReady || isBlockedPage()) return;
    handleUrlChange();
    if (document.visibilityState !== "visible") return;
    const curfewReason = getActiveCurfewReason();
    if (curfewReason) {
      enforceState();
      return;
    }
    const mode = shortsConfig[PLATFORM] || "hide";
    if (mode !== "budget") return;
    if (!isShortFormRoute()) {
      removePill();
      setGrayscale(false);
      return;
    }

    const prevDate = shortsUsage && shortsUsage.date;
    shortsUsage = normalizeUsageForToday(shortsUsage);
    if (prevDate !== shortsUsage.date) {
      unsavedTicks = 0;
      flushUsageToStorage(true);
    }

    shortsUsage[PLATFORM] = Math.max(0, Number(shortsUsage[PLATFORM] || 0)) + 1;
    unsavedTicks += 1;

    const budgetSec = totalBudgetSec();
    const usedSec = totalUsedSec();
    const leftSec = Math.max(0, budgetSec - usedSec);
    const usedRatio = budgetSec > 0 ? usedSec / budgetSec : 1;

    if (leftSec <= 0) {
      flushUsageToStorage(true);
      removePill();
      setGrayscale(true);
      redirectToBlocked("budget");
      return;
    }

    updatePill(leftSec, usedRatio);
    setGrayscale(usedRatio >= 0.8);
    if (lastFlushTs === 0 || unsavedTicks >= 2 || Date.now() - lastFlushTs >= 2000) {
      flushUsageToStorage(false);
    }
  }

  function scheduleScan() {
    if (scanScheduled) return;
    scanScheduled = true;
    requestAnimationFrame(() => {
      scanScheduled = false;
      enforceState();
    });
  }

  function handleUrlChange(force) {
    if (force || window.location.href !== lastUrl) {
      lastUrl = window.location.href;
      redirecting = false;
      enforceState();
    }
  }

  function loadStorageAndStart() {
    if (typeof chrome === "undefined" || !chrome.storage || !chrome.storage.local) {
      return;
    }
    try {
      chrome.storage.local.get(["shortsConfig", "shortsUsage", "desktopStatus", "uiTheme"], (items) => {
        const today = getLocalDateKey();
        const rawUsage = items && items.shortsUsage;
        const isStale = !rawUsage || typeof rawUsage !== "object" || rawUsage.date !== today;
        shortsConfig = normalizeConfig(items && items.shortsConfig);
        shortsUsage = normalizeUsageForToday(rawUsage);
        if (isStale) {
          chrome.storage.local.set({ shortsUsage: Object.assign({}, shortsUsage) });
        }
        desktopStatus = (items && items.desktopStatus) || null;
        savedUiTheme = String((items && items.uiTheme) || "nocturnal_emerald");
        storageReady = true;
        enforceState();
      });

      chrome.storage.onChanged.addListener((changes, areaName) => {
        if (areaName !== "local") return;
        if (changes.uiTheme) {
          savedUiTheme = String(changes.uiTheme.newValue || "nocturnal_emerald");
        }
        if (changes.shortsConfig) {
          shortsConfig = normalizeConfig(changes.shortsConfig.newValue);
        }
        if (changes.shortsUsage) {
          const today = getLocalDateKey();
          const rawPrevDate = shortsUsage && shortsUsage.date;
          const rawIncoming = changes.shortsUsage.newValue;
          const rawIncomingDate = rawIncoming && typeof rawIncoming === "object" ? rawIncoming.date : "";
          const curToday = normalizeUsageForToday(shortsUsage);
          const incoming = normalizeUsageForToday(rawIncoming);
          if (rawPrevDate === today && rawIncomingDate === today) {
            const incomingTotal =
              incoming.youtube_shorts +
              incoming.instagram_reels +
              incoming.tiktok +
              incoming.facebook_reels +
              incoming.blockedToday;
            if (incomingTotal === 0) {
              shortsUsage = incoming;
              unsavedTicks = 0;
            } else {
              shortsUsage = {
                date: today,
                youtube_shorts: Math.max(curToday.youtube_shorts, incoming.youtube_shorts),
                instagram_reels: Math.max(curToday.instagram_reels, incoming.instagram_reels),
                tiktok: Math.max(curToday.tiktok, incoming.tiktok),
                facebook_reels: Math.max(curToday.facebook_reels, incoming.facebook_reels),
                bonusMin: incoming.bonusMin,
                blockedToday: Math.max(curToday.blockedToday, incoming.blockedToday),
              };
            }
          } else {
            shortsUsage = incoming;
            unsavedTicks = 0;
          }
        }
        if (changes.desktopStatus) {
          desktopStatus = changes.desktopStatus.newValue || null;
        }
        redirecting = false;
        enforceState();
      });
    } catch (_err) {
      // Extension context may be invalidated during reload
    }
  }

  const observer = new MutationObserver(() => {
    if (!storageReady) return;
    handleUrlChange();
    const mode = shortsConfig[PLATFORM] || "hide";
    const path = String(window.location.pathname || "").toLowerCase();
    const maybeWatchOverlay = PLATFORM === "facebook_reels" && /^\/(watch|videos)(\/|$)/.test(path);
    if (mode === "hide" || getActiveCurfewReason() || (mode === "budget" && maybeWatchOverlay)) {
      scheduleScan();
    }
  });

  function startObserver() {
    if (document.documentElement) {
      observer.observe(document.documentElement, { childList: true, subtree: true });
    }
  }

  loadStorageAndStart();
  if (document.documentElement) {
    startObserver();
  } else {
    document.addEventListener("DOMContentLoaded", startObserver, { once: true });
  }

  window.addEventListener("popstate", () => handleUrlChange(false));
  if (window.navigation && typeof window.navigation.addEventListener === "function") {
    window.navigation.addEventListener("currententrychange", () => handleUrlChange(true));
  }
  if (typeof chrome !== "undefined" && chrome.runtime && chrome.runtime.onMessage && chrome.runtime.onMessage.addListener) {
    chrome.runtime.onMessage.addListener((msg) => {
      if (msg && msg.type === "SPA_URL_CHANGED") {
        handleUrlChange(true);
      }
    });
  }
  window.addEventListener("yt-navigate-finish", () => {
    redirecting = false;
    lastUrl = window.location.href;
    enforceState();
  });
  document.addEventListener("visibilitychange", () => {
    if (document.visibilityState === "visible") {
      enforceState();
    } else if (unsavedTicks > 0) {
      flushUsageToStorage(true);
    }
  });
  window.addEventListener("pagehide", () => {
    if (unsavedTicks > 0) {
      flushUsageToStorage(true);
    }
  });

  setInterval(handleUrlChange, 1000);
  if (!tickTimer) {
    tickTimer = setInterval(tickBudget, 1000);
  }
})();
"""


def build_x_guard_shorts_blocked_html() -> str:
    """Return strict MV3 CSP-compliant Short-Form Regulator interstitial HTML."""
    return """<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="utf-8">
  <title data-i18n="sb_page_title">Short-Form Video Paused — Miqat Guard</title>
  <link rel="stylesheet" href="shorts_blocked.css">
</head>
<body>
  <main class="shell">
    <section class="card">
      <div id="reasonBadge" class="badge" data-i18n="sb_badge_default">Short-Form Guard</div>
      <h1 id="platformHeading">Short-Form Video Paused</h1>
      <p id="reasonDesc" class="subtitle">
        This short-form video feed is currently paused to protect your attention.
      </p>

      <div class="usage-grid">
        <div class="stat-box">
          <div class="stat-label" data-i18n="sb_used_lbl">Used Today</div>
          <div id="usedVal" class="stat-val">00:00</div>
        </div>
        <div class="stat-box">
          <div class="stat-label" data-i18n="sb_rem_lbl">Remaining</div>
          <div id="remainingVal" class="stat-val">00:00</div>
        </div>
      </div>

      <div id="statusMsg" class="status-msg"></div>

      <div class="actions">
        <button id="backBtn" class="btn btn-secondary" type="button" data-i18n="fb_back">Go Back</button>
        <button id="extendBtn" class="btn btn-primary" type="button" data-i18n="sb_extend_btn">+10 min Extension</button>
      </div>
    </section>
  </main>
  <script src="ext_i18n.js"></script>
  <script src="shorts_blocked.js"></script>
</body>
</html>
"""


def build_x_guard_shorts_blocked_css() -> str:
    """Return theme-aware calm stylesheet for the Short-Form Regulator interstitial."""
    return build_x_guard_theme_vars_css() + """* {
  box-sizing: border-box;
  margin: 0;
  padding: 0;
}

body {
  min-height: 100vh;
  background: radial-gradient(circle at top, var(--mq-sidebar) 0%, var(--mq-bg) 65%);
  color: var(--mq-text);
  font-family: "Noto Sans", "Inter", system-ui, -apple-system, sans-serif;
  display: flex;
  align-items: center;
  justify-content: center;
  padding: 20px;
}

.shell {
  width: 100%;
  max-width: 520px;
}

.card {
  background: var(--mq-card);
  border: 1px solid var(--mq-border);
  border-radius: 14px;
  padding: 32px 26px;
  box-shadow: 0 18px 42px var(--mq-shadow);
  text-align: center;
  display: flex;
  flex-direction: column;
  gap: 16px;
}

.badge {
  align-self: center;
  background: var(--mq-accent-soft);
  color: var(--mq-info-text);
  border: 1px solid var(--mq-accent-border);
  border-radius: 999px;
  padding: 4px 12px;
  font-size: 12px;
  font-weight: 800;
}

.badge.warn {
  background: var(--mq-warn-soft);
  color: var(--mq-warn-text);
  border-color: var(--mq-warn);
}

h1 {
  font-size: 24px;
  font-weight: 800;
  color: var(--mq-text);
}

.subtitle {
  color: var(--mq-text-sec);
  font-size: 14px;
  line-height: 1.55;
}

.usage-grid {
  display: flex;
  gap: 12px;
}

.stat-box {
  flex: 1;
  background: var(--mq-surface);
  border: 1px solid var(--mq-border);
  border-radius: 12px;
  padding: 14px 12px;
}

.stat-label {
  font-size: 11px;
  font-weight: 700;
  letter-spacing: 0.08em;
  text-transform: uppercase;
  color: var(--mq-text-muted);
}

.stat-val {
  font-size: 28px;
  font-weight: 800;
  color: var(--mq-primary);
  margin-top: 4px;
  font-variant-numeric: tabular-nums;
}

.status-msg {
  font-size: 12.5px;
  color: var(--mq-warn-text);
  min-height: 18px;
  line-height: 1.4;
}

.actions {
  display: flex;
  justify-content: center;
  gap: 10px;
  flex-wrap: wrap;
}

.btn {
  border-radius: 9px;
  padding: 10px 18px;
  font-size: 13px;
  font-weight: 700;
  cursor: pointer;
  border: 1px solid var(--mq-border-strong);
}

.btn-secondary {
  background: var(--mq-surface);
  color: var(--mq-text);
}

.btn-secondary:hover {
  filter: brightness(1.06);
}

.btn-primary {
  background: var(--mq-primary-soft);
  border-color: var(--mq-primary-border);
  color: var(--mq-primary);
}

.btn-primary:hover:enabled {
  filter: brightness(1.08);
}

.btn:disabled {
  opacity: 0.45;
  cursor: not-allowed;
}
"""


def build_x_guard_shorts_blocked_js() -> str:
    """Return strict MV3 CSP-compliant controller for Short-Form Regulator interstitial."""
    return """// Generated by Miqat Guard (Miqat Layer 3 — Short-Form Regulator)
(function () {
  "use strict";

  const I18N = window.MiqatI18n;
  function tr(key, vars) {
    return I18N ? I18N.t(key, vars) : key;
  }

  const params = new URLSearchParams(window.location.search);
  const PLATFORM = params.get("platform") || "youtube_shorts";
  const REASON = params.get("reason") || "hard_block";

  const PLATFORM_NAMES = {
    youtube_shorts: "YouTube Shorts",
    instagram_reels: "Instagram Reels",
    tiktok: "TikTok",
    facebook_reels: "Facebook Reels",
  };

  const REASON_META = {
    hard_block: {
      badge: "Hard Block",
      warn: false,
      desc: "This platform is set to Hide mode in your Short-Form Regulator.",
    },
    budget: {
      badge: "Daily Budget Used",
      warn: true,
      desc: "You have used your short-form video budget for today. Take a restful break.",
    },
    focus: {
      badge: "Focus Lock Curfew",
      warn: true,
      desc: "Short-form video is locked during your active Focus session.",
    },
    prayer: {
      badge: "Pre-Prayer Curfew",
      warn: true,
      desc: "Short-form video is paused as the next prayer approaches.",
    },
  };

  const DEFAULT_SHORTS_CONFIG = {
    youtube_shorts: "hide",
    instagram_reels: "hide",
    tiktok: "hide",
    facebook_reels: "hide",
    dailyBudgetMin: 15,
  };
  const DEFAULT_SHORTS_USAGE = {
    date: "",
    youtube_shorts: 0,
    instagram_reels: 0,
    tiktok: 0,
    facebook_reels: 0,
    bonusMin: 0,
  };

  const reasonBadge = document.getElementById("reasonBadge");
  const platformHeading = document.getElementById("platformHeading");
  const reasonDesc = document.getElementById("reasonDesc");
  const usedVal = document.getElementById("usedVal");
  const remainingVal = document.getElementById("remainingVal");
  const statusMsg = document.getElementById("statusMsg");
  const backBtn = document.getElementById("backBtn");
  const extendBtn = document.getElementById("extendBtn");

  let shortsConfig = Object.assign({}, DEFAULT_SHORTS_CONFIG);
  let shortsUsage = Object.assign({}, DEFAULT_SHORTS_USAGE);
  let desktopStatus = null;
  let savedUiTheme = "nocturnal_emerald";

  function getLocalDateKey() {
    const d = new Date();
    return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`;
  }

  function normalizeUsageForToday(usage) {
    const today = getLocalDateKey();
    if (!usage || typeof usage !== "object" || usage.date !== today) {
      return {
        date: today,
        youtube_shorts: 0,
        instagram_reels: 0,
        tiktok: 0,
        facebook_reels: 0,
        bonusMin: 0,
        blockedToday: 0,
      };
    }
    return {
      date: today,
      youtube_shorts: Math.max(0, Math.floor(Number(usage.youtube_shorts || 0) || 0)),
      instagram_reels: Math.max(0, Math.floor(Number(usage.instagram_reels || 0) || 0)),
      tiktok: Math.max(0, Math.floor(Number(usage.tiktok || 0) || 0)),
      facebook_reels: Math.max(0, Math.floor(Number(usage.facebook_reels || 0) || 0)),
      bonusMin: Math.max(0, Math.floor(Number(usage.bonusMin || 0) || 0)),
      blockedToday: Math.max(0, Math.floor(Number(usage.blockedToday || 0) || 0)),
    };
  }

  function normalizeUsage(raw) {
    return normalizeUsageForToday(raw);
  }

  function formatMMSS(sec) {
    const s = Math.max(0, Math.floor(Number(sec || 0)));
    const mm = String(Math.floor(s / 60)).padStart(2, "0");
    const ss = String(s % 60).padStart(2, "0");
    return mm + ":" + ss;
  }

  function isCurfewLocked() {
    if (REASON === "focus" || REASON === "prayer") return true;
    if (!desktopStatus || typeof desktopStatus !== "object") return false;
    const sp = desktopStatus.shorts_policy || {};
    const focusCurfew = Boolean(
      desktopStatus.focus_lock &&
        desktopStatus.focus_lock.active === true &&
        sp.block_during_focus !== false
    );
    const prayerCurfew = Boolean(
      desktopStatus.prayer_curfew_active === true &&
        sp.block_before_prayer !== false
    );
    return focusCurfew || prayerCurfew;
  }

  function isStrictCooldownLocked() {
    const g = desktopStatus && desktopStatus.guard;
    const untilEpoch = Number(g && g.strict_until_epoch ? g.strict_until_epoch : 0);
    return Boolean(g && g.strict_locked && untilEpoch > Date.now() / 1000);
  }

  function render() {
    if (window.MiqatTheme) {
      window.MiqatTheme.applyTheme(window.MiqatTheme.resolveTheme(desktopStatus, savedUiTheme));
    }
    if (I18N) {
      I18N.setLang(I18N.resolveLang(desktopStatus), true);
      document.title = tr("sb_page_title");
      I18N.applyDom();
    }
    const pName = PLATFORM_NAMES[PLATFORM] || "Short-Form Video";
    const metaKey = REASON_META[REASON] ? REASON : "hard_block";
    const meta = REASON_META[metaKey];

    const secularMode = Boolean(desktopStatus && desktopStatus.anchor_mode && desktopStatus.anchor_mode !== "prayer");
    const suffix = metaKey === "hard_block" ? "hard" : metaKey;
    const useAnchorCurfew = metaKey === "prayer" && secularMode;
    platformHeading.textContent = tr("sb_paused_heading", { platform: pName });
    reasonBadge.textContent = tr(useAnchorCurfew ? "sb_anchor_badge" : "sb_" + suffix + "_badge");
    reasonBadge.className = meta.warn ? "badge warn" : "badge";
    reasonDesc.textContent = tr(useAnchorCurfew ? "sb_anchor_desc" : "sb_" + suffix + "_desc");

    const usage = normalizeUsage(shortsUsage);
    const budgetMin = Math.max(5, Math.min(60, Number(shortsConfig.dailyBudgetMin || 15) || 15));
    const usedSec = usage.youtube_shorts + usage.instagram_reels + usage.tiktok + usage.facebook_reels;
    const totalBudgetSec = (budgetMin + usage.bonusMin) * 60;
    const leftSec = Math.max(0, totalBudgetSec - usedSec);

    usedVal.textContent = formatMMSS(usedSec);
    remainingVal.textContent = formatMMSS(leftSec);

    const curfew = isCurfewLocked();
    const strict = isStrictCooldownLocked();
    if (curfew) {
      extendBtn.disabled = true;
      statusMsg.textContent = tr("sb_msg_curfew");
    } else if (strict) {
      extendBtn.disabled = true;
      statusMsg.textContent = tr("sb_msg_strict");
    } else if (REASON === "hard_block") {
      extendBtn.disabled = false;
      statusMsg.textContent = tr("sb_msg_tip");
    } else {
      extendBtn.disabled = false;
      statusMsg.textContent = "";
    }
  }

  backBtn.addEventListener("click", () => {
    if (window.history.length > 1) {
      window.history.back();
    } else {
      window.close();
    }
  });

  extendBtn.addEventListener("click", () => {
    if (isCurfewLocked() || isStrictCooldownLocked()) {
      render();
      return;
    }
    const query = new URLSearchParams({
      action: "shorts_extend",
      platform: PLATFORM,
      minutes: "10",
    }).toString();
    const url = chrome.runtime.getURL("calm_gate.html?" + query);
    if (chrome.tabs && typeof chrome.tabs.create === "function") {
      chrome.tabs.create({ url });
    } else {
      window.location.href = url;
    }
  });

  if (typeof chrome !== "undefined" && chrome.storage && chrome.storage.local) {
    chrome.storage.local.get(["shortsConfig", "shortsUsage", "desktopStatus", "uiTheme"], (items) => {
      if (items.shortsConfig && typeof items.shortsConfig === "object") {
        shortsConfig = Object.assign({}, DEFAULT_SHORTS_CONFIG, items.shortsConfig);
      }
      shortsUsage = normalizeUsage(items.shortsUsage);
      desktopStatus = items.desktopStatus || null;
      savedUiTheme = String(items.uiTheme || "nocturnal_emerald");
      render();
    });

    chrome.storage.onChanged.addListener((changes, areaName) => {
      if (areaName !== "local") return;
      if (changes.uiTheme) {
        savedUiTheme = String(changes.uiTheme.newValue || "nocturnal_emerald");
      }
      if (changes.shortsConfig && changes.shortsConfig.newValue) {
        shortsConfig = Object.assign({}, DEFAULT_SHORTS_CONFIG, changes.shortsConfig.newValue);
      }
      if (changes.shortsUsage) {
        shortsUsage = normalizeUsage(changes.shortsUsage.newValue);
      }
      if (changes.desktopStatus) {
        desktopStatus = changes.desktopStatus.newValue || null;
      }
      render();
    });
  } else {
    render();
  }
})();
"""


def install_x_guard_extension(
    mode: str = "hide_post",
    target_dir: Path | None = None,
    calm_levels: int = 5,
    local_bridge_token: str | None = None,
    bridge_port: int = 48731,
) -> Path:
    """Write the complete MV3 X/Twitter Guard extension (icons + popup + Calm Gate + Focus Lock)."""
    if mode not in X_GUARD_MODES:
        raise ValueError(f"Unsupported X guard mode {mode!r}. Expected one of {X_GUARD_MODES}.")
    out_dir = Path(target_dir) if target_dir is not None else X_GUARD_EXT_DIR
    out_dir.mkdir(parents=True, exist_ok=True)
    icons_dir = out_dir / "icons"
    icons_dir.mkdir(parents=True, exist_ok=True)

    text_files: dict[str, str] = {
        "manifest.json": json.dumps(build_x_guard_manifest(), indent=2, ensure_ascii=False) + "\n",
        "ext_i18n.js": build_x_guard_ext_i18n_js(),
        "background.js": build_x_guard_background_js(default_mode=mode, calm_levels=calm_levels),
        "content.js": build_x_guard_content_js(mode),
        "shorts_regulator.js": build_x_guard_shorts_regulator_js(),
        "popup.html": build_x_guard_popup_html(),
        "popup.css": build_x_guard_popup_css(),
        "popup.js": build_x_guard_popup_js(),
        "calm_gate.html": build_x_guard_calm_gate_html(),
        "calm_gate.css": build_x_guard_calm_gate_css(),
        "calm_gate.js": build_x_guard_calm_gate_js(),
        "focus_blocked.html": build_x_guard_focus_blocked_html(),
        "focus_blocked.css": build_x_guard_focus_blocked_css(),
        "focus_blocked.js": build_x_guard_focus_blocked_js(),
        "shorts_blocked.html": build_x_guard_shorts_blocked_html(),
        "shorts_blocked.css": build_x_guard_shorts_blocked_css(),
        "shorts_blocked.js": build_x_guard_shorts_blocked_js(),
    }
    for rel, content in text_files.items():
        (out_dir / rel).write_text(content, encoding="utf-8")

    for icon_size in (16, 48, 128):
        (icons_dir / f"icon{icon_size}.png").write_bytes(generate_shield_png(icon_size))

    if isinstance(local_bridge_token, str) and local_bridge_token.strip():
        local_cfg = {
            "bridge_token": str(local_bridge_token.strip()),
            "bridge_port": int(bridge_port),
        }
        (out_dir / "local_config.json").write_text(
            json.dumps(local_cfg, indent=2) + "\n",
            encoding="utf-8",
        )
    return out_dir


_X_MODE_RE = re.compile(r'const\s+MODE\s*=\s*"([^"]+)"')


def get_x_guard_status(target_dir: Path | None = None) -> dict:
    """Inspect whether all required X/Twitter Guard extension files exist and active mode."""
    out_dir = Path(target_dir) if target_dir is not None else X_GUARD_EXT_DIR
    missing = [name for name in X_GUARD_REQUIRED_FILES if not (out_dir / name).is_file()]
    if missing:
        return {"installed": False, "mode": None, "path": str(out_dir), "missing": missing}

    mode: str | None = None
    try:
        js_text = (out_dir / "content.js").read_text(encoding="utf-8", errors="ignore")
        m = _X_MODE_RE.search(js_text)
        if m:
            mode = m.group(1)
    except OSError:
        return {"installed": False, "mode": None, "path": str(out_dir), "missing": ["content.js"]}
    return {"installed": True, "mode": mode, "path": str(out_dir), "missing": []}


def run_privileged_helper(args: list[str]) -> tuple[bool, str]:
    """Run miqat-guard-helper.py via pkexec. Handles cancellation/errors gracefully."""
    pkexec_bin = shutil.which("pkexec") or "/usr/bin/pkexec"
    if not HELPER_PATH.is_file():
        return (False, f"Helper script not found: {HELPER_PATH}")
    cmd = [pkexec_bin, "/usr/bin/python3", str(HELPER_PATH), *args]
    try:
        proc = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            timeout=120,
            check=False,
        )
    except FileNotFoundError:
        return (False, "pkexec is not installed on this system.")
    except subprocess.TimeoutExpired:
        return (False, "Authorization timed out.")
    except Exception as exc:
        return (False, str(exc))

    if proc.returncode == 0:
        return (True, proc.stdout.strip() or "Protection updated.")
    if proc.returncode in (126, 127):
        return (False, "Authorization cancelled or dismissed.")
    err = proc.stderr.strip() or proc.stdout.strip()
    return (False, err or f"Helper failed with exit code {proc.returncode}.")


# ---------------------------------------------------------------------------
# Layer 2: KWin Active Browser Guard (Wayland D-Bus Scripting)
# ---------------------------------------------------------------------------

@pyqtClassInfo("D-Bus Interface", GUARD_IFACE)
class _KWinGuardBridge(QObject):
    blocked = pyqtSignal(str, str)

    @pyqtSlot(str, str)
    def reportBlocked(self, app_name: str, keyword: str):
        self.blocked.emit(str(app_name), str(keyword))


class KWinContentGuard(QObject):
    """Monitors browser window captions on KDE Plasma 6 Wayland without closing browser apps."""

    window_blocked = pyqtSignal(str, str)  # (app, matched_keyword)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.service_name = f"{GUARD_SERVICE_PREFIX}.p{os.getpid()}"
        self.bus = None
        self.bridge = _KWinGuardBridge(self)
        self.bridge.blocked.connect(self.window_blocked.emit)
        self._script_id: int | None = None
        self._active = False
        self._dbus_registered = False

        if not IS_WINDOWS and HAS_QT_DBUS and QDBusConnection is not None:
            try:
                bus = QDBusConnection.sessionBus()
                if bus is not None and bus.isConnected():
                    self.bus = bus
                    self._dbus_registered = bool(
                        self.bus.registerService(self.service_name)
                        and self.bus.registerObject(
                            GUARD_PATH,
                            self.bridge,
                            QDBusConnection.RegisterOption.ExportAllSlots,
                        )
                    )
            except Exception:
                self.bus = None
                self._dbus_registered = False

        atexit.register(self.stop)

    @property
    def is_active(self) -> bool:
        return self._active

    def _dbus_call(self, path: str, iface: str, method: str, args: list | None = None):
        if self.bus is None or not self.bus.isConnected():
            return None
        try:
            msg = QDBusMessage.createMethodCall("org.kde.KWin", path, iface, method)
            if args:
                msg.setArguments(args)
            return self.bus.call(msg)
        except Exception:
            return None

    def _unload_script(self, script_id: int | None = None):
        if self.bus is None or not self.bus.isConnected():
            return
        if script_id is not None and script_id >= 0:
            self._dbus_call(f"/Scripting/Script{script_id}", "org.kde.kwin.Script", "stop")
        self._dbus_call("/Scripting", "org.kde.kwin.Scripting", "unloadScript", [GUARD_PLUGIN])

    def _build_js(self, keywords: list[str], action: str) -> str:
        safe_action = "minimize" if action == "minimize" else "close"
        clean_kw = list(dict.fromkeys(k.strip().lower() for k in keywords if k and k.strip()))
        self_pid = os.getpid()
        return f"""
        (function () {{
            var SELF_PID = {self_pid};
            var KEYWORDS = {json.dumps(clean_kw)};
            var BROWSERS = {json.dumps(list(BROWSER_CLASS_KEYWORDS))};
            var EXCLUDED = {json.dumps(list(EXCLUDED_WINDOW_TITLES))};
            var ACTION = {json.dumps(safe_action)};
            var SERVICE = {json.dumps(self.service_name)};
            var PATH = {json.dumps(GUARD_PATH)};
            var IFACE = {json.dumps(GUARD_IFACE)};
            var watched = {{}};
            var lastReported = {{}};

            function getWins() {{
                return (typeof workspace.windowList === "function")
                    ? workspace.windowList()
                    : workspace.clientList();
            }}

            function isBrowser(cls) {{
                for (var i = 0; i < BROWSERS.length; i++) {{
                    if (cls.indexOf(BROWSERS[i]) !== -1) return true;
                }}
                return false;
            }}

            function isExcluded(cap, cls, w) {{
                if (w && typeof w.pid === "number" && w.pid === SELF_PID) return true;
                if (cls && (cls.indexOf("miqat") !== -1 || cls.indexOf("amman-schedule") !== -1)) return true;
                for (var i = 0; i < EXCLUDED.length; i++) {{
                    if (cap.indexOf(EXCLUDED[i]) !== -1) return true;
                }}
                return false;
            }}

            function matchKeyword(capLower) {{
                for (var i = 0; i < KEYWORDS.length; i++) {{
                    if (capLower.indexOf(KEYWORDS[i]) !== -1) return KEYWORDS[i];
                }}
                return "";
            }}

            function checkWindow(w) {{
                if (!w || w.specialWindow || w.skipTaskbar) return;
                var rawCap = String(w.caption || "");
                var cls = String(w.resourceClass || "").toLowerCase();
                if (!rawCap || isExcluded(rawCap, cls, w)) return;
                if (!isBrowser(cls)) return;

                var kw = matchKeyword(rawCap.toLowerCase());
                if (!kw) return;
                if (ACTION === "minimize" && w.minimized) return;

                var id = String(w.internalId || "");
                var sig = kw + "|" + rawCap;
                if (id && lastReported[id] === sig) return;
                if (id) lastReported[id] = sig;

                // Never close or kill entire browser windows (Edge/Chrome/Firefox/Brave).
                // Tab-level closing is delegated to the Miqat Guard MV3 extension via bridge.
                if (ACTION === "minimize") {{
                    w.minimized = true;
                }}

                callDBus(SERVICE, PATH, IFACE, "reportBlocked", cls, kw);
            }}

            function watchWindow(w) {{
                if (!w || !w.internalId) return;
                var id = String(w.internalId);
                if (watched[id]) return;
                watched[id] = true;
                if (w.captionChanged) {{
                    w.captionChanged.connect(function () {{
                        var rawCap = String(w.caption || "");
                        if (rawCap && !matchKeyword(rawCap.toLowerCase())) {{
                            delete lastReported[id];
                        }}
                        checkWindow(w);
                    }});
                }}
            }}

            function scanAll() {{
                var wins = getWins();
                for (var i = 0; i < wins.length; i++) {{
                    watchWindow(wins[i]);
                    checkWindow(wins[i]);
                }}
            }}

            if (workspace.windowActivated) {{
                workspace.windowActivated.connect(function (w) {{
                    if (w) {{
                        watchWindow(w);
                        checkWindow(w);
                    }}
                }});
            }}
            if (workspace.windowAdded) {{
                workspace.windowAdded.connect(function (w) {{
                    if (w) {{
                        watchWindow(w);
                        checkWindow(w);
                    }}
                }});
            }}
            scanAll();
        }})();
        """

    def start(self, keywords: list[str], action: str = "close") -> bool:
        """Load and activate the KWin caption guard script. Returns False if unavailable."""
        self.stop()
        clean_kw = [k.strip().lower() for k in keywords if k and k.strip()]
        if not clean_kw:
            return False
        if self.bus is None or not self.bus.isConnected():
            return False

        try:
            APP_DIR.mkdir(parents=True, exist_ok=True)
            js_path = APP_DIR / GUARD_JS_FILE
            js_path.write_text(self._build_js(clean_kw, action), encoding="utf-8")
        except OSError:
            return False

        self._unload_script()
        reply = self._dbus_call(
            "/Scripting",
            "org.kde.kwin.Scripting",
            "loadScript",
            [str(js_path), GUARD_PLUGIN],
        )
        if reply is None or reply.type() == QDBusMessage.MessageType.ErrorMessage or not reply.arguments():
            return False

        try:
            script_id = int(reply.arguments()[0])
        except (TypeError, ValueError):
            return False
        if script_id < 0:
            return False

        run_reply = self._dbus_call(f"/Scripting/Script{script_id}", "org.kde.kwin.Script", "run")
        if run_reply is None or run_reply.type() == QDBusMessage.MessageType.ErrorMessage:
            alt = self._dbus_call(f"/{script_id}", "org.kde.kwin.Script", "run")
            if alt is None or alt.type() == QDBusMessage.MessageType.ErrorMessage:
                self._dbus_call("/Scripting", "org.kde.kwin.Scripting", "start")

        self._script_id = script_id
        self._active = True
        return True

    def stop(self):
        """Unload the KWin guard script cleanly."""
        if not self._active and self._script_id is None:
            return
        self._unload_script(self._script_id)
        self._script_id = None
        self._active = False


# ---------------------------------------------------------------------------
# UI Components (Dark theme matching miqat.py)
# ---------------------------------------------------------------------------

class StrictDisableDialog(QDialog):
    """Anti-bypass confirmation dialog enforcing cooldown locks or phrase + 60s timer."""

    COUNTDOWN_SECONDS = 60

    def __init__(self, cfg: dict, action_label: str = "disable protection", parent=None):
        super().__init__(parent)
        self.cfg = cfg if isinstance(cfg, dict) else {}
        self.action_label = action_label
        self.setWindowTitle("Content Guard — Confirm Change")
        self.setMinimumWidth(460)

        self._locked, self._lock_remaining = is_strict_locked(self.cfg)
        self._strict_mode = self.cfg.get("strict_mode", "none")
        self._timer_remaining = self.COUNTDOWN_SECONDS if (not self._locked and self._strict_mode == "phrase_timer") else 0

        lay = QVBoxLayout(self)
        lay.setSpacing(12)
        lay.setContentsMargins(18, 16, 18, 16)

        self._lbl_title = QLabel()
        self._lbl_title.setStyleSheet("font-size: 16px; font-weight: 800; color: #f8fafc;")
        lay.addWidget(self._lbl_title)

        self._lbl_desc = QLabel()
        self._lbl_desc.setWordWrap(True)
        self._lbl_desc.setStyleSheet("color: #cbd5e1; font-size: 13px;")
        lay.addWidget(self._lbl_desc)

        self._lbl_countdown = QLabel()
        self._lbl_countdown.setStyleSheet("font-size: 15px; font-weight: 700; color: #f59e0b;")
        self._lbl_countdown.setVisible(False)
        lay.addWidget(self._lbl_countdown)

        self._bar = QProgressBar()
        self._bar.setRange(0, self.COUNTDOWN_SECONDS)
        self._bar.setValue(0)
        self._bar.setVisible(False)
        lay.addWidget(self._bar)

        self._lbl_phrase = QLabel()
        self._lbl_phrase.setWordWrap(True)
        self._lbl_phrase.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self._lbl_phrase.setStyleSheet(
            "background: #181f2c; border: 1px solid #2b384e; border-radius: 6px; "
            "padding: 8px; color: #38bdf8; font-weight: 700;"
        )
        self._lbl_phrase.setVisible(False)
        lay.addWidget(self._lbl_phrase)

        self._txt_phrase = QLineEdit()
        self._txt_phrase.setPlaceholderText("Type the exact phrase above...")
        self._txt_phrase.textChanged.connect(self._update_proceed_state)
        self._txt_phrase.setVisible(False)
        lay.addWidget(self._txt_phrase)

        btn_row = QHBoxLayout()
        btn_row.addStretch()
        self.btn_cancel = QPushButton("Cancel")
        self.btn_cancel.clicked.connect(self.reject)
        self.btn_proceed = QPushButton("Proceed")
        self.btn_proceed.setObjectName("warn")
        self.btn_proceed.clicked.connect(self._on_proceed)
        btn_row.addWidget(self.btn_cancel)
        btn_row.addWidget(self.btn_proceed)
        lay.addLayout(btn_row)

        self._tick_timer = QTimer(self)
        self._tick_timer.setInterval(1000)
        self._tick_timer.timeout.connect(self._on_tick)

        self._configure_mode()

    def _configure_mode(self):
        if self._locked:
            self._lbl_title.setText("Cooldown Lock Active")
            self._lbl_desc.setText(
                f"You cannot {self.action_label} until the cooldown lock expires."
            )
            self._lbl_countdown.setVisible(True)
            self._lbl_countdown.setText(f"Locked for: {format_duration(self._lock_remaining)}")
            self._bar.setVisible(False)
            self._lbl_phrase.setVisible(False)
            self._txt_phrase.setVisible(False)
            self.btn_cancel.setText("Close")
            self.btn_proceed.setEnabled(False)
            self.btn_proceed.setText("Locked")
            self._tick_timer.start()
        elif self._strict_mode == "phrase_timer":
            self._lbl_title.setText("Accountability Pause")
            self._lbl_desc.setText(
                f"To {self.action_label}, wait {self.COUNTDOWN_SECONDS} seconds and type the phrase below verbatim:"
            )
            self._lbl_countdown.setVisible(True)
            self._lbl_countdown.setText(f"Wait remaining: {self._timer_remaining}s")
            self._bar.setVisible(True)
            self._bar.setValue(self.COUNTDOWN_SECONDS - self._timer_remaining)
            self._lbl_phrase.setVisible(True)
            self._lbl_phrase.setText(ACCOUNTABILITY_PHRASE)
            self._txt_phrase.setVisible(True)
            self.btn_cancel.setText("Keep Protection On")
            self.btn_proceed.setText("Proceed")
            self._update_proceed_state()
            self._tick_timer.start()
        else:
            self._lbl_title.setText("Confirm Action")
            self._lbl_desc.setText(f"Are you sure you want to {self.action_label}?")
            self._lbl_countdown.setVisible(False)
            self._bar.setVisible(False)
            self._lbl_phrase.setVisible(False)
            self._txt_phrase.setVisible(False)
            self.btn_proceed.setEnabled(True)

    def _on_tick(self):
        if self._locked:
            locked, rem = is_strict_locked(self.cfg)
            self._locked = locked
            self._lock_remaining = rem
            if locked:
                self._lbl_countdown.setText(f"Locked for: {format_duration(rem)}")
            else:
                self._tick_timer.stop()
                self._lbl_countdown.setText("Cooldown expired.")
                self.btn_proceed.setEnabled(True)
                self.btn_proceed.setText("Proceed")
        elif self._strict_mode == "phrase_timer":
            if self._timer_remaining > 0:
                self._timer_remaining -= 1
                self._bar.setValue(self.COUNTDOWN_SECONDS - self._timer_remaining)
                if self._timer_remaining > 0:
                    self._lbl_countdown.setText(f"Wait remaining: {self._timer_remaining}s")
                else:
                    self._lbl_countdown.setText("Wait complete — type the phrase to proceed.")
                    self._lbl_countdown.setStyleSheet("font-size: 14px; font-weight: 700; color: #10b981;")
                    self._tick_timer.stop()
            self._update_proceed_state()

    def _update_proceed_state(self):
        if self._locked:
            self.btn_proceed.setEnabled(False)
            return
        if self._strict_mode == "phrase_timer":
            phrase_ok = self._txt_phrase.text().strip() == ACCOUNTABILITY_PHRASE
            self.btn_proceed.setEnabled(self._timer_remaining <= 0 and phrase_ok)
        else:
            self.btn_proceed.setEnabled(True)

    def _on_proceed(self):
        if self._locked:
            return
        if self._strict_mode == "phrase_timer":
            if self._timer_remaining > 0 or self._txt_phrase.text().strip() != ACCOUNTABILITY_PHRASE:
                return
        self.accept()


class ContentGuardTab(QWidget):
    """Settings and live dashboard tab for the 2-layer Content Blocker."""

    def __init__(
        self,
        data: dict,
        on_save,
        tray=None,
        notify_fn=None,
        bridge_server=None,
        embed_layer3: bool = True,
        parent=None,
    ):
        super().__init__(parent)
        self.data = data
        self.on_save = on_save
        self.tray = tray
        self.notify_fn = notify_fn
        self.bridge_server = bridge_server
        self._embed_layer3 = bool(embed_layer3)
        ensure_guard_config(self.data)
        self._cfg = self.data["content_guard"]

        self.kwin_guard = KWinContentGuard(self)
        self.kwin_guard.window_blocked.connect(self._on_window_blocked)

        self._helper_proc: QProcess | None = None
        self._helper_stdout: list[str] = []
        self._helper_stderr: list[str] = []
        self._helper_tmp_file: Path | None = None
        self._helper_context: dict = {}

        self._build_ui()
        self._refresh_custom_domains()
        self._refresh_custom_keywords()
        self._refresh_intercept_log()
        self._update_strict_ui()

        if self._cfg.get("kwin_guard_enabled", True):
            self._start_kwin_guard()

        self.refresh_status()

        self._lock_timer = QTimer(self)
        self._lock_timer.setInterval(1000)
        self._lock_timer.timeout.connect(self._tick_lock_label)
        locked, _ = is_strict_locked(self._cfg)
        if locked:
            self._lock_timer.start()

    # -- Helper accessors --

    def _combined_domains(self) -> list[str]:
        all_d: set[str] = set()
        for d in DEFAULT_ADULT_DOMAINS:
            norm = normalize_domain(d)
            if norm:
                all_d.add(norm)
        for d in self._cfg.get("custom_domains", []):
            norm = normalize_domain(d)
            if norm:
                all_d.add(norm)
        return sorted(all_d)

    def _combined_keywords(self) -> list[str]:
        kws = list(DEFAULT_NSFW_KEYWORDS)
        for k in self._cfg.get("custom_keywords", []):
            clean = str(k).strip().lower()
            if clean and clean not in kws:
                kws.append(clean)
        return kws

    def _start_kwin_guard(self) -> bool:
        action = self._cfg.get("kwin_action", "close")
        return self.kwin_guard.start(self._combined_keywords(), action=action)

    def refresh_urges_badge(self) -> None:
        cfg_count = max(0, int(self._cfg.get("urges_defeated", 0) or 0))
        legacy_guard = self.data.get("guard")
        if isinstance(legacy_guard, dict):
            try:
                legacy_count = max(0, int(legacy_guard.get("urges_defeated", 0) or 0))
            except (TypeError, ValueError):
                legacy_count = 0
            if legacy_count > cfg_count:
                cfg_count = legacy_count
                self._cfg["urges_defeated"] = cfg_count
        if hasattr(self, "lbl_urges_badge"):
            self.lbl_urges_badge.setText(f"🛡️ {tr('urges_overcome', count=cfg_count)}")

    def _refresh_urges_badge(self) -> None:
        self.refresh_urges_badge()

    def _confirm_disable(self, action_label: str) -> bool:
        if self._cfg.get("calm_gate_enabled", True):
            levels = max(3, min(7, int(self._cfg.get("calm_gate_levels", 5))))
            gate = CalmGateDialog(levels=levels, action_label=action_label, parent=self)
            res = gate.exec()
            if res == RESULT_KEPT_GUARD:
                self._cfg["urges_defeated"] = int(self._cfg.get("urges_defeated", 0)) + 1
                # Mirror into data["guard"]["urges_defeated"] if legacy section exists
                self.data.setdefault("guard", {})["urges_defeated"] = self._cfg["urges_defeated"]
                self.on_save()
                self._refresh_urges_badge()
                return False
            if res != RESULT_UNLOCK:
                return False

        locked, _ = is_strict_locked(self._cfg)
        mode = self._cfg.get("strict_mode", "none")
        if not locked and mode == "none":
            return True
        dlg = StrictDisableDialog(self._cfg, action_label=action_label, parent=self)
        return dlg.exec() == QDialog.DialogCode.Accepted

    def confirm_weaken(self, action_label: str) -> bool:
        """Run Calm Gate / Strict Disable confirmation before weakening a guard control."""
        return self._confirm_disable(action_label)

    def confirm_tamper_unlock(self, action_label: str) -> bool:
        """Always enforce a full >=5-level Calm Gate (plus strict lock) before tamper-lock unlock."""
        levels = max(5, min(7, int(self._cfg.get("calm_gate_levels", 5) or 5)))
        gate = CalmGateDialog(levels=levels, action_label=action_label, parent=self)
        res = gate.exec()
        if res == RESULT_KEPT_GUARD:
            self._cfg["urges_defeated"] = int(self._cfg.get("urges_defeated", 0)) + 1
            self.data.setdefault("guard", {})["urges_defeated"] = self._cfg["urges_defeated"]
            self.on_save()
            self._refresh_urges_badge()
            return False
        if res != RESULT_UNLOCK:
            return False

        locked, _ = is_strict_locked(self._cfg)
        mode = self._cfg.get("strict_mode", "none")
        if not locked and mode == "none":
            return True
        dlg = StrictDisableDialog(self._cfg, action_label=action_label, parent=self)
        return dlg.exec() == QDialog.DialogCode.Accepted

    def set_game_guard_widget(self, widget: QWidget) -> None:
        """Mount the Game Guard card into the dedicated slot below Layer 3."""
        while self._game_guard_slot.count():
            item = self._game_guard_slot.takeAt(0)
            old = item.widget() if item is not None else None
            if old is not None:
                old.setParent(None)
        if widget is not None:
            self._game_guard_slot.addWidget(widget)

    @staticmethod
    def _fmt_short_watch(seconds: int) -> str:
        s = max(0, int(seconds))
        mins, rem = divmod(s, 60)
        hrs, mins = divmod(mins, 60)
        if hrs:
            return f"{hrs}h {mins}m"
        if mins:
            return f"{mins}m {rem}s" if rem else f"{mins}m"
        return f"{rem}s"

    def update_shorts_usage(self, usage: dict) -> None:
        """Update synced today's short-form watch time summary and persist reference."""
        clean, _was_reset = normalize_shorts_usage_for_today(usage)
        self._cfg["shorts_usage_today"] = clean
        if hasattr(self, "lbl_shorts_usage"):
            yt = clean["youtube_shorts"]
            ig = clean["instagram_reels"]
            tt = clean["tiktok"]
            fb = clean["facebook_reels"]
            total = yt + ig + tt + fb
            self.lbl_shorts_usage.setText(
                tr(
                    "cg_shorts_today",
                    total=self._fmt_short_watch(total),
                    yt=self._fmt_short_watch(yt),
                    ig=self._fmt_short_watch(ig),
                    tt=self._fmt_short_watch(tt),
                    fb=self._fmt_short_watch(fb),
                )
            )

    def _on_shorts_curfew_toggled(self, checked: bool) -> None:
        prev = bool(
            self._cfg.get("shorts_block_during_focus", True)
            and self._cfg.get("shorts_block_before_prayer", True)
        )
        if not checked and prev:
            if not self._confirm_disable("allow Shorts/Reels during Focus & Pre-Prayer"):
                self.chk_shorts_curfew.blockSignals(True)
                self.chk_shorts_curfew.setChecked(True)
                self.chk_shorts_curfew.blockSignals(False)
                return
        self._cfg["shorts_block_during_focus"] = bool(checked)
        self._cfg["shorts_block_before_prayer"] = bool(checked)
        self.on_save()

    def _make_status_card(self, title: str) -> tuple[QFrame, QLabel, QLabel, QLabel]:
        card = QFrame()
        card.setObjectName("card")
        cl = QVBoxLayout(card)
        cl.setContentsMargins(12, 10, 12, 10)
        cl.setSpacing(4)
        t = get_theme()
        lbl_title = QLabel(title)
        lbl_title.setStyleSheet(f"color: {t['text_secondary']}; font-size: 11px; font-weight: 700;")
        lbl_val = QLabel("...")
        lbl_val.setStyleSheet(f"color: {t['text']}; font-size: 14px; font-weight: 800;")
        lbl_sub = QLabel("")
        lbl_sub.setStyleSheet(f"color: {t['text_muted']}; font-size: 11px;")
        lbl_sub.setWordWrap(True)
        cl.addWidget(lbl_title)
        cl.addWidget(lbl_val)
        cl.addWidget(lbl_sub)
        return card, lbl_title, lbl_val, lbl_sub

    # -- UI Construction --

    def _build_ui(self):
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        container = QWidget()
        lay = QVBoxLayout(container)
        lay.setSpacing(12)
        lay.setContentsMargins(8, 8, 8, 12)
        scroll.setWidget(container)
        outer.addWidget(scroll)

        # 1. Live Status Strip
        hdr_row = QHBoxLayout()
        t = get_theme()
        self._lbl_hdr = QLabel(tr("cg_tab_header"))
        self._lbl_hdr.setStyleSheet(f"font-size: 16px; font-weight: 800; color: {t['text']};")
        self.lbl_urges_badge = QLabel("")
        self.lbl_urges_badge.setStyleSheet(
            f"background-color: {t['primary_soft']}; color: {t['primary']}; "
            f"border: 1px solid {t['primary_border']}; "
            "border-radius: 11px; padding: 3px 10px; font-size: 12px; font-weight: 800;"
        )
        self._refresh_urges_badge()
        self.btn_refresh = QPushButton(tr("guard_refresh"))
        self.btn_refresh.clicked.connect(self.refresh_status)
        hdr_row.addWidget(self._lbl_hdr)
        hdr_row.addStretch()
        hdr_row.addWidget(self.lbl_urges_badge)
        hdr_row.addWidget(self.btn_refresh)
        lay.addLayout(hdr_row)

        strip = QHBoxLayout()
        strip.setSpacing(10)
        c1, self._lbl_dns_title, self.lbl_dns_val, self.lbl_dns_sub = self._make_status_card(tr("cg_card_dns"))
        c2, self._lbl_hosts_title, self.lbl_hosts_val, self.lbl_hosts_sub = self._make_status_card(tr("cg_card_hosts"))
        c3, self._lbl_kwin_title, self.lbl_kwin_val, self.lbl_kwin_sub = self._make_status_card(tr("cg_card_kwin"))
        c4, self._lbl_xguard_title, self.lbl_xguard_val, self.lbl_xguard_sub = self._make_status_card(tr("cg_card_xguard"))
        strip.addWidget(c1, 1)
        strip.addWidget(c2, 1)
        strip.addWidget(c3, 1)
        strip.addWidget(c4, 1)
        lay.addLayout(strip)

        # 2. DoH Bypass Warning Banner
        self.doh_banner = QFrame()
        self.doh_banner.setStyleSheet(
            f"QFrame {{ background-color: {t['warning_soft']}; border: 1px solid {t['warning']}; border-radius: 10px; }}"
        )
        bl = QVBoxLayout(self.doh_banner)
        bl.setContentsMargins(12, 10, 12, 10)
        bl.setSpacing(4)
        self.lbl_doh_title = QLabel(tr("cg_doh_title"))
        self.lbl_doh_title.setStyleSheet(f"color: {t['warning_text']}; font-weight: 800; border: none;")
        self.lbl_doh_body = QLabel("")
        self.lbl_doh_body.setWordWrap(True)
        self.lbl_doh_body.setStyleSheet(f"color: {t['warning_text']}; font-size: 12px; border: none;")
        bl.addWidget(self.lbl_doh_title)
        bl.addWidget(self.lbl_doh_body)
        self.doh_banner.setVisible(False)
        lay.addWidget(self.doh_banner)

        # 3. Layer 1 Controls
        l1_card = QFrame()
        l1_card.setObjectName("card")
        l1 = QVBoxLayout(l1_card)
        l1.setContentsMargins(14, 12, 14, 12)
        l1.setSpacing(8)
        self._lbl_l1_title = QLabel(tr("cg_l1_title"))
        self._lbl_l1_title.setStyleSheet("font-weight: 800; color: #E6C252; font-size: 14px;")
        l1.addWidget(self._lbl_l1_title)

        dns_row = QHBoxLayout()
        self._lbl_dns_prov = QLabel(tr("cg_dns_provider"))
        dns_row.addWidget(self._lbl_dns_prov)
        self.cmb_dns = QComboBox()
        for key, info in DNS_PROVIDERS.items():
            self.cmb_dns.addItem(info["label"], key)
        cur_idx = self.cmb_dns.findData(self._cfg.get("dns_provider", "cloudflare_family"))
        if cur_idx >= 0:
            self.cmb_dns.setCurrentIndex(cur_idx)
        self.cmb_dns.currentIndexChanged.connect(self._on_dns_provider_changed)
        dns_row.addWidget(self.cmb_dns, 1)
        l1.addLayout(dns_row)

        self.chk_hosts = QCheckBox(tr("cg_chk_hosts", count=len(DEFAULT_ADULT_DOMAINS)))
        self.chk_hosts.setChecked(self._cfg.get("hosts_enabled", True))
        self.chk_hosts.toggled.connect(self._on_hosts_toggled)
        l1.addWidget(self.chk_hosts)

        self.lbl_conn_info = QLabel("")
        self.lbl_conn_info.setStyleSheet("color: #94a3b8; font-size: 12px;")
        l1.addWidget(self.lbl_conn_info)

        l1_btns = QHBoxLayout()
        self.btn_apply_sys = QPushButton(tr("cg_btn_apply_sys"))
        self.btn_apply_sys.setObjectName("primary")
        self.btn_apply_sys.clicked.connect(self._apply_system_protection)
        self.btn_remove_sys = QPushButton(tr("cg_btn_remove_sys"))
        self.btn_remove_sys.clicked.connect(self._remove_system_protection)
        l1_btns.addWidget(self.btn_apply_sys)
        l1_btns.addWidget(self.btn_remove_sys)
        l1_btns.addStretch()
        l1.addLayout(l1_btns)

        self.sys_status_banner = QFrame()
        self.sys_status_banner.setObjectName("sysStatusBanner")
        self.sys_status_banner.setStyleSheet(
            "QFrame#sysStatusBanner { background-color: #141c28; border: 1px solid #263246; border-radius: 8px; }"
        )
        sb_lay = QVBoxLayout(self.sys_status_banner)
        sb_lay.setContentsMargins(10, 7, 10, 7)
        self.lbl_sys_msg = QLabel("")
        self.lbl_sys_msg.setWordWrap(True)
        self.lbl_sys_msg.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self.lbl_sys_msg.setStyleSheet("color: #cbd5e1; font-size: 12px; border: none; background: transparent;")
        sb_lay.addWidget(self.lbl_sys_msg)
        self.sys_status_banner.setVisible(False)
        l1.addWidget(self.sys_status_banner)
        lay.addWidget(l1_card)

        # 4. Layer 2 Controls
        l2_card = QFrame()
        l2_card.setObjectName("card")
        l2 = QVBoxLayout(l2_card)
        l2.setContentsMargins(14, 12, 14, 12)
        l2.setSpacing(8)
        self._lbl_l2_title = QLabel(tr("cg_l2_title"))
        self._lbl_l2_title.setStyleSheet("font-weight: 800; color: #E6C252; font-size: 14px;")
        l2.addWidget(self._lbl_l2_title)

        l2_top = QHBoxLayout()
        self.chk_kwin = QCheckBox(tr("cg_chk_kwin"))
        self.chk_kwin.setChecked(self._cfg.get("kwin_guard_enabled", True))
        self.chk_kwin.toggled.connect(self._on_kwin_toggled)
        l2_top.addWidget(self.chk_kwin)
        l2_top.addStretch()
        self._lbl_action = QLabel(tr("cg_lbl_action"))
        l2_top.addWidget(self._lbl_action)
        self.cmb_action = QComboBox()
        self.cmb_action.addItem(tr("cg_act_close"), "close")
        self.cmb_action.addItem(tr("cg_act_minimize"), "minimize")
        act_idx = self.cmb_action.findData(self._cfg.get("kwin_action", "close"))
        if act_idx >= 0:
            self.cmb_action.setCurrentIndex(act_idx)
        self.cmb_action.currentIndexChanged.connect(self._on_action_changed)
        l2_top.addWidget(self.cmb_action)
        l2.addLayout(l2_top)

        self._lbl_kw = QLabel(tr("cg_kw_lbl", count=len(DEFAULT_NSFW_KEYWORDS)))
        self._lbl_kw.setStyleSheet("color: #94a3b8; font-size: 12px;")
        l2.addWidget(self._lbl_kw)

        kw_row = QHBoxLayout()
        self.txt_keywords = QLineEdit(", ".join(self._cfg.get("custom_keywords", [])))
        self.txt_keywords.setPlaceholderText("e.g. badsite, nsfw-term")
        self.btn_save_kw = QPushButton(tr("cg_btn_save_kw"))
        self.btn_save_kw.setObjectName("accent")
        self.btn_save_kw.clicked.connect(self._save_keywords)
        kw_row.addWidget(self.txt_keywords, 1)
        kw_row.addWidget(self.btn_save_kw)
        l2.addLayout(kw_row)

        log_hdr = QHBoxLayout()
        self._lbl_log = QLabel(tr("cg_log_lbl"))
        self._lbl_log.setStyleSheet("color: #94a3b8; font-size: 12px; font-weight: 700;")
        self._btn_clear_log = QPushButton(tr("cg_btn_clear_log"))
        self._btn_clear_log.clicked.connect(self._clear_log)
        log_hdr.addWidget(self._lbl_log)
        log_hdr.addStretch()
        log_hdr.addWidget(self._btn_clear_log)
        l2.addLayout(log_hdr)

        self.lst_log = QListWidget()
        self.lst_log.setMaximumHeight(110)
        l2.addWidget(self.lst_log)
        lay.addWidget(l2_card)

        # 4b. Layer 3 Controls — X (Twitter) Sensitive Media Guard Extension
        l3_card = QFrame()
        l3_card.setObjectName("card")
        self.layer3_card = l3_card
        l3 = QVBoxLayout(l3_card)
        l3.setContentsMargins(14, 12, 14, 12)
        l3.setSpacing(8)
        self._lbl_l3_title = QLabel(tr("cg_l3_title"))
        self._lbl_l3_title.setStyleSheet("font-weight: 800; color: #E6C252; font-size: 14px;")
        l3.addWidget(self._lbl_l3_title)

        x_mode_row = QHBoxLayout()
        self._lbl_x_mode = QLabel(tr("cg_x_mode_lbl"))
        x_mode_row.addWidget(self._lbl_x_mode)
        self.cmb_x_mode = QComboBox()
        self.cmb_x_mode.addItem(tr("cg_x_hide_post"), "hide_post")
        self.cmb_x_mode.addItem(tr("cg_x_replace_badge"), "replace_badge")
        xm_idx = self.cmb_x_mode.findData(self._cfg.get("x_guard_mode", "hide_post"))
        if xm_idx >= 0:
            self.cmb_x_mode.setCurrentIndex(xm_idx)
        self.cmb_x_mode.currentIndexChanged.connect(self._on_x_mode_changed)
        x_mode_row.addWidget(self.cmb_x_mode, 1)
        l3.addLayout(x_mode_row)

        x_btns = QHBoxLayout()
        self.btn_gen_x_ext = QPushButton(tr("cg_btn_gen_ext"))
        self.btn_gen_x_ext.setObjectName("primary")
        self.btn_gen_x_ext.clicked.connect(self._generate_x_extension)
        self.btn_open_x_ext = QPushButton(tr("cg_btn_open_ext"))
        self.btn_open_x_ext.clicked.connect(self._open_x_extension_folder)
        x_btns.addWidget(self.btn_gen_x_ext)
        x_btns.addWidget(self.btn_open_x_ext)
        x_btns.addStretch()
        l3.addLayout(x_btns)

        self.lbl_x_ext_status = QLabel("")
        self.lbl_x_ext_status.setWordWrap(True)
        self.lbl_x_ext_status.setStyleSheet("color: #cbd5e1; font-size: 12px;")
        l3.addWidget(self.lbl_x_ext_status)

        self._lbl_x_hint = QLabel(tr("cg_x_hint"))
        self._lbl_x_hint.setWordWrap(True)
        self._lbl_x_hint.setStyleSheet("color: #94a3b8; font-size: 11.5px;")
        l3.addWidget(self._lbl_x_hint)

        self._lbl_x_rem = QLabel(tr("cg_x_reminder"))
        self._lbl_x_rem.setWordWrap(True)
        self._lbl_x_rem.setStyleSheet("color: #fbbf24; font-size: 11.5px; font-weight: 600;")
        l3.addWidget(self._lbl_x_rem)

        # Compact Desktop Bridge & Store Packaging section
        self._bridge_sep = QFrame()
        self._bridge_sep.setFrameShape(QFrame.Shape.HLine)
        self._bridge_sep.setStyleSheet(f"color: {t['border_hex']}; background-color: {t['border_hex']}; max-height: 1px;")
        l3.addWidget(self._bridge_sep)

        self._lbl_bridge_hdr = QLabel(tr("cg_bridge_hdr"))
        self._lbl_bridge_hdr.setStyleSheet("font-weight: 700; color: #94a3b8; font-size: 12px;")
        l3.addWidget(self._lbl_bridge_hdr)

        bridge_info_row = QHBoxLayout()
        bridge_info_row.setSpacing(10)
        self.lbl_bridge_status = QLabel(tr("cg_bridge_offline"))
        self.lbl_bridge_status.setStyleSheet("color: #94a3b8; font-size: 12px; font-weight: 700;")
        self.lbl_bridge_token = QLabel(tr("cg_token_not_set"))
        self.lbl_bridge_token.setStyleSheet("color: #cbd5e1; font-size: 12px; font-family: monospace;")
        bridge_info_row.addWidget(self.lbl_bridge_status)
        bridge_info_row.addWidget(QLabel("•"))
        bridge_info_row.addWidget(self.lbl_bridge_token)
        bridge_info_row.addStretch()
        l3.addLayout(bridge_info_row)

        bridge_btns = QHBoxLayout()
        self.btn_copy_token = QPushButton(tr("cg_btn_copy_token"))
        self.btn_copy_token.clicked.connect(self._copy_bridge_token)
        self.btn_rotate_token = QPushButton(tr("cg_btn_rotate"))
        self.btn_rotate_token.clicked.connect(self._rotate_bridge_token)
        self.btn_package_zips = QPushButton(tr("cg_btn_package"))
        self.btn_package_zips.setObjectName("accent")
        self.btn_package_zips.clicked.connect(self._package_store_zips)
        bridge_btns.addWidget(self.btn_copy_token)
        bridge_btns.addWidget(self.btn_rotate_token)
        bridge_btns.addWidget(self.btn_package_zips)
        bridge_btns.addStretch()
        l3.addLayout(bridge_btns)

        self._shorts_sep = QFrame()
        self._shorts_sep.setFrameShape(QFrame.Shape.HLine)
        self._shorts_sep.setStyleSheet(f"color: {t['border_hex']}; background-color: {t['border_hex']}; max-height: 1px;")
        l3.addWidget(self._shorts_sep)

        self._lbl_shorts_hdr = QLabel(tr("cg_shorts_hdr"))
        self._lbl_shorts_hdr.setStyleSheet("font-weight: 700; color: #94a3b8; font-size: 12px;")
        l3.addWidget(self._lbl_shorts_hdr)

        shorts_row = QHBoxLayout()
        shorts_row.setSpacing(10)
        self.lbl_shorts_usage = QLabel("")
        self.lbl_shorts_usage.setStyleSheet("color: #cbd5e1; font-size: 12px;")
        self.lbl_shorts_usage.setWordWrap(True)
        self.chk_shorts_curfew = QCheckBox(
            tr("cg_chk_shorts_curfew") if get_anchor_mode() == "prayer" else tr("cb_shorts_anchor")
        )
        self.chk_shorts_curfew.setChecked(
            bool(
                self._cfg.get("shorts_block_during_focus", True)
                and self._cfg.get("shorts_block_before_prayer", True)
            )
        )
        self.chk_shorts_curfew.toggled.connect(self._on_shorts_curfew_toggled)
        shorts_row.addWidget(self.lbl_shorts_usage, 1)
        shorts_row.addWidget(self.chk_shorts_curfew)
        l3.addLayout(shorts_row)
        self.update_shorts_usage(self._cfg.get("shorts_usage_today", {}))

        if self._embed_layer3:
            lay.addWidget(l3_card)

        # Slot for Game Guard card mounted by main app
        self._game_guard_slot = QVBoxLayout()
        lay.addLayout(self._game_guard_slot)

        # 5. Custom Blocked Domains
        dom_card = QFrame()
        dom_card.setObjectName("card")
        dl = QVBoxLayout(dom_card)
        dl.setContentsMargins(14, 12, 14, 12)
        dl.setSpacing(8)
        self._lbl_dom_title = QLabel(tr("cg_domains_title"))
        self._lbl_dom_title.setStyleSheet("font-weight: 800; color: #E6C252; font-size: 14px;")
        dl.addWidget(self._lbl_dom_title)

        add_row = QHBoxLayout()
        self.txt_domain = QLineEdit()
        self.txt_domain.setPlaceholderText("e.g. example.com or https://www.example.com/path")
        self.txt_domain.returnPressed.connect(self._add_domain)
        self.btn_add_domain = QPushButton(tr("cg_btn_add_domain"))
        self.btn_add_domain.setObjectName("accent")
        self.btn_add_domain.clicked.connect(self._add_domain)
        add_row.addWidget(self.txt_domain, 1)
        add_row.addWidget(self.btn_add_domain)
        dl.addLayout(add_row)

        self.lbl_domain_msg = QLabel("")
        self.lbl_domain_msg.setStyleSheet("color: #94a3b8; font-size: 12px;")
        dl.addWidget(self.lbl_domain_msg)

        dom_list_row = QHBoxLayout()
        self.lst_domains = QListWidget()
        self.lst_domains.setMaximumHeight(120)
        dom_list_row.addWidget(self.lst_domains, 1)
        self.btn_rm_domain = QPushButton(tr("cg_btn_rm_domain"))
        self.btn_rm_domain.clicked.connect(self._remove_domain)
        dom_side = QVBoxLayout()
        dom_side.addWidget(self.btn_rm_domain)
        dom_side.addStretch()
        dom_list_row.addLayout(dom_side)
        dl.addLayout(dom_list_row)

        self._kw_custom_sep = QFrame()
        self._kw_custom_sep.setFrameShape(QFrame.Shape.HLine)
        self._kw_custom_sep.setStyleSheet(f"color: {t['border_hex']}; background-color: {t['border_hex']}; max-height: 1px;")
        dl.addWidget(self._kw_custom_sep)

        self._lbl_kw_custom_title = QLabel(tr("cg_kw_custom_title"))
        self._lbl_kw_custom_title.setStyleSheet(f"font-weight: 700; color: {t['text_secondary']}; font-size: 12px;")
        dl.addWidget(self._lbl_kw_custom_title)

        kw_add_row = QHBoxLayout()
        self.txt_keyword = QLineEdit()
        self.txt_keyword.setPlaceholderText(tr("cg_kw_placeholder"))
        self.txt_keyword.returnPressed.connect(self._add_keyword)
        self.btn_add_keyword = QPushButton(tr("cg_btn_add_kw"))
        self.btn_add_keyword.setObjectName("accent")
        self.btn_add_keyword.clicked.connect(self._add_keyword)
        kw_add_row.addWidget(self.txt_keyword, 1)
        kw_add_row.addWidget(self.btn_add_keyword)
        dl.addLayout(kw_add_row)

        self.lbl_keyword_msg = QLabel("")
        self.lbl_keyword_msg.setStyleSheet("color: #94a3b8; font-size: 12px;")
        dl.addWidget(self.lbl_keyword_msg)

        kw_list_row = QHBoxLayout()
        self.lst_keywords = QListWidget()
        self.lst_keywords.setMaximumHeight(100)
        kw_list_row.addWidget(self.lst_keywords, 1)
        self.btn_rm_keyword = QPushButton(tr("cg_btn_rm_kw"))
        self.btn_rm_keyword.clicked.connect(self._remove_keyword)
        kw_side = QVBoxLayout()
        kw_side.addWidget(self.btn_rm_keyword)
        kw_side.addStretch()
        kw_list_row.addLayout(kw_side)
        dl.addLayout(kw_list_row)
        lay.addWidget(dom_card)

        # 5b. Strict Tamper Lock & Watchdog Card
        tamper_card = QFrame()
        tamper_card.setObjectName("card")
        tl = QVBoxLayout(tamper_card)
        tl.setContentsMargins(14, 12, 14, 12)
        tl.setSpacing(8)
        self._lbl_tamper_title = QLabel(tr("cg_tamper_title"))
        self._lbl_tamper_title.setStyleSheet("font-weight: 800; color: #E6C252; font-size: 14px;")
        tl.addWidget(self._lbl_tamper_title)

        self._lbl_tamper_desc = QLabel(tr("cg_tamper_desc"))
        self._lbl_tamper_desc.setWordWrap(True)
        self._lbl_tamper_desc.setStyleSheet("color: #94a3b8; font-size: 12px;")
        tl.addWidget(self._lbl_tamper_desc)

        self.lbl_tamper_policy_status = QLabel(tr("cg_tamper_policy_inactive"))
        self.lbl_tamper_policy_status.setStyleSheet("color: #cbd5e1; font-size: 12px; font-weight: 700;")
        tl.addWidget(self.lbl_tamper_policy_status)

        self.lbl_tamper_watchdog_status = QLabel(tr("cg_tamper_watchdog_inactive"))
        self.lbl_tamper_watchdog_status.setStyleSheet("color: #cbd5e1; font-size: 12px; font-weight: 700;")
        tl.addWidget(self.lbl_tamper_watchdog_status)

        ids_grid = QGridLayout()
        ids_grid.setSpacing(6)
        self._lbl_edge_id = QLabel(tr("cg_tamper_edge_id"))
        self.txt_edge_ext_id = QLineEdit(str(self._cfg.get("edge_extension_id", "")))
        self.txt_edge_ext_id.setPlaceholderText("32-char Edge Store ID")
        self.txt_edge_ext_id.editingFinished.connect(self._save_tamper_ext_ids)
        self._lbl_chrome_id = QLabel(tr("cg_tamper_chrome_id"))
        self.txt_chrome_ext_id = QLineEdit(str(self._cfg.get("chrome_extension_id", "")))
        self.txt_chrome_ext_id.setPlaceholderText("32-char Chrome Store ID")
        self.txt_chrome_ext_id.editingFinished.connect(self._save_tamper_ext_ids)
        self._lbl_firefox_id = QLabel(tr("cg_tamper_firefox_id"))
        self.txt_firefox_ext_id = QLineEdit(str(self._cfg.get("firefox_extension_id", DEFAULT_FIREFOX_EXT_ID)))
        self.txt_firefox_ext_id.editingFinished.connect(self._save_tamper_ext_ids)
        ids_grid.addWidget(self._lbl_edge_id, 0, 0)
        ids_grid.addWidget(self.txt_edge_ext_id, 0, 1)
        ids_grid.addWidget(self._lbl_chrome_id, 1, 0)
        ids_grid.addWidget(self.txt_chrome_ext_id, 1, 1)
        ids_grid.addWidget(self._lbl_firefox_id, 2, 0)
        ids_grid.addWidget(self.txt_firefox_ext_id, 2, 1)
        tl.addLayout(ids_grid)

        tamper_btns = QHBoxLayout()
        self.btn_tamper_policy_enable = QPushButton(tr("cg_btn_tamper_enable"))
        self.btn_tamper_policy_enable.setObjectName("primary")
        self.btn_tamper_policy_enable.clicked.connect(self._enable_browser_policy_lock)
        self.btn_tamper_policy_disable = QPushButton(tr("cg_btn_tamper_disable"))
        self.btn_tamper_policy_disable.setObjectName("warn")
        self.btn_tamper_policy_disable.clicked.connect(self._disable_browser_policy_lock)
        self.btn_watchdog_toggle = QPushButton(tr("cg_btn_watchdog_install"))
        self.btn_watchdog_toggle.clicked.connect(self._toggle_watchdog_service)
        tamper_btns.addWidget(self.btn_tamper_policy_enable)
        tamper_btns.addWidget(self.btn_tamper_policy_disable)
        tamper_btns.addWidget(self.btn_watchdog_toggle)
        tamper_btns.addStretch()
        tl.addLayout(tamper_btns)

        self.lbl_tamper_msg = QLabel("")
        self.lbl_tamper_msg.setWordWrap(True)
        self.lbl_tamper_msg.setStyleSheet("color: #94a3b8; font-size: 12px;")
        tl.addWidget(self.lbl_tamper_msg)
        lay.addWidget(tamper_card)

        # 6. Anti-Bypass / Strict Mode
        strict_card = QFrame()
        strict_card.setObjectName("card")
        sl = QVBoxLayout(strict_card)
        sl.setContentsMargins(14, 12, 14, 12)
        sl.setSpacing(8)
        self._lbl_strict_title = QLabel(tr("cg_strict_title"))
        self._lbl_strict_title.setStyleSheet("font-weight: 800; color: #E6C252; font-size: 14px;")
        sl.addWidget(self._lbl_strict_title)

        mode_row = QHBoxLayout()
        self._lbl_strict_mode = QLabel(tr("cg_strict_mode_lbl"))
        mode_row.addWidget(self._lbl_strict_mode)
        self.cmb_strict = QComboBox()
        self.cmb_strict.addItem(tr("cg_strict_off"), "none")
        self.cmb_strict.addItem(tr("cg_strict_phrase"), "phrase_timer")
        self.cmb_strict.addItem(tr("cg_strict_cooldown"), "cooldown")
        sm_idx = self.cmb_strict.findData(self._cfg.get("strict_mode", "none"))
        if sm_idx >= 0:
            self.cmb_strict.setCurrentIndex(sm_idx)
        self.cmb_strict.currentIndexChanged.connect(self._on_strict_mode_changed)
        mode_row.addWidget(self.cmb_strict, 1)

        self.btn_lock_24h = QPushButton(tr("cg_btn_lock_24h"))
        self.btn_lock_24h.setObjectName("warn")
        self.btn_lock_24h.clicked.connect(lambda: self._activate_cooldown(24))
        self.btn_lock_7d = QPushButton(tr("cg_btn_lock_7d"))
        self.btn_lock_7d.setObjectName("warn")
        self.btn_lock_7d.clicked.connect(lambda: self._activate_cooldown(24 * 7))
        mode_row.addWidget(self.btn_lock_24h)
        mode_row.addWidget(self.btn_lock_7d)
        sl.addLayout(mode_row)

        self.lbl_lock_status = QLabel(tr("cg_lock_none"))
        self.lbl_lock_status.setStyleSheet("color: #94a3b8; font-size: 12px; font-weight: 700;")
        sl.addWidget(self.lbl_lock_status)

        self.chk_doh_warn = QCheckBox(tr("cg_chk_doh"))
        self.chk_doh_warn.setChecked(self._cfg.get("doh_warn_enabled", True))
        self.chk_doh_warn.toggled.connect(self._on_doh_warn_toggled)
        sl.addWidget(self.chk_doh_warn)

        # Calm Gate controls
        calm_row = QHBoxLayout()
        self.chk_calm_gate = QCheckBox(tr("cg_chk_calm_gate"))
        self.chk_calm_gate.setChecked(bool(self._cfg.get("calm_gate_enabled", True)))
        self.chk_calm_gate.toggled.connect(self._on_calm_gate_toggled)
        calm_row.addWidget(self.chk_calm_gate, 1)

        self._lbl_levels = QLabel(tr("cg_lbl_levels"))
        calm_row.addWidget(self._lbl_levels)
        self.sp_calm_levels = QSpinBox()
        self.sp_calm_levels.setRange(3, 7)
        self.sp_calm_levels.setValue(int(self._cfg.get("calm_gate_levels", 5)))
        self.sp_calm_levels.valueChanged.connect(self._on_calm_levels_changed)
        calm_row.addWidget(self.sp_calm_levels)

        self.btn_test_calm_gate = QPushButton(f"🧘 {tr('btn_test_calm_gate')}")
        self.btn_test_calm_gate.setObjectName("accent")
        self.btn_test_calm_gate.clicked.connect(self._test_calm_gate)
        calm_row.addWidget(self.btn_test_calm_gate)
        sl.addLayout(calm_row)

        lay.addWidget(strict_card)

        lay.addStretch()

    # -- Status & Refresh --

    def refresh_status(self):
        dns = get_dns_status()
        hosts = get_hosts_status()
        kwin_on = self.kwin_guard.is_active

        t = get_theme()
        if dns["active"]:
            prov_label = DNS_PROVIDERS.get(dns["provider"], {}).get("label", dns["provider"])
            self.lbl_dns_val.setText(tr("cg_status_active"))
            self.lbl_dns_val.setStyleSheet(f"color: {t['ok_text']}; font-size: 14px; font-weight: 800;")
            self.lbl_dns_sub.setText(
                f"{prov_label}\nLive DNS: {', '.join(dns['dns_servers'][:3]) or 'filtered'}"
            )
        elif dns.get("partial"):
            self.lbl_dns_val.setText(tr("cg_status_partial"))
            self.lbl_dns_val.setStyleSheet(f"color: {t['danger_text']}; font-size: 14px; font-weight: 800;")
            self.lbl_dns_sub.setText(
                f"Conn: {dns['connection'] or 'n/a'}\nLive DNS: {', '.join(dns['dns_servers'][:4])}"
            )
        else:
            self.lbl_dns_val.setText(tr("cg_status_unfiltered"))
            self.lbl_dns_val.setStyleSheet(f"color: {t['warning_text']}; font-size: 14px; font-weight: 800;")
            if dns["connection"]:
                self.lbl_dns_sub.setText(
                    f"Conn: {dns['connection']}\nLive DNS: {', '.join(dns['dns_servers'][:3]) or 'auto'}"
                )
            else:
                self.lbl_dns_sub.setText("No active NetworkManager connection")

        conn_name = dns["connection"] or "none detected"
        conn_dev = f" ({dns['device']})" if dns.get("device") else ""
        conn_uuid = f" • UUID: {dns['uuid']}" if dns.get("uuid") else ""
        self.lbl_conn_info.setText(f"Active connection: {conn_name}{conn_dev}{conn_uuid}")

        if hosts["active"]:
            self.lbl_hosts_val.setText(f"{hosts['count']} DOMAINS")
            self.lbl_hosts_val.setStyleSheet(f"color: {t['ok_text']}; font-size: 14px; font-weight: 800;")
            self.lbl_hosts_sub.setText(f"{hosts['count'] * 2} entries active in /etc/hosts")
        else:
            self.lbl_hosts_val.setText(tr("cg_status_inactive"))
            self.lbl_hosts_val.setStyleSheet(f"color: {t['warning_text']}; font-size: 14px; font-weight: 800;")
            self.lbl_hosts_sub.setText("No marked block in /etc/hosts")

        if kwin_on:
            act = tr("cg_act_close") if self._cfg.get("kwin_action", "close") == "close" else tr("cg_act_minimize")
            self.lbl_kwin_val.setText(tr("cg_status_active"))
            self.lbl_kwin_val.setStyleSheet(f"color: {t['ok_text']}; font-size: 14px; font-weight: 800;")
            self.lbl_kwin_sub.setText(f"{act} • {len(self._combined_keywords())}")
        elif self._cfg.get("kwin_guard_enabled", True):
            self.lbl_kwin_val.setText(tr("cg_status_unavailable"))
            self.lbl_kwin_val.setStyleSheet(f"color: {t['warning_text']}; font-size: 14px; font-weight: 800;")
            self.lbl_kwin_sub.setText("KWin D-Bus scripting unavailable")
        else:
            self.lbl_kwin_val.setText(tr("cg_status_paused"))
            self.lbl_kwin_val.setStyleSheet(f"color: {t['text_secondary']}; font-size: 14px; font-weight: 800;")
            self.lbl_kwin_sub.setText(tr("gg_state_off"))

        # Layer 3 X/Twitter Guard status card
        x_status = get_x_guard_status()
        if x_status["installed"]:
            m_label = tr("cg_x_hide_post") if x_status["mode"] == "hide_post" else tr("cg_x_replace_badge")
            self.lbl_xguard_val.setText(tr("cg_status_ready"))
            self.lbl_xguard_val.setStyleSheet(f"color: {t['ok_text']}; font-size: 14px; font-weight: 800;")
            self.lbl_xguard_sub.setText(f"MV3 • {m_label}")
            self.lbl_x_ext_status.setText(f"{tr('cg_status_ready')} ({m_label}): {x_status['path']}")
            self.lbl_x_ext_status.setStyleSheet(f"color: {t['ok_text']}; font-size: 12px;")
        else:
            self.lbl_xguard_val.setText(tr("cg_status_not_built"))
            self.lbl_xguard_val.setStyleSheet(f"color: {t['text_secondary']}; font-size: 14px; font-weight: 800;")
            self.lbl_xguard_sub.setText("Click Generate below")
            self.lbl_x_ext_status.setText(f"Target folder: {x_status['path']}")
            self.lbl_x_ext_status.setStyleSheet(f"color: {t['text_secondary']}; font-size: 12px;")

        # DoH warning banner
        if self._cfg.get("doh_warn_enabled", True):
            warns = check_browser_doh_warnings()
            if warns:
                self.lbl_doh_body.setText("\n".join(f"• {w}" for w in warns))
                self.doh_banner.setVisible(True)
            else:
                self.doh_banner.setVisible(False)
        else:
            self.doh_banner.setVisible(False)

        self._refresh_bridge_ui()
        self._refresh_tamper_ui()
        self.refresh_urges_badge()
        self._tick_lock_label()

    def _tick_lock_label(self):
        locked, rem = is_strict_locked(self._cfg)
        t = get_theme()
        if locked:
            self.lbl_lock_status.setText(tr("cg_lock_active", rem=format_duration(rem)))
            self.lbl_lock_status.setStyleSheet(f"color: {t['warning_text']}; font-size: 12px; font-weight: 700;")
            if hasattr(self, "_lock_timer") and not self._lock_timer.isActive():
                self._lock_timer.start()
        else:
            if hasattr(self, "_lock_timer") and self._lock_timer.isActive():
                self._lock_timer.stop()
            if self._cfg.get("cooldown_until"):
                self._cfg["cooldown_until"] = None
                self.on_save()
            mode = self._cfg.get("strict_mode", "none")
            if mode == "phrase_timer":
                self.lbl_lock_status.setText(tr("cg_lock_phrase_active"))
                self.lbl_lock_status.setStyleSheet(f"color: {t['info_text']}; font-size: 12px; font-weight: 700;")
            else:
                self.lbl_lock_status.setText(tr("cg_lock_none"))
                self.lbl_lock_status.setStyleSheet(f"color: {t['text_secondary']}; font-size: 12px; font-weight: 700;")

    def _update_strict_ui(self):
        idx = self.cmb_strict.findData(self._cfg.get("strict_mode", "none"))
        if idx >= 0:
            self.cmb_strict.blockSignals(True)
            self.cmb_strict.setCurrentIndex(idx)
            self.cmb_strict.blockSignals(False)
        self._tick_lock_label()

    # -- Layer 1 Handlers (Async QProcess + visible banner) --

    def _set_sys_banner(self, text: str, level: str = "info") -> None:
        t = get_theme()
        palette = {
            "info": (t["surface"], t["accent"], t["text"]),
            "success": (t["floating_bg"], t["ok"], t["on_floating"]),
            "warn": (t["warning_soft"], t["warning"], t["warning_text"]),
            "error": (t["danger_soft"], t["danger"], t["danger_text"]),
        }
        bg, border, fg = palette.get(level, palette["info"])
        self.sys_status_banner.setStyleSheet(
            f"QFrame#sysStatusBanner {{ background-color: {bg}; border: 1px solid {border}; "
            f"border-left: 4px solid {border}; border-radius: 8px; }}"
        )
        self.lbl_sys_msg.setStyleSheet(
            f"color: {fg}; font-size: 12px; border: none; background: transparent;"
        )
        self.lbl_sys_msg.setText(text)
        self.sys_status_banner.setVisible(bool(text))

    def _set_sys_buttons_enabled(self, enabled: bool) -> None:
        self.btn_apply_sys.setEnabled(enabled)
        self.btn_remove_sys.setEnabled(enabled)
        if hasattr(self, "btn_tamper_policy_enable"):
            self.btn_tamper_policy_enable.setEnabled(enabled)
        if hasattr(self, "btn_tamper_policy_disable"):
            self.btn_tamper_policy_disable.setEnabled(enabled)

    def _cleanup_helper_tmp(self) -> None:
        tmp = self._helper_tmp_file
        self._helper_tmp_file = None
        if tmp and tmp.exists():
            try:
                tmp.unlink()
            except OSError:
                pass

    def _run_helper_async(
        self,
        args: list[str],
        tmp_file: Path | None = None,
        context: dict | None = None,
    ) -> None:
        if self._helper_proc is not None and self._helper_proc.state() != QProcess.ProcessState.NotRunning:
            self._set_sys_banner("A privileged operation is already running — please wait.", "warn")
            return
        if not HELPER_PATH.is_file():
            self._cleanup_helper_tmp()
            if tmp_file and tmp_file.exists():
                try:
                    tmp_file.unlink()
                except OSError:
                    pass
            msg = f"Helper script not found: {HELPER_PATH}"
            self._set_sys_banner(msg, "error")
            QMessageBox.warning(self, "Content Guard — Action Failed", msg)
            return

        pkexec_bin = shutil.which("pkexec") or "/usr/bin/pkexec"
        self._helper_stdout = []
        self._helper_stderr = []
        self._helper_tmp_file = tmp_file
        self._helper_context = dict(context or {})

        proc = QProcess(self)
        proc.readyReadStandardOutput.connect(self._on_helper_stdout)
        proc.readyReadStandardError.connect(self._on_helper_stderr)
        proc.finished.connect(self._on_helper_finished)
        proc.errorOccurred.connect(self._on_helper_error)
        self._helper_proc = proc

        self._set_sys_buttons_enabled(False)
        self._set_sys_banner("⏳ Waiting for Polkit authorization & applying system changes...", "info")
        proc.start(pkexec_bin, ["/usr/bin/python3", str(HELPER_PATH), *args])

    def _on_helper_stdout(self) -> None:
        if self._helper_proc is not None:
            chunk = bytes(self._helper_proc.readAllStandardOutput()).decode("utf-8", errors="replace")
            if chunk:
                self._helper_stdout.append(chunk)

    def _on_helper_stderr(self) -> None:
        if self._helper_proc is not None:
            chunk = bytes(self._helper_proc.readAllStandardError()).decode("utf-8", errors="replace")
            if chunk:
                self._helper_stderr.append(chunk)

    def _on_helper_error(self, err: QProcess.ProcessError) -> None:
        if self._helper_proc is None:
            return
        if err == QProcess.ProcessError.FailedToStart:
            proc_err = self._helper_proc.errorString().strip() or "Failed to launch pkexec."
            stderr_txt = "".join(self._helper_stderr).strip()
            detail = f"{proc_err}\n{stderr_txt}".strip()
            self._finalize_helper(ok=False, detail=detail, show_dialog=True)

    def _on_helper_finished(self, exit_code: int, exit_status: QProcess.ExitStatus) -> None:
        self._on_helper_stdout()
        self._on_helper_stderr()
        stdout_txt = "".join(self._helper_stdout).strip()
        stderr_txt = "".join(self._helper_stderr).strip()

        if exit_status == QProcess.ExitStatus.NormalExit and exit_code == 0:
            detail = stdout_txt or "System protection updated."
            if stderr_txt:
                detail += f"\n{stderr_txt}"
            self._finalize_helper(ok=True, detail=detail, show_dialog=False)
            return

        if exit_code in (126, 127):
            reason = "Authorization canceled or dismissed."
            parts = [reason]
            if stderr_txt:
                parts.append(stderr_txt)
            if stdout_txt:
                parts.append(stdout_txt)
            self._finalize_helper(ok=False, detail="\n".join(parts), show_dialog=True)
            return

        parts = [f"Helper exited with code {exit_code}."]
        if stderr_txt:
            parts.append(stderr_txt)
        if stdout_txt:
            parts.append(stdout_txt)
        self._finalize_helper(ok=False, detail="\n".join(parts), show_dialog=True)

    def _finalize_helper(self, ok: bool, detail: str, show_dialog: bool) -> None:
        ctx = self._helper_context
        self._helper_context = {}
        proc = self._helper_proc
        self._helper_proc = None
        if proc is not None:
            proc.deleteLater()
        self._cleanup_helper_tmp()
        self._set_sys_buttons_enabled(True)

        self.refresh_status()

        if not ok:
            self._set_sys_banner(detail, "error")
            if ctx.get("is_tamper_policy") and hasattr(self, "lbl_tamper_msg"):
                self.lbl_tamper_msg.setText(detail)
                self.lbl_tamper_msg.setStyleSheet(f"color: {get_theme()['danger_text']}; font-size: 12px;")
            if show_dialog:
                QMessageBox.warning(self, "Content Guard — Action Failed", detail)
            return

        if ctx.get("is_tamper_policy"):
            enabled_after = bool(ctx.get("tamper_enable", False))
            self._cfg["tamper_lock_enabled"] = enabled_after
            self.on_save()
            self._refresh_tamper_ui()
            if hasattr(self, "lbl_tamper_msg"):
                self.lbl_tamper_msg.setText(detail)
                self.lbl_tamper_msg.setStyleSheet(f"color: {get_theme()['ok_text']}; font-size: 12px;")
            self._set_sys_banner(detail, "success")
            return

        # Verify live runtime state after helper reports success
        dns_status = get_dns_status()
        hosts_status = get_hosts_status()
        summary_parts: list[str] = [detail]

        verify_bits: list[str] = []
        if hosts_status["active"]:
            verify_bits.append(f"/etc/hosts: {hosts_status['count']} domains verified")
        else:
            verify_bits.append("/etc/hosts: inactive")
        live_dns_str = ", ".join(dns_status["dns_servers"]) or "none"
        verify_bits.append(f"Live DNS: {live_dns_str}")
        summary_parts.append("Verified — " + " • ".join(verify_bits))

        level = "success"
        if ctx.get("expect_dns") and not dns_status["active"]:
            level = "warn"
            summary_parts.append(
                f"Warning: live DNS ({live_dns_str}) still does not match the selected filter."
            )
        if ctx.get("expect_hosts") and not hosts_status["active"]:
            level = "warn"
            summary_parts.append("Warning: /etc/hosts marker block was not detected after apply.")

        self._set_sys_banner("\n".join(summary_parts), level)

    def _on_dns_provider_changed(self):
        new_provider = self.cmb_dns.currentData()
        old_provider = self._cfg.get("dns_provider", "cloudflare_family")
        if new_provider == "none" and old_provider != "none":
            if not self._confirm_disable("switch DNS provider to unfiltered"):
                idx = self.cmb_dns.findData(old_provider)
                if idx >= 0:
                    self.cmb_dns.blockSignals(True)
                    self.cmb_dns.setCurrentIndex(idx)
                    self.cmb_dns.blockSignals(False)
                return
        self._cfg["dns_provider"] = new_provider
        self.on_save()
        self._set_sys_banner(
            "Settings saved — click 'Apply System Protection' to update /etc/hosts & DNS.",
            "info",
        )

    def _on_hosts_toggled(self, checked: bool):
        if not checked and self._cfg.get("hosts_enabled", True):
            if not self._confirm_disable("turn off the /etc/hosts blocklist"):
                self.chk_hosts.blockSignals(True)
                self.chk_hosts.setChecked(True)
                self.chk_hosts.blockSignals(False)
                return
        self._cfg["hosts_enabled"] = checked
        self.on_save()
        self._set_sys_banner(
            "Settings saved — click 'Apply System Protection' to update /etc/hosts & DNS.",
            "info",
        )

    def _write_domains_temp(self) -> Path:
        domains = self._combined_domains()
        fd, tmp_name = tempfile.mkstemp(prefix="miqat_domains_", suffix=".txt")
        tmp_file = Path(tmp_name)
        safe_chmod(tmp_file, 0o644)
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            fh.write("\n".join(domains) + "\n")
        return tmp_file

    def _run_windows_ps1_elevated(self, script_text: str, prefix: str = "miqat_win_") -> tuple[bool, str]:
        fd, ps_name = tempfile.mkstemp(prefix=prefix, suffix=".ps1")
        ps_path = Path(ps_name)
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            fh.write(script_text)
        return run_windows_elevated_powershell(ps_path)

    def _apply_system_protection(self):
        if IS_WINDOWS:
            if not self._cfg.get("hosts_enabled", True):
                self._set_sys_banner("Enable hosts blocklist first.", "warn")
                return
            tmp_file = self._write_domains_temp()
            ok, msg = self._run_windows_ps1_elevated(
                build_windows_hosts_script("apply", domains_file=tmp_file),
                prefix="miqat_hosts_apply_",
            )
            self._set_sys_banner(msg, "success" if ok else "error")
            self.refresh_status()
            return
        provider = self._cfg.get("dns_provider", "cloudflare_family")
        hosts_on = self._cfg.get("hosts_enabled", True)
        conn_info = get_active_nm_connection_info()
        target_conn = conn_info["uuid"] if conn_info else "auto"

        if not hosts_on and provider == "none":
            self._set_sys_banner(
                "Enable /etc/hosts blocklist or choose a DNS filter first.",
                "warn",
            )
            return

        tmp_file: Path | None = None
        expect_dns = False
        expect_hosts = False

        if hosts_on and provider != "none" and conn_info:
            tmp_file = self._write_domains_temp()
            args = ["apply-all", str(tmp_file), target_conn, provider]
            expect_dns = True
            expect_hosts = True
        elif hosts_on and provider == "none":
            tmp_file = self._write_domains_temp()
            args = ["apply-hosts", str(tmp_file)]
            expect_hosts = True
        elif provider != "none" and conn_info:
            args = ["set-dns", target_conn, provider]
            expect_dns = True
        else:
            tmp_file = self._write_domains_temp()
            args = ["apply-all", str(tmp_file), "auto", provider]
            expect_dns = True
            expect_hosts = True

        self._run_helper_async(
            args,
            tmp_file=tmp_file,
            context={"expect_dns": expect_dns, "expect_hosts": expect_hosts},
        )

    def _remove_system_protection(self):
        if not self._confirm_disable("remove system DNS & hosts protection"):
            return
        if IS_WINDOWS:
            ok, msg = self._run_windows_ps1_elevated(
                build_windows_hosts_script("remove"),
                prefix="miqat_hosts_remove_",
            )
            self._set_sys_banner(msg, "success" if ok else "error")
            self.refresh_status()
            return
        conn_info = get_active_nm_connection_info()
        target_conn = conn_info["uuid"] if conn_info else "auto"
        self._run_helper_async(
            ["remove-all", target_conn],
            tmp_file=None,
            context={"expect_dns": False, "expect_hosts": False},
        )

    # -- Layer 2 Handlers --

    def _on_kwin_toggled(self, checked: bool):
        if not checked and self._cfg.get("kwin_guard_enabled", True):
            if not self._confirm_disable("disable the KWin Active Guard"):
                self.chk_kwin.blockSignals(True)
                self.chk_kwin.setChecked(True)
                self.chk_kwin.blockSignals(False)
                return
        self._cfg["kwin_guard_enabled"] = checked
        self.on_save()
        if checked:
            self._start_kwin_guard()
        else:
            self.kwin_guard.stop()
        self.refresh_status()

    def _on_action_changed(self):
        action = self.cmb_action.currentData()
        self._cfg["kwin_action"] = action
        self.on_save()
        if self._cfg.get("kwin_guard_enabled", True):
            self._start_kwin_guard()
        self.refresh_status()

    def _save_keywords(self):
        raw_norm: list[str] = []
        for item in self.txt_keywords.text().split(","):
            norm = normalize_keyword(item)
            if norm and norm not in raw_norm:
                raw_norm.append(norm)
        existing = [
            normalize_keyword(k) for k in self._cfg.get("custom_keywords", []) if normalize_keyword(k)
        ]
        removed = [k for k in existing if k not in raw_norm]
        if removed:
            if not self._confirm_disable(f"remove blocked keyword(s): {', '.join(removed[:3])}"):
                self.txt_keywords.setText(", ".join(self._cfg.get("custom_keywords", [])))
                return
        self._cfg["custom_keywords"] = raw_norm
        self.on_save()
        self._refresh_custom_keywords()
        if self._cfg.get("kwin_guard_enabled", True):
            self._start_kwin_guard()
        self.refresh_status()

    def _on_window_blocked(self, app_name: str, keyword: str):
        ts = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        entry = {
            "time": ts,
            "app": app_name,
            "keyword": keyword,
            "action": self._cfg.get("kwin_action", "close"),
        }
        log = self._cfg.setdefault("intercept_log", [])
        log.insert(0, entry)
        if len(log) > _MAX_INTERCEPT_LOG:
            del log[_MAX_INTERCEPT_LOG:]
        self.on_save()
        self._refresh_intercept_log()
        if callable(self.notify_fn):
            verb = "Closed" if entry["action"] == "close" else "Minimized"
            try:
                self.notify_fn(
                    "Content Guard",
                    f"{verb} {app_name} window (matched '{keyword}').",
                )
            except Exception:
                pass

    def _refresh_intercept_log(self):
        self.lst_log.clear()
        for entry in self._cfg.get("intercept_log", [])[:_MAX_INTERCEPT_LOG]:
            if isinstance(entry, dict):
                line = f"{entry.get('time', '')}  •  {entry.get('app', '?')}  •  matched '{entry.get('keyword', '?')}' ({entry.get('action', 'close')})"
            else:
                line = str(entry)
            self.lst_log.addItem(line)

    def _clear_log(self):
        self._cfg["intercept_log"] = []
        self.on_save()
        self._refresh_intercept_log()

    # -- Custom Domains & Keywords Handlers --

    def _refresh_custom_domains(self):
        self.lst_domains.clear()
        for d in sorted(set(self._cfg.get("custom_domains", []))):
            self.lst_domains.addItem(d)
        self.chk_hosts.setText(tr("cg_chk_hosts", count=len(DEFAULT_ADULT_DOMAINS)))

    def _refresh_custom_keywords(self):
        if hasattr(self, "lst_keywords"):
            self.lst_keywords.clear()
            for k in sorted(set(self._cfg.get("custom_keywords", []))):
                self.lst_keywords.addItem(k)
        if hasattr(self, "txt_keywords"):
            self.txt_keywords.setText(", ".join(sorted(set(self._cfg.get("custom_keywords", [])))))
        if hasattr(self, "_lbl_kw"):
            self._lbl_kw.setText(tr("cg_kw_lbl", count=len(DEFAULT_NSFW_KEYWORDS)))

    def _sync_hosts_if_active(self) -> bool:
        """Auto-apply /etc/hosts update when hosts protection is active in interactive sessions."""
        if os.environ.get("QT_QPA_PLATFORM") == "offscreen":
            return False
        if not self._cfg.get("hosts_enabled", True):
            return False
        if not get_hosts_status().get("active"):
            return False
        if self._helper_proc is not None and self._helper_proc.state() != QProcess.ProcessState.NotRunning:
            return False
        tmp_file = self._write_domains_temp()
        self._run_helper_async(
            ["apply-hosts", str(tmp_file)],
            tmp_file=tmp_file,
            context={"expect_dns": False, "expect_hosts": True},
        )
        return True

    def _add_domain(self):
        raw = self.txt_domain.text()
        norm = normalize_domain(raw)
        if not norm:
            self.lbl_domain_msg.setText("Invalid domain. Enter a valid hostname like example.com.")
            self.lbl_domain_msg.setStyleSheet("color: #f87171; font-size: 12px;")
            return
        custom = self._cfg.setdefault("custom_domains", [])
        if norm in custom or norm in DEFAULT_ADULT_DOMAINS:
            self.lbl_domain_msg.setText(f"'{norm}' is already in the blocklist.")
            self.lbl_domain_msg.setStyleSheet("color: #f59e0b; font-size: 12px;")
            return
        custom.append(norm)
        custom.sort()
        self.on_save()
        self.txt_domain.clear()
        self._refresh_custom_domains()
        synced = self._sync_hosts_if_active()
        suffix = "Syncing /etc/hosts & bridge..." if synced else "Click 'Apply System Protection' to update /etc/hosts."
        self.lbl_domain_msg.setText(f"Added '{norm}'. {suffix}")
        self.lbl_domain_msg.setStyleSheet("color: #10b981; font-size: 12px;")

    def _remove_domain(self):
        item = self.lst_domains.currentItem()
        if not item:
            return
        domain = item.text().strip()
        if not self._confirm_disable(f"remove '{domain}' from your custom blocklist"):
            return
        custom = self._cfg.get("custom_domains", [])
        self._cfg["custom_domains"] = [d for d in custom if d != domain]
        self.on_save()
        self._refresh_custom_domains()
        synced = self._sync_hosts_if_active()
        suffix = "Syncing /etc/hosts & bridge..." if synced else "Click 'Apply System Protection' to sync /etc/hosts."
        self.lbl_domain_msg.setText(f"Removed '{domain}'. {suffix}")
        self.lbl_domain_msg.setStyleSheet("color: #cbd5e1; font-size: 12px;")

    def _add_keyword(self):
        raw = self.txt_keyword.text()
        norm = normalize_keyword(raw)
        if not norm:
            self.lbl_keyword_msg.setText("Invalid keyword. Enter at least 2 characters.")
            self.lbl_keyword_msg.setStyleSheet("color: #f87171; font-size: 12px;")
            return
        custom = self._cfg.setdefault("custom_keywords", [])
        if norm in custom or norm in DEFAULT_NSFW_KEYWORDS:
            self.lbl_keyword_msg.setText(f"'{norm}' is already in the keyword filter.")
            self.lbl_keyword_msg.setStyleSheet("color: #f59e0b; font-size: 12px;")
            return
        custom.append(norm)
        custom.sort()
        self.on_save()
        self.txt_keyword.clear()
        self._refresh_custom_keywords()
        if self._cfg.get("kwin_guard_enabled", True):
            self._start_kwin_guard()
        self.lbl_keyword_msg.setText(f"Added keyword '{norm}' (synced to KWin & browser bridge).")
        self.lbl_keyword_msg.setStyleSheet("color: #10b981; font-size: 12px;")

    def _remove_keyword(self):
        item = self.lst_keywords.currentItem()
        if not item:
            return
        kw = item.text().strip()
        if not self._confirm_disable(f"remove blocked keyword '{kw}'"):
            return
        custom = self._cfg.get("custom_keywords", [])
        self._cfg["custom_keywords"] = [k for k in custom if k != kw]
        self.on_save()
        self._refresh_custom_keywords()
        if self._cfg.get("kwin_guard_enabled", True):
            self._start_kwin_guard()
        self.lbl_keyword_msg.setText(f"Removed keyword '{kw}'.")
        self.lbl_keyword_msg.setStyleSheet("color: #cbd5e1; font-size: 12px;")

    # -- Strict Tamper Lock & Watchdog Handlers --

    def _save_tamper_ext_ids(self) -> None:
        if hasattr(self, "txt_edge_ext_id"):
            self._cfg["edge_extension_id"] = self.txt_edge_ext_id.text().strip()
        if hasattr(self, "txt_chrome_ext_id"):
            self._cfg["chrome_extension_id"] = self.txt_chrome_ext_id.text().strip()
        if hasattr(self, "txt_firefox_ext_id"):
            val = self.txt_firefox_ext_id.text().strip() or DEFAULT_FIREFOX_EXT_ID
            self._cfg["firefox_extension_id"] = val
        self.on_save()

    def _refresh_tamper_ui(self) -> None:
        if not hasattr(self, "lbl_tamper_policy_status"):
            return
        t = get_theme()
        ff_id = str(self._cfg.get("firefox_extension_id") or DEFAULT_FIREFOX_EXT_ID)
        pol_status = get_browser_policy_status(firefox_ext_id=ff_id)
        if pol_status["any_active"]:
            self.lbl_tamper_policy_status.setText(
                tr("cg_tamper_policy_active", browsers=", ".join(pol_status["active_browsers"]))
            )
            self.lbl_tamper_policy_status.setStyleSheet(f"color: {t['ok_text']}; font-size: 12px; font-weight: 700;")
        else:
            self.lbl_tamper_policy_status.setText(tr("cg_tamper_policy_inactive"))
            self.lbl_tamper_policy_status.setStyleSheet(f"color: {t['text_secondary']}; font-size: 12px; font-weight: 700;")

        wd_status = get_watchdog_status()
        if wd_status["installed"]:
            self.lbl_tamper_watchdog_status.setText(
                tr("cg_tamper_watchdog_active", path=wd_status["path"])
            )
            self.lbl_tamper_watchdog_status.setStyleSheet(f"color: {t['ok_text']}; font-size: 12px; font-weight: 700;")
            self.btn_watchdog_toggle.setText(tr("cg_btn_watchdog_remove"))
        else:
            self.lbl_tamper_watchdog_status.setText(tr("cg_tamper_watchdog_inactive"))
            self.lbl_tamper_watchdog_status.setStyleSheet(f"color: {t['text_secondary']}; font-size: 12px; font-weight: 700;")
            self.btn_watchdog_toggle.setText(tr("cg_btn_watchdog_install"))

    def _write_policy_bundle_temp(self) -> Path:
        self._save_tamper_ext_ids()
        bundle = build_browser_policy_bundle(self._cfg)
        fd, tmp_name = tempfile.mkstemp(prefix="miqat_policy_", suffix=".json")
        tmp_file = Path(tmp_name)
        safe_chmod(tmp_file, 0o644)
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            json.dump(bundle, fh, indent=2)
            fh.write("\n")
        return tmp_file

    def _enable_browser_policy_lock(self) -> None:
        if IS_WINDOWS:
            self._save_tamper_ext_ids()
            bundle = build_browser_policy_bundle(self._cfg, detected={"edge": True, "chrome": True, "firefox": True})
            ok, msg = self._run_windows_ps1_elevated(
                build_windows_policy_ps1(bundle, remove=False),
                prefix="miqat_pol_apply_",
            )
            if ok:
                self._cfg["tamper_lock_enabled"] = True
                self.on_save()
            self.lbl_tamper_msg.setText(msg)
            self._refresh_tamper_ui()
            return
        tmp_file = self._write_policy_bundle_temp()
        self._run_helper_async(
            ["apply-browser-policy", str(tmp_file)],
            tmp_file=tmp_file,
            context={"is_tamper_policy": True, "tamper_enable": True},
        )

    def _disable_browser_policy_lock(self) -> None:
        if not self.confirm_tamper_unlock("remove Browser Policy Tamper Lock"):
            return
        ff_id = str(self._cfg.get("firefox_extension_id") or DEFAULT_FIREFOX_EXT_ID)
        if IS_WINDOWS:
            ok, msg = self._run_windows_ps1_elevated(
                build_windows_policy_ps1(None, remove=True, firefox_ext_id=ff_id),
                prefix="miqat_pol_remove_",
            )
            if ok:
                self._cfg["tamper_lock_enabled"] = False
                self.on_save()
            self.lbl_tamper_msg.setText(msg)
            self._refresh_tamper_ui()
            return
        self._run_helper_async(
            ["remove-browser-policy", ff_id],
            tmp_file=None,
            context={"is_tamper_policy": True, "tamper_enable": False},
        )

    def _toggle_watchdog_service(self) -> None:
        wd = get_watchdog_status()
        t = get_theme()
        if wd["installed"]:
            if not self.confirm_tamper_unlock("remove Miqat Watchdog Service"):
                return
            ok, msg = remove_watchdog_service()
            if ok:
                self._cfg["watchdog_enabled"] = False
                self.on_save()
            self.lbl_tamper_msg.setText(msg)
            self.lbl_tamper_msg.setStyleSheet(
                f"color: {t['ok_text'] if ok else t['danger_text']}; font-size: 12px;"
            )
        else:
            ok, msg = install_watchdog_service()
            if ok:
                self._cfg["watchdog_enabled"] = True
                self.on_save()
            self.lbl_tamper_msg.setText(msg)
            self.lbl_tamper_msg.setStyleSheet(
                f"color: {t['ok_text'] if ok else t['danger_text']}; font-size: 12px;"
            )
        self._refresh_tamper_ui()

    # -- Layer 3 Handlers (X / Twitter Extension) --

    def _on_x_mode_changed(self):
        mode = str(self.cmb_x_mode.currentData() or "hide_post")
        if mode not in X_GUARD_MODES:
            mode = "hide_post"
        self._cfg["x_guard_mode"] = mode
        self.on_save()
        if get_x_guard_status()["installed"]:
            self.lbl_x_ext_status.setText(
                "Mode saved — click 'Generate / Update Extension' and reload the extension in your browser."
            )
            self.lbl_x_ext_status.setStyleSheet("color: #38bdf8; font-size: 12px;")

    def _get_bridge_settings(self) -> tuple[str, int]:
        settings = self.data.get("settings")
        if not isinstance(settings, dict):
            return ("", 48731)
        raw_tok = settings.get("bridge_token")
        tok = str(raw_tok).strip() if isinstance(raw_tok, str) else ""
        try:
            port = int(settings.get("bridge_port", 48731) or 48731)
        except (TypeError, ValueError):
            port = 48731
        return (tok, port)

    def _mask_token(self, token: str) -> str:
        if not token:
            return "Not set"
        tail = token[-4:] if len(token) >= 4 else token
        return f"••••...{tail}"

    def _refresh_bridge_ui(self) -> None:
        tok, port = self._get_bridge_settings()
        t = get_theme()
        if hasattr(self, "lbl_bridge_status"):
            if self.bridge_server is not None and bool(getattr(self.bridge_server, "is_running", False)):
                bound = int(getattr(self.bridge_server, "bound_port", port) or port)
                self.lbl_bridge_status.setText(tr("cg_bridge_running", port=bound))
                self.lbl_bridge_status.setStyleSheet(f"color: {t['ok_text']}; font-size: 12px; font-weight: 700;")
            else:
                self.lbl_bridge_status.setText(tr("cg_bridge_offline"))
                self.lbl_bridge_status.setStyleSheet(f"color: {t['text_secondary']}; font-size: 12px; font-weight: 700;")
        if hasattr(self, "lbl_bridge_token"):
            if not tok:
                self.lbl_bridge_token.setText(tr("cg_token_not_set"))
            else:
                self.lbl_bridge_token.setText(f"Token: {self._mask_token(tok)}")
        if hasattr(self, "btn_copy_token"):
            self.btn_copy_token.setEnabled(bool(tok))

    def apply_theme(self, theme_id: str | None = None) -> None:
        t = get_theme(theme_id)
        self._lbl_hdr.setStyleSheet(f"font-size: 16px; font-weight: 800; color: {t['text']};")
        self.lbl_urges_badge.setStyleSheet(
            f"background-color: {t['primary_soft']}; color: {t['primary']}; "
            f"border: 1px solid {t['primary_border']}; "
            "border-radius: 11px; padding: 3px 10px; font-size: 12px; font-weight: 800;"
        )
        for tl in (self._lbl_dns_title, self._lbl_hosts_title, self._lbl_kwin_title, self._lbl_xguard_title):
            tl.setStyleSheet(f"color: {t['text_secondary']}; font-size: 11px; font-weight: 700;")
        for sl in (self.lbl_dns_sub, self.lbl_hosts_sub, self.lbl_kwin_sub, self.lbl_xguard_sub):
            sl.setStyleSheet(f"color: {t['text_muted']}; font-size: 11px;")
        self.doh_banner.setStyleSheet(
            f"QFrame {{ background-color: {t['warning_soft']}; border: 1px solid {t['warning']}; border-radius: 10px; }}"
        )
        self.lbl_doh_title.setStyleSheet(f"color: {t['warning_text']}; font-weight: 800; border: none;")
        self.lbl_doh_body.setStyleSheet(f"color: {t['warning_text']}; font-size: 12px; border: none;")
        for h in (self._lbl_l1_title, self._lbl_l2_title, self._lbl_l3_title, self._lbl_dom_title, self._lbl_tamper_title, self._lbl_strict_title):
            h.setStyleSheet(f"font-weight: 800; color: {t['primary']}; font-size: 14px;")
        for m in (self.lbl_conn_info, self._lbl_kw, self._lbl_kw_custom_title, self._lbl_tamper_desc, self._lbl_x_hint, self._lbl_bridge_hdr, self._lbl_shorts_hdr, self.lbl_domain_msg, self.lbl_keyword_msg, self.lbl_tamper_msg):
            m.setStyleSheet(f"color: {t['text_secondary']}; font-size: 12px;")
        self._lbl_log.setStyleSheet(f"color: {t['text_secondary']}; font-size: 12px; font-weight: 700;")
        self._lbl_x_rem.setStyleSheet(f"color: {t['warning_text']}; font-size: 11.5px; font-weight: 600;")
        self.lbl_bridge_token.setStyleSheet(f"color: {t['text']}; font-size: 12px; font-family: monospace;")
        self.lbl_shorts_usage.setStyleSheet(f"color: {t['text']}; font-size: 12px;")
        self._bridge_sep.setStyleSheet(f"color: {t['border_hex']}; background-color: {t['border_hex']}; max-height: 1px;")
        self._shorts_sep.setStyleSheet(f"color: {t['border_hex']}; background-color: {t['border_hex']}; max-height: 1px;")
        self._kw_custom_sep.setStyleSheet(f"color: {t['border_hex']}; background-color: {t['border_hex']}; max-height: 1px;")
        self.sys_status_banner.setStyleSheet(
            f"QFrame#sysStatusBanner {{ background-color: {t['surface']}; border: 1px solid {t['border']}; border-radius: 8px; }}"
        )
        self.lbl_sys_msg.setStyleSheet(f"color: {t['text']}; font-size: 12px; border: none; background: transparent;")
        self.refresh_status()

    def retranslate(self) -> None:
        self._lbl_hdr.setText(tr("cg_tab_header"))
        self.btn_refresh.setText(tr("guard_refresh"))
        self._lbl_dns_title.setText(tr("cg_card_dns"))
        self._lbl_hosts_title.setText(tr("cg_card_hosts"))
        self._lbl_kwin_title.setText(tr("cg_card_kwin"))
        self._lbl_xguard_title.setText(tr("cg_card_xguard"))
        self.lbl_doh_title.setText(tr("cg_doh_title"))
        self._lbl_l1_title.setText(tr("cg_l1_title"))
        self._lbl_dns_prov.setText(tr("cg_dns_provider"))
        self.chk_hosts.setText(tr("cg_chk_hosts", count=len(DEFAULT_ADULT_DOMAINS)))
        self.btn_apply_sys.setText(tr("cg_btn_apply_sys"))
        self.btn_remove_sys.setText(tr("cg_btn_remove_sys"))
        self._lbl_l2_title.setText(tr("cg_l2_title"))
        self.chk_kwin.setText(tr("cg_chk_kwin"))
        self._lbl_action.setText(tr("cg_lbl_action"))
        self.cmb_action.setItemText(0, tr("cg_act_close"))
        self.cmb_action.setItemText(1, tr("cg_act_minimize"))
        self._lbl_kw.setText(tr("cg_kw_lbl", count=len(DEFAULT_NSFW_KEYWORDS)))
        self.btn_save_kw.setText(tr("cg_btn_save_kw"))
        self._lbl_log.setText(tr("cg_log_lbl"))
        self._btn_clear_log.setText(tr("cg_btn_clear_log"))
        self._lbl_l3_title.setText(tr("cg_l3_title"))
        self._lbl_x_mode.setText(tr("cg_x_mode_lbl"))
        self.cmb_x_mode.setItemText(0, tr("cg_x_hide_post"))
        self.cmb_x_mode.setItemText(1, tr("cg_x_replace_badge"))
        self.btn_gen_x_ext.setText(tr("cg_btn_gen_ext"))
        self.btn_open_x_ext.setText(tr("cg_btn_open_ext"))
        self._lbl_x_hint.setText(tr("cg_x_hint"))
        self._lbl_x_rem.setText(tr("cg_x_reminder"))
        self._lbl_bridge_hdr.setText(tr("cg_bridge_hdr"))
        self.btn_copy_token.setText(tr("cg_btn_copy_token"))
        self.btn_rotate_token.setText(tr("cg_btn_rotate"))
        self.btn_package_zips.setText(tr("cg_btn_package"))
        self._lbl_shorts_hdr.setText(tr("cg_shorts_hdr"))
        self.chk_shorts_curfew.setText(
            tr("cg_chk_shorts_curfew") if get_anchor_mode() == "prayer" else tr("cb_shorts_anchor")
        )
        self._lbl_dom_title.setText(tr("cg_domains_title"))
        self.btn_add_domain.setText(tr("cg_btn_add_domain"))
        self.btn_rm_domain.setText(tr("cg_btn_rm_domain"))
        self._lbl_kw_custom_title.setText(tr("cg_kw_custom_title"))
        self.txt_keyword.setPlaceholderText(tr("cg_kw_placeholder"))
        self.btn_add_keyword.setText(tr("cg_btn_add_kw"))
        self.btn_rm_keyword.setText(tr("cg_btn_rm_kw"))
        self._lbl_tamper_title.setText(tr("cg_tamper_title"))
        self._lbl_tamper_desc.setText(tr("cg_tamper_desc"))
        self._lbl_edge_id.setText(tr("cg_tamper_edge_id"))
        self._lbl_chrome_id.setText(tr("cg_tamper_chrome_id"))
        self._lbl_firefox_id.setText(tr("cg_tamper_firefox_id"))
        self.btn_tamper_policy_enable.setText(tr("cg_btn_tamper_enable"))
        self.btn_tamper_policy_disable.setText(tr("cg_btn_tamper_disable"))
        self._refresh_tamper_ui()
        self._lbl_strict_title.setText(tr("cg_strict_title"))
        self._lbl_strict_mode.setText(tr("cg_strict_mode_lbl"))
        self.cmb_strict.setItemText(0, tr("cg_strict_off"))
        self.cmb_strict.setItemText(1, tr("cg_strict_phrase"))
        self.cmb_strict.setItemText(2, tr("cg_strict_cooldown"))
        self.btn_lock_24h.setText(tr("cg_btn_lock_24h"))
        self.btn_lock_7d.setText(tr("cg_btn_lock_7d"))
        self.chk_doh_warn.setText(tr("cg_chk_doh"))
        self.chk_calm_gate.setText(tr("cg_chk_calm_gate"))
        self._lbl_levels.setText(tr("cg_lbl_levels"))
        self.btn_test_calm_gate.setText(f"🧘 {tr('btn_test_calm_gate')}")
        self.update_shorts_usage(self._cfg.get("shorts_usage_today", {}))
        self.refresh_status()

    def _copy_bridge_token(self) -> None:
        tok, _port = self._get_bridge_settings()
        if not tok:
            return
        clipboard = QApplication.clipboard()
        if clipboard is not None:
            clipboard.setText(tok)
        self.lbl_x_ext_status.setText("Bridge pairing token copied to clipboard.")
        self.lbl_x_ext_status.setStyleSheet("color: #10b981; font-size: 12px;")

    def _rotate_bridge_token(self) -> None:
        new_tok = secrets.token_hex(16)
        self.data.setdefault("settings", {})["bridge_token"] = new_tok
        self.on_save()
        if self.bridge_server is not None and hasattr(self.bridge_server, "set_token"):
            self.bridge_server.set_token(new_tok)
        self._refresh_bridge_ui()
        self.lbl_x_ext_status.setText(
            "Bridge token rotated — regenerate extension or re-pair in popup."
        )
        self.lbl_x_ext_status.setStyleSheet("color: #38bdf8; font-size: 12px;")

    def _package_store_zips(self) -> None:
        tok, _port = self._get_bridge_settings()
        mode = str(self._cfg.get("x_guard_mode", "hide_post"))
        try:
            from package_extension import package_all_stores

            result = package_all_stores(
                forbidden_tokens=[tok] if tok else None,
                mode=mode,
            )
        except Exception as exc:
            self.lbl_x_ext_status.setText(f"Packaging failed: {exc}")
            self.lbl_x_ext_status.setStyleSheet("color: #f87171; font-size: 12px;")
            QMessageBox.warning(self, "Layer 3 — Store Packaging Failed", str(exc))
            return

        dist_dir = Path(result["dist_dir"])
        chrom_name = Path(result["chromium"]).name
        ff_name = Path(result["firefox"]).name
        version = result.get("version", "")
        self.lbl_x_ext_status.setText(
            f"Built v{version} store archives: {chrom_name}, {ff_name} in {dist_dir}"
        )
        self.lbl_x_ext_status.setStyleSheet("color: #10b981; font-size: 12px;")
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(dist_dir)))

    def _generate_x_extension(self):
        mode = str(self.cmb_x_mode.currentData() or "hide_post")
        self._cfg["x_guard_mode"] = mode
        self.on_save()
        tok, port = self._get_bridge_settings()
        try:
            out_dir = install_x_guard_extension(
                mode=mode,
                calm_levels=int(self._cfg.get("calm_gate_levels", 5)),
                local_bridge_token=tok or None,
                bridge_port=port,
            )
        except Exception as exc:
            self.lbl_x_ext_status.setText(f"Failed to generate extension: {exc}")
            self.lbl_x_ext_status.setStyleSheet("color: #f87171; font-size: 12px;")
            QMessageBox.warning(self, "Layer 3 — Generation Failed", str(exc))
            return
        self.refresh_status()
        m_label = "Hide Entire Post" if mode == "hide_post" else "Non-Clickable Shield"
        self.lbl_x_ext_status.setText(
            f"Generated Manifest V3 extension ({m_label}) at {out_dir}. Reload it in your browser if already installed."
        )
        self.lbl_x_ext_status.setStyleSheet("color: #10b981; font-size: 12px;")

    def _open_x_extension_folder(self):
        if not X_GUARD_EXT_DIR.exists():
            tok, port = self._get_bridge_settings()
            try:
                install_x_guard_extension(
                    mode=str(self._cfg.get("x_guard_mode", "hide_post")),
                    calm_levels=int(self._cfg.get("calm_gate_levels", 5)),
                    local_bridge_token=tok or None,
                    bridge_port=port,
                )
                self.refresh_status()
            except Exception as exc:
                QMessageBox.warning(self, "Layer 3 — Open Folder Failed", str(exc))
                return
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(X_GUARD_EXT_DIR)))

    # -- Strict Mode Handlers --

    def _on_strict_mode_changed(self):
        new_mode = self.cmb_strict.currentData()
        old_mode = self._cfg.get("strict_mode", "none")
        rank = {"none": 0, "phrase_timer": 1, "cooldown": 2}
        if rank.get(new_mode, 0) < rank.get(old_mode, 0):
            if not self._confirm_disable(f"lower Strict Mode to '{new_mode}'"):
                self._update_strict_ui()
                return
        self._cfg["strict_mode"] = new_mode
        self.on_save()
        self._tick_lock_label()

    def _activate_cooldown(self, hours: int):
        now = datetime.now()
        target = now + timedelta(hours=hours)
        # Never shorten an already active cooldown lock
        locked, rem = is_strict_locked(self._cfg, now=now)
        if locked and target <= now + timedelta(seconds=rem):
            QMessageBox.information(
                self,
                "Cooldown Active",
                f"A longer cooldown lock is already active ({format_duration(rem)} remaining).",
            )
            return
        self._cfg["strict_mode"] = "cooldown"
        self._cfg["cooldown_until"] = target.isoformat(timespec="seconds")
        self.on_save()
        self._update_strict_ui()

    def _on_doh_warn_toggled(self, checked: bool):
        self._cfg["doh_warn_enabled"] = checked
        self.on_save()
        self.refresh_status()

    def _on_calm_gate_toggled(self, checked: bool):
        if not checked and self._cfg.get("calm_gate_enabled", True):
            if not self._confirm_disable("disable the Calm Gate unlock challenge"):
                self.chk_calm_gate.blockSignals(True)
                self.chk_calm_gate.setChecked(True)
                self.chk_calm_gate.blockSignals(False)
                return
        self._cfg["calm_gate_enabled"] = checked
        self.on_save()

    def _on_calm_levels_changed(self, value: int):
        self._cfg["calm_gate_levels"] = max(3, min(7, int(value)))
        self.on_save()

    def _test_calm_gate(self):
        levels = max(3, min(7, int(self._cfg.get("calm_gate_levels", 5))))
        dlg = CalmGateDialog(
            levels=levels,
            action_label="preview the cool-down",
            preview_mode=True,
            parent=self,
        )
        res = dlg.exec()
        if res == RESULT_KEPT_GUARD:
            self._cfg["urges_defeated"] = int(self._cfg.get("urges_defeated", 0)) + 1
            self.data.setdefault("guard", {})["urges_defeated"] = self._cfg["urges_defeated"]
            self.on_save()
            self._refresh_urges_badge()

    # -- Lifecycle --

    def shutdown(self):
        """Stop timers, cancel in-flight helper processes, and unload KWin guard cleanly."""
        if hasattr(self, "_lock_timer"):
            self._lock_timer.stop()
        if self._helper_proc is not None and self._helper_proc.state() != QProcess.ProcessState.NotRunning:
            self._helper_proc.terminate()
            if not self._helper_proc.waitForFinished(1000):
                self._helper_proc.kill()
        self._cleanup_helper_tmp()
        self.kwin_guard.stop()
