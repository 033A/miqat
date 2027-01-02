#!/usr/bin/env python3
"""Privileged helper for Miqat Content Guard.

Runs via pkexec to manage:
  - Marked block inside /etc/hosts (atomic write, preserves all other lines)
  - NetworkManager DNS provider filtering (Cloudflare Family / CleanBrowsing)

Zero third-party dependencies (Python stdlib only).
"""

from __future__ import annotations

import ipaddress
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path
from urllib.parse import urlsplit

HOSTS_PATH = Path("/etc/hosts")
EDGE_POLICY_PATH = Path("/etc/opt/edge/policies/managed/miqat_guard.json")
CHROME_POLICY_PATH = Path("/etc/opt/chrome/policies/managed/miqat_guard.json")
FIREFOX_POLICY_PATH = Path("/etc/firefox/policies/policies.json")
DEFAULT_FIREFOX_EXT_ID = "miqat-guard@033a.github.io"
_ALLOWED_POLICY_BROWSERS = ("edge", "chrome", "firefox")
_MAX_POLICY_FILE_BYTES = 1024 * 1024
HOSTS_START_MARKER = "# MIQAT-BLOCK-START"
HOSTS_END_MARKER = "# MIQAT-BLOCK-END"
LEGACY_HOSTS_START_MARKER = "# AMMAN-SCHEDULE-BLOCK-START"
LEGACY_HOSTS_END_MARKER = "# AMMAN-SCHEDULE-BLOCK-END"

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

_HOSTNAME_RE = re.compile(
    r"^(?=.{1,253}$)"
    r"(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+"
    r"(?:[a-z]{2,63}|xn--[a-z0-9-]{1,59})$"
)
_RESERVED_HOSTS = {"localhost", "localhost.localdomain", "local"}
_MAX_DOMAINS_FILE_BYTES = 5 * 1024 * 1024


def validate_domain(raw: str) -> str | None:
    """Strictly validate and normalize a bare lowercase hostname, or return None."""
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


def validate_connection_name(conn: str) -> str:
    """Reject empty, flag-like, or control-character NetworkManager connection names."""
    if not isinstance(conn, str):
        raise ValueError("Invalid connection name.")
    if any(ch in conn for ch in ("\r", "\n", "\x00")):
        raise ValueError("Connection name contains control characters.")
    cleaned = conn.strip()
    if not cleaned:
        raise ValueError("Connection name cannot be empty.")
    if cleaned.startswith("-"):
        raise ValueError("Connection name cannot start with '-'.")
    return cleaned


def validate_provider(provider: str) -> str:
    """Strictly validate DNS provider key against DNS_PROVIDERS."""
    if provider not in DNS_PROVIDERS:
        valid = ", ".join(DNS_PROVIDERS.keys())
        raise ValueError(f"Unknown DNS provider '{provider}'. Valid: {valid}")
    return provider


def load_domains_file(path_str: str) -> list[str]:
    """Read and strictly validate domains from a text file (one per line)."""
    path = Path(path_str)
    if not path.is_file():
        raise ValueError(f"Domains file not found: {path}")
    size = path.stat().st_size
    if size > _MAX_DOMAINS_FILE_BYTES:
        raise ValueError("Domains file exceeds maximum allowed size.")

    raw_text = path.read_text(encoding="utf-8")
    seen: set[str] = set()
    for lineno, line in enumerate(raw_text.splitlines(), start=1):
        stripped = line.strip()
        if not stripped or stripped.startswith("#"):
            continue
        domain = validate_domain(stripped)
        if domain is None:
            raise ValueError(f"Invalid domain on line {lineno}: {stripped!r}")
        seen.add(domain)

    if not seen:
        raise ValueError("Domains file contains no valid domains.")
    return sorted(seen)


def render_hosts_block(domains: list[str], newline: str = "\n") -> str:
    """Render marked hosts block with both apex and www. entries."""
    unique: set[str] = set()
    for d in domains:
        norm = validate_domain(d)
        if norm:
            unique.add(norm)
    lines = [HOSTS_START_MARKER]
    for domain in sorted(unique):
        lines.append(f"0.0.0.0 {domain}")
        lines.append(f"0.0.0.0 www.{domain}")
    lines.append(HOSTS_END_MARKER)
    return newline.join(lines)


def _find_marker_span(
    lines: list[str],
    start_marker: str = HOSTS_START_MARKER,
    end_marker: str = HOSTS_END_MARKER,
) -> tuple[int, int] | None:
    """Return (start_idx, end_idx) inclusive for a valid marker pair, or None."""
    start_idx: int | None = None
    for idx, line in enumerate(lines):
        stripped = line.rstrip("\r\n")
        if stripped == start_marker and start_idx is None:
            start_idx = idx
        elif stripped == end_marker and start_idx is not None:
            return (start_idx, idx)
    return None


def _find_any_marker_span(lines: list[str]) -> tuple[int, int] | None:
    """Return (start_idx, end_idx) inclusive for the earliest new or legacy marker pair."""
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
    block_text = render_hosts_block(domains, newline=newline)
    block_lines = block_text.splitlines(keepends=True)
    # Ensure final marker line carries newline terminator
    block_lines = [ln if ln.endswith(("\n", "\r\n")) else ln + newline for ln in block_lines]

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
        # Preserve original end-line newline style if present
        if not lines[end_idx].endswith(("\n", "\r\n")):
            block_lines[-1] = block_lines[-1].rstrip("\r\n")
        return "".join(lines[:start_idx] + block_lines + lines[end_idx + 1 :])

    # Append new block with a single blank separator line
    prefix = list(lines)
    if prefix and not prefix[-1].endswith(("\n", "\r\n")):
        prefix[-1] = prefix[-1] + newline
    prefix.append(newline)
    return "".join(prefix + block_lines)


def remove_hosts_block(existing_text: str) -> str:
    """Remove all Miqat and legacy Amman Schedule blocks (and their single preceding blank line)."""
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


def write_hosts_atomic(content: str, hosts_path: Path = HOSTS_PATH) -> None:
    """Atomically replace hosts_path using a temp file in the same directory."""
    parent = hosts_path.parent
    fd, tmp_name = tempfile.mkstemp(prefix=".hosts.miqat.", dir=str(parent))
    tmp_path = Path(tmp_name)
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="") as fh:
            fh.write(content)
            fh.flush()
            os.fsync(fh.fileno())
        os.chmod(tmp_path, 0o644)
        os.replace(tmp_path, hosts_path)
    finally:
        if tmp_path.exists():
            try:
                tmp_path.unlink()
            except OSError:
                pass

    if hosts_path == HOSTS_PATH:
        restorecon = shutil.which("restorecon")
        if restorecon:
            try:
                subprocess.run(
                    [restorecon, str(hosts_path)],
                    capture_output=True,
                    text=True,
                    timeout=5,
                    check=False,
                )
            except Exception:
                pass


def cmd_apply_hosts(domains_file: str, hosts_path: Path = HOSTS_PATH) -> str:
    domains = load_domains_file(domains_file)
    existing = hosts_path.read_text(encoding="utf-8") if hosts_path.exists() else ""
    updated = apply_hosts_block(existing, domains)
    write_hosts_atomic(updated, hosts_path=hosts_path)

    verified = hosts_path.read_text(encoding="utf-8") if hosts_path.exists() else ""
    if (
        HOSTS_START_MARKER not in verified
        or HOSTS_END_MARKER not in verified
        or LEGACY_HOSTS_START_MARKER in verified
    ):
        raise RuntimeError(
            f"Verification failed: expected {HOSTS_START_MARKER}...{HOSTS_END_MARKER} without legacy markers in {hosts_path} after write."
        )
    return f"Applied & verified {len(domains)} blocked domains ({len(domains) * 2} entries) in {hosts_path}."


def cmd_remove_hosts(hosts_path: Path = HOSTS_PATH) -> str:
    if not hosts_path.exists():
        return f"{hosts_path} does not exist."
    existing = hosts_path.read_text(encoding="utf-8")
    updated = remove_hosts_block(existing)
    if updated == existing:
        return "No Miqat Content Guard block found in /etc/hosts."
    write_hosts_atomic(updated, hosts_path=hosts_path)

    verified = hosts_path.read_text(encoding="utf-8") if hosts_path.exists() else ""
    if HOSTS_START_MARKER in verified or LEGACY_HOSTS_START_MARKER in verified:
        raise RuntimeError(
            f"Verification failed: block marker still present in {hosts_path} after removal."
        )
    return f"Removed & verified Miqat Content Guard block cleared from {hosts_path}."


def _run_nmcli(args: list[str]) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["nmcli", *args],
        capture_output=True,
        text=True,
        timeout=20,
        check=False,
    )


def _split_nmcli_terse(line: str) -> list[str]:
    """Split a nmcli -t line on unescaped colons."""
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
_UUID_RE = re.compile(r"^[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}$")


def find_active_connection_uuid() -> tuple[str, str]:
    """Return (uuid, device) for the primary active NetworkManager connection."""
    proc = _run_nmcli(["-t", "-f", "UUID,DEVICE,TYPE", "con", "show", "--active"])
    preferred: list[tuple[str, str]] = []
    fallback: list[tuple[str, str]] = []

    if proc.returncode == 0:
        for line in proc.stdout.splitlines():
            fields = _split_nmcli_terse(line)
            if len(fields) < 3:
                continue
            uuid, dev, ctype = fields[0].strip(), fields[1].strip(), fields[2].strip().lower()
            if not uuid or not dev or dev in ("--", "lo"):
                continue
            if ctype in _PREFERRED_NM_TYPES:
                preferred.append((uuid, dev))
            elif ctype not in _IGNORED_NM_TYPES:
                fallback.append((uuid, dev))
    else:
        proc2 = _run_nmcli(["-t", "-f", "UUID,DEVICE", "con", "show", "--active"])
        if proc2.returncode != 0:
            detail = proc2.stderr.strip() or proc2.stdout.strip() or "nmcli failed."
            raise RuntimeError(f"Could not query active connections: {detail}")
        for line in proc2.stdout.splitlines():
            fields = _split_nmcli_terse(line)
            if len(fields) < 2:
                continue
            uuid, dev = fields[0].strip(), fields[1].strip()
            if not uuid or not dev or dev in ("--", "lo"):
                continue
            fallback.append((uuid, dev))

    if preferred:
        return preferred[0]
    if fallback:
        return fallback[0]
    raise RuntimeError("No active non-loopback NetworkManager connection found.")


def resolve_target_uuid(conn_arg: str) -> str:
    """Resolve 'auto', a connection name, or a UUID to the exact active connection UUID."""
    conn = validate_connection_name(conn_arg)
    if conn.lower() == "auto":
        uuid, _dev = find_active_connection_uuid()
        return uuid

    proc = _run_nmcli(["-t", "-f", "UUID,NAME,DEVICE", "con", "show", "--active"])
    if proc.returncode == 0:
        for line in proc.stdout.splitlines():
            fields = _split_nmcli_terse(line)
            if len(fields) < 3:
                continue
            uuid, name, dev = fields[0].strip(), fields[1].strip(), fields[2].strip()
            if not uuid or dev in ("", "--", "lo"):
                continue
            if uuid == conn or name == conn:
                return uuid

    if _UUID_RE.match(conn):
        return conn
    return conn


def _flush_dns_cache() -> None:
    resolvectl = shutil.which("resolvectl")
    if not resolvectl:
        return
    try:
        subprocess.run(
            [resolvectl, "flush-caches"],
            capture_output=True,
            text=True,
            timeout=5,
            check=False,
        )
    except Exception:
        pass


def _bring_connection_up(uuid: str) -> tuple[bool, str]:
    proc = _run_nmcli(["con", "up", uuid])
    if proc.returncode == 0:
        return True, f"Reactivated connection {uuid}"
    detail = proc.stderr.strip() or proc.stdout.strip() or f"nmcli con up {uuid} failed."
    return False, detail


def cmd_set_dns(conn_raw: str, provider_raw: str) -> str:
    provider = validate_provider(provider_raw)
    uuid = resolve_target_uuid(conn_raw)
    if provider == "none":
        return cmd_clear_dns(uuid)

    info = DNS_PROVIDERS[provider]
    v4 = " ".join(info["ipv4"])
    v6 = " ".join(info["ipv6"])

    mod = _run_nmcli([
        "con", "mod", uuid,
        "ipv4.dns", v4,
        "ipv4.ignore-auto-dns", "yes",
        "ipv6.dns", v6,
        "ipv6.ignore-auto-dns", "yes",
    ])
    note = ""
    if mod.returncode != 0:
        err = (mod.stderr or mod.stdout).strip()
        if "ipv6" in err.lower():
            mod = _run_nmcli([
                "con", "mod", uuid,
                "ipv4.dns", v4,
                "ipv4.ignore-auto-dns", "yes",
            ])
            note = " (IPv4 only; IPv6 unavailable)"
        if mod.returncode != 0:
            raise RuntimeError(mod.stderr.strip() or mod.stdout.strip() or "nmcli con mod failed.")

    ok, detail = _bring_connection_up(uuid)
    if not ok:
        raise RuntimeError(f"DNS saved on UUID {uuid}, but 'nmcli con up' failed: {detail}")
    _flush_dns_cache()
    return f"Set DNS [{v4}] on UUID {uuid} ({info['label']}){note}."


def cmd_clear_dns(conn_raw: str) -> str:
    uuid = resolve_target_uuid(conn_raw)
    mod = _run_nmcli([
        "con", "mod", uuid,
        "ipv4.dns", "",
        "ipv4.ignore-auto-dns", "no",
        "ipv6.dns", "",
        "ipv6.ignore-auto-dns", "no",
    ])
    if mod.returncode != 0:
        err = (mod.stderr or mod.stdout).strip()
        if "ipv6" in err.lower():
            mod = _run_nmcli([
                "con", "mod", uuid,
                "ipv4.dns", "",
                "ipv4.ignore-auto-dns", "no",
            ])
        if mod.returncode != 0:
            raise RuntimeError(mod.stderr.strip() or mod.stdout.strip() or "nmcli con mod failed.")

    ok, detail = _bring_connection_up(uuid)
    if not ok:
        raise RuntimeError(f"DNS cleared on UUID {uuid}, but 'nmcli con up' failed: {detail}")
    _flush_dns_cache()
    return f"Restored automatic DHCP DNS on UUID {uuid}."


def _restorecon(target: Path) -> None:
    restorecon = shutil.which("restorecon")
    if not restorecon:
        return
    try:
        subprocess.run(
            [restorecon, str(target)],
            capture_output=True,
            text=True,
            timeout=5,
            check=False,
        )
    except Exception:
        pass


def _write_json_atomic(path: Path, payload: dict, is_system_path: bool = False) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    os.chmod(path.parent, 0o755)
    fd, tmp_name = tempfile.mkstemp(prefix=".miqat_policy_", dir=str(path.parent))
    tmp_path = Path(tmp_name)
    text = json.dumps(payload, indent=2, sort_keys=True) + "\n"
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as fh:
            fh.write(text)
            fh.flush()
            os.fsync(fh.fileno())
        os.chmod(tmp_path, 0o644)
        os.replace(tmp_path, path)
    finally:
        if tmp_path.exists():
            try:
                tmp_path.unlink()
            except OSError:
                pass
    if is_system_path:
        _restorecon(path)


def _policy_targets(paths: dict[str, Path] | None = None) -> dict[str, Path]:
    if paths is None:
        return {
            "edge": EDGE_POLICY_PATH,
            "chrome": CHROME_POLICY_PATH,
            "firefox": FIREFOX_POLICY_PATH,
        }
    return {
        "edge": Path(paths.get("edge", EDGE_POLICY_PATH)),
        "chrome": Path(paths.get("chrome", CHROME_POLICY_PATH)),
        "firefox": Path(paths.get("firefox", FIREFOX_POLICY_PATH)),
    }


def apply_browser_policies(
    bundle: dict,
    paths: dict[str, Path] | None = None,
) -> list[str]:
    """Atomically write allowlisted Edge/Chrome/Firefox managed tamper-lock policies."""
    if not isinstance(bundle, dict) or not bundle:
        raise ValueError("Policy bundle must be a non-empty JSON object.")
    bad_keys = [k for k in bundle.keys() if k not in _ALLOWED_POLICY_BROWSERS]
    if bad_keys:
        raise ValueError(f"Unsupported browser policy target(s): {', '.join(bad_keys)}")

    targets = _policy_targets(paths)
    is_system = paths is None
    written: list[str] = []

    for browser in ("edge", "chrome"):
        if browser not in bundle:
            continue
        pol = bundle[browser]
        if not isinstance(pol, dict):
            raise ValueError(f"Policy for '{browser}' must be a JSON object.")
        _write_json_atomic(targets[browser], pol, is_system_path=is_system)
        written.append(browser)

    if "firefox" in bundle:
        ff_in = bundle["firefox"]
        if not isinstance(ff_in, dict) or not isinstance(ff_in.get("policies"), dict):
            raise ValueError("Firefox policy must be a JSON object containing a 'policies' object.")
        ff_path = targets["firefox"]
        existing: dict = {"policies": {}}
        if ff_path.is_file():
            try:
                loaded = json.loads(ff_path.read_text(encoding="utf-8"))
                if isinstance(loaded, dict) and isinstance(loaded.get("policies"), dict):
                    existing = loaded
            except Exception:
                existing = {"policies": {}}
        merged = dict(existing.get("policies", {}))
        new_pol = ff_in["policies"]
        if "BlockAboutAddons" in new_pol:
            merged["BlockAboutAddons"] = bool(new_pol["BlockAboutAddons"])
        if isinstance(new_pol.get("ExtensionSettings"), dict):
            ext_map = dict(merged.get("ExtensionSettings", {})) if isinstance(merged.get("ExtensionSettings"), dict) else {}
            for ext_id, ext_cfg in new_pol["ExtensionSettings"].items():
                if isinstance(ext_id, str) and isinstance(ext_cfg, dict):
                    ext_map[ext_id] = ext_cfg
            if ext_map:
                merged["ExtensionSettings"] = ext_map
        existing["policies"] = merged
        _write_json_atomic(ff_path, existing, is_system_path=is_system)
        written.append("firefox")

    return written


def remove_browser_policies(
    paths: dict[str, Path] | None = None,
    firefox_ext_id: str = DEFAULT_FIREFOX_EXT_ID,
) -> list[str]:
    """Remove Miqat managed tamper-lock policies, preserving unrelated Firefox policies."""
    targets = _policy_targets(paths)
    is_system = paths is None
    updated: list[str] = []

    for browser in ("edge", "chrome"):
        path = targets[browser]
        if path.exists():
            path.unlink()
            updated.append(browser)

    ff_path = targets["firefox"]
    if ff_path.is_file():
        try:
            loaded = json.loads(ff_path.read_text(encoding="utf-8"))
        except Exception:
            loaded = None
        if isinstance(loaded, dict) and isinstance(loaded.get("policies"), dict):
            pol = dict(loaded["policies"])
            changed = False
            if "BlockAboutAddons" in pol:
                pol.pop("BlockAboutAddons", None)
                changed = True
            ext_map = pol.get("ExtensionSettings")
            if isinstance(ext_map, dict) and firefox_ext_id in ext_map:
                ext_map = dict(ext_map)
                ext_map.pop(firefox_ext_id, None)
                if ext_map:
                    pol["ExtensionSettings"] = ext_map
                else:
                    pol.pop("ExtensionSettings", None)
                changed = True
            if changed:
                if pol:
                    loaded["policies"] = pol
                    _write_json_atomic(ff_path, loaded, is_system_path=is_system)
                else:
                    ff_path.unlink()
                updated.append("firefox")

    return updated


def cmd_apply_browser_policy(bundle_file: str, paths: dict[str, Path] | None = None) -> str:
    path = Path(bundle_file)
    if not path.is_file():
        raise FileNotFoundError(f"Policy bundle file not found: {bundle_file}")
    if path.stat().st_size > _MAX_POLICY_FILE_BYTES:
        raise ValueError("Policy bundle file exceeds maximum allowed size.")
    bundle = json.loads(path.read_text(encoding="utf-8"))
    written = apply_browser_policies(bundle, paths=paths)
    return f"Applied managed browser policy lock for: {', '.join(written)}."


def cmd_remove_browser_policy(
    firefox_ext_id: str = DEFAULT_FIREFOX_EXT_ID,
    paths: dict[str, Path] | None = None,
) -> str:
    cleaned_id = str(firefox_ext_id or DEFAULT_FIREFOX_EXT_ID).strip()
    if not re.fullmatch(r"[A-Za-z0-9_.@\-]{3,128}", cleaned_id):
        cleaned_id = DEFAULT_FIREFOX_EXT_ID
    removed = remove_browser_policies(paths=paths, firefox_ext_id=cleaned_id)
    if not removed:
        return "No Miqat managed browser policy files found."
    return f"Removed managed browser policy lock for: {', '.join(removed)}."


def _usage() -> str:
    return (
        "Usage:\n"
        "  miqat-guard-helper.py apply-hosts <domains_file>\n"
        "  miqat-guard-helper.py remove-hosts\n"
        "  miqat-guard-helper.py set-dns <provider>\n"
        "  miqat-guard-helper.py set-dns <uuid|connection_name|auto> <provider>\n"
        "  miqat-guard-helper.py clear-dns\n"
        "  miqat-guard-helper.py clear-dns <uuid|connection_name|auto>\n"
        "  miqat-guard-helper.py apply-all <domains_file> <uuid|connection_name|auto> <provider>\n"
        "  miqat-guard-helper.py remove-all <uuid|connection_name|auto>\n"
        "  miqat-guard-helper.py apply-browser-policy <bundle_json>\n"
        "  miqat-guard-helper.py remove-browser-policy [firefox_ext_id]"
    )


def main(argv: list[str] | None = None) -> int:
    args = sys.argv[1:] if argv is None else list(argv)
    if not args:
        if cmd == "apply-browser-policy" and len(args) == 2:
            print(cmd_apply_browser_policy(args[1]))
            return 0
        if cmd == "remove-browser-policy" and len(args) in (1, 2):
            ext_id = args[1] if len(args) == 2 else DEFAULT_FIREFOX_EXT_ID
            print(cmd_remove_browser_policy(ext_id))
            return 0

        print(_usage(), file=sys.stderr)
        return 2

    cmd = args[0]
    try:
        if cmd == "apply-hosts" and len(args) == 2:
            print(cmd_apply_hosts(args[1]))
            return 0
        if cmd == "remove-hosts" and len(args) == 1:
            print(cmd_remove_hosts())
            return 0
        if cmd == "set-dns" and len(args) == 2:
            print(cmd_set_dns("auto", args[1]))
            return 0
        if cmd == "set-dns" and len(args) == 3:
            print(cmd_set_dns(args[1], args[2]))
            return 0
        if cmd == "clear-dns" and len(args) == 1:
            print(cmd_clear_dns("auto"))
            return 0
        if cmd == "clear-dns" and len(args) == 2:
            print(cmd_clear_dns(args[1]))
            return 0
        if cmd == "apply-all" and len(args) == 4:
            msgs = [
                cmd_apply_hosts(args[1]),
                cmd_set_dns(args[2], args[3]),
            ]
            print("\n".join(msgs))
            return 0
        if cmd == "remove-all" and len(args) == 2:
            errors: list[str] = []
            msgs: list[str] = []
            try:
                msgs.append(cmd_remove_hosts())
            except Exception as exc:
                errors.append(str(exc))
            try:
                msgs.append(cmd_clear_dns(args[1]))
            except Exception as exc:
                errors.append(str(exc))
            if msgs:
                print("\n".join(msgs))
            if errors:
                print("\n".join(errors), file=sys.stderr)
                return 1
            return 0

        if cmd == "apply-browser-policy" and len(args) == 2:
            print(cmd_apply_browser_policy(args[1]))
            return 0
        if cmd == "remove-browser-policy" and len(args) in (1, 2):
            ext_id = args[1] if len(args) == 2 else DEFAULT_FIREFOX_EXT_ID
            print(cmd_remove_browser_policy(ext_id))
            return 0

        print(_usage(), file=sys.stderr)
        return 2
    except Exception as exc:
        print(str(exc), file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
