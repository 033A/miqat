#!/usr/bin/env python3
"""Cross-platform path, subprocess, audio, autostart, and watchdog helpers for Miqat.

Zero third-party dependencies (Python stdlib only). Keeps all Linux behavior unchanged
while adding native Windows support (%APPDATA%\\Miqat, CREATE_NO_WINDOW, winsound,
HKCU Run autostart, and schtasks watchdog).
"""

from __future__ import annotations

import os
import subprocess
import sys
from collections.abc import Callable, Mapping
from pathlib import Path

IS_WINDOWS: bool = sys.platform == "win32"
WINDOWS_AUTOSTART_KEY = r"HKCU\Software\Microsoft\Windows\CurrentVersion\Run"
WINDOWS_AUTOSTART_VALUE = "Miqat"
WINDOWS_WATCHDOG_TASK = "MiqatWatchdog"
CREATE_NO_WINDOW_FLAG = 0x08000000


def is_frozen() -> bool:
    """Return True when running inside a PyInstaller frozen executable."""
    return bool(getattr(sys, "frozen", False))


def get_bundle_dir() -> Path:
    """Return resource bundle directory (sys._MEIPASS when frozen, else module dir)."""
    if is_frozen():
        meipass = getattr(sys, "_MEIPASS", None)
        if meipass:
            return Path(meipass)
    return Path(__file__).resolve().parent


def get_data_dir(
    platform_override: str | None = None,
    env: Mapping[str, str] | None = None,
    home: Path | None = None,
) -> Path:
    """Return per-user Miqat data directory (Linux unchanged, Windows uses %APPDATA%\\Miqat)."""
    plat = platform_override if platform_override is not None else sys.platform
    env_map = env if env is not None else os.environ
    base_home = Path(home) if home is not None else Path.home()
    if plat == "win32":
        appdata = str(env_map.get("APPDATA") or "").strip()
        if appdata:
            return Path(appdata) / "Miqat"
        return base_home / "AppData" / "Roaming" / "Miqat"
    return base_home / ".local" / "share" / "miqat"


def get_hosts_path(
    platform_override: str | None = None,
    env: Mapping[str, str] | None = None,
) -> Path:
    """Return system hosts file path for the target OS."""
    plat = platform_override if platform_override is not None else sys.platform
    env_map = env if env is not None else os.environ
    if plat == "win32":
        sysroot = str(env_map.get("SystemRoot") or r"C:\Windows").strip()
        return Path(sysroot) / "System32" / "drivers" / "etc" / "hosts"
    return Path("/etc/hosts")


def get_subprocess_kwargs(platform_override: str | None = None) -> dict:
    """Return subprocess keyword args hiding console windows on Windows."""
    plat = platform_override if platform_override is not None else sys.platform
    if plat == "win32":
        return {"creationflags": getattr(subprocess, "CREATE_NO_WINDOW", CREATE_NO_WINDOW_FLAG)}
    return {}


def safe_chmod(path: Path | str, mode: int, platform_override: str | None = None) -> None:
    """Apply POSIX file permissions only on non-Windows platforms."""
    plat = platform_override if platform_override is not None else sys.platform
    if plat == "win32":
        return
    try:
        os.chmod(path, mode)
    except OSError:
        pass


def get_autostart_command(
    frozen: bool | None = None,
    executable: str | None = None,
    script_path: str | None = None,
    platform_override: str | None = None,
) -> str:
    """Build the command line used for Windows HKCU Run autostart or Scheduled Task."""
    is_frz = is_frozen() if frozen is None else bool(frozen)
    exe = str(executable or sys.executable)
    plat = platform_override if platform_override is not None else sys.platform
    if is_frz:
        return f'"{exe}" --minimized'
    script = str(script_path or (Path(__file__).resolve().parent / "miqat.py"))
    if plat == "win32":
        exe_path = Path(exe)
        if exe_path.name.lower() == "python.exe":
            pythonw = exe_path.with_name("pythonw.exe")
            if pythonw.is_file():
                exe = str(pythonw)
    return f'"{exe}" "{script}" --minimized'


def build_windows_autostart_commands(
    enabled: bool,
    command: str = "",
    value_name: str = WINDOWS_AUTOSTART_VALUE,
) -> list[list[str]]:
    """Build reg.exe commands to add or remove Miqat from HKCU Run."""
    if enabled:
        cmd = command or get_autostart_command(platform_override="win32")
        return [
            [
                "reg",
                "add",
                WINDOWS_AUTOSTART_KEY,
                "/v",
                value_name,
                "/t",
                "REG_SZ",
                "/d",
                cmd,
                "/f",
            ]
        ]
    return [["reg", "delete", WINDOWS_AUTOSTART_KEY, "/v", value_name, "/f"]]


def set_windows_autostart(
    enabled: bool,
    command: str | None = None,
    run_cmd: Callable[..., object] | None = None,
) -> tuple[bool, str]:
    """Enable or disable Windows login autostart under HKCU\\...\\Run."""
    cmd_str = command or get_autostart_command(platform_override="win32")
    if run_cmd is None and IS_WINDOWS:
        try:
            import winreg  # type: ignore[import-not-found]

            subkey = r"Software\Microsoft\Windows\CurrentVersion\Run"
            with winreg.CreateKeyEx(
                winreg.HKEY_CURRENT_USER, subkey, 0, winreg.KEY_SET_VALUE
            ) as key:
                if enabled:
                    winreg.SetValueEx(key, WINDOWS_AUTOSTART_VALUE, 0, winreg.REG_SZ, cmd_str)
                else:
                    try:
                        winreg.DeleteValue(key, WINDOWS_AUTOSTART_VALUE)
                    except FileNotFoundError:
                        pass
            return (True, "Windows autostart enabled." if enabled else "Windows autostart removed.")
        except OSError as exc:
            return (False, f"Windows autostart failed: {exc}")

    exec_cmd = subprocess.run if run_cmd is None else run_cmd
    for cmd in build_windows_autostart_commands(enabled, cmd_str):
        try:
            exec_cmd(cmd, capture_output=True, text=True, timeout=5, check=False, **get_subprocess_kwargs())
        except (OSError, subprocess.SubprocessError) as exc:
            return (False, f"reg.exe failed: {exc}")
    return (True, "Windows autostart enabled." if enabled else "Windows autostart removed.")


def get_windows_autostart_status(run_cmd: Callable[..., object] | None = None) -> bool:
    """Return True if Miqat is registered under HKCU Run."""
    if run_cmd is None and IS_WINDOWS:
        try:
            import winreg  # type: ignore[import-not-found]

            subkey = r"Software\Microsoft\Windows\CurrentVersion\Run"
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, subkey, 0, winreg.KEY_READ) as key:
                winreg.QueryValueEx(key, WINDOWS_AUTOSTART_VALUE)
                return True
        except OSError:
            return False
    return False


def build_windows_watchdog_commands(
    install: bool,
    command: str = "",
    task_name: str = WINDOWS_WATCHDOG_TASK,
) -> list[list[str]]:
    """Build schtasks commands to create or remove the per-user Miqat watchdog task."""
    if install:
        cmd = command or get_autostart_command(platform_override="win32")
        return [
            [
                "schtasks",
                "/Create",
                "/TN",
                task_name,
                "/SC",
                "ONLOGON",
                "/TR",
                cmd,
                "/RL",
                "LIMITED",
                "/F",
            ]
        ]
    return [["schtasks", "/Delete", "/TN", task_name, "/F"]]


def play_wav_async(path: str | Path) -> bool:
    """Play a local WAV file asynchronously without blocking the UI thread."""
    p_str = str(path)
    if IS_WINDOWS:
        try:
            import winsound  # type: ignore[import-not-found]

            winsound.PlaySound(p_str, winsound.SND_FILENAME | winsound.SND_ASYNC)
            return True
        except Exception:
            return False
    for player in (["pw-play", p_str], ["paplay", p_str], ["aplay", "-q", p_str]):
        try:
            subprocess.Popen(player, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            return True
        except FileNotFoundError:
            continue
        except OSError:
            continue
    return False
