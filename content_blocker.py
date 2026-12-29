#!/usr/bin/env python3
"""2-layer System-Level Adult / X Content Blocker for Amman Schedule (KDE Plasma 6 / Wayland).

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
import shutil
import subprocess
import tempfile
from datetime import datetime, timedelta
from pathlib import Path
from urllib.parse import urlsplit

from PyQt6.QtCore import QObject, QProcess, Qt, QTimer, pyqtClassInfo, pyqtSignal, pyqtSlot
from PyQt6.QtDBus import QDBusConnection, QDBusMessage
from PyQt6.QtWidgets import (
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
    QVBoxLayout,
    QWidget,
)

APP_DIR = Path.home() / ".local" / "share" / "amman-schedule"
HELPER_PATH = Path(__file__).resolve().parent / "amman-guard-helper.py"

HOSTS_START_MARKER = "# AMMAN-SCHEDULE-BLOCK-START"
HOSTS_END_MARKER = "# AMMAN-SCHEDULE-BLOCK-END"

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
    }
    for key, val in defaults.items():
        if key not in cfg:
            cfg[key] = list(val) if isinstance(val, list) else val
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
    for list_key in ("custom_domains", "custom_keywords", "intercept_log"):
        if not isinstance(cfg.get(list_key), list):
            cfg[list_key] = []
            modified = True
    for bool_key in ("hosts_enabled", "kwin_guard_enabled", "doh_warn_enabled"):
        if not isinstance(cfg.get(bool_key), bool):
            cfg[bool_key] = bool(defaults[bool_key])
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


def _find_marker_span(lines: list[str]) -> tuple[int, int] | None:
    start_idx: int | None = None
    for idx, line in enumerate(lines):
        stripped = line.rstrip("\r\n")
        if stripped == HOSTS_START_MARKER and start_idx is None:
            start_idx = idx
        elif stripped == HOSTS_END_MARKER and start_idx is not None:
            return (start_idx, idx)
    return None


def apply_hosts_block(existing_text: str, domains: list[str]) -> str:
    """Idempotently replace marked block or append at end; preserve all other lines verbatim."""
    newline = "\r\n" if "\r\n" in existing_text else "\n"
    raw_block = render_hosts_block(domains)
    block_lines = [ln + newline for ln in raw_block.split("\n")]

    if not existing_text:
        return "".join(block_lines)

    lines = existing_text.splitlines(keepends=True)
    span = _find_marker_span(lines)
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
    """Strip only the marked block and the single blank separator line inserted before it."""
    if not existing_text:
        return existing_text
    lines = existing_text.splitlines(keepends=True)
    span = _find_marker_span(lines)
    if span is None:
        return existing_text

    start_idx, end_idx = span
    cut_start = start_idx
    if cut_start > 0 and lines[cut_start - 1] in ("\n", "\r\n"):
        cut_start -= 1
    return "".join(lines[:cut_start] + lines[end_idx + 1 :])


def parse_hosts_block_status(hosts_text: str) -> tuple[bool, list[str]]:
    """Return (has_block, unique_sorted_apex_domains) from hosts file text."""
    lines = hosts_text.splitlines()
    span = _find_marker_span(lines)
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
    """Read hosts_path and return status dict for the Amman Schedule block."""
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


def run_privileged_helper(args: list[str]) -> tuple[bool, str]:
    """Run amman-guard-helper.py via pkexec. Handles cancellation/errors gracefully."""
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
        return f"""
        (function () {{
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

            function isExcluded(cap) {{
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
                if (!rawCap || isExcluded(rawCap)) return;
                var cls = String(w.resourceClass || "").toLowerCase();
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
# UI Components (Dark theme matching amman-schedule.py)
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

    def __init__(self, data: dict, on_save, tray=None, notify_fn=None, parent=None):
        super().__init__(parent)
        self.data = data
        self.on_save = on_save
        self.tray = tray
        self.notify_fn = notify_fn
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

    def _confirm_disable(self, action_label: str) -> bool:
        locked, _ = is_strict_locked(self._cfg)
        mode = self._cfg.get("strict_mode", "none")
        if not locked and mode == "none":
            return True
        dlg = StrictDisableDialog(self._cfg, action_label=action_label, parent=self)
        return dlg.exec() == QDialog.DialogCode.Accepted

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
        hdr = QLabel("Content Guard — 2-Layer System Protection")
        hdr.setStyleSheet("font-size: 16px; font-weight: 800; color: #f8fafc;")
        self.btn_refresh = QPushButton("↻ Refresh")
        self.btn_refresh.clicked.connect(self.refresh_status)
        hdr_row.addWidget(hdr)
        hdr_row.addStretch()
        hdr_row.addWidget(self.btn_refresh)
        lay.addLayout(hdr_row)

        strip = QHBoxLayout()
        strip.setSpacing(10)
        c1, self.lbl_dns_val, self.lbl_dns_sub = self._make_status_card("LAYER 1 • SYSTEM DNS")
        c2, self.lbl_hosts_val, self.lbl_hosts_sub = self._make_status_card("LAYER 1 • /etc/hosts BLOCKLIST")
        c3, self.lbl_kwin_val, self.lbl_kwin_sub = self._make_status_card("LAYER 2 • KWIN ACTIVE GUARD")
        strip.addWidget(c1, 1)
        strip.addWidget(c2, 1)
        strip.addWidget(c3, 1)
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
        l1_title.setStyleSheet("font-weight: 700; color: #38bdf8; font-size: 14px;")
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
        l2_title.setStyleSheet("font-weight: 700; color: #38bdf8; font-size: 14px;")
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

        # 5. Custom Blocked Domains
        dom_card = QFrame()
        dom_card.setObjectName("card")
        dl = QVBoxLayout(dom_card)
        dl.setContentsMargins(14, 12, 14, 12)
        dl.setSpacing(8)
        dom_title = QLabel("Custom Blocked Domains")
        dom_title.setStyleSheet("font-weight: 700; color: #38bdf8; font-size: 14px;")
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
        strict_title.setStyleSheet("font-weight: 700; color: #38bdf8; font-size: 14px;")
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
        fd, tmp_name = tempfile.mkstemp(prefix="amman_domains_", suffix=".txt")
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
