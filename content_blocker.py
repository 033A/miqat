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
import tempfile
import zlib
from datetime import datetime, timedelta
from pathlib import Path
from urllib.parse import urlsplit

from PyQt6.QtCore import QObject, QProcess, Qt, QTimer, QUrl, pyqtClassInfo, pyqtSignal, pyqtSlot
from PyQt6.QtDBus import QDBusConnection, QDBusMessage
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

APP_DIR = Path.home() / ".local" / "share" / "miqat"
HELPER_PATH = Path(__file__).resolve().parent / "miqat-guard-helper.py"
X_GUARD_EXT_DIR = APP_DIR / "miqat-guard-extension"
X_GUARD_EXT_VERSION = "2.1.0"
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

DEFAULT_ADULT_DOMAINS: list[str] = [
    "4tube.com",
    "8tube.xxx",
    "adultfriendfinder.com",
    "bangbros.com",
    "beeg.com",
    "bongacams.com",
    "brazzers.com",
    "cam4.com",
    "camsoda.com",
    "chaturbate.com",
    "cliphunter.com",
    "coomer.su",
    "daftsex.com",
    "drtuber.com",
    "e-hentai.org",
    "efukt.com",
    "empflix.com",
    "eporner.com",
    "erome.com",
    "extremetube.com",
    "fapello.com",
    "fapster.xxx",
    "fuq.com",
    "gelbooru.com",
    "gotporn.com",
    "hanime.tv",
    "heavy-r.com",
    "hentaihaven.xxx",
    "hqporner.com",
    "ixxx.com",
    "javhd.com",
    "jizzbunker.com",
    "keezmovies.com",
    "kemono.su",
    "livejasmin.com",
    "missav.com",
    "motherless.com",
    "myfreecams.com",
    "naughtyamerica.com",
    "nhentai.net",
    "nubilefilms.com",
    "nuvid.com",
    "onlyfans.com",
    "porn.com",
    "porndig.com",
    "pornhd.com",
    "pornhub.com",
    "pornmd.com",
    "pornone.com",
    "porntrex.com",
    "realitykings.com",
    "redgifs.com",
    "redtube.com",
    "rule34.xxx",
    "simpcity.su",
    "spankbang.com",
    "spankwire.com",
    "stripchat.com",
    "sunporno.com",
    "supjav.com",
    "sxyprn.com",
    "thumbzilla.com",
    "tnaflix.com",
    "tube8.com",
    "tubegalore.com",
    "txxx.com",
    "upornia.com",
    "vporn.com",
    "xhamster.com",
    "xnxx.com",
    "xtube.com",
    "xvideos.com",
    "xxxbunker.com",
    "xxxvideos.com",
    "yespornplease.com",
    "youjizz.com",
    "youporn.com",
]

# Carefully curated to avoid false positives on university medical/science PDFs
DEFAULT_NSFW_KEYWORDS: list[str] = [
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
    "porn.com",
    "nsfw",
    "xxx",
]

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
        },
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
    ):
        if not isinstance(cfg.get(bool_key), bool):
            cfg[bool_key] = bool(defaults[bool_key])
            modified = True
    usage_today = cfg.get("shorts_usage_today")
    if not isinstance(usage_today, dict):
        cfg["shorts_usage_today"] = dict(defaults["shorts_usage_today"])
        modified = True
    else:
        raw_date = usage_today.get("date")
        if not isinstance(raw_date, str):
            usage_today["date"] = ""
            modified = True
        for plat in SHORTS_PLATFORMS:
            raw_val = usage_today.get(plat, 0)
            if isinstance(raw_val, bool):
                sec_val = 0
            else:
                try:
                    sec_val = max(0, int(raw_val))
                except (TypeError, ValueError):
                    sec_val = 0
            if usage_today.get(plat) != sec_val or isinstance(raw_val, bool):
                usage_today[plat] = sec_val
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


def get_hosts_status(hosts_path: Path = Path("/etc/hosts")) -> dict:
    """Read hosts_path and return status dict for the Miqat Content Guard block."""
    try:
        text = hosts_path.read_text(encoding="utf-8")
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


X_GUARD_REQUIRED_FILES: tuple[str, ...] = (
    "manifest.json",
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
                "js": ["content.js"],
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
                "js": ["shorts_regulator.js"],
                "run_at": "document_start",
                "all_frames": False,
            },
        ],
        "web_accessible_resources": [
            {
                "resources": [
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
  calmLevels: {levels},
  urgesOvercome: 0,
  pausedUntil: 0,
  bridgeConnected: false,
  bridgeToken: "",
  bridgePort: 48731,
  desktopStatus: null,
  desktopConnected: false,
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
let pollTimer = null;
let tabListenersAttached = false;
let currentDesktopStatus = null;
let lastShortsSyncTs = 0;
let shortsSyncInFlight = false;
const lastBlockedTabTs = {{}};

function localTodayKey() {{
  const d = new Date();
  const y = d.getFullYear();
  const m = String(d.getMonth() + 1).padStart(2, "0");
  const day = String(d.getDate()).padStart(2, "0");
  return y + "-" + m + "-" + day;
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

function normalizeShortsUsage(raw) {{
  const today = localTodayKey();
  const src = raw && typeof raw === "object" ? raw : {{}};
  if (src.date !== today) {{
    return Object.assign({{}}, DEFAULT_STATE.shortsUsage, {{ date: today }});
  }}
  return {{
    date: today,
    youtube_shorts: Math.max(0, Math.floor(Number(src.youtube_shorts || 0) || 0)),
    instagram_reels: Math.max(0, Math.floor(Number(src.instagram_reels || 0) || 0)),
    tiktok: Math.max(0, Math.floor(Number(src.tiktok || 0) || 0)),
    facebook_reels: Math.max(0, Math.floor(Number(src.facebook_reels || 0) || 0)),
    bonusMin: Math.max(0, Math.floor(Number(src.bonusMin || 0) || 0)),
    blockedToday: Math.max(0, Math.floor(Number(src.blockedToday || 0) || 0)),
  }};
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

function recordBlockedIncrement(tabId, done) {{
  const key = String(tabId === undefined || tabId === null ? "global" : tabId);
  const now = Date.now();
  if (lastBlockedTabTs[key] && now - lastBlockedTabTs[key] < 1500) {{
    if (typeof done === "function") done();
    return;
  }}
  lastBlockedTabTs[key] = now;
  chrome.storage.local.get(["shortsUsage"], (items) => {{
    const usage = normalizeShortsUsage(items && items.shortsUsage);
    usage.blockedToday = Math.max(0, Number(usage.blockedToday || 0)) + 1;
    chrome.storage.local.set({{ shortsUsage: usage }}, () => {{
      if (typeof done === "function") done();
    }});
  }});
}}

function handleShortsSpaNavigation(tabId, rawUrl) {{
  const platform = classifyShortFormUrl(rawUrl);
  if (!platform) return;
  if (typeof rawUrl === "string" && rawUrl.indexOf("shorts_blocked.html") !== -1) return;

  chrome.storage.local.get(["shortsConfig", "shortsUsage", "desktopStatus"], (items) => {{
    const cfg = normalizeShortsConfig(items && items.shortsConfig);
    const usage = normalizeShortsUsage(items && items.shortsUsage);
    const ds = (items && items.desktopStatus) || null;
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
        try {{
          chrome.tabs.update(tabId, {{ url: blockedUrl }});
        }} catch (_err) {{
          // Tab may already be closed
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

    const mergedToken = String(items.bridgeToken || "");
    const mergedPort = Number(items.bridgePort || 48731) || 48731;
    currentDesktopStatus = items.desktopStatus || null;

    const finalize = () => {{
      if (Object.keys(updates).length > 0) {{
        chrome.storage.local.set(updates, () => {{
          if (chrome.tabs && chrome.tabs.onUpdated && chrome.tabs.onUpdated.addListener) {{
  chrome.tabs.onUpdated.addListener((tabId, changeInfo, _tab) => {{
    if (changeInfo && typeof changeInfo.url === "string" && changeInfo.url) {{
      handleShortsSpaNavigation(tabId, changeInfo.url);
    }}
  }});
}}

ensureTabListeners();
          scheduleBridgePoll(250);
        }});
      }} else {{
        if (chrome.tabs && chrome.tabs.onUpdated && chrome.tabs.onUpdated.addListener) {{
  chrome.tabs.onUpdated.addListener((tabId, changeInfo, _tab) => {{
    if (changeInfo && typeof changeInfo.url === "string" && changeInfo.url) {{
      handleShortsSpaNavigation(tabId, changeInfo.url);
    }}
  }});
}}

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
          chrome.storage.local.set({{
            desktopStatus: data,
            desktopConnected: true,
          }});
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

function enforceFocusLockOnActiveTab() {{
  if (!chrome.permissions || !chrome.tabs) return;
  chrome.permissions.contains({{ permissions: ["tabs"] }}, (granted) => {{
    if (!granted) return;
    if (chrome.tabs && chrome.tabs.onUpdated && chrome.tabs.onUpdated.addListener) {{
  chrome.tabs.onUpdated.addListener((tabId, changeInfo, _tab) => {{
    if (changeInfo && typeof changeInfo.url === "string" && changeInfo.url) {{
      handleShortsSpaNavigation(tabId, changeInfo.url);
    }}
  }});
}}

ensureTabListeners();
    try {{
      chrome.tabs.query({{ active: true, currentWindow: true }}, (tabs) => {{
        if (Array.isArray(tabs) && tabs[0]) {{
          evaluateTabForFocusLock(tabs[0]);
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
    evaluateTabForFocusLock(tab);
  }}
}}

function handleTabActivated(activeInfo) {{
  if (!activeInfo || activeInfo.tabId === undefined || !chrome.tabs) return;
  try {{
    chrome.tabs.get(activeInfo.tabId, (tab) => {{
      if (chrome.runtime.lastError) return;
      evaluateTabForFocusLock(tab);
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

  chrome.storage.local.get(["bridgeConnected", "bridgeToken", "bridgePort"], (items) => {{
    const connected = Boolean(items && items.bridgeConnected);
    const token = String((items && items.bridgeToken) || "").trim();
    const port = Number((items && items.bridgePort) || 48731) || 48731;
    if (!connected || !token) return;

    const payload = {{
      date: String(usage.date || "").slice(0, 32),
      youtube_shorts: Math.max(0, Math.floor(Number(usage.youtube_shorts || 0) || 0)),
      instagram_reels: Math.max(0, Math.floor(Number(usage.instagram_reels || 0) || 0)),
      tiktok: Math.max(0, Math.floor(Number(usage.tiktok || 0) || 0)),
      facebook_reels: Math.max(0, Math.floor(Number(usage.facebook_reels || 0) || 0)),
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
      if (chrome.tabs && chrome.tabs.onUpdated && chrome.tabs.onUpdated.addListener) {{
  chrome.tabs.onUpdated.addListener((tabId, changeInfo, _tab) => {{
    if (changeInfo && typeof changeInfo.url === "string" && changeInfo.url) {{
      handleShortsSpaNavigation(tabId, changeInfo.url);
    }}
  }});
}}

ensureTabListeners();
      pollDesktopBridge();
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
          try {{
            chrome.tabs.update(sender.tab.id, {{ url: msg.url }});
            sendResponse({{ ok: true }});
          }} catch (_err) {{
            sendResponse({{ ok: false }});
          }}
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
    if (chrome.tabs && chrome.tabs.onUpdated && chrome.tabs.onUpdated.addListener) {{
  chrome.tabs.onUpdated.addListener((tabId, changeInfo, _tab) => {{
    if (changeInfo && typeof changeInfo.url === "string" && changeInfo.url) {{
      handleShortsSpaNavigation(tabId, changeInfo.url);
    }}
  }});
}}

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
  if (changes.bridgeConnected || changes.bridgeToken || changes.bridgePort) {{
    if (chrome.tabs && chrome.tabs.onUpdated && chrome.tabs.onUpdated.addListener) {{
  chrome.tabs.onUpdated.addListener((tabId, changeInfo, _tab) => {{
    if (changeInfo && typeof changeInfo.url === "string" && changeInfo.url) {{
      handleShortsSpaNavigation(tabId, changeInfo.url);
    }}
  }});
}}

ensureTabListeners();
    scheduleBridgePoll(250);
  }}
}});

chrome.runtime.onInstalled.addListener(() => {{
  chrome.storage.local.set({{ pendingUpdateVersion: "" }});
  ensureDefaultsAndResume();
  ensureBridgeAlarm();
}});

chrome.runtime.onStartup.addListener(() => {{
  ensureDefaultsAndResume();
  ensureBridgeAlarm();
}});

chrome.alarms.onAlarm.addListener((alarm) => {{
  if (!alarm) return;
  if (alarm.name === RESUME_ALARM) {{
    chrome.storage.local.set({{ enabled: true, pausedUntil: 0 }});
  }} else if (alarm.name === BRIDGE_ALARM) {{
    pollDesktopBridge();
  }}
}});

if (chrome.tabs && chrome.tabs.onUpdated && chrome.tabs.onUpdated.addListener) {{
  chrome.tabs.onUpdated.addListener((tabId, changeInfo, _tab) => {{
    if (changeInfo && typeof changeInfo.url === "string" && changeInfo.url) {{
      handleShortsSpaNavigation(tabId, changeInfo.url);
    }}
  }});
}}

ensureTabListeners();
ensureBridgeAlarm();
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
  const SHIELD_ATTR = "data-xguard-blocked";
  const HIDDEN_TWEET_ATTR = "data-xguard-hidden-tweet";

  // Fail closed immediately at document_start before async storage resolves
  let guardEnabled = true;
  let activeMode = MODE;
  let pausedUntil = 0;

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
    badge.textContent = customText || "🛡️ Adult / Sensitive Media Blocked by Miqat Guard";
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
          createShieldElement("🛡️ Adult / Sensitive Profile Blocked by Miqat Guard")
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
      row.setAttribute("title", "Locked OFF by Miqat Guard");
    }});
  }}

  let scheduled = false;
  function runScan() {{
    scheduled = false;
    try {{
      applyLiveModeVisibility();
      if (!isProtectionActive()) return;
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
    chrome.storage.local.get(["enabled", "mode", "pausedUntil"], (items) => {{
      if (items.enabled !== undefined) guardEnabled = Boolean(items.enabled);
      if (items.mode === "hide_post" || items.mode === "replace_badge") {{
        activeMode = items.mode;
      }}
      pausedUntil = Number(items.pausedUntil || 0);
      runScan();
    }});

    chrome.storage.onChanged.addListener((changes, areaName) => {{
      if (areaName !== "local") return;
      if (changes.enabled) guardEnabled = Boolean(changes.enabled.newValue);
      if (changes.mode && (changes.mode.newValue === "hide_post" || changes.mode.newValue === "replace_badge")) {{
        activeMode = changes.mode.newValue;
      }}
      if (changes.pausedUntil) pausedUntil = Number(changes.pausedUntil.newValue || 0);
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
      <div class="brand">Miqat Guard</div>
      <span id="urgesBadge" class="badge">Urges: 0</span>
    </header>

    <div id="updatePill" class="update-pill" hidden>
      <span id="updateText" class="update-text"></span>
      <button id="updateBtn" class="btn-update" type="button">↻ Apply Update</button>
    </div>

    <section id="statusCard" class="card status-active">
      <div id="statusLabel" class="status-title">Protection Active</div>
      <div id="statusSub" class="status-sub">Sensitive media warnings are locked</div>
    </section>

    <div id="strictBanner" class="strict-banner" hidden></div>

    <section id="syncCard" class="card sync-card">
      <div class="sync-hdr">
        <span class="sync-title">Desktop App Sync</span>
        <span id="bridgeBadge" class="sync-badge sync-standalone">⚪ Standalone</span>
      </div>
      <div id="syncLive" class="sync-live" hidden>
        <div id="syncBlock" class="sync-line"></div>
        <div id="syncPrayer" class="sync-line sync-muted"></div>
        <div id="syncFocus" class="sync-focus" hidden></div>
      </div>
      <details id="pairDetails" class="pair-details">
        <summary class="pair-summary">Pair Desktop App</summary>
        <div class="pair-body">
          <label class="field-lbl" for="bridgePortInput">Local Port</label>
          <input id="bridgePortInput" class="control" type="number" min="1024" max="65535" value="48731">
          <label class="field-lbl field-gap-sm" for="bridgeTokenInput">Pairing Token</label>
          <input id="bridgeTokenInput" class="control" type="password" autocomplete="off" placeholder="Paste token from Desktop App">
          <div class="pair-btns">
            <button id="connectBtn" class="btn btn-accent btn-sm" type="button">Connect</button>
            <button id="disconnectBtn" class="btn btn-muted btn-sm" type="button" hidden>Disconnect</button>
          </div>
        </div>
      </details>
      <div id="bridgeMsg" class="bridge-msg" hidden></div>
    </section>

    <section class="card">
      <label class="field-lbl" for="modeSelect">Blocking Mode</label>
      <select id="modeSelect" class="control">
        <option value="hide_post">Hide Entire Post (Stricter)</option>
        <option value="replace_badge">Shield Badge (Replace Media)</option>
      </select>

      <label class="field-lbl field-gap" for="levelsSelect">Calm Gate Levels</label>
      <select id="levelsSelect" class="control">
        <option value="3">3 Levels (Quick)</option>
        <option value="4">4 Levels</option>
        <option value="5">5 Levels (Recommended)</option>
        <option value="6">6 Levels</option>
        <option value="7">7 Levels (Deep Reset)</option>
      </select>
    </section>

    <section class="card shorts-card">
      <div class="shorts-hdr">
        <span class="shorts-title">Short-Form Regulator</span>
        <span id="shortsUsageBadge" class="shorts-badge">Hide Active • 0 blocked</span>
      </div>
      <div class="shorts-row shorts-row-budget">
        <label class="shorts-lbl" for="shortsBudgetSelect">Daily Budget</label>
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
            <option value="hide">Hide</option>
            <option value="budget">Budget</option>
            <option value="off">Off</option>
          </select>
        </div>
        <div class="shorts-row">
          <label class="shorts-lbl" for="shortsIgSelect">Instagram Reels</label>
          <select id="shortsIgSelect" class="control control-sm">
            <option value="hide">Hide</option>
            <option value="budget">Budget</option>
            <option value="off">Off</option>
          </select>
        </div>
        <div class="shorts-row">
          <label class="shorts-lbl" for="shortsTtSelect">TikTok</label>
          <select id="shortsTtSelect" class="control control-sm">
            <option value="hide">Hide</option>
            <option value="budget">Budget</option>
            <option value="off">Off</option>
          </select>
        </div>
        <div class="shorts-row">
          <label class="shorts-lbl" for="shortsFbSelect">Facebook Reels</label>
          <select id="shortsFbSelect" class="control control-sm">
            <option value="hide">Hide</option>
            <option value="budget">Budget</option>
            <option value="off">Off</option>
          </select>
        </div>
      </div>
    </section>

    <div class="actions">
      <button id="toggleBtn" class="btn btn-warn" type="button">Pause / Disable Guard</button>
      <button id="previewBtn" class="btn btn-accent" type="button">Test Calm Gate</button>
    </div>

    <div id="notice" class="notice" hidden></div>

    <footer class="foot">
      <a href="https://github.com/033A/miqat" target="_blank" rel="noopener noreferrer">
        Miqat Desktop App — Free &amp; Open Source
      </a>
    </footer>
  </main>
  <script src="popup.js"></script>
</body>
</html>
"""


def build_x_guard_popup_css() -> str:
    """Return dark-slate popup stylesheet matching Miqat."""
    return """* {
  box-sizing: border-box;
  margin: 0;
  padding: 0;
}

body {
  width: 320px;
  background: #111622;
  color: #F8FAFC;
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
  background: #093624;
  border: 1px solid rgba(255, 255, 255, 0.08);
  border-radius: 12px;
  padding: 8px 10px;
}

.brand {
  font-size: 15px;
  font-weight: 800;
  color: #E6C252;
  letter-spacing: 0.02em;
}

.badge {
  background: rgba(230, 194, 82, 0.16);
  color: #E6C252;
  border: 1px solid rgba(230, 194, 82, 0.45);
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
  background: #124E35;
  border: 1px solid #00E599;
  border-radius: 11px;
  padding: 6px 9px;
}

.update-pill[hidden] {
  display: none;
}

.update-text {
  font-size: 11px;
  font-weight: 700;
  color: #F8FAFC;
}

.btn-update {
  background: #00E599;
  color: #093624;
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
  background: #1A2130;
  border: 1px solid rgba(255, 255, 255, 0.08);
  border-radius: 14px;
  padding: 10px 12px;
}

.status-active {
  border-color: rgba(0, 229, 153, 0.45);
  background: #124E35;
}

.status-paused {
  border-color: #F59E0B;
  background: rgba(245, 158, 11, 0.12);
}

.status-title {
  font-size: 14px;
  font-weight: 800;
  color: #f8fafc;
}

.status-sub {
  font-size: 11.5px;
  color: #cbd5e1;
  margin-top: 2px;
}

.strict-banner {
  background: #332109;
  border: 1px solid #f59e0b;
  color: #fde68a;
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
  color: #cbd5e1;
}

.sync-badge {
  border-radius: 999px;
  padding: 2px 8px;
  font-size: 10.5px;
  font-weight: 700;
}

.sync-connected {
  background: rgba(0, 229, 153, 0.14);
  color: #00E599;
  border: 1px solid rgba(0, 229, 153, 0.45);
}

.sync-standalone {
  background: #212A3C;
  color: #94A3B8;
  border: 1px solid rgba(255, 255, 255, 0.08);
}

.sync-live {
  margin-top: 7px;
  padding-top: 7px;
  border-top: 1px solid rgba(255, 255, 255, 0.08);
  display: flex;
  flex-direction: column;
  gap: 3px;
}

.sync-line {
  font-size: 11.5px;
  color: #F8FAFC;
  font-weight: 600;
  font-variant-numeric: tabular-nums;
}

.sync-muted {
  color: #94A3B8;
  font-weight: 500;
}

.sync-focus {
  margin-top: 2px;
  background: #124E35;
  border: 1px solid #00E599;
  color: #00E599;
  border-radius: 7px;
  padding: 3px 7px;
  font-size: 11px;
  font-weight: 700;
}

.pair-summary {
  cursor: pointer;
  color: #E6C252;
  font-size: 11.5px;
  font-weight: 700;
  user-select: none;
  list-style: none;
}

.control {
  width: 100%;
  background: #212A3C;
  color: #F8FAFC;
  border: 1px solid rgba(255, 255, 255, 0.10);
  border-radius: 8px;
  padding: 6px 8px;
  font-size: 12.5px;
}

.control:focus {
  outline: none;
  border-color: #00E599;
}

.control-sm {
  width: 96px;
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
  color: #cbd5e1;
}

.shorts-badge {
  background: #102a36;
  color: #99f6e4;
  border: 1px solid #14b8a6;
  border-radius: 999px;
  padding: 2px 7px;
  font-size: 10.5px;
  font-weight: 700;
  font-variant-numeric: tabular-nums;
}

.shorts-badge.warn {
  background: #332109;
  color: #fde68a;
  border-color: #f59e0b;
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
  border-bottom: 1px solid #223047;
}

.shorts-lbl {
  font-size: 11.5px;
  color: #e2e8f0;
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
  border: 1px solid #334155;
  background: #1b2434;
  color: #f8fafc;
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
  background: #3a2308;
  border-color: #f59e0b;
  color: #fde68a;
}

.btn-resume {
  background: #059669;
  border-color: #10b981;
  color: #ffffff;
}

.btn-accent {
  background: #132c3d;
  border-color: #38bdf8;
  color: #bae6fd;
}

.btn-muted {
  background: #182232;
  border-color: #334155;
  color: #cbd5e1;
}

.btn[hidden] {
  display: none;
}

.bridge-msg {
  margin-top: 4px;
  font-size: 11px;
  color: #bae6fd;
}

.bridge-msg.err {
  color: #fca5a5;
}

.bridge-msg[hidden] {
  display: none;
}

.notice {
  background: #132235;
  border: 1px solid #2a4a6b;
  border-radius: 7px;
  padding: 6px 9px;
  color: #bae6fd;
  font-size: 11.5px;
}

.foot {
  text-align: center;
  padding-top: 2px;
}

.foot a {
  color: #64748b;
  font-size: 11px;
  text-decoration: none;
}

.foot a:hover {
  color: #38bdf8;
  text-decoration: underline;
}
"""


def build_x_guard_popup_js() -> str:
    """Return popup controller implementing Calm Gate, Desktop Bridge Sync, and Strict Cooldown."""
    return """// Generated by Miqat Guard (Miqat Layer 3)
(function () {
  "use strict";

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
    "calmLevels",
    "urgesOvercome",
    "pausedUntil",
    "bridgeConnected",
    "bridgeToken",
    "bridgePort",
    "desktopStatus",
    "desktopConnected",
    "pendingUpdateVersion",
    "shortsConfig",
    "shortsUsage",
  ];

  let state = {
    enabled: true,
    mode: "hide_post",
    calmLevels: 5,
    urgesOvercome: 0,
    pausedUntil: 0,
    bridgeConnected: false,
    bridgeToken: "",
    bridgePort: 48731,
    desktopStatus: null,
    desktopConnected: false,
    pendingUpdateVersion: "",
    shortsConfig: Object.assign({}, DEFAULT_SHORTS_CONFIG),
    shortsUsage: Object.assign({}, DEFAULT_SHORTS_USAGE),
  };

  function todayKey() {
    const d = new Date();
    const y = d.getFullYear();
    const m = String(d.getMonth() + 1).padStart(2, "0");
    const day = String(d.getDate()).padStart(2, "0");
    return y + "-" + m + "-" + day;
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

  function normalizeShortsUsage(raw) {
    const today = todayKey();
    const src = raw && typeof raw === "object" ? raw : {};
    if (src.date !== today) {
      return Object.assign({}, DEFAULT_SHORTS_USAGE, { date: today });
    }
    return {
      date: today,
      youtube_shorts: Math.max(0, Math.floor(Number(src.youtube_shorts || 0) || 0)),
      instagram_reels: Math.max(0, Math.floor(Number(src.instagram_reels || 0) || 0)),
      tiktok: Math.max(0, Math.floor(Number(src.tiktok || 0) || 0)),
      facebook_reels: Math.max(0, Math.floor(Number(src.facebook_reels || 0) || 0)),
      bonusMin: Math.max(0, Math.floor(Number(src.bonusMin || 0) || 0)),
      blockedToday: Math.max(0, Math.floor(Number(src.blockedToday || 0) || 0)),
    };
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
    const su = normalizeShortsUsage(state.shortsUsage);
    const modes = [sc.youtube_shorts, sc.instagram_reels, sc.tiktok, sc.facebook_reels];
    const allHide = modes.every((m) => m === "hide");
    const anyBudget = modes.some((m) => m === "budget");
    const anyHide = modes.some((m) => m === "hide");
    const usedSec = su.youtube_shorts + su.instagram_reels + su.tiktok + su.facebook_reels;
    const totalBudgetSec = (sc.dailyBudgetMin + su.bonusMin) * 60;
    const leftSec = Math.max(0, totalBudgetSec - usedSec);

    if (allHide) {
      shortsUsageBadge.textContent = "Hide Active • " + su.blockedToday + " blocked";
      shortsUsageBadge.className = "shorts-badge";
    } else if (anyBudget) {
      shortsUsageBadge.textContent = formatMMSS(usedSec) + " used • " + formatMMSS(leftSec) + " left";
      if (totalBudgetSec > 0 && usedSec / totalBudgetSec >= 0.8) {
        shortsUsageBadge.className = "shorts-badge warn";
      } else {
        shortsUsageBadge.className = "shorts-badge";
      }
    } else if (anyHide) {
      shortsUsageBadge.textContent = "Hide Active • " + su.blockedToday + " blocked";
      shortsUsageBadge.className = "shorts-badge";
    } else {
      shortsUsageBadge.textContent = "Regulator Off";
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
      updateText.textContent = "Update ready";
      updateBtn.textContent = "↻ Apply v" + pendingVer + " Update";
      updatePill.hidden = false;
      return;
    }
    if (desktopExtVer && isNewerVersion(desktopExtVer, currentVer)) {
      updateText.textContent = "Desktop synced v" + desktopExtVer;
      updateBtn.textContent = "↻ Reload Extension for v" + desktopExtVer;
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
    return "🔒 Locked by Desktop Strict Cooldown until " + formatHHMM(untilEpoch);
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
    if (!blk) return "Block: Open / Free time";
    if (typeof blk === "string") return "Now: " + blk;
    const title = String(blk.title || blk.name || "Active block");
    if (blk.ends_in_min !== undefined) {
      return "Now: " + title + " (" + Math.max(0, Number(blk.ends_in_min)) + "m left)";
    }
    if (blk.remaining_min !== undefined) {
      return "Now: " + title + " (" + Math.max(0, Number(blk.remaining_min)) + "m left)";
    }
    if (blk.remaining_sec !== undefined) {
      return "Now: " + title + " (" + formatShortDuration(blk.remaining_sec) + " left)";
    }
    return "Now: " + title;
  }

  function describeNextPrayer(ds) {
    if (!ds) return "";
    const np = ds.next_prayer;
    if (!np) return "";
    if (typeof np === "string") return "Next Prayer: " + np;
    const name = String(np.name || "Prayer");
    const tStr = np.time ? " (" + np.time + ")" : "";
    if (np.in_min !== undefined) {
      return "Next: " + name + " in " + Math.max(0, Number(np.in_min)) + "m" + tStr;
    }
    if (np.eta_sec !== undefined) {
      return "Next: " + name + " in " + formatShortDuration(np.eta_sec) + tStr;
    }
    if (np.eta_min !== undefined) {
      return "Next: " + name + " in " + Math.max(0, Number(np.eta_min)) + "m" + tStr;
    }
    if (np.eta_str) {
      return "Next: " + name + " in " + np.eta_str + tStr;
    }
    return "Next: " + name + tStr;
  }

  function renderDesktopSync() {
    const connected = Boolean(state.bridgeConnected && state.desktopConnected && state.desktopStatus);
    if (connected) {
      bridgeBadge.textContent = "🟢 Connected";
      bridgeBadge.className = "sync-badge sync-connected";
      syncLive.hidden = false;
      syncBlock.textContent = describeCurrentBlock(state.desktopStatus);
      const pTxt = describeNextPrayer(state.desktopStatus);
      syncPrayer.textContent = pTxt;
      syncPrayer.hidden = !pTxt;

      const fl = state.desktopStatus.focus_lock;
      if (fl && fl.active) {
        syncFocus.hidden = false;
        syncFocus.textContent = "🎯 Focus Lock active • " + formatShortDuration(fl.remaining_sec);
      } else {
        syncFocus.hidden = true;
      }
      disconnectBtn.hidden = false;
    } else {
      bridgeBadge.textContent = "⚪ Standalone";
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
    const active = isActiveNow();
    const lock = getStrictLock();
    const localUrges = Math.max(0, Number(state.urgesOvercome || 0));
    const desktopUrges = Number(
      state.desktopStatus && state.desktopStatus.guard && state.desktopStatus.guard.urges_defeated
        ? state.desktopStatus.guard.urges_defeated
        : 0
    );
    const displayUrges = Math.max(localUrges, desktopUrges);

    urgesBadge.textContent = "🛡️ Urges: " + displayUrges;
    modeSelect.value = state.mode;
    levelsSelect.value = String(state.calmLevels);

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
      statusLabel.textContent = "🛡️ Protection Active";
      statusSub.textContent =
        state.mode === "hide_post"
          ? "Sensitive posts are completely hidden"
          : "Sensitive media replaced with shield badge";
      toggleBtn.className = "btn btn-warn";
      toggleBtn.textContent = lock.locked ? "🔒 Pause Locked (Cooldown)" : "Pause / Disable Guard";
      toggleBtn.disabled = lock.locked;
    } else {
      statusCard.className = "card status-paused";
      statusLabel.textContent =
        state.pausedUntil > Date.now()
          ? "⏳ Paused until " + formatTime(state.pausedUntil)
          : "⏳ Guard Paused";
      statusSub.textContent = "Tap below to resume protection immediately";
      toggleBtn.className = "btn btn-resume";
      toggleBtn.textContent = "🛡️ Resume Protection Now";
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
      state = {
        enabled: items.enabled !== undefined ? Boolean(items.enabled) : true,
        mode: items.mode === "replace_badge" ? "replace_badge" : "hide_post",
        calmLevels: Math.max(3, Math.min(7, Number(items.calmLevels || 5))),
        urgesOvercome: Math.max(0, Number(items.urgesOvercome || 0)),
        pausedUntil: Number(items.pausedUntil || 0),
        bridgeConnected: Boolean(items.bridgeConnected),
        bridgeToken: String(items.bridgeToken || ""),
        bridgePort: Number(items.bridgePort || 48731) || 48731,
        desktopStatus: items.desktopStatus || null,
        desktopConnected: Boolean(items.desktopConnected),
        pendingUpdateVersion: String(items.pendingUpdateVersion || "").trim(),
        shortsConfig: normalizeShortsConfig(items.shortsConfig),
        shortsUsage: normalizeShortsUsage(items.shortsUsage),
      };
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
    showBridgeMsg("Verifying desktop bridge...", false);
    connectBtn.disabled = true;
    const controller = new AbortController();
    const timeoutId = setTimeout(() => controller.abort(), 3500);
    fetch("http://127.0.0.1:" + port + "/api/v1/status", {
      method: "GET",
      headers: { "X-Bridge-Token": token },
      signal: controller.signal,
    })
      .then((res) => {
        if (res.status === 401) throw new Error("Invalid token (401)");
        if (res.status === 403) throw new Error("Blocked by CORS/Host (403)");
        if (!res.ok) throw new Error("Desktop bridge returned HTTP " + res.status);
        return res.json();
      })
      .then((data) => {
        state.bridgeConnected = true;
        state.bridgeToken = token;
        state.bridgePort = port;
        state.desktopStatus = data;
        state.desktopConnected = true;
        pairDetails.open = false;
        showBridgeMsg("Connected to Desktop App.", false);
        render();

        chrome.storage.local.set(
          {
            bridgeConnected: true,
            bridgeToken: token,
            bridgePort: port,
            desktopStatus: data,
            desktopConnected: true,
          },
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
        const isHttpMsg =
          rawMsg.indexOf("Invalid token (401)") !== -1 ||
          rawMsg.indexOf("Blocked by CORS/Host (403)") !== -1 ||
          rawMsg.indexOf("Desktop bridge returned HTTP ") !== -1;
        const msg = isHttpMsg
          ? rawMsg
          : "Cannot reach 127.0.0.1:" + port + " — is Miqat running?";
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
      showBridgeMsg("Enter the pairing token from Content Guard tab.", true);
      return;
    }
    if (!Number.isInteger(port) || port < 1024 || port > 65535) {
      showBridgeMsg("Port must be between 1024 and 65535.", true);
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
          showBridgeMsg("Browser permission denied", true);
          return;
        }
        verifyAndSaveBridge(token, port);
      };

      try {
        // Call synchronously inside click handler before any await/storage lookup to preserve user gesture.
        const maybePromise = chrome.permissions.request(reqPayload, (granted) => {
          if (chrome.runtime && chrome.runtime.lastError) {
            finishPermission(false, chrome.runtime.lastError.message || "Browser permission denied");
            return;
          }
          finishPermission(Boolean(granted));
        });
        if (maybePromise && typeof maybePromise.then === "function") {
          maybePromise
            .then((granted) => finishPermission(Boolean(granted)))
            .catch(() => finishPermission(false, "Browser permission denied"));
        }
      } catch (_err) {
        finishPermission(false, "Browser permission denied");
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
        showBridgeMsg("Disconnected — running in Standalone mode.", false);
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
        showNotice("Switched to Hide Entire Post.");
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
        showNotice("Calm Gate set to " + nextLevels + " levels.");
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
          showNotice("Short-form daily budget set to " + nextBudget + " min.");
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
          showNotice((SHORTS_PLATFORM_LABELS[platformKey] || platformKey) + " set to " + nextMode + ".");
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
        showNotice("Protection resumed.");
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
  <title>Miqat Calm Gate — Take a Moment</title>
  <link rel="stylesheet" href="calm_gate.css">
</head>
<body>
  <main class="shell">
    <header class="topbar">
      <div class="title">Miqat Calm Gate — Cool-Down</div>
      <button id="muteBtn" class="mute-btn" type="button">Sound On</button>
    </header>

    <div id="strictBanner" class="strict-banner" hidden></div>

    <section id="stageIntro" class="card stage">
      <div class="intro-icon">🌿</div>
      <h1>Pause before changing protection</h1>
      <p id="introDesc" class="muted">
        Take two slow breaths and complete a gentle color-and-sound echo before deciding.
      </p>
      <button id="beginBtn" class="btn btn-primary" type="button">Begin Cool-Down</button>
    </section>

    <section id="stageBreath" class="card stage" hidden>
      <div id="breathHint" class="stage-sub">Follow the glowing circle gently</div>
      <div class="breath-wrap">
        <div id="breathOrb" class="breath-orb">
          <div class="breath-copy">
            <div id="breathPhase" class="breath-phase">Inhale</div>
            <div id="breathMeta" class="breath-meta">4s • Breath 1 of 2</div>
          </div>
        </div>
      </div>
      <div id="pausedBanner1" class="paused-note" hidden>Paused while this tab is hidden — return here to continue.</div>
    </section>

    <section id="stageEcho" class="card stage" hidden>
      <div id="levelTitle" class="level-title">Level 1 of 5</div>
      <div id="levelDots" class="level-dots"></div>
      <div id="echoStatus" class="stage-sub">Watch and listen carefully...</div>
      <div class="pad-row pad-row-top">
        <button class="pad" data-pad="0" type="button">Ocean Teal</button>
        <button class="pad" data-pad="1" type="button">Sage Green</button>
        <button class="pad" data-pad="2" type="button">Twilight Indigo</button>
      </div>
      <div class="pad-row pad-row-bot">
        <button class="pad" data-pad="3" type="button">Warm Amber</button>
        <button class="pad" data-pad="4" type="button">Dusty Plum</button>
      </div>
      <div id="pausedBanner2" class="paused-note" hidden>Paused while this tab is hidden.</div>
    </section>

    <section id="stageDone" class="card stage" hidden>
      <div class="intro-icon">🌿</div>
      <h1>Your mind is clear. You're back in control.</h1>
      <p class="muted">
        You paused, breathed, and stayed intentional. What do you want to do next?
      </p>
      <button id="keepBtn" class="btn btn-keep" type="button">🛡️ Keep Guard On — I'm Good</button>
      <div class="secondary-actions">
        <button id="unlockPauseBtn" class="btn btn-muted" type="button" disabled>Pause Guard for 15 min (5s)</button>
        <button id="applyChangeBtn" class="btn btn-muted" type="button" disabled hidden>Apply Requested Change (5s)</button>
      </div>
    </section>

    <footer class="foot">
      <button id="cancelLink" class="link-btn" type="button">Close tab &amp; keep guard active</button>
    </footer>
  </main>
  <script src="calm_gate.js"></script>
</body>
</html>
"""


def build_x_guard_calm_gate_css() -> str:
    """Return low-stimulation calming stylesheet for the full-tab Calm Gate."""
    return """* {
  box-sizing: border-box;
  margin: 0;
  padding: 0;
}

body {
  min-height: 100vh;
  background: radial-gradient(circle at top, #093624 0%, #111622 65%);
  color: #F8FAFC;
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
  color: #E6C252;
}

.mute-btn {
  background: #212A3C;
  border: 1px solid rgba(255, 255, 255, 0.10);
  color: #F8FAFC;
  border-radius: 8px;
  padding: 5px 12px;
  font-size: 12px;
  font-weight: 600;
  cursor: pointer;
}

.mute-btn:hover {
  background: #2A364C;
}

.strict-banner {
  background: rgba(245, 158, 11, 0.12);
  border: 1px solid #F59E0B;
  color: #FCD34D;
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
  background: #1A2130;
  border: 1px solid rgba(255, 255, 255, 0.08);
  border-radius: 14px;
  padding: 28px 24px;
  box-shadow: 0 18px 40px rgba(0, 0, 0, 0.38);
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
  color: #d8f3f0;
}

.muted {
  color: #94a3b8;
  font-size: 14px;
  max-width: 440px;
  line-height: 1.5;
}

.stage-sub {
  color: #cbd5e1;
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
  background: radial-gradient(circle, #2a7b88 0%, #1f5670 62%, #283661 100%);
  box-shadow: 0 0 42px rgba(56, 178, 172, 0.38), 0 0 85px rgba(59, 76, 139, 0.25);
  border: 1.5px solid rgba(110, 210, 205, 0.55);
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
  color: #e6f7f6;
}

.breath-meta {
  font-size: 13px;
  color: #b8d7e0;
  margin-top: 4px;
}

.level-title {
  font-size: 16px;
  font-weight: 700;
  color: #9bd3ce;
}

.level-dots {
  font-size: 18px;
  letter-spacing: 8px;
  color: #52b788;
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
  background: #332109;
  border: 1px solid #f59e0b;
  color: #fde68a;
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
  background: #124E35;
  color: #F8FAFC;
  border: 1px solid #00E599;
}

.btn-primary:hover {
  background: #166343;
}

.btn-keep {
  width: 100%;
  background: #124E35;
  color: #00E599;
  border: 1.5px solid #00E599;
  font-size: 15.5px;
  padding: 14px 20px;
}

.btn-keep:hover {
  background: #166343;
}

.secondary-actions {
  display: flex;
  gap: 10px;
  flex-wrap: wrap;
  justify-content: center;
}

.btn-muted {
  background: #161d29;
  border: 1px solid #2b384e;
  color: #94a3b8;
  font-size: 12.5px;
  font-weight: 600;
  padding: 8px 14px;
}

.btn-muted:hover:enabled {
  background: #243044;
  color: #e2e8f0;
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
  color: #64748b;
  font-size: 12px;
  cursor: pointer;
}

.link-btn:hover {
  color: #cbd5e1;
}
"""


def build_x_guard_calm_gate_js() -> str:
    """Return Web Audio API Calm Gate controller (pauses on tab blur, MV3 CSP-safe)."""
    return """// Generated by Miqat Guard (Miqat Layer 3)
(function () {
  "use strict";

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

  function todayKey() {
    const d = new Date();
    const y = d.getFullYear();
    const m = String(d.getMonth() + 1).padStart(2, "0");
    const day = String(d.getDate()).padStart(2, "0");
    return y + "-" + m + "-" + day;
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
    if (ACTION === "mode") return "Apply Shield Badge Mode";
    if (ACTION === "levels") return "Set Calm Gate to " + VALUE + " Levels";
    if (ACTION === "shorts_mode") {
      const pName = SHORTS_PLATFORM_LABELS[PLATFORM] || PLATFORM || "Platform";
      const mName = SHORTS_MODE_LABELS[VALUE] || VALUE || "Budget";
      return "Set " + pName + " to " + mName;
    }
    if (ACTION === "shorts_budget") {
      return "Set Daily Budget to " + VALUE + " min";
    }
    if (ACTION === "shorts_extend") {
      return "Add +" + MINUTES + " min Extension";
    }
    return "Apply Requested Change";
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
      label = "Inhale";
      left = Math.max(1, Math.ceil(INHALE_SEC - inCycle));
    } else if (inCycle < INHALE_SEC + HOLD_SEC) {
      scale = 0.97;
      label = "Hold";
      left = Math.max(1, Math.ceil(INHALE_SEC + HOLD_SEC - inCycle));
    } else {
      const ex = inCycle - (INHALE_SEC + HOLD_SEC);
      const p = ex / EXHALE_SEC;
      scale = 0.97 - 0.52 * (0.5 * (1 - Math.cos(Math.PI * p)));
      label = "Exhale";
      left = Math.max(1, Math.ceil(EXHALE_SEC - ex));
    }

    breathOrb.style.transform = "scale(" + scale.toFixed(3) + ")";
    breathPhase.textContent = label;
    breathMeta.textContent = left + "s • Breath " + (cycleIdx + 1) + " of " + TOTAL_CYCLES;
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
    levelTitle.textContent = "Level " + currentLevel + " of " + totalLevels;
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
    beginPlayback("Watch and listen carefully...");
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
      echoStatus.textContent = "Your turn — repeat all " + sequence.length + " tones slowly.";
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
        echoStatus.textContent = "Take a breath — let's try this level again";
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
      const msg = lock.locked
        ? "🔒 Locked by Desktop Strict Cooldown until " + formatHHMM(lock.untilEpoch)
        : "🔒 Short-form extensions are disabled during active Focus or Pre-Prayer curfew.";
      if (strictBanner) {
        strictBanner.textContent = msg;
        strictBanner.hidden = false;
      }
      if (currentStage === "done") {
        const lockLabel = lock.locked ? "🔒 Locked (Strict Cooldown)" : "🔒 Locked (Curfew Active)";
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
        ? "🔒 Locked (Curfew Active)"
        : "🔒 Locked (Strict Cooldown)";
      unlockPauseBtn.textContent = lockLabel;
      if (!applyChangeBtn.hidden) {
        applyChangeBtn.textContent = lockLabel;
      }
      return;
    }

    if (ACTION === "preview") {
      unlockPauseBtn.hidden = false;
      unlockPauseBtn.textContent = "Close Preview (" + checkpointLeft + "s)";
      applyChangeBtn.hidden = true;
    } else if (isShortsAction()) {
      unlockPauseBtn.hidden = true;
      applyChangeBtn.hidden = false;
      applyChangeBtn.textContent = getApplyActionLabel() + " (" + checkpointLeft + "s)";
    } else if (isChangeAction()) {
      unlockPauseBtn.hidden = false;
      unlockPauseBtn.textContent = "Pause Guard for 15 min (" + checkpointLeft + "s)";
      applyChangeBtn.hidden = false;
      applyChangeBtn.textContent = getApplyActionLabel() + " (" + checkpointLeft + "s)";
    } else {
      unlockPauseBtn.hidden = false;
      unlockPauseBtn.textContent = "Pause Guard for 15 min (" + checkpointLeft + "s)";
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
          ACTION === "preview" ? "Close Preview" : "Pause Guard for 15 min";
        applyChangeBtn.textContent = getApplyActionLabel();
      } else if (ACTION === "preview") {
        unlockPauseBtn.textContent = "Close Preview (" + checkpointLeft + "s)";
      } else {
        unlockPauseBtn.textContent = "Pause Guard for 15 min (" + checkpointLeft + "s)";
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
      const today = todayKey();
      chrome.storage.local.get(["shortsUsage"], (items) => {
        const raw = items.shortsUsage && typeof items.shortsUsage === "object" ? items.shortsUsage : {};
        const cur = raw.date === today
          ? Object.assign({}, DEFAULT_SHORTS_USAGE, raw, { date: today })
          : Object.assign({}, DEFAULT_SHORTS_USAGE, { date: today });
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
    muteBtn.textContent = muted ? "Muted" : "Sound On";
  });

  beginBtn.addEventListener("click", () => {
    ensureAudio();
    startBreathStage();
  });

  document.addEventListener("visibilitychange", updatePauseBanners);

  // Describe requested action and read configured Calm Gate levels & desktop sync state
  if (ACTION === "mode") {
    introDesc.textContent = "Before switching to Shield Badge mode, take two calm breaths and complete the color-and-sound echo.";
  } else if (ACTION === "levels") {
    introDesc.textContent = "Before lowering Calm Gate levels, take two calm breaths and complete the current echo.";
  } else if (ACTION === "shorts_mode") {
    const pName = SHORTS_PLATFORM_LABELS[PLATFORM] || PLATFORM || "Short-form video";
    const mName = SHORTS_MODE_LABELS[VALUE] || VALUE || "Budget";
    introDesc.textContent = "Before switching " + pName + " to " + mName + " mode, take two calm breaths and complete the echo.";
  } else if (ACTION === "shorts_budget") {
    introDesc.textContent = "Before raising your daily short-form budget to " + VALUE + " min, take two calm breaths and complete the echo.";
  } else if (ACTION === "shorts_extend") {
    introDesc.textContent = "Before adding a +" + MINUTES + " min short-form extension today, take two calm breaths and complete the echo.";
  } else if (ACTION === "preview") {
    introDesc.textContent = "Preview mode: experience the breathing anchor and color-and-sound echo without changing protection.";
  }

  chrome.storage.onChanged.addListener((changes, areaName) => {
    if (areaName !== "local") return;
    if (changes.desktopStatus) desktopStatus = changes.desktopStatus.newValue || null;
    if (changes.bridgeConnected) bridgeConnected = Boolean(changes.bridgeConnected.newValue);
    if (changes.bridgeToken) bridgeToken = String(changes.bridgeToken.newValue || "").trim();
    if (changes.bridgePort) bridgePort = Number(changes.bridgePort.newValue || 48731) || 48731;
    updateStrictBannerAndButtons();
  });

  chrome.storage.local.get(
    ["calmLevels", "desktopStatus", "bridgeConnected", "bridgeToken", "bridgePort"],
    (items) => {
      totalLevels = Math.max(3, Math.min(7, Number(items.calmLevels || 5)));
      desktopStatus = items.desktopStatus || null;
      bridgeConnected = Boolean(items.bridgeConnected);
      bridgeToken = String(items.bridgeToken || "").trim();
      bridgePort = Number(items.bridgePort || 48731) || 48731;
      levelTitle.textContent = "Level 1 of " + totalLevels;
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
  <title>Return to Focus — Miqat Guard</title>
  <link rel="stylesheet" href="focus_blocked.css">
</head>
<body>
  <main class="shell">
    <section class="card">
      <div class="badge">🎯 Miqat Focus Lock Active</div>
      <h1>Return to Focus</h1>
      <p class="subtitle">
        This tab is paused while your scheduled focus session is running.
        When the session ends, you will return automatically.
      </p>

      <div class="countdown-box">
        <div class="countdown-label">Time Remaining</div>
        <div id="countdownVal" class="countdown-val">--:--</div>
      </div>

      <div class="allowed-box">
        <div class="allowed-label">Allowed Working Places</div>
        <div id="allowedVal" class="allowed-val">Your assigned focus window</div>
      </div>

      <div id="targetRow" class="target-row" hidden>
        <span class="target-label">Paused page:</span>
        <span id="targetVal" class="target-val"></span>
      </div>

      <div id="statusMsg" class="status-msg"></div>

      <div class="actions">
        <button id="backBtn" class="btn btn-secondary" type="button">Go Back</button>
        <a id="returnLink" class="btn btn-primary" href="#" hidden>Return to Page</a>
      </div>
    </section>
  </main>
  <script src="focus_blocked.js"></script>
</body>
</html>
"""


def build_x_guard_focus_blocked_css() -> str:
    """Return dark-slate calming stylesheet for the Focus Lock interstitial."""
    return """* {
  box-sizing: border-box;
  margin: 0;
  padding: 0;
}

body {
  min-height: 100vh;
  background: radial-gradient(circle at top, #093624 0%, #111622 65%);
  color: #F8FAFC;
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
  background: #1A2130;
  border: 1px solid rgba(255, 255, 255, 0.08);
  border-radius: 14px;
  padding: 32px 26px;
  box-shadow: 0 18px 42px rgba(0, 0, 0, 0.38);
  text-align: center;
  display: flex;
  flex-direction: column;
  gap: 16px;
}

.badge {
  align-self: center;
  background: rgba(230, 194, 82, 0.16);
  color: #E6C252;
  border: 1px solid rgba(230, 194, 82, 0.45);
  border-radius: 999px;
  padding: 4px 12px;
  font-size: 12px;
  font-weight: 800;
}

h1 {
  font-size: 26px;
  font-weight: 800;
  color: #F8FAFC;
}

.subtitle {
  color: #94A3B8;
  font-size: 14px;
  line-height: 1.55;
}

.countdown-box {
  background: #212A3C;
  border: 1px solid rgba(255, 255, 255, 0.08);
  border-radius: 12px;
  padding: 16px;
}

.countdown-label {
  font-size: 11px;
  font-weight: 700;
  letter-spacing: 0.08em;
  text-transform: uppercase;
  color: #64748B;
}

.countdown-val {
  font-size: 40px;
  font-weight: 800;
  color: #E6C252;
  margin-top: 4px;
  font-variant-numeric: tabular-nums;
}

.allowed-box {
  background: #101926;
  border: 1px solid #243247;
  border-radius: 10px;
  padding: 12px 14px;
}

.allowed-label {
  font-size: 11px;
  font-weight: 700;
  letter-spacing: 0.06em;
  text-transform: uppercase;
  color: #94a3b8;
  margin-bottom: 4px;
}

.allowed-val {
  font-size: 14px;
  font-weight: 700;
  color: #e2e8f0;
  line-height: 1.4;
}

.target-row {
  font-size: 12px;
  color: #64748b;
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
  color: #00E599;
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
  border: 1px solid rgba(255, 255, 255, 0.12);
}

.btn-secondary {
  background: #212A3C;
  color: #F8FAFC;
}

.btn-secondary:hover {
  background: #2B364D;
}

.btn-primary {
  background: #124E35;
  border-color: #00E599;
  color: #F8FAFC;
}

.btn-primary:hover {
  filter: brightness(1.1);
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

  const params = new URLSearchParams(window.location.search);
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
    statusMsg.textContent = "Focus Lock ended — returning you to your page...";
    if (safeTarget) {
      returnLink.hidden = false;
      setTimeout(() => {
        window.location.replace(safeTarget);
      }, 300);
    } else {
      statusMsg.textContent = "Focus Lock ended. You may safely close this tab.";
    }
  }

  function applyDesktopStatus(ds) {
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
      ["desktopStatus", "desktopConnected", "bridgeConnected", "bridgeToken", "bridgePort"],
      (items) => {
        applyDesktopStatus(items.desktopStatus || null);
      }
    );
  }

  if (typeof chrome !== "undefined" && chrome.storage && chrome.storage.onChanged) {
    chrome.storage.onChanged.addListener((changes, areaName) => {
      if (areaName !== "local") return;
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

  function todayKey() {
    const d = new Date();
    const y = d.getFullYear();
    const m = String(d.getMonth() + 1).padStart(2, "0");
    const day = String(d.getDate()).padStart(2, "0");
    return y + "-" + m + "-" + day;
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

  function normalizeUsage(raw) {
    const today = todayKey();
    const src = raw && typeof raw === "object" ? raw : {};
    if (src.date !== today) {
      return Object.assign({}, DEFAULT_SHORTS_USAGE, { date: today });
    }
    return {
      date: today,
      youtube_shorts: Math.max(0, Math.floor(Number(src.youtube_shorts || 0) || 0)),
      instagram_reels: Math.max(0, Math.floor(Number(src.instagram_reels || 0) || 0)),
      tiktok: Math.max(0, Math.floor(Number(src.tiktok || 0) || 0)),
      facebook_reels: Math.max(0, Math.floor(Number(src.facebook_reels || 0) || 0)),
      bonusMin: Math.max(0, Math.floor(Number(src.bonusMin || 0) || 0)),
      blockedToday: Math.max(0, Math.floor(Number(src.blockedToday || 0) || 0)),
    };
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
    if (usedRatio >= 0.8) {
      pill.style.background = "rgba(51, 33, 9, 0.94)";
      pill.style.border = "1px solid #f59e0b";
      pill.style.color = "#fde68a";
    } else {
      pill.style.background = "rgba(14, 19, 27, 0.92)";
      pill.style.border = "1px solid #14b8a6";
      pill.style.color = "#99f6e4";
    }
    pill.textContent = "⏱ " + formatMMSS(leftSec) + " left";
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

    const today = todayKey();
    if (shortsUsage.date !== today) {
      shortsUsage = normalizeUsage({ date: today });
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

    const today = todayKey();
    if (shortsUsage.date !== today) {
      shortsUsage = normalizeUsage({ date: today });
      unsavedTicks = 0;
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
      chrome.storage.local.get(["shortsConfig", "shortsUsage", "desktopStatus"], (items) => {
        shortsConfig = normalizeConfig(items && items.shortsConfig);
        shortsUsage = normalizeUsage(items && items.shortsUsage);
        desktopStatus = (items && items.desktopStatus) || null;
        storageReady = true;
        enforceState();
      });

      chrome.storage.onChanged.addListener((changes, areaName) => {
        if (areaName !== "local") return;
        if (changes.shortsConfig) {
          shortsConfig = normalizeConfig(changes.shortsConfig.newValue);
        }
        if (changes.shortsUsage) {
          const incoming = normalizeUsage(changes.shortsUsage.newValue);
          if (incoming.date === shortsUsage.date) {
            shortsUsage = {
              date: incoming.date,
              youtube_shorts: Math.max(shortsUsage.youtube_shorts, incoming.youtube_shorts),
              instagram_reels: Math.max(shortsUsage.instagram_reels, incoming.instagram_reels),
              tiktok: Math.max(shortsUsage.tiktok, incoming.tiktok),
              facebook_reels: Math.max(shortsUsage.facebook_reels, incoming.facebook_reels),
              bonusMin: incoming.bonusMin,
              blockedToday: Math.max(shortsUsage.blockedToday, incoming.blockedToday),
            };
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
  <title>Short-Form Video Paused — Miqat Guard</title>
  <link rel="stylesheet" href="shorts_blocked.css">
</head>
<body>
  <main class="shell">
    <section class="card">
      <div id="reasonBadge" class="badge">Short-Form Guard</div>
      <h1 id="platformHeading">Short-Form Video Paused</h1>
      <p id="reasonDesc" class="subtitle">
        This short-form video feed is currently paused to protect your attention.
      </p>

      <div class="usage-grid">
        <div class="stat-box">
          <div class="stat-label">Used Today</div>
          <div id="usedVal" class="stat-val">00:00</div>
        </div>
        <div class="stat-box">
          <div class="stat-label">Remaining</div>
          <div id="remainingVal" class="stat-val">00:00</div>
        </div>
      </div>

      <div id="statusMsg" class="status-msg"></div>

      <div class="actions">
        <button id="backBtn" class="btn btn-secondary" type="button">Go Back</button>
        <button id="extendBtn" class="btn btn-primary" type="button">+10 min Extension</button>
      </div>
    </section>
  </main>
  <script src="shorts_blocked.js"></script>
</body>
</html>
"""


def build_x_guard_shorts_blocked_css() -> str:
    """Return calm dark-slate stylesheet for the Short-Form Regulator interstitial."""
    return """* {
  box-sizing: border-box;
  margin: 0;
  padding: 0;
}

body {
  min-height: 100vh;
  background: radial-gradient(circle at top, #093624 0%, #111622 65%);
  color: #F8FAFC;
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
  background: #1A2130;
  border: 1px solid rgba(255, 255, 255, 0.08);
  border-radius: 14px;
  padding: 32px 26px;
  box-shadow: 0 18px 42px rgba(0, 0, 0, 0.38);
  text-align: center;
  display: flex;
  flex-direction: column;
  gap: 16px;
}

.badge {
  align-self: center;
  background: rgba(0, 229, 153, 0.14);
  color: #00E599;
  border: 1px solid rgba(0, 229, 153, 0.45);
  border-radius: 999px;
  padding: 4px 12px;
  font-size: 12px;
  font-weight: 800;
}

.badge.warn {
  background: rgba(245, 158, 11, 0.12);
  color: #FCD34D;
  border-color: #F59E0B;
}

h1 {
  font-size: 24px;
  font-weight: 800;
  color: #F8FAFC;
}

.subtitle {
  color: #94A3B8;
  font-size: 14px;
  line-height: 1.55;
}

.usage-grid {
  display: flex;
  gap: 12px;
}

.stat-box {
  flex: 1;
  background: #212A3C;
  border: 1px solid rgba(255, 255, 255, 0.08);
  border-radius: 12px;
  padding: 14px 12px;
}

.stat-label {
  font-size: 11px;
  font-weight: 700;
  letter-spacing: 0.08em;
  text-transform: uppercase;
  color: #64748B;
}

.stat-val {
  font-size: 28px;
  font-weight: 800;
  color: #E6C252;
  margin-top: 4px;
  font-variant-numeric: tabular-nums;
}

.status-msg {
  font-size: 12.5px;
  color: #fbbf24;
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
  border: 1px solid #334155;
}

.btn-secondary {
  background: #1b2434;
  color: #cbd5e1;
}

.btn-secondary:hover {
  background: #243146;
}

.btn-primary {
  background: #132c3d;
  border-color: #38bdf8;
  color: #bae6fd;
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

  function todayKey() {
    const d = new Date();
    const y = d.getFullYear();
    const m = String(d.getMonth() + 1).padStart(2, "0");
    const day = String(d.getDate()).padStart(2, "0");
    return y + "-" + m + "-" + day;
  }

  function normalizeUsage(raw) {
    const today = todayKey();
    const src = raw && typeof raw === "object" ? raw : {};
    if (src.date !== today) {
      return Object.assign({}, DEFAULT_SHORTS_USAGE, { date: today });
    }
    return {
      date: today,
      youtube_shorts: Math.max(0, Math.floor(Number(src.youtube_shorts || 0) || 0)),
      instagram_reels: Math.max(0, Math.floor(Number(src.instagram_reels || 0) || 0)),
      tiktok: Math.max(0, Math.floor(Number(src.tiktok || 0) || 0)),
      facebook_reels: Math.max(0, Math.floor(Number(src.facebook_reels || 0) || 0)),
      bonusMin: Math.max(0, Math.floor(Number(src.bonusMin || 0) || 0)),
    };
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
    const pName = PLATFORM_NAMES[PLATFORM] || "Short-Form Video";
    const meta = REASON_META[REASON] || REASON_META.hard_block;

    platformHeading.textContent = pName + " Paused";
    reasonBadge.textContent = meta.badge;
    reasonBadge.className = meta.warn ? "badge warn" : "badge";
    reasonDesc.textContent = meta.desc;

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
      statusMsg.textContent = "Extensions are disabled during an active Focus or Pre-Prayer curfew.";
    } else if (strict) {
      extendBtn.disabled = true;
      statusMsg.textContent = "Extensions are locked by Desktop Strict Cooldown.";
    } else if (REASON === "hard_block") {
      extendBtn.disabled = false;
      statusMsg.textContent = "Tip: switch this platform to Budget mode in the popup to use extensions.";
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
    chrome.storage.local.get(["shortsConfig", "shortsUsage", "desktopStatus"], (items) => {
      if (items.shortsConfig && typeof items.shortsConfig === "object") {
        shortsConfig = Object.assign({}, DEFAULT_SHORTS_CONFIG, items.shortsConfig);
      }
      shortsUsage = normalizeUsage(items.shortsUsage);
      desktopStatus = items.desktopStatus || null;
      render();
    });

    chrome.storage.onChanged.addListener((changes, areaName) => {
      if (areaName !== "local") return;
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
    """Monitors browser window captions on KDE Plasma 6 Wayland and closes/minimizes matches."""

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

                if (ACTION === "minimize") {{
                    w.minimized = true;
                }} else if (typeof w.closeWindow === "function") {{
                    w.closeWindow();
                }} else {{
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
            self.lbl_urges_badge.setText(f"🛡️ Urges Overcome: {cfg_count}")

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
        src = usage if isinstance(usage, dict) else {}
        clean: dict = {"date": str(src.get("date", "") or "")[:32]}
        for plat in SHORTS_PLATFORMS:
            raw = src.get(plat, 0)
            if isinstance(raw, bool):
                val = 0
            else:
                try:
                    val = max(0, int(raw))
                except (TypeError, ValueError):
                    val = 0
            clean[plat] = val
        self._cfg["shorts_usage_today"] = clean
        if hasattr(self, "lbl_shorts_usage"):
            yt = clean["youtube_shorts"]
            ig = clean["instagram_reels"]
            tt = clean["tiktok"]
            fb = clean["facebook_reels"]
            total = yt + ig + tt + fb
            self.lbl_shorts_usage.setText(
                f"Today: {self._fmt_short_watch(total)} "
                f"(YT {self._fmt_short_watch(yt)} • IG {self._fmt_short_watch(ig)} • "
                f"TT {self._fmt_short_watch(tt)} • FB {self._fmt_short_watch(fb)})"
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

    def _make_status_card(self, title: str) -> tuple[QFrame, QLabel, QLabel]:
        card = QFrame()
        card.setObjectName("card")
        cl = QVBoxLayout(card)
        cl.setContentsMargins(12, 10, 12, 10)
        cl.setSpacing(4)
        lbl_title = QLabel(title)
        lbl_title.setStyleSheet("color: #94a3b8; font-size: 11px; font-weight: 700;")
        lbl_val = QLabel("Checking...")
        lbl_val.setStyleSheet("color: #f8fafc; font-size: 14px; font-weight: 800;")
        lbl_sub = QLabel("")
        lbl_sub.setStyleSheet("color: #64748b; font-size: 11px;")
        lbl_sub.setWordWrap(True)
        cl.addWidget(lbl_title)
        cl.addWidget(lbl_val)
        cl.addWidget(lbl_sub)
        return card, lbl_val, lbl_sub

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
        hdr = QLabel("Content Guard — 3-Layer System Protection")
        hdr.setStyleSheet("font-size: 16px; font-weight: 800; color: #f8fafc;")
        self.lbl_urges_badge = QLabel("")
        self.lbl_urges_badge.setStyleSheet(
            "background-color: rgba(230, 194, 82, 0.16); color: #E6C252; "
            "border: 1px solid rgba(230, 194, 82, 0.45); "
            "border-radius: 11px; padding: 3px 10px; font-size: 12px; font-weight: 800;"
        )
        self._refresh_urges_badge()
        self.btn_refresh = QPushButton("↻ Refresh")
        self.btn_refresh.clicked.connect(self.refresh_status)
        hdr_row.addWidget(hdr)
        hdr_row.addStretch()
        hdr_row.addWidget(self.lbl_urges_badge)
        hdr_row.addWidget(self.btn_refresh)
        lay.addLayout(hdr_row)

        strip = QHBoxLayout()
        strip.setSpacing(10)
        c1, self.lbl_dns_val, self.lbl_dns_sub = self._make_status_card("LAYER 1 • SYSTEM DNS")
        c2, self.lbl_hosts_val, self.lbl_hosts_sub = self._make_status_card("LAYER 1 • /etc/hosts BLOCKLIST")
        c3, self.lbl_kwin_val, self.lbl_kwin_sub = self._make_status_card("LAYER 2 • KWIN ACTIVE GUARD")
        c4, self.lbl_xguard_val, self.lbl_xguard_sub = self._make_status_card("LAYER 3 • X / TWITTER GUARD")
        strip.addWidget(c1, 1)
        strip.addWidget(c2, 1)
        strip.addWidget(c3, 1)
        strip.addWidget(c4, 1)
        lay.addLayout(strip)

        # 2. DoH Bypass Warning Banner
        self.doh_banner = QFrame()
        self.doh_banner.setStyleSheet(
            "QFrame { background-color: #3a2308; border: 1px solid #f59e0b; border-radius: 10px; }"
        )
        bl = QVBoxLayout(self.doh_banner)
        bl.setContentsMargins(12, 10, 12, 10)
        bl.setSpacing(4)
        self.lbl_doh_title = QLabel("⚠ Browser DNS-over-HTTPS (DoH) Bypass Detected")
        self.lbl_doh_title.setStyleSheet("color: #fbbf24; font-weight: 800; border: none;")
        self.lbl_doh_body = QLabel("")
        self.lbl_doh_body.setWordWrap(True)
        self.lbl_doh_body.setStyleSheet("color: #fde68a; font-size: 12px; border: none;")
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
        l1_title = QLabel("Layer 1 — System DNS & /etc/hosts Blocklist")
        l1_title.setStyleSheet("font-weight: 800; color: #E6C252; font-size: 14px;")
        l1.addWidget(l1_title)

        dns_row = QHBoxLayout()
        dns_row.addWidget(QLabel("DNS Filter Provider:"))
        self.cmb_dns = QComboBox()
        for key, info in DNS_PROVIDERS.items():
            self.cmb_dns.addItem(info["label"], key)
        cur_idx = self.cmb_dns.findData(self._cfg.get("dns_provider", "cloudflare_family"))
        if cur_idx >= 0:
            self.cmb_dns.setCurrentIndex(cur_idx)
        self.cmb_dns.currentIndexChanged.connect(self._on_dns_provider_changed)
        dns_row.addWidget(self.cmb_dns, 1)
        l1.addLayout(dns_row)

        self.chk_hosts = QCheckBox(
            f"Enable /etc/hosts adult domain blocklist ({len(DEFAULT_ADULT_DOMAINS)} default + custom)"
        )
        self.chk_hosts.setChecked(self._cfg.get("hosts_enabled", True))
        self.chk_hosts.toggled.connect(self._on_hosts_toggled)
        l1.addWidget(self.chk_hosts)

        self.lbl_conn_info = QLabel("")
        self.lbl_conn_info.setStyleSheet("color: #94a3b8; font-size: 12px;")
        l1.addWidget(self.lbl_conn_info)

        l1_btns = QHBoxLayout()
        self.btn_apply_sys = QPushButton("🛡 Apply System Protection")
        self.btn_apply_sys.setObjectName("primary")
        self.btn_apply_sys.clicked.connect(self._apply_system_protection)
        self.btn_remove_sys = QPushButton("Remove System Protection")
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
        l2_title = QLabel("Layer 2 — KWin Active Browser Guard (Wayland)")
        l2_title.setStyleSheet("font-weight: 800; color: #E6C252; font-size: 14px;")
        l2.addWidget(l2_title)

        l2_top = QHBoxLayout()
        self.chk_kwin = QCheckBox("Enable KWin Active Guard")
        self.chk_kwin.setChecked(self._cfg.get("kwin_guard_enabled", True))
        self.chk_kwin.toggled.connect(self._on_kwin_toggled)
        l2_top.addWidget(self.chk_kwin)
        l2_top.addStretch()
        l2_top.addWidget(QLabel("Action:"))
        self.cmb_action = QComboBox()
        self.cmb_action.addItem("Close Window", "close")
        self.cmb_action.addItem("Minimize Window", "minimize")
        act_idx = self.cmb_action.findData(self._cfg.get("kwin_action", "close"))
        if act_idx >= 0:
            self.cmb_action.setCurrentIndex(act_idx)
        self.cmb_action.currentIndexChanged.connect(self._on_action_changed)
        l2_top.addWidget(self.cmb_action)
        l2.addLayout(l2_top)

        kw_lbl = QLabel(
            f"Custom NSFW Keywords (comma-separated, added to {len(DEFAULT_NSFW_KEYWORDS)} built-in keywords):"
        )
        kw_lbl.setStyleSheet("color: #94a3b8; font-size: 12px;")
        l2.addWidget(kw_lbl)

        kw_row = QHBoxLayout()
        self.txt_keywords = QLineEdit(", ".join(self._cfg.get("custom_keywords", [])))
        self.txt_keywords.setPlaceholderText("e.g. badsite, nsfw-term")
        self.btn_save_kw = QPushButton("Save Keywords")
        self.btn_save_kw.setObjectName("accent")
        self.btn_save_kw.clicked.connect(self._save_keywords)
        kw_row.addWidget(self.txt_keywords, 1)
        kw_row.addWidget(self.btn_save_kw)
        l2.addLayout(kw_row)

        log_hdr = QHBoxLayout()
        log_lbl = QLabel("Recent Intercept Log:")
        log_lbl.setStyleSheet("color: #94a3b8; font-size: 12px; font-weight: 700;")
        btn_clear_log = QPushButton("Clear Log")
        btn_clear_log.clicked.connect(self._clear_log)
        log_hdr.addWidget(log_lbl)
        log_hdr.addStretch()
        log_hdr.addWidget(btn_clear_log)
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
        l3_title = QLabel("Layer 3 — X (Twitter) & Short-Form Regulator (Browser Extension)")
        l3_title.setStyleSheet("font-weight: 800; color: #E6C252; font-size: 14px;")
        l3.addWidget(l3_title)

        x_mode_row = QHBoxLayout()
        x_mode_row.addWidget(QLabel("Blocking Mode:"))
        self.cmb_x_mode = QComboBox()
        self.cmb_x_mode.addItem("Hide Entire Post", "hide_post")
        self.cmb_x_mode.addItem("Replace Media with Non-Clickable Shield", "replace_badge")
        xm_idx = self.cmb_x_mode.findData(self._cfg.get("x_guard_mode", "hide_post"))
        if xm_idx >= 0:
            self.cmb_x_mode.setCurrentIndex(xm_idx)
        self.cmb_x_mode.currentIndexChanged.connect(self._on_x_mode_changed)
        x_mode_row.addWidget(self.cmb_x_mode, 1)
        l3.addLayout(x_mode_row)

        x_btns = QHBoxLayout()
        self.btn_gen_x_ext = QPushButton("📦 Generate / Update Extension")
        self.btn_gen_x_ext.setObjectName("primary")
        self.btn_gen_x_ext.clicked.connect(self._generate_x_extension)
        self.btn_open_x_ext = QPushButton("📂 Open Extension Folder")
        self.btn_open_x_ext.clicked.connect(self._open_x_extension_folder)
        x_btns.addWidget(self.btn_gen_x_ext)
        x_btns.addWidget(self.btn_open_x_ext)
        x_btns.addStretch()
        l3.addLayout(x_btns)

        self.lbl_x_ext_status = QLabel("")
        self.lbl_x_ext_status.setWordWrap(True)
        self.lbl_x_ext_status.setStyleSheet("color: #cbd5e1; font-size: 12px;")
        l3.addWidget(self.lbl_x_ext_status)

        x_hint = QLabel(
            "Includes toolbar popup + built-in Web Audio Calm Gate cool-down. "
            "Load unpacked: chrome://extensions or edge://extensions (Developer Mode → Load unpacked), "
            "or about:debugging in Firefox."
        )
        x_hint.setWordWrap(True)
        x_hint.setStyleSheet("color: #94a3b8; font-size: 11.5px;")
        l3.addWidget(x_hint)

        x_rem = QLabel(
            "Reminder: keep X's \"Display media that may contain sensitive content\" turned OFF so X flags adult media."
        )
        x_rem.setWordWrap(True)
        x_rem.setStyleSheet("color: #fbbf24; font-size: 11.5px; font-weight: 600;")
        l3.addWidget(x_rem)

        # Compact Desktop Bridge & Store Packaging section
        bridge_sep = QFrame()
        bridge_sep.setFrameShape(QFrame.Shape.HLine)
        bridge_sep.setStyleSheet("color: #253042; background-color: #253042; max-height: 1px;")
        l3.addWidget(bridge_sep)

        bridge_hdr = QLabel("Desktop Bridge & Store Packaging")
        bridge_hdr.setStyleSheet("font-weight: 700; color: #94a3b8; font-size: 12px;")
        l3.addWidget(bridge_hdr)

        bridge_info_row = QHBoxLayout()
        bridge_info_row.setSpacing(10)
        self.lbl_bridge_status = QLabel("Offline")
        self.lbl_bridge_status.setStyleSheet("color: #94a3b8; font-size: 12px; font-weight: 700;")
        self.lbl_bridge_token = QLabel("Token: Not set")
        self.lbl_bridge_token.setStyleSheet("color: #cbd5e1; font-size: 12px; font-family: monospace;")
        bridge_info_row.addWidget(self.lbl_bridge_status)
        bridge_info_row.addWidget(QLabel("•"))
        bridge_info_row.addWidget(self.lbl_bridge_token)
        bridge_info_row.addStretch()
        l3.addLayout(bridge_info_row)

        bridge_btns = QHBoxLayout()
        self.btn_copy_token = QPushButton("Copy Token")
        self.btn_copy_token.clicked.connect(self._copy_bridge_token)
        self.btn_rotate_token = QPushButton("Rotate")
        self.btn_rotate_token.clicked.connect(self._rotate_bridge_token)
        self.btn_package_zips = QPushButton("📦 Package Store Zips")
        self.btn_package_zips.setObjectName("accent")
        self.btn_package_zips.clicked.connect(self._package_store_zips)
        bridge_btns.addWidget(self.btn_copy_token)
        bridge_btns.addWidget(self.btn_rotate_token)
        bridge_btns.addWidget(self.btn_package_zips)
        bridge_btns.addStretch()
        l3.addLayout(bridge_btns)

        shorts_sep = QFrame()
        shorts_sep.setFrameShape(QFrame.Shape.HLine)
        shorts_sep.setStyleSheet("color: #253042; background-color: #253042; max-height: 1px;")
        l3.addWidget(shorts_sep)

        shorts_hdr = QLabel("📱 Short-Form Regulator")
        shorts_hdr.setStyleSheet("font-weight: 700; color: #94a3b8; font-size: 12px;")
        l3.addWidget(shorts_hdr)

        shorts_row = QHBoxLayout()
        shorts_row.setSpacing(10)
        self.lbl_shorts_usage = QLabel("Today: 0s (YT 0s • IG 0s • TT 0s • FB 0s)")
        self.lbl_shorts_usage.setStyleSheet("color: #cbd5e1; font-size: 12px;")
        self.lbl_shorts_usage.setWordWrap(True)
        self.chk_shorts_curfew = QCheckBox("Block Shorts/Reels during Focus & Pre-Prayer")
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
        dom_title = QLabel("Custom Blocked Domains")
        dom_title.setStyleSheet("font-weight: 800; color: #E6C252; font-size: 14px;")
        dl.addWidget(dom_title)

        add_row = QHBoxLayout()
        self.txt_domain = QLineEdit()
        self.txt_domain.setPlaceholderText("e.g. example.com or https://www.example.com/path")
        self.txt_domain.returnPressed.connect(self._add_domain)
        self.btn_add_domain = QPushButton("Validate & Add")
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
        self.btn_rm_domain = QPushButton("Remove Selected")
        self.btn_rm_domain.clicked.connect(self._remove_domain)
        dom_side = QVBoxLayout()
        dom_side.addWidget(self.btn_rm_domain)
        dom_side.addStretch()
        dom_list_row.addLayout(dom_side)
        dl.addLayout(dom_list_row)
        lay.addWidget(dom_card)

        # 6. Anti-Bypass / Strict Mode
        strict_card = QFrame()
        strict_card.setObjectName("card")
        sl = QVBoxLayout(strict_card)
        sl.setContentsMargins(14, 12, 14, 12)
        sl.setSpacing(8)
        strict_title = QLabel("Anti-Bypass & Strict Lock")
        strict_title.setStyleSheet("font-weight: 800; color: #E6C252; font-size: 14px;")
        sl.addWidget(strict_title)

        mode_row = QHBoxLayout()
        mode_row.addWidget(QLabel("Strict Mode:"))
        self.cmb_strict = QComboBox()
        self.cmb_strict.addItem("Off", "none")
        self.cmb_strict.addItem("Phrase + 60s Timer", "phrase_timer")
        self.cmb_strict.addItem("Cooldown Lock", "cooldown")
        sm_idx = self.cmb_strict.findData(self._cfg.get("strict_mode", "none"))
        if sm_idx >= 0:
            self.cmb_strict.setCurrentIndex(sm_idx)
        self.cmb_strict.currentIndexChanged.connect(self._on_strict_mode_changed)
        mode_row.addWidget(self.cmb_strict, 1)

        self.btn_lock_24h = QPushButton("🔒 Lock 24h")
        self.btn_lock_24h.setObjectName("warn")
        self.btn_lock_24h.clicked.connect(lambda: self._activate_cooldown(24))
        self.btn_lock_7d = QPushButton("🔒 Lock 7d")
        self.btn_lock_7d.setObjectName("warn")
        self.btn_lock_7d.clicked.connect(lambda: self._activate_cooldown(24 * 7))
        mode_row.addWidget(self.btn_lock_24h)
        mode_row.addWidget(self.btn_lock_7d)
        sl.addLayout(mode_row)

        self.lbl_lock_status = QLabel("No active cooldown lock.")
        self.lbl_lock_status.setStyleSheet("color: #94a3b8; font-size: 12px; font-weight: 700;")
        sl.addWidget(self.lbl_lock_status)

        self.chk_doh_warn = QCheckBox("Warn when browser DNS-over-HTTPS (DoH) bypass is detected")
        self.chk_doh_warn.setChecked(self._cfg.get("doh_warn_enabled", True))
        self.chk_doh_warn.toggled.connect(self._on_doh_warn_toggled)
        sl.addWidget(self.chk_doh_warn)

        # Calm Gate controls
        calm_row = QHBoxLayout()
        self.chk_calm_gate = QCheckBox("Enable Calm Gate unlock challenge (Breath + Color-Tone Echo)")
        self.chk_calm_gate.setChecked(bool(self._cfg.get("calm_gate_enabled", True)))
        self.chk_calm_gate.toggled.connect(self._on_calm_gate_toggled)
        calm_row.addWidget(self.chk_calm_gate, 1)

        calm_row.addWidget(QLabel("Levels:"))
        self.sp_calm_levels = QSpinBox()
        self.sp_calm_levels.setRange(3, 7)
        self.sp_calm_levels.setValue(int(self._cfg.get("calm_gate_levels", 5)))
        self.sp_calm_levels.valueChanged.connect(self._on_calm_levels_changed)
        calm_row.addWidget(self.sp_calm_levels)

        self.btn_test_calm_gate = QPushButton("🧘 Test Calm Gate")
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

        if dns["active"]:
            prov_label = DNS_PROVIDERS.get(dns["provider"], {}).get("label", dns["provider"])
            self.lbl_dns_val.setText("ACTIVE")
            self.lbl_dns_val.setStyleSheet("color: #10b981; font-size: 14px; font-weight: 800;")
            self.lbl_dns_sub.setText(
                f"{prov_label}\nLive DNS: {', '.join(dns['dns_servers'][:3]) or 'filtered'}"
            )
        elif dns.get("partial"):
            self.lbl_dns_val.setText("PARTIAL / LEAK")
            self.lbl_dns_val.setStyleSheet("color: #ef4444; font-size: 14px; font-weight: 800;")
            self.lbl_dns_sub.setText(
                f"Conn: {dns['connection'] or 'n/a'}\nLive DNS: {', '.join(dns['dns_servers'][:4])}"
            )
        else:
            self.lbl_dns_val.setText("UNFILTERED")
            self.lbl_dns_val.setStyleSheet("color: #f59e0b; font-size: 14px; font-weight: 800;")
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
            self.lbl_hosts_val.setStyleSheet("color: #10b981; font-size: 14px; font-weight: 800;")
            self.lbl_hosts_sub.setText(f"{hosts['count'] * 2} entries active in /etc/hosts")
        else:
            self.lbl_hosts_val.setText("INACTIVE")
            self.lbl_hosts_val.setStyleSheet("color: #f59e0b; font-size: 14px; font-weight: 800;")
            self.lbl_hosts_sub.setText("No marked block in /etc/hosts")

        if kwin_on:
            act = "Close" if self._cfg.get("kwin_action", "close") == "close" else "Minimize"
            self.lbl_kwin_val.setText("ACTIVE")
            self.lbl_kwin_val.setStyleSheet("color: #10b981; font-size: 14px; font-weight: 800;")
            self.lbl_kwin_sub.setText(f"Action: {act} • {len(self._combined_keywords())} keywords")
        elif self._cfg.get("kwin_guard_enabled", True):
            self.lbl_kwin_val.setText("UNAVAILABLE")
            self.lbl_kwin_val.setStyleSheet("color: #f59e0b; font-size: 14px; font-weight: 800;")
            self.lbl_kwin_sub.setText("KWin D-Bus scripting unavailable")
        else:
            self.lbl_kwin_val.setText("PAUSED")
            self.lbl_kwin_val.setStyleSheet("color: #94a3b8; font-size: 14px; font-weight: 800;")
            self.lbl_kwin_sub.setText("Turned off in settings")

        # Layer 3 X/Twitter Guard status card
        x_status = get_x_guard_status()
        if x_status["installed"]:
            m_label = "Hide Post" if x_status["mode"] == "hide_post" else "Shield Badge"
            self.lbl_xguard_val.setText("READY")
            self.lbl_xguard_val.setStyleSheet("color: #10b981; font-size: 14px; font-weight: 800;")
            self.lbl_xguard_sub.setText(f"MV3 ext • {m_label}")
            self.lbl_x_ext_status.setText(f"Extension ready ({m_label}): {x_status['path']}")
            self.lbl_x_ext_status.setStyleSheet("color: #10b981; font-size: 12px;")
        else:
            self.lbl_xguard_val.setText("NOT BUILT")
            self.lbl_xguard_val.setStyleSheet("color: #94a3b8; font-size: 14px; font-weight: 800;")
            self.lbl_xguard_sub.setText("Click Generate below")
            self.lbl_x_ext_status.setText(f"Target folder: {x_status['path']}")
            self.lbl_x_ext_status.setStyleSheet("color: #94a3b8; font-size: 12px;")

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
        self.refresh_urges_badge()
        self._tick_lock_label()

    def _tick_lock_label(self):
        locked, rem = is_strict_locked(self._cfg)
        if locked:
            self.lbl_lock_status.setText(f"🔒 Cooldown lock active: {format_duration(rem)} remaining")
            self.lbl_lock_status.setStyleSheet("color: #f59e0b; font-size: 12px; font-weight: 700;")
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
                self.lbl_lock_status.setText("Phrase + 60s timer active before disabling protection.")
                self.lbl_lock_status.setStyleSheet("color: #38bdf8; font-size: 12px; font-weight: 700;")
            else:
                self.lbl_lock_status.setText("No active cooldown lock.")
                self.lbl_lock_status.setStyleSheet("color: #94a3b8; font-size: 12px; font-weight: 700;")

    def _update_strict_ui(self):
        idx = self.cmb_strict.findData(self._cfg.get("strict_mode", "none"))
        if idx >= 0:
            self.cmb_strict.blockSignals(True)
            self.cmb_strict.setCurrentIndex(idx)
            self.cmb_strict.blockSignals(False)
        self._tick_lock_label()

    # -- Layer 1 Handlers (Async QProcess + visible banner) --

    def _set_sys_banner(self, text: str, level: str = "info") -> None:
        palette = {
            "info": ("#132235", "#2a4a6b", "#bae6fd"),
            "success": ("#0c2a21", "#10b981", "#a7f3d0"),
            "warn": ("#332109", "#f59e0b", "#fde68a"),
            "error": ("#2f1419", "#ef4444", "#fecaca"),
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
            if show_dialog:
                QMessageBox.warning(self, "Content Guard — Action Failed", detail)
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
        os.chmod(tmp_file, 0o644)
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            fh.write("\n".join(domains) + "\n")
        return tmp_file

    def _apply_system_protection(self):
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
        if not self._confirm_disable("remove system DNS & /etc/hosts protection"):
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
        raw = [k.strip().lower() for k in self.txt_keywords.text().split(",") if k.strip()]
        self._cfg["custom_keywords"] = list(dict.fromkeys(raw))
        self.on_save()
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

    # -- Custom Domains Handlers --

    def _refresh_custom_domains(self):
        self.lst_domains.clear()
        for d in sorted(set(self._cfg.get("custom_domains", []))):
            self.lst_domains.addItem(d)
        self.chk_hosts.setText(
            f"Enable /etc/hosts adult domain blocklist ({len(DEFAULT_ADULT_DOMAINS)} default + {len(self._cfg.get('custom_domains', []))} custom)"
        )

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
        self.lbl_domain_msg.setText(
            f"Added '{norm}'. Click 'Apply System Protection' to update /etc/hosts."
        )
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
        self.lbl_domain_msg.setText(
            f"Removed '{domain}'. Click 'Apply System Protection' to sync /etc/hosts."
        )
        self.lbl_domain_msg.setStyleSheet("color: #cbd5e1; font-size: 12px;")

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
        if hasattr(self, "lbl_bridge_status"):
            if self.bridge_server is not None and bool(getattr(self.bridge_server, "is_running", False)):
                bound = int(getattr(self.bridge_server, "bound_port", port) or port)
                self.lbl_bridge_status.setText(f"127.0.0.1:{bound} • Running")
                self.lbl_bridge_status.setStyleSheet("color: #10b981; font-size: 12px; font-weight: 700;")
            else:
                self.lbl_bridge_status.setText("Offline")
                self.lbl_bridge_status.setStyleSheet("color: #94a3b8; font-size: 12px; font-weight: 700;")
        if hasattr(self, "lbl_bridge_token"):
            self.lbl_bridge_token.setText(f"Token: {self._mask_token(tok)}")
        if hasattr(self, "btn_copy_token"):
            self.btn_copy_token.setEnabled(bool(tok))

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
