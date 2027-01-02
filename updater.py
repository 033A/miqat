#!/usr/bin/env python3
"""Safe GitHub Releases auto-updater for Miqat.

Uses only the Python standard library and PyQt6.
  - Async release check via GitHub REST API (UpdateChecker QThread)
  - Safe tarball extraction (blocks path traversal, symlinks, special files)
  - Pre-install py_compile verification of every extracted module
  - Backup of installed modules to ~/.local/share/miqat/backups/
  - Atomic replacement via os.replace preserving executable permissions
  - Rollback helper restoring the most recent backup
"""

from __future__ import annotations

import json
import os
import py_compile
import re
import shutil
import tarfile
import tempfile
import urllib.error
import urllib.request
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Callable

from PyQt6.QtCore import Qt, QThread, pyqtSignal
from i18n import tr
from platform_utils import get_data_dir, is_frozen, safe_chmod
from ui_theme import get_theme
from PyQt6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QSizePolicy,
    QWidget,
)

APP_VERSION = "2.3.0"
DEFAULT_GITHUB_REPO = "033A/miqat"

APP_DIR = get_data_dir()
BACKUPS_DIR = APP_DIR / "backups"
BIN_DIR = Path.home() / ".local" / "bin"

MANAGED_MODULES: tuple[str, ...] = (
    "miqat.py",
    "focus_lock.py",
    "scheduler_engine.py",
    "timeline_ui.py",
    "content_blocker.py",
    "miqat-guard-helper.py",
    "updater.py",
    "location_prayer.py",
    "i18n.py",
    "calm_gate.py",
    "bridge_server.py",
    "package_extension.py",
    "game_guard.py",
    "ui_theme.py",
    "platform_utils.py",
)
EXECUTABLE_MODULES: frozenset[str] = frozenset({
    "miqat.py",
    "miqat-guard-helper.py",
    "package_extension.py",
})
AUTO_CHECK_INTERVAL_HOURS = 6

_SEMVER_RE = re.compile(r"^[vV]?(\d+)\.(\d+)(?:\.(\d+))?(?:[-+].*)?$")
_REPO_RE = re.compile(r"^[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+$")


@dataclass(frozen=True)
class ReleaseInfo:
    version: str
    tag_name: str
    notes: str
    html_url: str
    download_url: str
    windows_exe_url: str = ""


# ---------------------------------------------------------------------------
# Pure Helpers (versioning, payload parsing, extraction, install, rollback)
# ---------------------------------------------------------------------------

def parse_version(raw: str) -> tuple[int, int, int]:
    """Parse a semantic version tag like 'v1.2.3' or '1.0.10-rc1' into (major, minor, patch)."""
    if not isinstance(raw, str):
        raise ValueError(f"Invalid version: {raw!r}")
    match = _SEMVER_RE.match(raw.strip())
    if not match:
        raise ValueError(f"Invalid semantic version: {raw!r}")
    major = int(match.group(1))
    minor = int(match.group(2))
    patch = int(match.group(3) or 0)
    return (major, minor, patch)


def normalize_version_str(raw: str) -> str:
    """Return canonical 'X.Y.Z' string for a valid version tag."""
    major, minor, patch = parse_version(raw)
    return f"{major}.{minor}.{patch}"


def is_newer_version(latest: str, current: str = APP_VERSION) -> bool:
    """Return True if semantic version `latest` is strictly newer than `current`."""
    return parse_version(latest) > parse_version(current)


def validate_repo(repo: str) -> str:
    """Validate and clean an 'owner/name' GitHub repository slug."""
    cleaned = str(repo or "").strip().strip("/")
    if not _REPO_RE.match(cleaned):
        raise ValueError(f"Invalid GitHub repository '{repo}'. Expected 'owner/repo'.")
    return cleaned


def parse_release_payload(payload: dict) -> ReleaseInfo:
    """Parse GitHub /releases/latest JSON into a ReleaseInfo dataclass."""
    if not isinstance(payload, dict):
        raise ValueError("Invalid release JSON payload.")
    tag = str(payload.get("tag_name") or "").strip()
    if not tag:
        raise ValueError("Release payload missing 'tag_name'.")
    version = normalize_version_str(tag)
    notes = str(payload.get("body") or "").strip()
    html_url = str(payload.get("html_url") or "").strip()

    download_url = ""
    windows_exe_url = ""
    assets = payload.get("assets")
    if isinstance(assets, list):
        for asset in assets:
            if not isinstance(asset, dict):
                continue
            name = str(asset.get("name") or "").lower()
            url = str(asset.get("browser_download_url") or "").strip()
            if not url:
                continue
            if not download_url and (name.endswith(".tar.gz") or name.endswith(".tgz")):
                download_url = url
            if not windows_exe_url and (name == "miqat.exe" or (name.startswith("miqat") and name.endswith(".exe"))):
                windows_exe_url = url

    if not download_url:
        download_url = str(payload.get("tarball_url") or "").strip()
    if not download_url and not windows_exe_url:
        raise ValueError("Release payload has no downloadable archive URL.")

    return ReleaseInfo(
        version=version,
        tag_name=tag_name if (tag_name := tag) else tag,
        notes=notes,
        html_url=html_url,
        download_url=download_url,
        windows_exe_url=windows_exe_url,
    )


def is_frozen_app() -> bool:
    """Return True when running as a frozen PyInstaller executable."""
    return is_frozen()


def download_windows_exe(
    release: ReleaseInfo,
    dest_dir: Path | None = None,
    current_version: str = APP_VERSION,
    progress_cb: Callable[[str], None] | None = None,
    urlopen_fn: Callable[..., object] | None = None,
) -> Path:
    """Download the Windows release executable atomically without touching data.json."""
    url = str(release.windows_exe_url or "").strip()
    if not url:
        raise ValueError("Release does not include a Miqat.exe Windows asset.")
    out_dir = Path(dest_dir) if dest_dir is not None else (get_data_dir() / "updates")
    out_dir.mkdir(parents=True, exist_ok=True)
    dest = out_dir / f"Miqat-v{release.version}.exe"
    if progress_cb is not None:
        progress_cb(f"Downloading Miqat-v{release.version}.exe...")
    req = urllib.request.Request(
        url,
        headers={
            "Accept": "application/octet-stream",
            "User-Agent": f"Miqat/{current_version}",
        },
    )
    opener = urllib.request.urlopen if urlopen_fn is None else urlopen_fn
    fd, tmp_name = tempfile.mkstemp(prefix=".miqat_exe_", dir=str(out_dir))
    tmp_path = Path(tmp_name)
    try:
        with opener(req, timeout=60) as resp, os.fdopen(fd, "wb") as out_fh:  # type: ignore[attr-defined]
            shutil.copyfileobj(resp, out_fh)
            out_fh.flush()
            os.fsync(out_fh.fileno())
        os.replace(tmp_path, dest)
    finally:
        if tmp_path.exists():
            try:
                tmp_path.unlink()
            except OSError:
                pass
    return dest


def should_auto_check(settings: dict, now: datetime | None = None) -> bool:
    """Return True if startup auto-check is enabled and >= 6h passed since last check."""
    if not isinstance(settings, dict) or not settings.get("auto_check_updates", True):
        return False
    raw = settings.get("last_update_check")
    if not raw or not isinstance(raw, str):
        return True
    try:
        iso = raw[:-1] + "+00:00" if raw.endswith("Z") else raw
        last_dt = datetime.fromisoformat(iso)
    except ValueError:
        return True

    if now is None:
        ref = datetime.now(tz=last_dt.tzinfo) if last_dt.tzinfo is not None else datetime.now()
    elif last_dt.tzinfo is not None and now.tzinfo is None:
        ref = now.astimezone(last_dt.tzinfo)
    elif last_dt.tzinfo is None and now.tzinfo is not None:
        ref = now.replace(tzinfo=None)
    else:
        ref = now

    elapsed_sec = (ref - last_dt).total_seconds()
    return elapsed_sec >= AUTO_CHECK_INTERVAL_HOURS * 3600


def safe_extract_tarball(tar_path: Path, dest_dir: Path) -> None:
    """Safely extract a tar archive, rejecting path traversal, links, and special files."""
    dest_root = dest_dir.resolve()
    dest_root.mkdir(parents=True, exist_ok=True)

    with tarfile.open(tar_path, mode="r:*") as tf:
        members = tf.getmembers()
        for member in members:
            raw_name = member.name
            if not raw_name or "\x00" in raw_name:
                raise RuntimeError(f"Unsafe archive entry name: {raw_name!r}")
            rel = Path(raw_name)
            if rel.is_absolute() or ".." in rel.parts:
                raise RuntimeError(f"Blocked path traversal entry in archive: {raw_name!r}")
            if member.issym() or member.islnk():
                raise RuntimeError(f"Blocked link entry in archive: {raw_name!r}")
            if not (member.isreg() or member.isdir()):
                raise RuntimeError(f"Blocked special entry in archive: {raw_name!r}")

            target = (dest_root / rel).resolve()
            if target != dest_root and dest_root not in target.parents:
                raise RuntimeError(f"Archive entry escapes destination: {raw_name!r}")

        for member in members:
            target = (dest_root / member.name).resolve()
            if member.isdir():
                target.mkdir(parents=True, exist_ok=True)
            else:
                target.parent.mkdir(parents=True, exist_ok=True)
                src_fh = tf.extractfile(member)
                if src_fh is None:
                    continue
                with src_fh, open(target, "wb") as out_fh:
                    shutil.copyfileobj(src_fh, out_fh)


def locate_modules(
    extracted_root: Path,
    module_names: tuple[str, ...] = MANAGED_MODULES,
) -> dict[str, Path]:
    """Find managed Python modules inside an extracted release tree."""
    wanted = set(module_names)
    found: dict[str, Path] = {}
    for candidate in sorted(extracted_root.rglob("*.py")):
        if not candidate.is_file():
            continue
        if candidate.name in wanted and candidate.name not in found:
            found[candidate.name] = candidate
    if not found or "miqat.py" not in found:
        raise RuntimeError(
            "Release archive does not contain required module 'miqat.py'."
        )
    return found


def compile_verify_modules(modules: dict[str, Path], tmp_pyc_dir: Path) -> None:
    """Compile-check every module into tmp_pyc_dir before touching installed files."""
    tmp_pyc_dir.mkdir(parents=True, exist_ok=True)
    for name, src_path in modules.items():
        pyc_path = tmp_pyc_dir / f"{name}.pyc"
        py_compile.compile(str(src_path), cfile=str(pyc_path), doraise=True)


def _atomic_write_bytes(dest: Path, data: bytes, mode: int) -> None:
    """Write bytes atomically into dest.parent with os.replace and explicit mode."""
    dest.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(prefix=".miqat_upd_", dir=str(dest.parent))
    tmp_path = Path(tmp_name)
    try:
        with os.fdopen(fd, "wb") as fh:
            fh.write(data)
            fh.flush()
            os.fsync(fh.fileno())
        safe_chmod(tmp_path, mode)
        os.replace(tmp_path, dest)
    finally:
        if tmp_path.exists():
            try:
                tmp_path.unlink()
            except OSError:
                pass


def install_from_tarball(
    tar_path: Path,
    bin_dir: Path = BIN_DIR,
    backups_dir: Path = BACKUPS_DIR,
    current_version: str = APP_VERSION,
    progress_cb: Callable[[str], None] | None = None,
) -> tuple[list[str], Path]:
    """Verify, back up, and atomically install managed modules from a tarball.

    Never modifies ~/.local/share/miqat/data.json.
    """
    def report(msg: str) -> None:
        if progress_cb is not None:
            progress_cb(msg)

    with tempfile.TemporaryDirectory(prefix="miqat_update_") as work_tmp:
        work_dir = Path(work_tmp)
        extract_dir = work_dir / "extracted"
        pyc_dir = work_dir / "pyc"

        report("Extracting release archive safely...")
        safe_extract_tarball(tar_path, extract_dir)

        report("Locating application modules...")
        modules = locate_modules(extract_dir)

        report(f"Verifying syntax of {len(modules)} module(s)...")
        compile_verify_modules(modules, pyc_dir)

        # Back up currently installed files only after all syntax checks pass
        report(f"Backing up current version (v{current_version})...")
        backups_dir.mkdir(parents=True, exist_ok=True)
        backup_name = f"v{current_version}"
        backup_dir = backups_dir / backup_name
        if backup_dir.exists():
            stamp = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S")
            backup_dir = backups_dir / f"{backup_name}_{stamp}"
        backup_dir.mkdir(parents=True, exist_ok=False)

        backed_up: list[str] = []
        for name in MANAGED_MODULES:
            installed = bin_dir / name
            if installed.is_file():
                shutil.copy2(installed, backup_dir / name)
                backed_up.append(name)

        meta = {
            "version": current_version,
            "created_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
            "files": backed_up,
        }
        (backup_dir / "backup_meta.json").write_text(
            json.dumps(meta, indent=2), encoding="utf-8"
        )

        # Atomically replace each module while preserving executable permissions
        report("Installing updated modules atomically...")
        installed_names: list[str] = []
        for name in sorted(modules.keys()):
            src = modules[name]
            dest = bin_dir / name
            mode = 0o755 if name in EXECUTABLE_MODULES else 0o644
            _atomic_write_bytes(dest, src.read_bytes(), mode)
            installed_names.append(name)

    return installed_names, backup_dir


def _backup_sort_key(backup_dir: Path) -> float:
    meta_path = backup_dir / "backup_meta.json"
    if meta_path.is_file():
        try:
            meta = json.loads(meta_path.read_text(encoding="utf-8"))
            raw = str(meta.get("created_at") or "")
            if raw:
                iso = raw[:-1] + "+00:00" if raw.endswith("Z") else raw
                return datetime.fromisoformat(iso).timestamp()
        except Exception:
            pass
    try:
        return backup_dir.stat().st_mtime
    except OSError:
        return 0.0


def list_backups(backups_dir: Path = BACKUPS_DIR) -> list[Path]:
    """Return valid backup directories sorted newest-first."""
    if not backups_dir.is_dir():
        return []
    dirs: list[Path] = []
    for entry in backups_dir.iterdir():
        if not entry.is_dir():
            continue
        if any(entry.glob("*.py")):
            dirs.append(entry)
    dirs.sort(key=_backup_sort_key, reverse=True)
    return dirs


def has_backup(backups_dir: Path = BACKUPS_DIR) -> bool:
    """Return True if at least one valid rollback backup exists."""
    return len(list_backups(backups_dir)) > 0


def rollback_last_update(
    bin_dir: Path = BIN_DIR,
    backups_dir: Path = BACKUPS_DIR,
) -> tuple[str, list[str]]:
    """Restore the most recent backup into bin_dir atomically.

    Never modifies ~/.local/share/miqat/data.json.
    """
    backups = list_backups(backups_dir)
    if not backups:
        raise FileNotFoundError("No backup found to roll back to.")
    chosen = backups[0]

    to_restore: dict[str, Path] = {}
    for name in MANAGED_MODULES:
        candidate = chosen / name
        if candidate.is_file():
            to_restore[name] = candidate
    if not to_restore:
        raise RuntimeError(f"Backup '{chosen.name}' contains no managed modules.")

    with tempfile.TemporaryDirectory(prefix="miqat_rollback_") as tmp:
        compile_verify_modules(to_restore, Path(tmp))

    restored: list[str] = []
    for name, src in to_restore.items():
        dest = bin_dir / name
        mode = 0o755 if name in EXECUTABLE_MODULES else 0o644
        _atomic_write_bytes(dest, src.read_bytes(), mode)
        restored.append(name)

    return chosen.name, restored


# ---------------------------------------------------------------------------
# Async Qt Worker Threads
# ---------------------------------------------------------------------------

class UpdateChecker(QThread):
    """Checks GitHub Releases API asynchronously for a newer version."""

    update_available = pyqtSignal(object)  # ReleaseInfo
    up_to_date = pyqtSignal(str)           # latest version string
    check_failed = pyqtSignal(str)         # human-readable error

    def __init__(
        self,
        repo: str = DEFAULT_GITHUB_REPO,
        current_version: str = APP_VERSION,
        silent: bool = False,
        parent=None,
    ):
        super().__init__(parent)
        self.repo = repo
        self.current_version = current_version
        self.silent = silent

    def run(self):
        try:
            slug = validate_repo(self.repo)
            url = f"https://api.github.com/repos/{slug}/releases/latest"
            req = urllib.request.Request(
                url,
                headers={
                    "Accept": "application/vnd.github+json",
                    "User-Agent": f"Miqat/{self.current_version}",
                },
            )
            with urllib.request.urlopen(req, timeout=10) as resp:
                payload = json.loads(resp.read().decode("utf-8"))
            release = parse_release_payload(payload)
        except urllib.error.HTTPError as exc:
            if exc.code == 404:
                self.check_failed.emit(f"No release found for '{self.repo}' (HTTP 404).")
            elif exc.code in (403, 429):
                self.check_failed.emit(f"GitHub API rate limit reached (HTTP {exc.code}).")
            else:
                self.check_failed.emit(f"GitHub API error (HTTP {exc.code}).")
            return
        except urllib.error.URLError as exc:
            self.check_failed.emit(f"Offline or unreachable: {exc.reason}")
            return
        except Exception as exc:
            self.check_failed.emit(f"Update check failed: {exc}")
            return

        if is_newer_version(release.version, self.current_version):
            self.update_available.emit(release)
        else:
            self.up_to_date.emit(release.version)


class UpdateInstaller(QThread):
    """Downloads a release tarball, syntax-checks, backs up, and installs atomically."""

    progress = pyqtSignal(str)
    succeeded = pyqtSignal(str, str)  # (version, backup_dir_str)
    failed = pyqtSignal(str)

    def __init__(
        self,
        release: ReleaseInfo,
        bin_dir: Path = BIN_DIR,
        backups_dir: Path = BACKUPS_DIR,
        current_version: str = APP_VERSION,
        frozen: bool | None = None,
        parent=None,
    ):
        super().__init__(parent)
        self.release = release
        self.bin_dir = Path(bin_dir)
        self.backups_dir = Path(backups_dir)
        self.current_version = current_version
        self._frozen = is_frozen_app() if frozen is None else bool(frozen)

    def run(self):
        if self._frozen:
            try:
                if self.release.windows_exe_url:
                    exe_path = download_windows_exe(
                        self.release,
                        dest_dir=self.backups_dir.parent / "updates",
                        current_version=self.current_version,
                        progress_cb=self.progress.emit,
                    )
                    self.succeeded.emit(self.release.version, str(exe_path))
                elif self.release.html_url:
                    self.succeeded.emit(self.release.version, self.release.html_url)
                else:
                    self.failed.emit("No Windows executable asset found for this release.")
            except Exception as exc:
                self.failed.emit(str(exc))
            return

        tmp_tar: Path | None = None
        try:
            self.progress.emit(f"Downloading v{self.release.version}...")
            fd, tmp_name = tempfile.mkstemp(prefix="miqat_rel_", suffix=".tar.gz")
            os.close(fd)
            tmp_tar = Path(tmp_name)

            req = urllib.request.Request(
                self.release.download_url,
                headers={
                    "Accept": "application/octet-stream, application/vnd.github+json",
                    "User-Agent": f"Miqat/{self.current_version}",
                },
            )
            with urllib.request.urlopen(req, timeout=30) as resp, open(tmp_tar, "wb") as out_fh:
                shutil.copyfileobj(resp, out_fh)

            _installed, backup_dir = install_from_tarball(
                tmp_tar,
                bin_dir=self.bin_dir,
                backups_dir=self.backups_dir,
                current_version=self.current_version,
                progress_cb=self.progress.emit,
            )
            self.succeeded.emit(self.release.version, str(backup_dir))
        except Exception as exc:
            self.failed.emit(str(exc))
        finally:
            if tmp_tar and tmp_tar.exists():
                try:
                    tmp_tar.unlink()
                except OSError:
                    pass


# ---------------------------------------------------------------------------
# Slim Update Banner Widget
# ---------------------------------------------------------------------------

class UpdateBanner(QFrame):
    """Slim dismissible banner shown at the top of the main window when an update exists."""

    release_notes_requested = pyqtSignal(object)  # ReleaseInfo
    install_requested = pyqtSignal(object)        # ReleaseInfo
    dismissed = pyqtSignal()

    def __init__(self, parent: QWidget | None = None):
        super().__init__(parent)
        self._release: ReleaseInfo | None = None

        self.setObjectName("updateBanner")
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.setStyleSheet(
            """
            QFrame#updateBanner {
                background-color: #124E35;
                border: 1px solid rgba(0, 229, 153, 0.45);
                border-left: 4px solid #E6C252;
                border-radius: 12px;
            }
            QLabel {
                background: transparent;
                border: none;
                color: #F8FAFC;
                font-size: 12.5px;
                font-weight: 700;
            }
            """
        )

        row = QHBoxLayout(self)
        row.setContentsMargins(10, 5, 10, 5)
        row.setSpacing(8)

        self._lbl = QLabel("")
        self._lbl.setWordWrap(True)
        row.addWidget(self._lbl, 1)

        self._btn_notes = QPushButton(tr("btn_release_notes"))
        self._btn_notes.setFixedHeight(24)
        self._btn_notes.clicked.connect(self._on_notes)
        row.addWidget(self._btn_notes)

        self._btn_install = QPushButton(tr("btn_update_restart"))
        self._btn_install.setObjectName("accent")
        self._btn_install.setFixedHeight(24)
        self._btn_install.clicked.connect(self._on_install)
        row.addWidget(self._btn_install)

        self._btn_dismiss = QPushButton(tr("btn_dismiss"))
        self._btn_dismiss.setFixedHeight(24)
        self._btn_dismiss.clicked.connect(self._on_dismiss)
        row.addWidget(self._btn_dismiss)

        self._mode = "idle"
        self._last_msg = ""
        self.apply_theme()
        self.hide()

    def apply_theme(self, theme_id: str | None = None) -> None:
        t = get_theme(theme_id)
        self.setStyleSheet(
            f"""
            QFrame#updateBanner {{
                background-color: {t["floating_bg"]};
                border: 1px solid {t["accent_border"]};
                border-left: 4px solid {t["primary"]};
                border-radius: 12px;
            }}
            QLabel {{
                background: transparent;
                border: none;
                color: {t["text"]};
                font-size: 12.5px;
                font-weight: 700;
            }}
            """
        )
        if self._mode == "error":
            self._lbl.setStyleSheet(f"background: transparent; border: none; color: {t['danger_text']}; font-size: 12px; font-weight: 700;")
        elif self._mode == "installing":
            self._lbl.setStyleSheet(f"background: transparent; border: none; color: {t['info_text']}; font-size: 12.5px; font-weight: 700;")
        else:
            self._lbl.setStyleSheet(f"background: transparent; border: none; color: {t['text']}; font-size: 12.5px; font-weight: 700;")

    def show_release(self, release: ReleaseInfo) -> None:
        self._release = release
        self._mode = "release"
        t = get_theme()
        self._lbl.setStyleSheet(f"background: transparent; border: none; color: {t['text']}; font-size: 12.5px; font-weight: 700;")
        self._lbl.setText(f"🚀 {tr('update_available', version=release.version)}")
        self._btn_notes.setEnabled(True)
        self._btn_install.setEnabled(True)
        self._btn_install.setText(tr("btn_update_restart"))
        self._btn_dismiss.setEnabled(True)
        self.show()

    def set_installing(self, message: str) -> None:
        self._mode = "installing"
        self._last_msg = message
        t = get_theme()
        self._lbl.setStyleSheet(f"background: transparent; border: none; color: {t['info_text']}; font-size: 12.5px; font-weight: 700;")
        self._lbl.setText(f"⏳ {message}")
        self._btn_notes.setEnabled(False)
        self._btn_install.setEnabled(False)
        self._btn_install.setText(tr("update_btn_updating"))
        self._btn_dismiss.setEnabled(False)
        self.show()

    def set_error(self, message: str) -> None:
        self._mode = "error"
        self._last_msg = message
        t = get_theme()
        self._lbl.setStyleSheet(f"background: transparent; border: none; color: {t['danger_text']}; font-size: 12px; font-weight: 700;")
        self._lbl.setText(tr("update_failed_prefix", message=message))
        self._btn_notes.setEnabled(self._release is not None)
        self._btn_install.setEnabled(self._release is not None)
        self._btn_install.setText(tr("update_btn_retry"))
        self._btn_dismiss.setEnabled(True)
        self.show()

    def retranslate(self) -> None:
        self._btn_notes.setText(tr("btn_release_notes"))
        self._btn_dismiss.setText(tr("btn_dismiss"))
        if self._mode == "release" and self._release is not None:
            self._lbl.setText(f"🚀 {tr('update_available', version=self._release.version)}")
            self._btn_install.setText(tr("btn_update_restart"))
        elif self._mode == "installing":
            self._btn_install.setText(tr("update_btn_updating"))
        elif self._mode == "error":
            self._lbl.setText(tr("update_failed_prefix", message=self._last_msg))
            self._btn_install.setText(tr("update_btn_retry"))
        else:
            self._btn_install.setText(tr("btn_update_restart"))

    def _on_notes(self) -> None:
        if self._release is not None:
            self.release_notes_requested.emit(self._release)

    def _on_install(self) -> None:
        if self._release is not None:
            self.install_requested.emit(self._release)

    def _on_dismiss(self) -> None:
        self.hide()
        self.dismissed.emit()


__all__ = [
    "APP_VERSION",
    "DEFAULT_GITHUB_REPO",
    "BACKUPS_DIR",
    "BIN_DIR",
    "MANAGED_MODULES",
    "EXECUTABLE_MODULES",
    "AUTO_CHECK_INTERVAL_HOURS",
    "ReleaseInfo",
    "parse_version",
    "normalize_version_str",
    "is_newer_version",
    "validate_repo",
    "parse_release_payload",
    "should_auto_check",
    "safe_extract_tarball",
    "locate_modules",
    "compile_verify_modules",
    "install_from_tarball",
    "list_backups",
    "has_backup",
    "rollback_last_update",
    "UpdateChecker",
    "UpdateInstaller",
    "UpdateBanner",
]
