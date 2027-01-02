#!/usr/bin/env python3
"""Game Guard — Steam & Epic Games Blocker / Regulator for Miqat.

Provides:
  - Pure `/proc` process scanner with strict false-positive allowlist
  - Config schema normalization (`ensure_game_guard_config`)
  - Pure policy & daily budget accounting helpers
  - Non-blocking `QTimer`-driven `GameGuardController` (zero QThreads)
  - Dark-slate `GameGuardCard` widget matching Miqat's Content Guard styling
"""

from __future__ import annotations

import csv
import os
import signal
import subprocess
import time
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

from PyQt6.QtCore import QObject, Qt, QTimer, pyqtSignal
from PyQt6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QSpinBox,
    QVBoxLayout,
    QWidget,
)
from i18n import get_anchor_mode, tr, tr_anchor
from platform_utils import IS_WINDOWS, get_subprocess_kwargs
from ui_theme import get_theme

# ---------------------------------------------------------------------------
# Constants & Signatures
# ---------------------------------------------------------------------------

VALID_MODES: tuple[str, ...] = ("off", "hard_block", "schedule_and_budget")
_MODE_RANK: dict[str, int] = {
    "off": 0,
    "schedule_and_budget": 1,
    "hard_block": 2,
}

PRAYER_NAMES: tuple[str, ...] = ("Fajr", "Dhuhr", "Asr", "Maghrib", "Isha")

STEAM_FLATPAK_ID = "com.valvesoftware.Steam"
HEROIC_FLATPAK_ID = "com.heroicgameslauncher.hgl"

# False-positive allowlist (checked FIRST before any game or custom signature).
ALLOWLIST_BROWSERS: frozenset[str] = frozenset(
    {
        "firefox",
        "firefox-bin",
        "chrome",
        "chromium",
        "chromium-browser",
        "chromium-browse",  # 15-char Linux /proc/<pid>/comm truncation
        "google-chrome",
        "brave",
        "brave-browser",
        "msedge",
        "msedge.exe",
        "microsoft-edge",
        "chrome.exe",
        "firefox.exe",
        "brave.exe",
        "vivaldi",
        "vivaldi-bin",
        "opera",
        "librewolf",
        "zen",
        "zen-bin",
        "zen-browser",
        "floorp",
        "epiphany",
        "falkon",
    }
)

ALLOWLIST_EDITORS: frozenset[str] = frozenset(
    {
        "code",
        "code.exe",
        "codium",
        "cursor",
        "vim",
        "nvim",
        "emacs",
        "kate",
        "subl",
        "pycharm",
        "idea",
        "zed",
        "gedit",
        "nano",
    }
)

ALLOWLIST_TERMINALS: frozenset[str] = frozenset(
    {
        "konsole",
        "gnome-terminal",
        "gnome-terminal-",  # 15-char Linux comm truncation
        "gnome-terminal-server",
        "kitty",
        "alacritty",
        "wezterm",
        "wezterm-gui",
        "foot",
        "tilix",
        "xterm",
        "bash",
        "zsh",
        "fish",
        "sh",
        "tmux",
        "screen",
        "windowsterminal.exe",
        "powershell.exe",
        "pwsh.exe",
        "cmd.exe",
    }
)

ALLOWLIST_MIQAT_SCRIPTS: frozenset[str] = frozenset(
    {
        "miqat.py",
        "miqat.exe",
        "amman-schedule.py",
        "miqat-guard-helper.py",
    }
)

_ALLOWLIST_EXACT_EXECS: frozenset[str] = (
    ALLOWLIST_BROWSERS | ALLOWLIST_EDITORS | ALLOWLIST_TERMINALS
)

# Careful prefixes (never match unrelated binaries like `zenity` or `shadow`).
_ALLOWLIST_EXEC_PREFIXES: tuple[str, ...] = (
    "google-chrome",
    "brave-browser",
    "microsoft-edge",
    "chromium-browser",
    "chromium-browse",
    "zen-bin",
    "zen-browser",
    "firefox-",
    "chromium-",
    "brave-",
    "msedge-",
    "vivaldi-",
    "opera-",
    "librewolf-",
    "floorp-",
    "epiphany-",
    "falkon-",
    "code-",
    "codium-",
    "cursor-",
    "pycharm",
    "idea-",
    "zed-",
    "sublime_text",
    "gnome-terminal-",
    "wezterm-",
)

_STEAM_EXACT_EXECS: frozenset[str] = frozenset(
    {
        "steam",
        "steam.sh",
        "steam.exe",
        "steamservice.exe",
        "steamwebhelper",
        "steamwebhelper.exe",
        "reaper",
        "pressure-vessel",
    }
)

_HEROIC_EXACT_EXECS: frozenset[str] = frozenset(
    {
        "heroic",
        "heroic-bin",
        "heroic.exe",
        "heroic.appimage",
        "heroicgameslauncher",
        "epicgameslauncher",
        "epicgameslauncher.exe",
        "epicwebhelper.exe",
    }
)

_LEGENDARY_EXACT_EXECS: frozenset[str] = frozenset(
    {
        "legendary",
        "legendary.exe",
        "legendary-gl",
    }
)

_RARE_EXACT_EXECS: frozenset[str] = frozenset({"rare", "rare.exe"})


# ---------------------------------------------------------------------------
# Internal Token Helpers
# ---------------------------------------------------------------------------

def _split_cmdline_tokens(cmdline: str) -> list[str]:
    """Safely split a space-joined cmdline string without raising on quotes."""
    tokens: list[str] = []
    for raw in cmdline.split():
        cleaned = raw.strip().strip('"').strip("'")
        if cleaned:
            tokens.append(cleaned)
    return tokens


def _basename_lower(path_or_name: str) -> str:
    """Return lowercased POSIX/Windows basename."""
    normalized = path_or_name.replace("\\", "/").rstrip("/")
    if not normalized:
        return ""
    return normalized.rsplit("/", 1)[-1].lower()


def _is_allowlisted_exec(name_lower: str) -> bool:
    if not name_lower:
        return False
    if name_lower in _ALLOWLIST_EXACT_EXECS:
        return True
    for prefix in _ALLOWLIST_EXEC_PREFIXES:
        if name_lower.startswith(prefix):
            return True
    return False


def _is_process_allowlisted(comm_l: str, argv0_base: str, argv1_base: str) -> bool:
    if comm_l in ALLOWLIST_MIQAT_SCRIPTS:
        return True
    if argv0_base in ALLOWLIST_MIQAT_SCRIPTS or argv1_base in ALLOWLIST_MIQAT_SCRIPTS:
        return True
    if _is_allowlisted_exec(comm_l) or _is_allowlisted_exec(argv0_base):
        return True
    return False


def _extract_flatpak_id(cmdline_l: str) -> str | None:
    if STEAM_FLATPAK_ID.lower() in cmdline_l:
        return STEAM_FLATPAK_ID
    if HEROIC_FLATPAK_ID.lower() in cmdline_l:
        return HEROIC_FLATPAK_ID
    return None


def _clean_custom_keywords(raw: object) -> list[str]:
    if not isinstance(raw, list):
        return []
    out: list[str] = []
    seen: set[str] = set()
    for item in raw:
        if not isinstance(item, str):
            continue
        kw = item.strip()
        key = kw.lower()
        if kw and key not in seen:
            seen.add(key)
            out.append(kw)
    return out


def _clamp_int(val: object, default: int, lo: int, hi: int) -> int:
    try:
        parsed = int(val)  # type: ignore[arg-type]
    except (TypeError, ValueError):
        return default
    return max(lo, min(hi, parsed))


# ---------------------------------------------------------------------------
# 1. Pure /proc Scanner
# ---------------------------------------------------------------------------

def classify_process(
    pid: int,
    comm: str,
    cmdline: str,
    cfg: dict,
    *,
    self_pid: int | None = None,
) -> dict | None:
    """Classify a single process dict, or return None if ignored/safe/unmatched."""
    effective_self = os.getpid() if self_pid is None else self_pid
    if pid <= 2 or pid == effective_self:
        return None
    if not cmdline or not cmdline.strip():
        return None

    comm_clean = comm.strip()
    comm_l = _basename_lower(comm_clean)
    tokens = _split_cmdline_tokens(cmdline)
    argv0_base = _basename_lower(tokens[0]) if tokens else ""
    argv1_base = _basename_lower(tokens[1]) if len(tokens) > 1 else ""

    # False-positive allowlist checked FIRST.
    if _is_process_allowlisted(comm_l, argv0_base, argv1_base):
        return None

    cmdline_l = cmdline.lower()
    cmdline_slash_l = cmdline_l.replace("\\", "/")
    flatpak_id = _extract_flatpak_id(cmdline_l)

    # Steam signatures.
    if bool(cfg.get("block_steam", True)):
        if (
            comm_l in _STEAM_EXACT_EXECS
            or argv0_base in _STEAM_EXACT_EXECS
            or comm_l.startswith("pressure-vessel")
            or argv0_base.startswith("pressure-vessel")
            or STEAM_FLATPAK_ID.lower() in cmdline_l
            or "steamapps/common/" in cmdline_slash_l
            or "/steamwebhelper" in cmdline_slash_l
        ):
            if comm_l == "steamwebhelper" or argv0_base == "steamwebhelper" or "/steamwebhelper" in cmdline_slash_l:
                label = "Steam WebHelper"
            elif comm_l == "reaper" or argv0_base == "reaper":
                label = "Steam Game (reaper)"
            elif comm_l.startswith("pressure-vessel") or argv0_base.startswith("pressure-vessel"):
                label = "Steam Runtime"
            elif "steamapps/common/" in cmdline_slash_l:
                label = f"Steam Game ({comm_clean or argv0_base or 'unknown'})"
            else:
                label = "Steam"
            return {
                "pid": pid,
                "comm": comm_clean,
                "cmdline": cmdline,
                "category": "steam",
                "label": label,
                "flatpak_id": flatpak_id,
            }

    # Epic / Heroic / Legendary / Rare signatures.
    if bool(cfg.get("block_epic", True)):
        epic_label: str | None = None
        if HEROIC_FLATPAK_ID.lower() in cmdline_l:
            epic_label = "Heroic Games Launcher"
        elif comm_l in _HEROIC_EXACT_EXECS or argv0_base in _HEROIC_EXACT_EXECS:
            epic_label = "Heroic Games Launcher"
        elif comm_l in _LEGENDARY_EXACT_EXECS or argv0_base in _LEGENDARY_EXACT_EXECS:
            epic_label = "Legendary (Epic)"
        elif (
            "epicgameslauncher" in comm_l
            or comm_l == "epicgameslaunch"
            or "epicgameslauncher" in argv0_base
        ):
            epic_label = "Epic Games Launcher"
        elif comm_l in _RARE_EXACT_EXECS or argv0_base in _RARE_EXACT_EXECS:
            epic_label = "Rare (Epic)"
        elif "games/heroic/" in cmdline_slash_l:
            epic_label = f"Heroic Game ({comm_clean or argv0_base or 'unknown'})"
        elif "epic games/" in cmdline_slash_l:
            epic_label = f"Epic Game ({comm_clean or argv0_base or 'unknown'})"

        if epic_label is not None:
            return {
                "pid": pid,
                "comm": comm_clean,
                "cmdline": cmdline,
                "category": "epic",
                "label": epic_label,
                "flatpak_id": flatpak_id,
            }

    # Custom keywords (case-insensitive substring match against comm or cmdline).
    raw_keywords = cfg.get("custom_keywords", [])
    if isinstance(raw_keywords, list):
        for raw_kw in raw_keywords:
            if not isinstance(raw_kw, str):
                continue
            kw = raw_kw.strip()
            if not kw:
                continue
            kw_l = kw.lower()
            if kw_l in comm_l or kw_l in cmdline_l:
                return {
                    "pid": pid,
                    "comm": comm_clean,
                    "cmdline": cmdline,
                    "category": "custom",
                    "label": f"Custom: {kw}",
                    "flatpak_id": flatpak_id,
                }

    return None


def parse_tasklist_csv(
    csv_text: str,
    cfg: dict,
    self_pid: int | None = None,
) -> list[dict]:
    """Parse Windows `tasklist /FO CSV /NH` output and classify matching game processes."""
    effective_self = os.getpid() if self_pid is None else self_pid
    matches: list[dict] = []
    if not csv_text:
        return matches
    for row in csv.reader(csv_text.splitlines()):
        if len(row) < 2:
            continue
        image_name = row[0].strip()
        pid_raw = row[1].strip()
        if not image_name or not pid_raw.isdigit():
            continue
        pid = int(pid_raw)
        if pid <= 0 or pid == effective_self:
            continue
        hit = classify_process(pid, image_name, image_name, cfg, self_pid=effective_self)
        if hit is not None:
            matches.append(hit)
    matches.sort(key=lambda item: item["pid"])
    return matches


def scan_game_processes(
    cfg: dict,
    proc_root: Path = Path("/proc"),
    self_pid: int | None = None,
    *,
    run_cmd: Callable[..., object] | None = None,
    is_windows: bool | None = None,
) -> list[dict]:
    """Scan running processes for game launchers/games (Linux /proc or Windows tasklist)."""
    effective_self = os.getpid() if self_pid is None else self_pid
    use_win = IS_WINDOWS if is_windows is None else bool(is_windows)
    if use_win:
        exec_cmd = subprocess.run if run_cmd is None else run_cmd
        try:
            proc = exec_cmd(
                ["tasklist", "/FO", "CSV", "/NH"],
                capture_output=True,
                text=True,
                timeout=5,
                check=False,
                **get_subprocess_kwargs("win32" if use_win else None),
            )
            stdout = getattr(proc, "stdout", "") or ""
            return parse_tasklist_csv(stdout, cfg, self_pid=effective_self)
        except (OSError, subprocess.SubprocessError):
            return []

    matches: list[dict] = []
    try:
        entries = list(proc_root.iterdir())
    except OSError:
        return matches

    for entry in entries:
        name = entry.name
        if not name.isdigit():
            continue
        pid = int(name)
        if pid <= 2 or pid == effective_self:
            continue
        try:
            raw_cmd = (entry / "cmdline").read_bytes()
        except OSError:
            continue
        if not raw_cmd:
            continue
        cmdline = " ".join(
            part.decode("utf-8", errors="replace")
            for part in raw_cmd.split(b"\x00")
            if part
        )
        if not cmdline.strip():
            continue
        try:
            comm = (entry / "comm").read_text(encoding="utf-8", errors="replace").strip()
        except OSError:
            continue
        hit = classify_process(pid, comm, cmdline, cfg, self_pid=effective_self)
        if hit is not None:
            matches.append(hit)

    matches.sort(key=lambda item: item["pid"])
    return matches


# ---------------------------------------------------------------------------
# 2. Config Schema Helper
# ---------------------------------------------------------------------------

def ensure_game_guard_config(data: dict) -> bool:
    """Seed and normalize `data['game_guard']` defaults. Returns True if modified."""
    modified = False
    cfg = data.get("game_guard")
    if not isinstance(cfg, dict):
        cfg = {}
        data["game_guard"] = cfg
        modified = True

    defaults: dict = {
        "mode": "off",
        "block_steam": True,
        "block_epic": True,
        "custom_keywords": [],
        "daily_budget_min": 60,
        "block_during_focus": True,
        "block_prayer_buffer": True,
        "prayer_before_min": 15,
        "prayer_after_min": 10,
        "block_quiet_hours": False,
        "quiet_start_min": 1380,
        "quiet_end_min": 300,
        "usage_date": "",
        "used_seconds": 0,
        "bonus_minutes_today": 0,
        "warned_5m_date": "",
        "warned_1m_date": "",
    }
    for key, val in defaults.items():
        if key not in cfg:
            cfg[key] = list(val) if isinstance(val, list) else val
            modified = True

    if cfg.get("mode") not in VALID_MODES:
        cfg["mode"] = "off"
        modified = True

    for bool_key in (
        "block_steam",
        "block_epic",
        "block_during_focus",
        "block_prayer_buffer",
        "block_quiet_hours",
    ):
        if not isinstance(cfg.get(bool_key), bool):
            cfg[bool_key] = bool(defaults[bool_key])
            modified = True

    cleaned_kw = _clean_custom_keywords(cfg.get("custom_keywords"))
    if cfg.get("custom_keywords") != cleaned_kw:
        cfg["custom_keywords"] = cleaned_kw
        modified = True

    int_bounds: dict[str, tuple[int, int, int]] = {
        "daily_budget_min": (60, 0, 480),
        "prayer_before_min": (15, 0, 120),
        "prayer_after_min": (10, 0, 120),
        "quiet_start_min": (1380, 0, 1439),
        "quiet_end_min": (300, 0, 1439),
        "used_seconds": (0, 0, 86400 * 7),
        "bonus_minutes_today": (0, 0, 1440),
    }
    for int_key, (default_val, lo, hi) in int_bounds.items():
        clamped = _clamp_int(cfg.get(int_key, default_val), default_val, lo, hi)
        if cfg.get(int_key) != clamped:
            cfg[int_key] = clamped
            modified = True

    for str_key in ("usage_date", "warned_5m_date", "warned_1m_date"):
        if not isinstance(cfg.get(str_key), str):
            cfg[str_key] = ""
            modified = True

    return modified


# ---------------------------------------------------------------------------
# 3. Pure Policy & Accounting Helpers
# ---------------------------------------------------------------------------

def reset_daily_usage_if_needed(cfg: dict, today_iso: str) -> bool:
    """Reset daily accounting fields when `usage_date != today_iso`."""
    if cfg.get("usage_date") == today_iso:
        return False
    cfg["usage_date"] = today_iso
    cfg["used_seconds"] = 0
    cfg["bonus_minutes_today"] = 0
    cfg["warned_5m_date"] = ""
    cfg["warned_1m_date"] = ""
    return True


def is_in_prayer_buffer(
    now_min: int,
    prayers: dict[str, int],
    before_min: int = 15,
    after_min: int = 10,
) -> tuple[bool, str]:
    """Return `(in_buffer, prayer_name)` across the 5 obligatory prayers.

    Handles midnight wrap-around using shortest signed modular distance.
    """
    before = max(0, int(before_min))
    after = max(0, int(after_min))
    if before == 0 and after == 0:
        return (False, "")

    now_mod = int(now_min) % 1440
    for prayer_name in PRAYER_NAMES:
        raw_p = prayers.get(prayer_name)
        if raw_p is None:
            continue
        p_mod = int(raw_p) % 1440
        diff = (now_mod - p_mod + 720) % 1440 - 720
        if -before <= diff < after:
            return (True, prayer_name)
    return (False, "")


def is_in_quiet_hours(now_min: int, start_min: int, end_min: int) -> bool:
    """Return True if `now_min` falls inside `[start_min, end_min)` modulo 1440."""
    now_mod = int(now_min) % 1440
    start_mod = int(start_min) % 1440
    end_mod = int(end_min) % 1440
    if start_mod == end_mod:
        return False
    if start_mod < end_mod:
        return start_mod <= now_mod < end_mod
    return now_mod >= start_mod or now_mod < end_mod


@dataclass(frozen=True)
class GamePolicyDecision:
    should_block: bool
    reason: str
    remaining_sec: int
    budget_sec: int


def evaluate_game_policy(
    cfg: dict,
    *,
    now_dt: datetime,
    prayers: dict[str, int] | None = None,
    focus_lock_active: bool = False,
) -> GamePolicyDecision:
    """Evaluate whether games should currently be blocked under `cfg`."""
    budget_min = max(0, int(cfg.get("daily_budget_min", 60))) + max(
        0, int(cfg.get("bonus_minutes_today", 0))
    )
    budget_sec = budget_min * 60
    used_sec = max(0, int(cfg.get("used_seconds", 0)))
    remaining_sec = max(0, budget_sec - used_sec)

    mode = cfg.get("mode", "off")
    if mode == "off":
        return GamePolicyDecision(False, "off", remaining_sec, budget_sec)
    if mode == "hard_block":
        return GamePolicyDecision(True, "hard_block", remaining_sec, budget_sec)

    now_min = now_dt.hour * 60 + now_dt.minute
    if bool(cfg.get("block_during_focus", True)) and focus_lock_active:
        return GamePolicyDecision(True, "focus_lock", remaining_sec, budget_sec)

    if bool(cfg.get("block_prayer_buffer", True)) and prayers:
        in_prayer, prayer_name = is_in_prayer_buffer(
            now_min,
            prayers,
            before_min=int(cfg.get("prayer_before_min", 15)),
            after_min=int(cfg.get("prayer_after_min", 10)),
        )
        if in_prayer:
            return GamePolicyDecision(
                True, f"prayer_buffer:{prayer_name}", remaining_sec, budget_sec
            )

    if bool(cfg.get("block_quiet_hours", False)):
        if is_in_quiet_hours(
            now_min,
            int(cfg.get("quiet_start_min", 1380)),
            int(cfg.get("quiet_end_min", 300)),
        ):
            return GamePolicyDecision(True, "quiet_hours", remaining_sec, budget_sec)

    if remaining_sec <= 0:
        return GamePolicyDecision(True, "budget_exhausted", 0, budget_sec)

    return GamePolicyDecision(False, "allowed", remaining_sec, budget_sec)


def terminate_game_processes(
    matches: list[dict],
    *,
    run_cmd: Callable[..., object] | None = None,
    kill_fn: Callable[[int, int], None] | None = None,
    schedule_sigkill_fn: Callable[[list[int], int], None] | None = None,
    is_windows: bool | None = None,
) -> list[str]:
    """Terminate matched game processes (taskkill on Windows; Flatpak + SIGTERM/SIGKILL on Linux).

    `schedule_sigkill_fn`, when provided, is called with `(surviving_pids, 3000)`.
    """
    if not matches:
        return []

    exec_cmd = subprocess.run if run_cmd is None else run_cmd
    actions: list[str] = []
    use_win = IS_WINDOWS if is_windows is None else bool(is_windows)

    if use_win:
        seen_images: set[str] = set()
        for match in matches:
            comm = str(match.get("comm") or "").strip()
            if not comm:
                continue
            key = comm.lower()
            if key in seen_images:
                continue
            if _is_allowlisted_exec(key) or key in ALLOWLIST_MIQAT_SCRIPTS:
                continue
            seen_images.add(key)
            exe_name = comm if key.endswith(".exe") else comm
            try:
                exec_cmd(
                    ["taskkill", "/F", "/IM", exe_name],
                    capture_output=True,
                    text=True,
                    timeout=5,
                    check=False,
                    **get_subprocess_kwargs("win32"),
                )
                actions.append(f"taskkill /F /IM {exe_name}")
            except (OSError, subprocess.SubprocessError) as exc:
                actions.append(f"taskkill /F /IM {exe_name} failed: {exc}")
        return actions

    send_kill = os.kill if kill_fn is None else kill_fn

    seen_flatpaks: set[str] = set()
    for match in matches:
        fid = match.get("flatpak_id")
        if isinstance(fid, str) and fid and fid not in seen_flatpaks:
            seen_flatpaks.add(fid)
            try:
                exec_cmd(
                    ["flatpak", "kill", fid],
                    capture_output=True,
                    text=True,
                    timeout=5,
                    check=False,
                )
                actions.append(f"flatpak kill {fid}")
            except (OSError, subprocess.SubprocessError) as exc:
                actions.append(f"flatpak kill {fid} failed: {exc}")

    seen_pids: set[int] = set()
    surviving_pids: list[int] = []
    for match in matches:
        raw_pid = match.get("pid")
        if not isinstance(raw_pid, int) or raw_pid <= 2 or raw_pid in seen_pids:
            continue
        seen_pids.add(raw_pid)
        label = str(match.get("label") or match.get("comm") or raw_pid)
        try:
            send_kill(raw_pid, signal.SIGTERM)
            actions.append(f"SIGTERM pid={raw_pid} ({label})")
            surviving_pids.append(raw_pid)
        except ProcessLookupError:
            actions.append(f"already exited pid={raw_pid} ({label})")
        except PermissionError:
            actions.append(f"permission denied pid={raw_pid} ({label})")
        except OSError as exc:
            actions.append(f"SIGTERM failed pid={raw_pid} ({label}): {exc}")

    if surviving_pids and schedule_sigkill_fn is not None:
        schedule_sigkill_fn(surviving_pids, 3000)
        actions.append(f"scheduled SIGKILL in 3000ms for {len(surviving_pids)} pid(s)")

    return actions


def _format_reason_text(reason: str) -> str:
    if reason == "hard_block":
        return "Hard Block active"
    if reason == "focus_lock":
        return "Focus Lock active"
    if reason == "quiet_hours":
        return "Quiet Hours active"
    if reason == "budget_exhausted":
        return "Daily gaming budget exhausted"
    if reason.startswith("prayer_buffer:"):
        prayer_name = reason.split(":", 1)[1]
        if get_anchor_mode() == "prayer":
            return f"Prayer buffer active ({prayer_name})"
        return tr("gg_reason_anchor_buffer", anchor=tr_anchor(prayer_name))
    if reason == "off":
        return "Off"
    return "Allowed"


def _fmt_mm_ss(total_sec: int) -> str:
    sec = max(0, int(total_sec))
    mins, rem = divmod(sec, 60)
    return f"{mins}:{rem:02d}"


def _build_badge(
    cfg: dict,
    decision: GamePolicyDecision,
    matches: list[dict],
) -> tuple[str, str]:
    """Return `(badge_text, badge_tone)` where tone is muted|ok|warn|danger."""
    mode = cfg.get("mode", "off")
    if mode == "off":
        return ("Off", "muted")

    if matches:
        first_label = str(matches[0].get("label") or matches[0].get("comm") or "game")
        extra = f" (+{len(matches) - 1})" if len(matches) > 1 else ""
        if decision.should_block:
            return (f"Blocked: {first_label}{extra}", "danger")
        return (f"Running: {first_label}{extra}", "warn")

    if mode == "hard_block":
        return ("Hard Block", "danger")

    used_min = int(cfg.get("used_seconds", 0)) // 60
    budget_min = decision.budget_sec // 60
    if decision.should_block:
        tone = "danger" if decision.reason == "budget_exhausted" else "warn"
        if decision.reason == "budget_exhausted":
            return (f"Budget: {used_min} / {budget_min} min (Exhausted)", tone)
        return (f"Blocked: {_format_reason_text(decision.reason)}", tone)

    tone = "warn" if decision.remaining_sec <= 300 else "ok"
    return (f"Budget: {used_min} / {budget_min} min", tone)


# ---------------------------------------------------------------------------
# 4. Controller (QObject + QTimer, zero QThreads)
# ---------------------------------------------------------------------------

class GameGuardController(QObject):
    """Polls `/proc`, tracks daily gaming usage, and enforces Game Guard policy."""

    status_changed = pyqtSignal(dict)

    def __init__(
        self,
        data: dict,
        on_save: Callable[[], None],
        context_provider: Callable[[], dict] | None = None,
        notify_fn: Callable[[str, str], None] | None = None,
        poll_interval_ms: int = 3000,
        parent: QObject | None = None,
    ) -> None:
        super().__init__(parent)
        self._data = data
        self._on_save = on_save
        self._context_provider = context_provider
        self._notify_fn = notify_fn
        self._poll_interval_ms = max(500, int(poll_interval_ms))

        if ensure_game_guard_config(self._data):
            self._safe_save()

        self._last_monotonic: float = time.monotonic()
        self._elapsed_accum: float = 0.0
        self._unsaved_elapsed: float = 0.0
        self._last_block_notify_mono: float = 0.0
        self._last_block_notify_reason: str = ""
        self._last_status: dict = {}
        self._sigkill_timers: list[QTimer] = []

        self._poll_timer = QTimer(self)
        self._poll_timer.setInterval(self._poll_interval_ms)
        self._poll_timer.timeout.connect(self.evaluate_now)

        self._sync_timer_state()
        self.evaluate_now()

    @property
    def cfg(self) -> dict:
        ensure_game_guard_config(self._data)
        return self._data["game_guard"]

    @property
    def last_status(self) -> dict:
        return dict(self._last_status)

    def _safe_save(self) -> None:
        try:
            self._on_save()
        except Exception:
            pass

    def _safe_notify(self, title: str, body: str) -> None:
        if self._notify_fn is None:
            return
        try:
            self._notify_fn(title, body)
        except Exception:
            pass

    def _read_context(self) -> tuple[dict[str, int] | None, bool]:
        if self._context_provider is None:
            return (None, False)
        try:
            ctx = self._context_provider() or {}
        except Exception:
            return (None, False)
        prayers = ctx.get("prayers")
        if not isinstance(prayers, dict):
            prayers = None
        focus_active = bool(ctx.get("focus_lock_active", False))
        return (prayers, focus_active)

    def _sync_timer_state(self) -> None:
        if self.cfg.get("mode", "off") == "off":
            if self._poll_timer.isActive():
                self._poll_timer.stop()
        else:
            if not self._poll_timer.isActive():
                self._last_monotonic = time.monotonic()
                self._poll_timer.start()

    def _schedule_sigkill(self, pids: list[int], delay_ms: int = 3000) -> None:
        if not pids:
            return
        target_pids = list(pids)
        timer = QTimer(self)
        timer.setSingleShot(True)

        def _escalate() -> None:
            if timer in self._sigkill_timers:
                self._sigkill_timers.remove(timer)
            timer.deleteLater()
            for pid in target_pids:
                try:
                    os.kill(pid, 0)
                except ProcessLookupError:
                    continue
                except PermissionError:
                    continue
                except OSError:
                    continue
                try:
                    os.kill(pid, getattr(signal, "SIGKILL", signal.SIGTERM))
                except (ProcessLookupError, PermissionError, OSError):
                    continue

        timer.timeout.connect(_escalate)
        self._sigkill_timers.append(timer)
        timer.start(max(0, int(delay_ms)))

    def dry_run_scan(self) -> list[dict]:
        """Run `/proc` detection without terminating any process."""
        return scan_game_processes(self.cfg)

    def evaluate_now(self) -> dict:
        """Evaluate policy, update daily usage accounting, enforce blocks, and emit status."""
        cfg = self.cfg
        now_dt = datetime.now()
        today_iso = now_dt.date().isoformat()
        now_mono = time.monotonic()
        delta = max(0.0, min(10.0, now_mono - self._last_monotonic))
        self._last_monotonic = now_mono

        dirty = False
        if reset_daily_usage_if_needed(cfg, today_iso):
            self._elapsed_accum = 0.0
            self._unsaved_elapsed = 0.0
            dirty = True

        prayers, focus_active = self._read_context()
        mode = cfg.get("mode", "off")

        if mode == "off":
            matches: list[dict] = []
        else:
            matches = scan_game_processes(cfg)

        decision = evaluate_game_policy(
            cfg,
            now_dt=now_dt,
            prayers=prayers,
            focus_lock_active=focus_active,
        )

        # Track usage while running & unblocked in schedule_and_budget mode.
        if mode == "schedule_and_budget" and matches and not decision.should_block:
            self._elapsed_accum += delta
            whole_sec = int(self._elapsed_accum)
            if whole_sec > 0:
                self._elapsed_accum -= whole_sec
                cfg["used_seconds"] = int(cfg.get("used_seconds", 0)) + whole_sec
                self._unsaved_elapsed += whole_sec
                if self._unsaved_elapsed >= 15.0:
                    dirty = True
                    self._unsaved_elapsed = 0.0
                decision = evaluate_game_policy(
                    cfg,
                    now_dt=now_dt,
                    prayers=prayers,
                    focus_lock_active=focus_active,
                )

            # One-shot daily warnings at <= 5m and <= 1m remaining.
            if not decision.should_block:
                if decision.remaining_sec <= 60 and cfg.get("warned_1m_date") != today_iso:
                    cfg["warned_1m_date"] = today_iso
                    cfg["warned_5m_date"] = today_iso
                    dirty = True
                    self._safe_notify(
                        "Game Guard — 1 Minute Left",
                        f"Your daily gaming budget has {_fmt_mm_ss(decision.remaining_sec)} remaining.",
                    )
                elif decision.remaining_sec <= 300 and cfg.get("warned_5m_date") != today_iso:
                    cfg["warned_5m_date"] = today_iso
                    dirty = True
                    self._safe_notify(
                        "Game Guard — 5 Minutes Left",
                        f"Your daily gaming budget has {_fmt_mm_ss(decision.remaining_sec)} remaining.",
                    )

        # Enforce termination when blocked and matches exist.
        actions: list[str] = []
        if decision.should_block and matches:
            actions = terminate_game_processes(
                matches,
                schedule_sigkill_fn=self._schedule_sigkill,
            )
            should_notify = (
                decision.reason != self._last_block_notify_reason
                or (now_mono - self._last_block_notify_mono) >= 30.0
            )
            if should_notify:
                self._last_block_notify_mono = now_mono
                self._last_block_notify_reason = decision.reason
                labels = ", ".join(
                    dict.fromkeys(str(m.get("label") or m.get("comm")) for m in matches)
                )
                self._safe_notify(
                    "Game Guard — Blocked",
                    f"Closed {labels} ({_format_reason_text(decision.reason)}).",
                )
            dirty = True

        if dirty:
            self._unsaved_elapsed = 0.0
            self._safe_save()

        badge_text, badge_tone = _build_badge(cfg, decision, matches)
        status = {
            "mode": mode,
            "should_block": decision.should_block,
            "reason": decision.reason,
            "reason_text": _format_reason_text(decision.reason),
            "used_seconds": int(cfg.get("used_seconds", 0)),
            "budget_sec": decision.budget_sec,
            "remaining_sec": decision.remaining_sec,
            "bonus_minutes_today": int(cfg.get("bonus_minutes_today", 0)),
            "running_games": matches,
            "actions": actions,
            "badge_text": badge_text,
            "badge_tone": badge_tone,
        }
        self._last_status = status
        self.status_changed.emit(dict(status))
        return dict(status)

    def add_bonus_minutes(self, minutes: int = 15) -> None:
        cfg = self.cfg
        add_min = max(1, int(minutes))
        today_iso = datetime.now().date().isoformat()
        reset_daily_usage_if_needed(cfg, today_iso)
        cfg["bonus_minutes_today"] = int(cfg.get("bonus_minutes_today", 0)) + add_min
        # Re-arm warnings if new remaining time crosses back above thresholds.
        budget_sec = (
            int(cfg.get("daily_budget_min", 60)) + int(cfg.get("bonus_minutes_today", 0))
        ) * 60
        remaining_sec = max(0, budget_sec - int(cfg.get("used_seconds", 0)))
        if remaining_sec > 300:
            cfg["warned_5m_date"] = ""
        if remaining_sec > 60:
            cfg["warned_1m_date"] = ""
        self._safe_save()
        self.evaluate_now()

    def reset_today_usage(self) -> None:
        cfg = self.cfg
        today_iso = datetime.now().date().isoformat()
        cfg["usage_date"] = today_iso
        cfg["used_seconds"] = 0
        cfg["bonus_minutes_today"] = 0
        cfg["warned_5m_date"] = ""
        cfg["warned_1m_date"] = ""
        self._elapsed_accum = 0.0
        self._unsaved_elapsed = 0.0
        self._last_block_notify_reason = ""
        self._safe_save()
        self.evaluate_now()

    def notify_config_changed(self) -> None:
        ensure_game_guard_config(self._data)
        self._last_block_notify_reason = ""
        self._sync_timer_state()
        self._safe_save()
        self.evaluate_now()

    def shutdown(self) -> None:
        if self._poll_timer.isActive():
            self._poll_timer.stop()
        for timer in list(self._sigkill_timers):
            try:
                timer.stop()
                timer.deleteLater()
            except RuntimeError:
                pass
        self._sigkill_timers.clear()
        if self._unsaved_elapsed > 0:
            self._unsaved_elapsed = 0.0
            self._safe_save()


# ---------------------------------------------------------------------------
# 5. UI Card Widget
# ---------------------------------------------------------------------------

def _badge_style(tone: str, theme_id: str | None = None) -> str:
    t = get_theme(theme_id)
    if tone == "ok":
        return (
            f"background-color: {t['floating_bg']}; color: {t['ok_text']}; "
            f"border: 1px solid {t['accent_border']}; "
            "border-radius: 10px; padding: 3px 10px; font-size: 11px; font-weight: 700;"
        )
    if tone == "warn":
        return (
            f"background-color: {t['warning_soft']}; color: {t['warning_text']}; "
            f"border: 1px solid {t['warning']}; "
            "border-radius: 10px; padding: 3px 10px; font-size: 11px; font-weight: 700;"
        )
    if tone == "danger":
        return (
            f"background-color: {t['danger_soft']}; color: {t['danger_text']}; "
            f"border: 1px solid {t['danger']}; "
            "border-radius: 10px; padding: 3px 10px; font-size: 11px; font-weight: 700;"
        )
    return (
        f"background-color: {t['surface']}; color: {t['text_secondary']}; "
        f"border: 1px solid {t['border']}; "
        "border-radius: 10px; padding: 3px 10px; font-size: 11px; font-weight: 700;"
    )


class GameGuardCard(QFrame):
    """Dark-slate card for configuring and monitoring Miqat's Game Guard."""

    def __init__(
        self,
        controller: GameGuardController,
        confirm_weaken_fn: Callable[[str], bool],
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self._controller = controller
        self._confirm_weaken = confirm_weaken_fn
        self._last_mode: str = str(self._controller.cfg.get("mode", "off"))
        self._last_budget: int = int(self._controller.cfg.get("daily_budget_min", 60))

        self.setObjectName("card")
        self._build_ui()
        self.sync_from_config()
        self._update_status_badge(self._controller.last_status)
        self._controller.status_changed.connect(self._update_status_badge)

    def _build_ui(self) -> None:
        lay = QVBoxLayout(self)
        lay.setContentsMargins(14, 12, 14, 12)
        lay.setSpacing(10)

        # Header row
        header = QHBoxLayout()
        header.setSpacing(8)
        self._lbl_title = QLabel(tr("gg_card_title"))
        self._lbl_title.setStyleSheet("font-weight: 800; color: #E6C252; font-size: 14px;")
        header.addWidget(self._lbl_title, 1)

        self.lbl_status_badge = QLabel(tr("gg_badge_off"))
        self.lbl_status_badge.setStyleSheet(_badge_style("muted"))
        header.addWidget(self.lbl_status_badge)
        lay.addLayout(header)

        self._lbl_subtitle = QLabel(tr("gg_subtitle"))
        self._lbl_subtitle.setWordWrap(True)
        self._lbl_subtitle.setStyleSheet("color: #94a3b8; font-size: 12px;")
        lay.addWidget(self._lbl_subtitle)

        # Mode & budget row
        grid = QGridLayout()
        grid.setHorizontalSpacing(12)
        grid.setVerticalSpacing(8)

        self._lbl_mode = QLabel(tr("gg_lbl_mode"))
        grid.addWidget(self._lbl_mode, 0, 0)
        self.cmb_mode = QComboBox()
        self.cmb_mode.addItem(tr("gg_mode_off"), "off")
        self.cmb_mode.addItem(tr("gg_mode_hard"), "hard_block")
        self.cmb_mode.addItem(tr("gg_mode_budget"), "schedule_and_budget")
        self.cmb_mode.currentIndexChanged.connect(self._on_mode_changed)
        grid.addWidget(self.cmb_mode, 0, 1)

        self._lbl_budget = QLabel(tr("gg_lbl_budget"))
        grid.addWidget(self._lbl_budget, 0, 2)
        self.sp_budget = QSpinBox()
        self.sp_budget.setRange(0, 480)
        self.sp_budget.setSuffix(tr("min_suffix"))
        self.sp_budget.valueChanged.connect(self._on_budget_changed)
        grid.addWidget(self.sp_budget, 0, 3)

        lay.addLayout(grid)

        # Launcher toggles
        launchers_row = QHBoxLayout()
        launchers_row.setSpacing(16)
        self.chk_steam = QCheckBox(tr("gg_chk_steam"))
        self.chk_steam.toggled.connect(
            lambda checked: self._on_guard_checkbox_toggled(
                self.chk_steam, "block_steam", checked, "Disable Steam blocking"
            )
        )
        self.chk_epic = QCheckBox(tr("gg_chk_epic"))
        self.chk_epic.toggled.connect(
            lambda checked: self._on_guard_checkbox_toggled(
                self.chk_epic, "block_epic", checked, "Disable Epic/Heroic blocking"
            )
        )
        launchers_row.addWidget(self.chk_steam)
        launchers_row.addWidget(self.chk_epic)
        launchers_row.addStretch()
        lay.addLayout(launchers_row)

        # Schedule rules
        rules_row = QHBoxLayout()
        rules_row.setSpacing(16)
        self.chk_focus = QCheckBox(tr("gg_chk_focus"))
        self.chk_focus.toggled.connect(
            lambda checked: self._on_guard_checkbox_toggled(
                self.chk_focus, "block_during_focus", checked, "Allow games during Focus Lock"
            )
        )
        self.chk_prayer = QCheckBox(
            tr("gg_chk_prayer") if get_anchor_mode() == "prayer" else tr("gg_chk_anchor_buffer")
        )
        self.chk_prayer.toggled.connect(
            lambda checked: self._on_guard_checkbox_toggled(
                self.chk_prayer, "block_prayer_buffer", checked, "Disable Prayer Buffer game blocking"
            )
        )
        self.chk_quiet = QCheckBox(tr("gg_chk_quiet"))
        self.chk_quiet.toggled.connect(
            lambda checked: self._on_guard_checkbox_toggled(
                self.chk_quiet, "block_quiet_hours", checked, "Disable Quiet Hours game blocking"
            )
        )
        rules_row.addWidget(self.chk_focus)
        rules_row.addWidget(self.chk_prayer)
        rules_row.addWidget(self.chk_quiet)
        rules_row.addStretch()
        lay.addLayout(rules_row)

        # Custom keywords
        self._lbl_custom = QLabel(tr("gg_lbl_keywords"))
        self._lbl_custom.setStyleSheet("color: #cbd5e1; font-size: 12px;")
        lay.addWidget(self._lbl_custom)

        custom_row = QHBoxLayout()
        custom_row.setSpacing(8)
        self.txt_custom_games = QLineEdit()
        self.txt_custom_games.setPlaceholderText(tr("gg_ph_keywords"))
        self.txt_custom_games.returnPressed.connect(self._on_save_custom_clicked)
        self.btn_save_custom = QPushButton(tr("gg_btn_save_kw"))
        self.btn_save_custom.clicked.connect(self._on_save_custom_clicked)
        custom_row.addWidget(self.txt_custom_games, 1)
        custom_row.addWidget(self.btn_save_custom)
        lay.addLayout(custom_row)

        # Live budget / status detail line
        self.lbl_usage_detail = QLabel("")
        self.lbl_usage_detail.setStyleSheet("color: #94a3b8; font-size: 12px;")
        lay.addWidget(self.lbl_usage_detail)

        # Action buttons
        btn_row = QHBoxLayout()
        btn_row.setSpacing(8)
        self.btn_dry_run = QPushButton(tr("gg_btn_dry_run"))
        self.btn_dry_run.clicked.connect(self._on_dry_run_clicked)
        self.btn_extend_15m = QPushButton(tr("btn_extend_15m"))
        self.btn_extend_15m.clicked.connect(self._on_extend_clicked)
        self.btn_reset_usage = QPushButton(tr("btn_reset_today"))
        self.btn_reset_usage.clicked.connect(self._on_reset_clicked)
        btn_row.addWidget(self.btn_dry_run)
        btn_row.addWidget(self.btn_extend_15m)
        btn_row.addWidget(self.btn_reset_usage)
        btn_row.addStretch()
        lay.addLayout(btn_row)

        # Inline dry-run results banner
        self.dry_run_banner = QFrame()
        self.dry_run_banner.setObjectName("gameGuardDryRunBanner")
        self.dry_run_banner.setStyleSheet(
            "QFrame#gameGuardDryRunBanner { background-color: #212A3C; "
            "border: 1px solid rgba(255, 255, 255, 0.08); border-radius: 10px; }"
        )
        dr_lay = QVBoxLayout(self.dry_run_banner)
        dr_lay.setContentsMargins(10, 7, 10, 7)
        self.lbl_dry_run = QLabel("")
        self.lbl_dry_run.setWordWrap(True)
        self.lbl_dry_run.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self.lbl_dry_run.setStyleSheet(
            "color: #cbd5e1; font-size: 12px; border: none; background: transparent;"
        )
        dr_lay.addWidget(self.lbl_dry_run)
        self.dry_run_banner.setVisible(False)
        lay.addWidget(self.dry_run_banner)

        self.apply_theme()

    def apply_theme(self, theme_id: str | None = None) -> None:
        t = get_theme(theme_id)
        self._lbl_title.setStyleSheet(f"font-weight: 800; color: {t['primary']}; font-size: 14px;")
        self._lbl_subtitle.setStyleSheet(f"color: {t['text_secondary']}; font-size: 12px;")
        self._lbl_custom.setStyleSheet(f"color: {t['text_secondary']}; font-size: 12px;")
        self.lbl_usage_detail.setStyleSheet(f"color: {t['text_secondary']}; font-size: 12px;")
        self.dry_run_banner.setStyleSheet(
            f"QFrame#gameGuardDryRunBanner {{ background-color: {t['surface']}; "
            f"border: 1px solid {t['border']}; border-radius: 10px; }}"
        )
        self.lbl_dry_run.setStyleSheet(
            f"color: {t['text']}; font-size: 12px; border: none; background: transparent;"
        )
        self._update_status_badge(self._controller.last_status)

    def sync_from_config(self) -> None:
        cfg = self._controller.cfg
        mode = str(cfg.get("mode", "off"))
        budget = int(cfg.get("daily_budget_min", 60))
        self._last_mode = mode
        self._last_budget = budget

        self.cmb_mode.blockSignals(True)
        idx = self.cmb_mode.findData(mode)
        if idx >= 0:
            self.cmb_mode.setCurrentIndex(idx)
        self.cmb_mode.blockSignals(False)

        self.sp_budget.blockSignals(True)
        self.sp_budget.setValue(budget)
        self.sp_budget.blockSignals(False)

        for widget, key, default in (
            (self.chk_steam, "block_steam", True),
            (self.chk_epic, "block_epic", True),
            (self.chk_focus, "block_during_focus", True),
            (self.chk_prayer, "block_prayer_buffer", True),
            (self.chk_quiet, "block_quiet_hours", False),
        ):
            widget.blockSignals(True)
            widget.setChecked(bool(cfg.get(key, default)))
            widget.blockSignals(False)

        keywords = cfg.get("custom_keywords", [])
        self.txt_custom_games.setText(", ".join(keywords) if isinstance(keywords, list) else "")

    def _on_mode_changed(self, _index: int) -> None:
        new_mode = str(self.cmb_mode.currentData() or "off")
        old_mode = self._last_mode
        if new_mode == old_mode:
            return
        if _MODE_RANK.get(new_mode, 0) < _MODE_RANK.get(old_mode, 0):
            label = f"Weaken Game Guard mode ({old_mode} → {new_mode})"
            if not self._confirm_weaken(label):
                self.cmb_mode.blockSignals(True)
                old_idx = self.cmb_mode.findData(old_mode)
                if old_idx >= 0:
                    self.cmb_mode.setCurrentIndex(old_idx)
                self.cmb_mode.blockSignals(False)
                return

        self._last_mode = new_mode
        self._controller.cfg["mode"] = new_mode
        self._controller.notify_config_changed()

    def _on_budget_changed(self, new_val: int) -> None:
        old_val = self._last_budget
        if new_val == old_val:
            return
        if new_val > old_val:
            label = f"Raise daily gaming budget ({old_val} → {new_val} min)"
            if not self._confirm_weaken(label):
                self.sp_budget.blockSignals(True)
                self.sp_budget.setValue(old_val)
                self.sp_budget.blockSignals(False)
                return

        self._last_budget = new_val
        self._controller.cfg["daily_budget_min"] = new_val
        self._controller.notify_config_changed()

    def _on_guard_checkbox_toggled(
        self,
        checkbox: QCheckBox,
        cfg_key: str,
        checked: bool,
        weaken_label: str,
    ) -> None:
        cfg = self._controller.cfg
        if not checked and cfg.get("mode", "off") != "off":
            if not self._confirm_weaken(weaken_label):
                checkbox.blockSignals(True)
                checkbox.setChecked(True)
                checkbox.blockSignals(False)
                return
        cfg[cfg_key] = bool(checked)
        self._controller.notify_config_changed()

    def _on_save_custom_clicked(self) -> None:
        cfg = self._controller.cfg
        old_keywords = _clean_custom_keywords(cfg.get("custom_keywords", []))
        raw_parts = [p.strip() for p in self.txt_custom_games.text().split(",")]
        new_keywords = _clean_custom_keywords(raw_parts)

        old_lower = {k.lower() for k in old_keywords}
        new_lower = {k.lower() for k in new_keywords}
        removed = old_lower - new_lower
        if removed and cfg.get("mode", "off") != "off":
            if not self._confirm_weaken("Remove custom Game Guard keyword(s)"):
                self.txt_custom_games.setText(", ".join(old_keywords))
                return

        cfg["custom_keywords"] = new_keywords
        self.txt_custom_games.setText(", ".join(new_keywords))
        self._controller.notify_config_changed()

    def _on_dry_run_clicked(self) -> None:
        matches = self._controller.dry_run_scan()
        self.dry_run_banner.setVisible(True)
        if not matches:
            self.lbl_dry_run.setText(tr("gg_dry_run_none"))
            return
        lines = []
        for match in matches:
            fp = f" [flatpak: {match['flatpak_id']}]" if match.get("flatpak_id") else ""
            lines.append(
                f"• PID {match['pid']} — {match['label']} ({match['category']}){fp} — comm={match['comm']}"
            )
        self.lbl_dry_run.setText(tr("gg_dry_run_found", count=len(matches), lines="\n".join(lines)))

    def _on_extend_clicked(self) -> None:
        if not self._confirm_weaken(tr("btn_extend_15m")):
            return
        self._controller.add_bonus_minutes(15)

    def _on_reset_clicked(self) -> None:
        if not self._confirm_weaken(tr("btn_reset_today")):
            return
        self._controller.reset_today_usage()

    def retranslate(self) -> None:
        self._lbl_title.setText(tr("gg_card_title"))
        self._lbl_subtitle.setText(tr("gg_subtitle"))
        self._lbl_mode.setText(tr("gg_lbl_mode"))
        self._lbl_budget.setText(tr("gg_lbl_budget"))
        self.sp_budget.setSuffix(tr("min_suffix"))
        self.cmb_mode.blockSignals(True)
        for i, key in enumerate(("gg_mode_off", "gg_mode_hard", "gg_mode_budget")):
            self.cmb_mode.setItemText(i, tr(key))
        self.cmb_mode.blockSignals(False)
        self.chk_steam.setText(tr("gg_chk_steam"))
        self.chk_epic.setText(tr("gg_chk_epic"))
        self.chk_focus.setText(tr("gg_chk_focus"))
        self.chk_prayer.setText(
            tr("gg_chk_prayer") if get_anchor_mode() == "prayer" else tr("gg_chk_anchor_buffer")
        )
        self.chk_quiet.setText(tr("gg_chk_quiet"))
        self._lbl_custom.setText(tr("gg_lbl_keywords"))
        self.txt_custom_games.setPlaceholderText(tr("gg_ph_keywords"))
        self.btn_save_custom.setText(tr("gg_btn_save_kw"))
        self.btn_dry_run.setText(tr("gg_btn_dry_run"))
        self.btn_extend_15m.setText(tr("btn_extend_15m"))
        self.btn_reset_usage.setText(tr("btn_reset_today"))
        self._update_status_badge(self._controller.last_status)

    def _update_status_badge(self, status: dict) -> None:
        if not status:
            return
        tone = str(status.get("badge_tone", "muted"))
        mode = str(status.get("mode", "off"))
        used_sec = int(status.get("used_seconds", 0))
        budget_sec = int(status.get("budget_sec", 0))
        remaining_sec = int(status.get("remaining_sec", 0))
        if mode == "off":
            badge_txt = tr("gg_badge_off")
        elif status.get("should_block"):
            badge_txt = tr("gg_badge_blocked")
        elif status.get("active_matches"):
            badge_txt = tr("gg_badge_running", count=len(status["active_matches"]))
        else:
            badge_txt = tr("gg_badge_active", used=used_sec // 60, budget=budget_sec // 60)
        self.lbl_status_badge.setText(badge_txt)
        self.lbl_status_badge.setStyleSheet(_badge_style(tone))

        if mode == "off":
            self.lbl_usage_detail.setText(tr("bento_gg_paused"))
        elif mode == "hard_block":
            self.lbl_usage_detail.setText(tr("bento_gg_hard"))
        else:
            self.lbl_usage_detail.setText(
                tr("gg_usage_detail", used=used_sec // 60, budget=budget_sec // 60, rem=remaining_sec // 60)
            )
