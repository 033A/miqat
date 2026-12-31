#!/usr/bin/env python3
import json
import math
import os
import shutil
import struct
import subprocess
import sys
import threading
import time
import urllib.request
import wave
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

from PyQt6.QtCore import Qt, QThread, QTimer, pyqtSignal, pyqtSlot
from bridge_server import DEFAULT_BRIDGE_PORT, LocalBridgeServer, ensure_bridge_config
from content_blocker import (
    ContentGuardTab,
    X_GUARD_EXT_DIR,
    X_GUARD_EXT_VERSION,
    ensure_guard_config,
    install_x_guard_extension,
    is_strict_locked,
)
from game_guard import (
    GameGuardCard,
    GameGuardController,
    ensure_game_guard_config,
)
from focus_lock import (
    FocusHudPill,
    KWinFocusManager,
    PreLockInTab,
    WindowPickerDialog,
    collect_rules,
    confirm_early_unlock,
    ensure_workspace_config,
    get_block_workplace_ids,
    window_matches_rules,
)
from i18n import (
    SUPPORTED_LANGUAGES,
    apply_qt_layout_direction,
    get_language,
    is_rtl,
    set_language,
    tr,
    tr_prayer,
)
from location_prayer import (
    ALADHAN_METHODS,
    ASR_SCHOOLS,
    DEFAULT_LOCATION,
    HIGH_LAT_METHODS,
    CitySearcher,
    GlobalPrayerFetcher,
    LocationAutoDetector,
    calc_solar_fallback,
    ensure_location_config,
    method_for_country,
    prayer_cache_key,
)
from scheduler_engine import (
    DAY_NAMES,
    DAY_TYPES,
    DAY_TYPE_LABELS,
    WORK_WEEK_PRESETS,
    Recommendation,
    SolvedDay,
    apply_preset,
    clear_stale_today_override,
    default_tasks,
    detect_work_week_preset,
    ensure_tasks_config,
    fmt_min,
    generate_recommendations,
    get_all_profile_tasks,
    get_profile_tasks,
    get_starter_preset,
    parse_hhmm,
    resolve_day_type,
    set_today_override,
    solve_day,
    sync_legacy_tasks,
)
from timeline_ui import (
    CalmGateBentoCard,
    CelestialPrayerArcWidget,
    CollisionBanner,
    DayTypeBar,
    FirstRunWelcomeDialog,
    GameGuardBentoCard,
    PrayerTimelineWidget,
    PresetsManagerDialog,
    RecommendationBanner,
    ShortsRegulatorBentoCard,
    TaskEditorDialog,
)
from ui_theme import (
    COL_CARD_BG,
    COL_GOLD,
    COL_MINT,
    COL_SIDEBAR,
    COL_TEXT,
    COL_TEXT_MUTED,
    COL_TEXT_SEC,
    COL_TILE_BG,
    MIQAT_APP_ICON_SVG,
    build_app_qss,
    create_miqat_app_icon,
    export_app_icon_svg,
    get_icon,
    get_pixmap,
    render_svg_pixmap,
)
from updater import (
    APP_VERSION,
    DEFAULT_GITHUB_REPO,
    ReleaseInfo,
    UpdateBanner,
    UpdateChecker,
    UpdateInstaller,
    has_backup,
    is_newer_version,
    rollback_last_update,
    should_auto_check,
)
from PyQt6.QtGui import QAction, QColor, QFont, QIcon, QPainter, QPixmap
from PyQt6.QtWidgets import (
    QApplication,
    QButtonGroup,
    QCheckBox,
    QComboBox,
    QFileDialog,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMainWindow,
    QMenu,
    QMessageBox,
    QProgressBar,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QSpinBox,
    QStackedWidget,
    QSystemTrayIcon,
    QTabWidget,
    QTextEdit,
    QVBoxLayout,
    QWidget,
)

BRAND_NAME = "Miqat"
BRAND_SLUG = "miqat"
BRAND_TAGLINE = "Free Forever · Open Source · Prayer-Anchored Focus & Content Guard"
GITHUB_REPO = "033A/miqat"

APP_DIR = Path.home() / ".local" / "share" / "miqat"
LEGACY_APP_DIR = Path.home() / ".local" / "share" / "amman-schedule"
DATA_FILE = APP_DIR / "data.json"
CACHE_FILE = APP_DIR / "prayer_cache.json"
WORK_CHIME = APP_DIR / "work_chime.wav"
REST_CHIME = APP_DIR / "rest_chime.wav"

AMMAN_LAT = 31.9539
AMMAN_LON = 35.9106
AMMAN_TZ = 3.0  # Permanent UTC+3

DEFAULT_SETTINGS = {
    "notifications": True,
    "lead_minutes": 5,
    "rl_cutoff_alert": True,
    "sound_enabled": True,
    "minimize_to_tray": True,
    "offsets": {"Fajr": 0, "Dhuhr": 0, "Asr": 0, "Maghrib": 0, "Isha": 0},
    "pomo_work": 25,
    "pomo_rest": 5,
    "pomo_long": 15,
    "pomo_cycles": 4,
    "update_repo": DEFAULT_GITHUB_REPO,
    "auto_check_updates": True,
    "last_update_check": None,
    "language": "en",
    "location": dict(DEFAULT_LOCATION),
}

QSS = build_app_qss()


# ---------------------------------------------------------------------------
# Utilities: Audio, Notifications, Prayer Calculations
# ---------------------------------------------------------------------------

def migrate_legacy_data(
    app_dir: Path | None = None,
    legacy_dir: Path | None = None,
) -> bool:
    """Copy legacy amman-schedule user data into miqat without modifying the source."""
    target_dir = Path(app_dir) if app_dir is not None else APP_DIR
    target_data = (target_dir / "data.json") if app_dir is not None else DATA_FILE
    src_dir = Path(legacy_dir) if legacy_dir is not None else LEGACY_APP_DIR
    migrated = False

    if not target_data.exists() and (src_dir / "data.json").is_file():
        target_dir.mkdir(parents=True, exist_ok=True)
        shutil.copy2(src_dir / "data.json", target_data)
        src_sounds = src_dir / "calm_sounds"
        dst_sounds = target_dir / "calm_sounds"
        if src_sounds.is_dir() and not dst_sounds.exists():
            shutil.copytree(src_sounds, dst_sounds)
        for wav in ("work_chime.wav", "rest_chime.wav"):
            src_wav = src_dir / wav
            dst_wav = target_dir / wav
            if src_wav.is_file() and not dst_wav.exists():
                shutil.copy2(src_wav, dst_wav)
        migrated = True

    if target_data.is_file():
        try:
            payload = json.loads(target_data.read_text(encoding="utf-8"))
            if (
                isinstance(payload, dict)
                and isinstance(payload.get("settings"), dict)
                and payload["settings"].get("update_repo") == "033A/amman-schedule"
            ):
                payload["settings"]["update_repo"] = GITHUB_REPO
                target_data.write_text(
                    json.dumps(payload, indent=2, ensure_ascii=False),
                    encoding="utf-8",
                )
                migrated = True
        except Exception:
            pass

    return migrated


def ensure_chimes():
    APP_DIR.mkdir(parents=True, exist_ok=True)
    if not WORK_CHIME.exists():
        _write_chime(WORK_CHIME, [(523.25, 0.16), (659.25, 0.16), (783.99, 0.28)])
    if not REST_CHIME.exists():
        _write_chime(REST_CHIME, [(659.25, 0.18), (523.25, 0.30)])


def _write_chime(path: Path, notes: list[tuple[float, float]]):
    rate = 22050
    frames = bytearray()
    for freq, dur in notes:
        n = int(rate * dur)
        for i in range(n):
            t = i / rate
            env = min(1.0, i / 400.0) * max(0.0, 1.0 - (i / n) ** 1.6)
            val = int(14000 * env * math.sin(2.0 * math.pi * freq * t))
            frames += struct.pack("<h", val)
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    with wave.open(str(path), "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(rate)
        wf.writeframes(frames)


def play_chime(kind: str = "work"):
    path = str(WORK_CHIME if kind == "work" else REST_CHIME)
    for player in (["pw-play", path], ["paplay", path], ["aplay", "-q", path]):
        try:
            subprocess.Popen(player, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            return
        except FileNotFoundError:
            continue


def send_desktop_notification(title: str, body: str, urgency: str = "normal", tray=None):
    try:
        subprocess.Popen(
            ["notify-send", "-a", "Miqat", "-u", urgency, title, body],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
    except FileNotFoundError:
        if tray:
            tray.showMessage(title, body, QSystemTrayIcon.MessageIcon.Information, 6000)


def calc_amman_solar_fallback(d: date) -> dict[str, int]:
    """Backward-compatible wrapper for Amman, Jordan using global calc_solar_fallback."""
    return calc_solar_fallback(
        d,
        lat=AMMAN_LAT,
        lon=AMMAN_LON,
        tz_name="Asia/Amman",
        method=23,
        school=0,
        high_lat_method=3,
    )


class PrayerFetcher(QThread):
    fetched = pyqtSignal(str, dict)
    failed = pyqtSignal(str)

    def __init__(self, target_date: date):
        super().__init__()
        self.target_date = target_date

    def run(self):
        iso = self.target_date.isoformat()
        ddmmyyyy = self.target_date.strftime("%d-%m-%Y")
        url = (
            f"https://api.aladhan.com/v1/timingsByCity/{ddmmyyyy}"
            "?city=Amman&country=Jordan&method=23"
        )
        try:
            req = urllib.request.Request(url, headers={"User-Agent": "Miqat/2.0"})
            with urllib.request.urlopen(req, timeout=6) as resp:
                payload = json.loads(resp.read().decode("utf-8"))
            t = payload["data"]["timings"]
            parsed = {
                k: parse_hhmm(t[k])
                for k in ("Fajr", "Sunrise", "Dhuhr", "Asr", "Maghrib", "Isha")
            }
            self.fetched.emit(iso, parsed)
        except Exception as exc:
            self.failed.emit(f"{iso}: {exc}")


# ---------------------------------------------------------------------------
# Schedule Builder
# ---------------------------------------------------------------------------

def build_schedule(d: date, prayers: dict[str, int], day_mode: str = "auto") -> tuple[list[dict], list[str]]:
    """Backward-compatible wrapper delegating to scheduler_engine.solve_day()."""
    balanced = get_starter_preset("balanced")
    profiles = balanced["day_profiles"] if balanced else {}
    if day_mode in DAY_TYPES:
        dt = day_mode
    elif day_mode == "uni":
        dt = "work_day"
    elif day_mode == "open":
        dt = "day_off"
    else:
        dt, _ = resolve_day_type(d, None)
    tasks = profiles.get(dt, default_tasks())
    solved = solve_day(d, prayers, tasks, day_type=dt, ignore_weekdays=True)
    return solved.blocks, solved.badges


# ---------------------------------------------------------------------------
# Tray Icon Helper
# ---------------------------------------------------------------------------

def create_app_icon() -> QIcon:
    return create_miqat_app_icon()


# ---------------------------------------------------------------------------
# Main Window
# ---------------------------------------------------------------------------

_DETACHED_BG_THREADS: set[QThread] = set()
_THREAD_SIGNAL_NAMES = (
    "fetched",
    "failed",
    "detected",
    "results_ready",
    "update_available",
    "up_to_date",
    "check_failed",
    "progress",
    "succeeded",
    "finished",
)


def _disconnect_thread_signals(thr: QThread) -> None:
    for name in _THREAD_SIGNAL_NAMES:
        sig = getattr(thr, name, None)
        if sig is None:
            continue
        try:
            sig.disconnect()
        except (TypeError, RuntimeError):
            pass


def _on_detached_thread_finished(thr: QThread) -> None:
    _DETACHED_BG_THREADS.discard(thr)
    try:
        thr.deleteLater()
    except RuntimeError:
        pass


def _is_thread_running(thr: QThread | None) -> bool:
    if thr is None:
        return False
    try:
        return bool(thr.isRunning())
    except RuntimeError:
        return False


class MiqatApp(QMainWindow):
    def __init__(self):
        super().__init__()
        ensure_chimes()
        self.setWindowTitle("Miqat")
        self.setMinimumSize(820, 620)
        self.app_icon = create_app_icon()
        self.setWindowIcon(self.app_icon)

        self._force_quit = False
        self._shutting_down = False
        self._tray_hint_shown = False
        self._notified_keys: set[str] = set()
        self._bg_threads: set[QThread] = set()
        self._pending_fetch_date: date | None = None
        self._fetch_thread: GlobalPrayerFetcher | None = None
        self._loc_detector: LocationAutoDetector | None = None
        self._city_searcher: CitySearcher | None = None
        self._city_search_results: list[dict] = []
        self._update_checker: UpdateChecker | None = None
        self._update_installer: UpdateInstaller | None = None
        self._available_release: ReleaseInfo | None = None
        self._last_tick_min: int = -1
        self._last_tray_tip: str = ""

        migrate_legacy_data()
        self.data = self._load_data()
        ensure_workspace_config(self.data)
        migrated_tasks = ensure_tasks_config(self.data)
        migrated_guard = ensure_guard_config(self.data)
        migrated_game = ensure_game_guard_config(self.data)
        migrated_loc = ensure_location_config(self.data)
        migrated_bridge = ensure_bridge_config(self.data)
        if "language" not in self.data["settings"]:
            self.data["settings"]["language"] = "en"
            migrated_loc = True
        if migrated_tasks or migrated_guard or migrated_game or migrated_loc or migrated_bridge:
            self._save_data()

        lang = set_language(str(self.data["settings"].get("language", "en")))
        app_inst = QApplication.instance()
        if app_inst is not None:
            apply_qt_layout_direction(app_inst, lang)
        apply_qt_layout_direction(self, lang)
        self._update_window_title()
        self.prayer_cache = self._load_cache()
        self.selected_date = date.today()
        clear_stale_today_override(self.data, self.selected_date)
        self.viewing_day_type, _ = resolve_day_type(self.selected_date, self.data.get("schedule_config"))
        self.current_blocks: list[dict] = []
        self.current_solved: SolvedDay | None = None
        self.current_recommendations: list[Recommendation] = []
        self.dismissed_rec_ids: set[str] = set()
        self.today_blocks: list[dict] = []
        self.today_prayers: dict[str, int] = {}

        # Pomodoro state
        s = self.data["settings"]
        self.pomo_phase = "work"  # work | rest | long
        self.pomo_running = False
        self.pomo_cycle = 1
        self.pomo_total_sec = s["pomo_work"] * 60
        self.pomo_left_sec = self.pomo_total_sec
        self.pomo_linked_block: tuple[str, str] | None = None  # (id, title)
        self.focus_lock = KWinFocusManager(self)
        self.focus_hud = FocusHudPill(on_unlock=self._request_early_unlock)
        self.focus_strict_unlock = False
        self._locked_titles: list[str] = []
        self._locked_title_rules: list[str] = []

        # Secure localhost bridge for X Guard MV3 browser extension
        self._bridge_lock = threading.Lock()
        self.bridge_server = LocalBridgeServer(
            token=str(self.data["settings"].get("bridge_token", "")),
            status_provider=self._build_bridge_status,
            port=int(self.data["settings"].get("bridge_port", DEFAULT_BRIDGE_PORT)),
            on_urge_defeated=self._increment_urge_from_bridge,
            on_shorts_usage=self._record_shorts_usage_from_bridge,
            parent=self,
        )
        self.bridge_server.urge_defeated_received.connect(self._on_bridge_urge_defeated)
        self.bridge_server.shorts_usage_received.connect(self._on_bridge_shorts_usage)
        self.bridge_server.start()

        self._setup_tray()
        self.game_guard = GameGuardController(
            self.data,
            on_save=self._save_data,
            context_provider=self._game_guard_context,
            notify_fn=lambda title, body: send_desktop_notification(
                title, body, tray=getattr(self, "tray", None)
            ),
            parent=self,
        )
        self._build_ui()
        self._auto_sync_local_extension()
        self._load_date(self.selected_date)
        self._refresh_today_prayers()

        self.ticker = QTimer(self)
        self.ticker.timeout.connect(self._on_tick)
        self.ticker.start(1000)
        self._on_tick()

        self._startup_update_timer = QTimer(self)
        self._startup_update_timer.setSingleShot(True)
        self._startup_update_timer.timeout.connect(self._maybe_auto_check_updates)
        self._startup_update_timer.start(5000)

    # ---------------- Storage ----------------

    def _load_data(self) -> dict:
        APP_DIR.mkdir(parents=True, exist_ok=True)
        if DATA_FILE.exists():
            try:
                d = json.loads(DATA_FILE.read_text(encoding="utf-8"))
                d.setdefault("days", {})
                d.setdefault("settings", {})
                for k, v in DEFAULT_SETTINGS.items():
                    d["settings"].setdefault(k, v if not isinstance(v, dict) else dict(v))
                if d["settings"].get("update_repo") == "033A/amman-schedule":
                    d["settings"]["update_repo"] = DEFAULT_GITHUB_REPO
                return d
            except Exception:
                pass
        return {"days": {}, "settings": json.loads(json.dumps(DEFAULT_SETTINGS))}

    def _save_data(self):
        APP_DIR.mkdir(parents=True, exist_ok=True)
        DATA_FILE.write_text(json.dumps(self.data, indent=2, ensure_ascii=False), encoding="utf-8")

    def _load_cache(self) -> dict:
        if CACHE_FILE.exists():
            try:
                return json.loads(CACHE_FILE.read_text(encoding="utf-8"))
            except Exception:
                pass
        return {}

    def _save_cache(self):
        APP_DIR.mkdir(parents=True, exist_ok=True)
        CACHE_FILE.write_text(json.dumps(self.prayer_cache, indent=2), encoding="utf-8")

    def _day_record(self, iso: str) -> dict:
        return self.data["days"].setdefault(
            iso, {"done": {}, "notes": {}, "reflection": "", "focus_min": 0}
        )

    def _apply_offsets(self, raw: dict[str, int]) -> dict[str, int]:
        offs = self.data["settings"]["offsets"]
        out = dict(raw)
        for k in ("Fajr", "Dhuhr", "Asr", "Maghrib", "Isha"):
            out[k] = raw[k] + int(offs.get(k, 0))
        return out

    def _location(self) -> dict:
        ensure_location_config(self.data)
        return self.data["settings"]["location"]

    def _update_window_title(self):
        loc = self._location()
        city = str(loc.get("city") or "Amman")
        self.setWindowTitle(tr("app_title", city=city))

    def _get_prayers_sync(self, d: date) -> tuple[dict[str, int], bool]:
        loc = self._location()
        ckey = prayer_cache_key(d, loc)
        if ckey in self.prayer_cache:
            return self._apply_offsets(self.prayer_cache[ckey]), True
        fallback = calc_solar_fallback(
            d,
            lat=float(loc["lat"]),
            lon=float(loc["lon"]),
            tz_name=str(loc["timezone"]),
            method=int(loc["method"]),
            school=int(loc["school"]),
            high_lat_method=int(loc["high_lat_method"]),
        )
        return self._apply_offsets(fallback), False

    def _track_thread(self, thr: QThread, slot_attr: str | None = None) -> None:
        self._bg_threads.add(thr)
        if slot_attr:
            setattr(self, slot_attr, thr)
        thr.finished.connect(lambda t=thr, attr=slot_attr: self._on_bg_thread_finished(t, attr))

    def _on_bg_thread_finished(self, thr: QThread, slot_attr: str | None = None) -> None:
        self._bg_threads.discard(thr)
        if slot_attr and getattr(self, slot_attr, None) is thr:
            setattr(self, slot_attr, None)
        try:
            thr.deleteLater()
        except RuntimeError:
            pass
        if (
            slot_attr == "_fetch_thread"
            and self._pending_fetch_date is not None
            and not self._shutting_down
            and not self._force_quit
        ):
            pending = self._pending_fetch_date
            self._pending_fetch_date = None
            self._fetch_prayers_async(pending)

    def stop_background_threads(self, timeout_ms: int = 2000) -> None:
        self._shutting_down = True
        self._pending_fetch_date = None
        if hasattr(self, "ticker"):
            self.ticker.stop()
        if hasattr(self, "_startup_update_timer"):
            self._startup_update_timer.stop()
        if hasattr(self, "bento_calm_gate"):
            self.bento_calm_gate.stop_animation()

        threads: list[QThread] = []
        seen: set[int] = set()
        for thr in (
            *list(self._bg_threads),
            self._fetch_thread,
            self._loc_detector,
            self._city_searcher,
            self._update_checker,
            self._update_installer,
        ):
            if thr is None or id(thr) in seen:
                continue
            seen.add(id(thr))
            threads.append(thr)

        for thr in threads:
            _disconnect_thread_signals(thr)
            try:
                if thr.isRunning():
                    thr.requestInterruption()
                    thr.quit()
            except RuntimeError:
                pass

        deadline = time.monotonic() + max(0, timeout_ms) / 1000.0
        for thr in threads:
            try:
                if not thr.isRunning():
                    continue
                remaining = int((deadline - time.monotonic()) * 1000)
                if remaining > 0:
                    thr.wait(remaining)
            except RuntimeError:
                pass

        self._bg_threads.clear()
        self._fetch_thread = None
        self._loc_detector = None
        self._city_searcher = None
        self._update_checker = None
        self._update_installer = None

        for thr in threads:
            try:
                if thr.isRunning():
                    thr.setParent(None)
                    _DETACHED_BG_THREADS.add(thr)
                    thr.finished.connect(lambda t=thr: _on_detached_thread_finished(t))
                    if not thr.isRunning():
                        _on_detached_thread_finished(thr)
                else:
                    thr.deleteLater()
            except RuntimeError:
                pass

    def _fetch_prayers_async(self, d: date):
        if self._shutting_down or self._force_quit:
            return
        loc = self._location()
        ckey = prayer_cache_key(d, loc)
        if ckey in self.prayer_cache:
            return
        if _is_thread_running(self._fetch_thread):
            self._pending_fetch_date = d
            return
        thr = GlobalPrayerFetcher(d, loc, parent=self)
        thr.fetched.connect(self._on_prayers_fetched)
        self._track_thread(thr, "_fetch_thread")
        thr.start()

    def _on_prayers_fetched(self, cache_key: str, parsed: dict):
        self.prayer_cache[cache_key] = parsed
        self._save_cache()
        loc = self._location()
        if cache_key == prayer_cache_key(date.today(), loc):
            self._refresh_today_prayers()
        if cache_key == prayer_cache_key(self.selected_date, loc):
            self._render_schedule()

    def _solve_for_date(
        self,
        d: date,
        prayers: dict[str, int],
        day_type: str | None = None,
        ignore_weekdays: bool = False,
    ) -> SolvedDay:
        resolved_dt, is_ov = resolve_day_type(d, self.data.get("schedule_config"))
        eff_dt = day_type if day_type in DAY_TYPES else resolved_dt
        tasks = get_profile_tasks(self.data, eff_dt)
        return solve_day(
            d,
            prayers,
            tasks,
            day_overrides=self.data.get("day_overrides"),
            day_type=eff_dt,
            day_type_overridden=(is_ov if day_type is None else False),
            ignore_weekdays=ignore_weekdays,
        )

    def _refresh_today_prayers(self):
        today = date.today()
        clear_stale_today_override(self.data, today)
        prayers, cached = self._get_prayers_sync(today)
        self.today_prayers = prayers
        self.today_blocks = self._solve_for_date(today, prayers).blocks
        if not cached:
            self._fetch_prayers_async(today)

    # ---------------- UI Construction ----------------

    def _build_ui(self):
        root = QWidget()
        self.setCentralWidget(root)
        shell = QHBoxLayout(root)
        shell.setContentsMargins(0, 0, 0, 0)
        shell.setSpacing(0)

        # ---- Left Navigation Sidebar (210px, Nocturnal Emerald #093624) ----
        sidebar = QFrame()
        sidebar.setObjectName("sidebar")
        sidebar.setFixedWidth(210)
        sl = QVBoxLayout(sidebar)
        sl.setContentsMargins(14, 16, 14, 14)
        sl.setSpacing(6)

        # Brand emblem + wordmark
        brand_row = QHBoxLayout()
        brand_row.setSpacing(10)
        emblem = QLabel()
        emblem.setPixmap(render_svg_pixmap(MIQAT_APP_ICON_SVG, 36))
        emblem.setFixedSize(36, 36)
        brand_row.addWidget(emblem)

        brand_col = QVBoxLayout()
        brand_col.setSpacing(0)
        lbl_brand = QLabel("MIQAT")
        lbl_brand.setStyleSheet(
            f"color: {COL_GOLD}; font-size: 19px; font-weight: 900; letter-spacing: 2px;"
        )
        lbl_ver = QLabel(f"v{APP_VERSION}")
        lbl_ver.setStyleSheet(f"color: {COL_TEXT_SEC}; font-size: 10px; font-weight: 600;")
        brand_col.addWidget(lbl_brand)
        brand_col.addWidget(lbl_ver)
        brand_row.addLayout(brand_col)
        brand_row.addStretch()
        sl.addLayout(brand_row)
        sl.addSpacing(12)

        # 6 navigation items with duotone SVG icons & active gold dot
        nav_specs = (
            ("Timeline", "timeline"),
            ("Focus Lock", "focus_lock"),
            ("Content Guard", "content_guard"),
            ("Game Guard", "game_guard"),
            ("Shorts Regulator", "shorts_regulator"),
            ("Settings", "settings"),
        )
        self._nav_group = QButtonGroup(self)
        self._nav_group.setExclusive(True)
        self._nav_buttons: list[QPushButton] = []
        for idx, (label, icon_name) in enumerate(nav_specs):
            btn = QPushButton(f"  {label}")
            btn.setObjectName("navBtn")
            btn.setCheckable(True)
            btn.setIcon(get_icon(icon_name, size=19))
            btn.setIconSize(btn.iconSize().expandedTo(emblem.size() * 0.54))
            btn.setFixedHeight(38)
            btn.setCursor(Qt.CursorShape.PointingHandCursor)
            self._nav_group.addButton(btn, idx)
            self._nav_buttons.append(btn)
            sl.addWidget(btn)

        sl.addStretch()

        # Sidebar footer: live bridge status & urges counter
        footer = QFrame()
        footer.setObjectName("sidebarFooter")
        fl = QVBoxLayout(footer)
        fl.setContentsMargins(10, 8, 10, 8)
        fl.setSpacing(3)

        self.lbl_sidebar_bridge = QLabel("● Bridge Active")
        self.lbl_sidebar_bridge.setStyleSheet(f"color: {COL_MINT}; font-size: 10.5px; font-weight: 700;")
        self.lbl_sidebar_urges = QLabel("Urges Overcome: 0")
        self.lbl_sidebar_urges.setStyleSheet(f"color: {COL_GOLD}; font-size: 10.5px; font-weight: 700;")
        fl.addWidget(self.lbl_sidebar_bridge)
        fl.addWidget(self.lbl_sidebar_urges)
        sl.addWidget(footer)
        shell.addWidget(sidebar)

        # ---- Right Main Content Stage (#111622) ----
        stage = QWidget()
        main = QVBoxLayout(stage)
        main.setContentsMargins(14, 12, 14, 12)
        main.setSpacing(10)
        shell.addWidget(stage, 1)

        # Update Available Banner (hidden until a newer GitHub release is found)
        self.update_banner = UpdateBanner()
        self.update_banner.release_notes_requested.connect(self._show_release_notes)
        self.update_banner.install_requested.connect(self._start_update_install)
        self.update_banner.dismissed.connect(self.update_banner.hide)
        main.addWidget(self.update_banner)

        # Mini focus bar (visible when timer running on another page)
        self.mini_bar = QFrame()
        self.mini_bar.setObjectName("innerTile")
        ml = QHBoxLayout(self.mini_bar)
        ml.setContentsMargins(12, 5, 10, 5)
        self.lbl_mini = QLabel("")
        self.lbl_mini.setStyleSheet(f"color: {COL_MINT}; font-weight: 700; font-size: 12px;")
        btn_mini_open = QPushButton("Open Timer")
        btn_mini_open.setFixedHeight(24)
        btn_mini_open.setObjectName("primary")
        btn_mini_open.clicked.connect(lambda: self._switch_page(1))
        ml.addWidget(self.lbl_mini)
        ml.addStretch()
        ml.addWidget(btn_mini_open)
        self.mini_bar.hide()
        main.addWidget(self.mini_bar)

        # Build core guard / prelock / game guard widgets before assembling pages
        self.prelock_tab = PreLockInTab(self.data, self.focus_lock, self._save_data, self)
        self.guard_tab = ContentGuardTab(
            self.data,
            self._save_data,
            tray=self.tray,
            notify_fn=send_desktop_notification,
            bridge_server=self.bridge_server,
            embed_layer3=False,
            parent=self,
        )
        self.game_guard_card = GameGuardCard(
            self.game_guard,
            confirm_weaken_fn=self.guard_tab.confirm_weaken,
            parent=self,
        )

        # Stacked pages (kept as self.tabs with count == 6 for backward compatibility)
        self.tabs = QStackedWidget()
        self.tabs.addWidget(self._build_schedule_tab())      # 0: Timeline Dashboard
        self.tabs.addWidget(self._build_focus_page())        # 1: Focus Lock (+ Pre-Lock + Streaks)
        self.tabs.addWidget(self.guard_tab)                  # 2: Content Guard
        self.tabs.addWidget(self._build_game_guard_page())   # 3: Game Guard
        self.tabs.addWidget(self._build_shorts_page())       # 4: Shorts Regulator
        self.tabs.addWidget(self._build_settings_tab())      # 5: Settings
        self.tabs.currentChanged.connect(self._on_tab_changed)
        main.addWidget(self.tabs, 1)

        # Connect sidebar nav group & default to Timeline
        self._nav_group.idClicked.connect(self._switch_page)
        self._nav_buttons[0].setChecked(True)
        self._refresh_sidebar_footer()

        # Keep bento cards synchronized with live Game Guard controller
        self.game_guard.status_changed.connect(self._on_game_guard_status_for_bento)

    def _switch_page(self, idx: int) -> None:
        idx = max(0, min(self.tabs.count() - 1, int(idx)))
        if self.tabs.currentIndex() != idx:
            self.tabs.setCurrentIndex(idx)
        for i, btn in enumerate(self._nav_buttons):
            btn.blockSignals(True)
            btn.setChecked(i == idx)
            btn.blockSignals(False)

    def _refresh_sidebar_footer(self) -> None:
        if hasattr(self, "lbl_sidebar_bridge"):
            port = int(self.data.get("settings", {}).get("bridge_port", DEFAULT_BRIDGE_PORT) or DEFAULT_BRIDGE_PORT)
            if self.bridge_server.is_running:
                bound = int(self.bridge_server.bound_port or port)
                self.lbl_sidebar_bridge.setText(f"● Bridge Active · 127.0.0.1:{bound}")
                self.lbl_sidebar_bridge.setStyleSheet(f"color: {COL_MINT}; font-size: 10px; font-weight: 700;")
            else:
                self.lbl_sidebar_bridge.setText(f"● Bridge Offline · {port}")
                self.lbl_sidebar_bridge.setStyleSheet(f"color: {COL_TEXT_SEC}; font-size: 10px; font-weight: 600;")
        cfg = self.data.get("content_guard", {})
        urges = max(0, int(cfg.get("urges_defeated", 0) or 0))
        if hasattr(self, "lbl_sidebar_urges"):
            self.lbl_sidebar_urges.setText(f"Urges Overcome: {urges}")
        if hasattr(self, "bento_calm_gate"):
            locked, rem = is_strict_locked(cfg)
            rem_txt = f"{rem // 3600}h {(rem % 3600) // 60}m" if locked else ""
            self.bento_calm_gate.update_state(urges, locked, rem_txt)
        if hasattr(self, "bento_shorts"):
            port = int(self.data.get("settings", {}).get("bridge_port", DEFAULT_BRIDGE_PORT) or DEFAULT_BRIDGE_PORT)
            bound = int(self.bridge_server.bound_port or port) if self.bridge_server.is_running else port
            self.bento_shorts.update_state(
                cfg.get("shorts_usage_today", {}),
                bridge_running=bool(self.bridge_server.is_running),
                bridge_port=bound,
            )

    def _on_game_guard_status_for_bento(self, status: dict) -> None:
        if hasattr(self, "bento_game_guard"):
            self.bento_game_guard.update_state(self.game_guard.cfg, status)

    def _build_focus_page(self) -> QWidget:
        """Page 1: Inner sub-tabs combining Focus Timer, Pre-Lock Workspaces, and Streaks."""
        self.focus_subtabs = QTabWidget()
        self.focus_subtabs.addTab(self._build_focus_tab(), "Focus Timer")
        self.focus_subtabs.addTab(self.prelock_tab, tr("tab_prelock"))
        self.focus_subtabs.addTab(self._build_streaks_tab(), tr("tab_streaks"))
        self.focus_subtabs.currentChanged.connect(
            lambda idx: self._render_streaks() if idx == 2 else None
        )
        return self.focus_subtabs

    def _build_game_guard_page(self) -> QWidget:
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        wrap = QWidget()
        lay = QVBoxLayout(wrap)
        lay.setContentsMargins(4, 4, 4, 8)
        lay.setSpacing(12)
        lay.addWidget(self.game_guard_card)
        lay.addStretch()
        scroll.setWidget(wrap)
        return scroll

    def _build_shorts_page(self) -> QWidget:
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        wrap = QWidget()
        lay = QVBoxLayout(wrap)
        lay.setContentsMargins(4, 4, 4, 8)
        lay.setSpacing(12)
        hdr = QLabel("Shorts Regulator & Browser Extension (Miqat Guard v" + X_GUARD_EXT_VERSION + ")")
        hdr.setStyleSheet(f"font-size: 16px; font-weight: 800; color: {COL_TEXT}; padding-left: 2px;")
        lay.addWidget(hdr)
        lay.addWidget(self.guard_tab.layer3_card)
        lay.addStretch()
        scroll.setWidget(wrap)
        return scroll

    def _build_schedule_tab(self) -> QWidget:
        w = QWidget()
        outer = QVBoxLayout(w)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(12)

        # Top Celestial Prayer Arc Hero Widget
        self.prayer_arc = CelestialPrayerArcWidget()
        outer.addWidget(self.prayer_arc)

        # Two-Column Bento Workspace (~60% Left Schedule / ~40% Right Bento Stack)
        cols = QHBoxLayout()
        cols.setSpacing(12)

        # Left Bento Card: Today's Prayer-Anchored Schedule
        left_card = QFrame()
        left_card.setObjectName("bentoCard")
        lay = QVBoxLayout(left_card)
        lay.setContentsMargins(14, 12, 14, 12)
        lay.setSpacing(8)

        ctrl = QHBoxLayout()
        ctrl.setSpacing(6)
        sched_title = QLabel("Today's Prayer-Anchored Schedule")
        sched_title.setStyleSheet(f"color: {COL_TEXT}; font-size: 14px; font-weight: 800;")
        ctrl.addWidget(sched_title)
        ctrl.addSpacing(4)

        self.lbl_date = QLabel("")
        self.lbl_date.setStyleSheet(f"font-size: 12px; font-weight: 700; color: {COL_GOLD}; padding: 0 4px;")

        ctrl.addStretch()
        ctrl.addWidget(self.lbl_date)

        self.btn_presets = QPushButton(tr("btn_presets"))
        self.btn_presets.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_presets.clicked.connect(self._open_presets_manager)
        ctrl.addWidget(self.btn_presets)

        btn_add_task = QPushButton(tr("btn_add_task"))
        btn_add_task.setObjectName("accent")
        btn_add_task.clicked.connect(self._add_task)
        ctrl.addWidget(btn_add_task)
        lay.addLayout(ctrl)

        # 3-Day-Type Profile Switcher + 1-click Today Override
        self.day_type_bar = DayTypeBar(self.viewing_day_type)
        self.day_type_bar.day_type_selected.connect(self._on_day_type_selected)
        self.day_type_bar.today_override_changed.connect(self._on_today_override_changed)
        lay.addWidget(self.day_type_bar)

        # Slim Profile-Editing / Non-Today Banner (hidden when viewing live today)
        self.profile_edit_banner = QFrame()
        self.profile_edit_banner.setObjectName("innerTile")
        peb_lay = QHBoxLayout(self.profile_edit_banner)
        peb_lay.setContentsMargins(10, 5, 10, 5)
        peb_lay.setSpacing(8)
        self.lbl_profile_edit = QLabel("")
        self.lbl_profile_edit.setStyleSheet(f"color: {COL_GOLD}; font-size: 11.5px; font-weight: 600;")
        self.btn_back_today = QPushButton(tr("btn_back_today"))
        self.btn_back_today.setFixedHeight(24)
        self.btn_back_today.setStyleSheet("padding: 2px 10px; font-size: 11px;")
        self.btn_back_today.clicked.connect(self._back_to_today)
        peb_lay.addWidget(self.lbl_profile_edit, 1)
        peb_lay.addWidget(self.btn_back_today)
        self.profile_edit_banner.setVisible(False)
        lay.addWidget(self.profile_edit_banner)

        # Slim Now & Next status strip + progress bar (updated on 1s tick)
        status_row = QHBoxLayout()
        status_row.setSpacing(10)
        self.lbl_now = QLabel("Loading Miqat schedule...")
        self.lbl_now.setStyleSheet(f"font-size: 12px; font-weight: 700; color: {COL_TEXT};")
        self.lbl_next = QLabel("")
        self.lbl_next.setStyleSheet(f"font-size: 11.5px; color: {COL_GOLD}; font-weight: 600;")
        status_row.addWidget(self.lbl_now)
        status_row.addStretch()
        status_row.addWidget(self.lbl_next)
        lay.addLayout(status_row)

        self.now_bar = QProgressBar()
        self.now_bar.setRange(0, 100)
        self.now_bar.setTextVisible(False)
        self.now_bar.setFixedHeight(4)
        lay.addWidget(self.now_bar)

        # Hidden-safe prayer summary / badges labels (preserved for state updates)
        self.lbl_prayers = QLabel("")
        self.lbl_prayers.setVisible(False)
        self.lbl_badges = QLabel("")
        self.lbl_badges.setWordWrap(True)
        self.lbl_badges.setStyleSheet(f"color: {COL_MINT}; font-size: 11px; font-weight: 600;")
        lay.addWidget(self.lbl_badges)

        # Collision & Smart Recommendation banners
        self.collision_banner = CollisionBanner()
        lay.addWidget(self.collision_banner)

        self.rec_banner = RecommendationBanner()
        self.rec_banner.apply_today.connect(self._apply_rec_today)
        self.rec_banner.apply_permanent.connect(self._apply_rec_permanent)
        self.rec_banner.dismissed.connect(self._dismiss_rec)
        lay.addWidget(self.rec_banner)

        # Adaptive Prayer-Anchored Card Timeline
        self.timeline = PrayerTimelineWidget()
        self.timeline.task_toggled.connect(self._on_timeline_task_toggled)
        self.timeline.task_note_edited.connect(self._on_timeline_note_edited)
        self.timeline.task_focus_requested.connect(self._launch_focus_for_block)
        self.timeline.task_edit_requested.connect(self._edit_task)
        self.timeline.task_delete_requested.connect(self._delete_task)
        lay.addWidget(self.timeline, 1)

        # Slim reflection row
        ref_row = QHBoxLayout()
        ref_row.setSpacing(8)
        ref_lbl = QLabel("Reflection:")
        ref_lbl.setStyleSheet(f"font-weight: 600; font-size: 11.5px; color: {COL_TEXT_SEC};")
        self.txt_reflection = QLineEdit()
        self.txt_reflection.setPlaceholderText("What went well today? What to fix tomorrow?")
        self.txt_reflection.textEdited.connect(self._on_reflection_edited)
        ref_row.addWidget(ref_lbl)
        ref_row.addWidget(self.txt_reflection, 1)
        lay.addLayout(ref_row)

        cols.addWidget(left_card, 6)

        # Right Bento Column (~40%): Calm Gate, Game Guard, Shorts Regulator
        right_col = QVBoxLayout()
        right_col.setSpacing(12)

        self.bento_calm_gate = CalmGateBentoCard()
        self.bento_calm_gate.test_requested.connect(
            lambda: (self.guard_tab._test_calm_gate(), self._refresh_sidebar_footer())
        )
        right_col.addWidget(self.bento_calm_gate)

        self.bento_game_guard = GameGuardBentoCard()
        self.bento_game_guard.reset_requested.connect(self.game_guard_card._on_reset_clicked)
        self.bento_game_guard.extend_requested.connect(self.game_guard_card._on_extend_clicked)
        self.bento_game_guard.open_requested.connect(lambda: self._switch_page(3))
        self.bento_game_guard.update_state(self.game_guard.cfg, self.game_guard.last_status)
        right_col.addWidget(self.bento_game_guard)

        self.bento_shorts = ShortsRegulatorBentoCard()
        self.bento_shorts.open_requested.connect(lambda: self._switch_page(4))
        right_col.addWidget(self.bento_shorts)
        right_col.addStretch(1)

        cols.addLayout(right_col, 4)
        outer.addLayout(cols, 1)
        return w

    def _build_focus_tab(self) -> QWidget:
        w = QWidget()
        lay = QVBoxLayout(w)
        lay.setAlignment(Qt.AlignmentFlag.AlignTop)
        lay.setSpacing(14)

        # Presets
        prow = QHBoxLayout()
        prow.addWidget(QLabel("Presets:"))
        for name, wk, rs, lg in (
            ("Classic 25/5", 25, 5, 15),
            ("Deep Work 50/10", 50, 10, 20),
            ("Exam 45/15", 45, 15, 25),
            ("Ultradian 90/20", 90, 20, 30),
            ("Quick 15/3", 15, 3, 10),
        ):
            b = QPushButton(name)
            b.clicked.connect(lambda _, a=wk, r=rs, l=lg: self._apply_preset(a, r, l))
            prow.addWidget(b)
        prow.addStretch()
        lay.addLayout(prow)

        # Timer Card
        card = QFrame()
        card.setObjectName("heroCard")
        cl = QVBoxLayout(card)
        cl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        cl.setContentsMargins(24, 24, 24, 24)
        cl.setSpacing(12)

        self.lbl_pomo_phase = QLabel("WORK SESSION • CYCLE 1/4")
        self.lbl_pomo_phase.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.lbl_pomo_phase.setStyleSheet("color: #38bdf8; font-weight: 700; letter-spacing: 1px;")
        cl.addWidget(self.lbl_pomo_phase)

        self.lbl_pomo_link = QLabel("Linked block: None (click 'Focus' on any schedule block)")
        self.lbl_pomo_link.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.lbl_pomo_link.setStyleSheet("color: #94a3b8; font-size: 12px;")
        cl.addWidget(self.lbl_pomo_link)

        self.lbl_pomo_clock = QLabel("25:00")
        self.lbl_pomo_clock.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.lbl_pomo_clock.setStyleSheet("font-size: 68px; font-weight: 800; color: #f8fafc;")
        cl.addWidget(self.lbl_pomo_clock)

        self.pomo_bar = QProgressBar()
        self.pomo_bar.setRange(0, 100)
        self.pomo_bar.setValue(0)
        self.pomo_bar.setFixedWidth(420)
        self.pomo_bar.setTextVisible(False)
        cl.addWidget(self.pomo_bar, alignment=Qt.AlignmentFlag.AlignCenter)

        # Prayer fit button
        self.btn_fit_prayer = QPushButton("")
        self.btn_fit_prayer.setObjectName("warn")
        self.btn_fit_prayer.clicked.connect(self._fit_before_prayer)
        self.btn_fit_prayer.hide()
        cl.addWidget(self.btn_fit_prayer, alignment=Qt.AlignmentFlag.AlignCenter)

        # Controls
        btns = QHBoxLayout()
        self.btn_pomo_start = QPushButton("▶ Start")
        self.btn_pomo_start.setObjectName("primary")
        self.btn_pomo_start.setFixedWidth(130)
        self.btn_pomo_start.clicked.connect(self._toggle_pomo)

        btn_reset = QPushButton("↺ Reset")
        btn_reset.clicked.connect(self._reset_pomo)

        btn_skip = QPushButton("⏭ Switch Work/Rest")
        btn_skip.clicked.connect(self._skip_pomo_phase)

        btns.addStretch()
        btns.addWidget(self.btn_pomo_start)
        btns.addWidget(btn_reset)
        btns.addWidget(btn_skip)
        btns.addStretch()
        cl.addLayout(btns)
        self.chk_window_lock = QCheckBox("🔒 Focus Window Lock (pick allowed window when starting Work)")
        self.chk_window_lock.setChecked(True)
        cl.addWidget(self.chk_window_lock, alignment=Qt.AlignmentFlag.AlignCenter)
        lay.addWidget(card)

        # Custom Work / Rest durations
        cfg = QFrame()
        cfg.setObjectName("card")
        gl = QGridLayout(cfg)
        gl.setContentsMargins(16, 14, 16, 14)

        s = self.data["settings"]
        self.sp_work = QSpinBox()
        self.sp_work.setRange(1, 180)
        self.sp_work.setValue(s["pomo_work"])
        self.sp_work.setSuffix(" min")

        self.sp_rest = QSpinBox()
        self.sp_rest.setRange(1, 60)
        self.sp_rest.setValue(s["pomo_rest"])
        self.sp_rest.setSuffix(" min")

        self.sp_long = QSpinBox()
        self.sp_long.setRange(1, 90)
        self.sp_long.setValue(s["pomo_long"])
        self.sp_long.setSuffix(" min")

        self.sp_cycles = QSpinBox()
        self.sp_cycles.setRange(1, 10)
        self.sp_cycles.setValue(s["pomo_cycles"])

        for sp in (self.sp_work, self.sp_rest, self.sp_long, self.sp_cycles):
            sp.valueChanged.connect(self._on_pomo_settings_changed)

        gl.addWidget(QLabel("Work Duration:"), 0, 0)
        gl.addWidget(self.sp_work, 0, 1)
        gl.addWidget(QLabel("Short Rest:"), 0, 2)
        gl.addWidget(self.sp_rest, 0, 3)
        gl.addWidget(QLabel("Long Rest:"), 1, 0)
        gl.addWidget(self.sp_long, 1, 1)
        gl.addWidget(QLabel("Cycles before Long Rest:"), 1, 2)
        gl.addWidget(self.sp_cycles, 1, 3)

        lay.addWidget(cfg)
        lay.addStretch()
        return w

    def _build_streaks_tab(self) -> QWidget:
        w = QWidget()
        lay = QVBoxLayout(w)
        lay.setSpacing(10)

        self.lbl_streak_summary = QLabel("")
        self.lbl_streak_summary.setStyleSheet(
            "background: #181f2c; border: 1px solid #253042; border-radius: 10px; "
            "padding: 12px; font-size: 14px; font-weight: 700;"
        )
        lay.addWidget(self.lbl_streak_summary)

        # Habit streaks grid
        self.habit_frame = QFrame()
        self.habit_frame.setObjectName("card")
        self.habit_grid = QGridLayout(self.habit_frame)
        lay.addWidget(self.habit_frame)

        # 30-day heatmap
        hm_title = QLabel("Last 30 Days (click any day to open it)")
        hm_title.setStyleSheet("font-weight: 700; color: #94a3b8;")
        lay.addWidget(hm_title)

        self.hm_frame = QFrame()
        self.hm_frame.setObjectName("card")
        self.hm_grid = QGridLayout(self.hm_frame)
        self.hm_grid.setSpacing(5)
        lay.addWidget(self.hm_frame)

        # Searchable history log
        srow = QHBoxLayout()
        srow.addWidget(QLabel("Activity Log:"))
        self.txt_log_search = QLineEdit()
        self.txt_log_search.setPlaceholderText("Filter notes (e.g. SprechCard, Rocket League, uni)...")
        self.txt_log_search.textChanged.connect(self._render_log_only)
        srow.addWidget(self.txt_log_search, 1)
        lay.addLayout(srow)

        self.txt_history = QTextEdit()
        self.txt_history.setReadOnly(True)
        lay.addWidget(self.txt_history, 1)
        return w

    def _build_settings_tab(self) -> QWidget:
        outer = QWidget()
        outer_lay = QVBoxLayout(outer)
        outer_lay.setContentsMargins(0, 0, 0, 0)

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        w = QWidget()
        lay = QVBoxLayout(w)
        lay.setSpacing(12)
        lay.setContentsMargins(6, 6, 6, 10)
        scroll.setWidget(w)
        outer_lay.addWidget(scroll)

        s = self.data["settings"]

        # Schedule & Work Week card
        wkcard = QFrame()
        wkcard.setObjectName("card")
        wkl = QVBoxLayout(wkcard)
        wkl.setContentsMargins(16, 14, 16, 14)
        wkl.setSpacing(8)

        wk_hdr = QHBoxLayout()
        wk_title = QLabel(tr("work_week_card"))
        wk_title.setStyleSheet(f"font-weight: 700; color: {COL_MINT}; font-size: 13.5px;")
        wk_hdr.addWidget(wk_title)
        wk_hdr.addStretch()
        btn_wk_st = QPushButton(tr("work_week_sun_thu"))
        btn_wk_st.clicked.connect(lambda: self._apply_work_week_days(WORK_WEEK_PRESETS["sun_thu"]))
        btn_wk_mf = QPushButton(tr("work_week_mon_fri"))
        btn_wk_mf.clicked.connect(lambda: self._apply_work_week_days(WORK_WEEK_PRESETS["mon_fri"]))
        wk_hdr.addWidget(btn_wk_st)
        wk_hdr.addWidget(btn_wk_mf)
        wkl.addLayout(wk_hdr)

        wk_days_row = QHBoxLayout()
        wk_days_row.setSpacing(10)
        self.work_day_checks: dict[int, QCheckBox] = {}
        for idx, dname in enumerate(DAY_NAMES):
            cb = QCheckBox(f"{dname} (Jumu'ah)" if idx == 4 else dname)
            if idx == 4:
                cb.setEnabled(False)
                cb.setToolTip(tr("work_week_friday_note"))
            else:
                cb.toggled.connect(self._on_work_day_checkbox_toggled)
            self.work_day_checks[idx] = cb
            wk_days_row.addWidget(cb)
        wk_days_row.addStretch()
        wkl.addLayout(wk_days_row)

        wk_foot = QHBoxLayout()
        wk_note = QLabel(tr("work_week_friday_note"))
        wk_note.setStyleSheet(f"color: {COL_TEXT_MUTED}; font-size: 11px;")
        btn_mgr = QPushButton(tr("btn_presets"))
        btn_mgr.setObjectName("accent")
        btn_mgr.clicked.connect(self._open_presets_manager)
        wk_foot.addWidget(wk_note, 1)
        wk_foot.addWidget(btn_mgr)
        wkl.addLayout(wk_foot)
        lay.addWidget(wkcard)
        self._sync_work_week_ui()

        # Notifications card
        ncard = QFrame()
        ncard.setObjectName("card")
        nl = QGridLayout(ncard)
        nl.setContentsMargins(16, 14, 16, 14)

        self.chk_notif = QCheckBox("Enable Desktop Notifications (KDE Plasma / notify-send)")
        self.chk_notif.setChecked(s["notifications"])
        self.chk_rl = QCheckBox("Critical Alert at Rocket League Cutoff")
        self.chk_rl.setChecked(s["rl_cutoff_alert"])
        self.chk_sound = QCheckBox("Enable Audio Chimes")
        self.chk_sound.setChecked(s["sound_enabled"])
        self.chk_tray = QCheckBox("Minimize to System Tray on Close")
        self.chk_tray.setChecked(s["minimize_to_tray"])

        self.sp_lead = QSpinBox()
        self.sp_lead.setRange(0, 30)
        self.sp_lead.setValue(s["lead_minutes"])
        self.sp_lead.setSuffix(" min before block")

        for cb in (self.chk_notif, self.chk_rl, self.chk_sound, self.chk_tray):
            cb.toggled.connect(self._save_settings_from_ui)
        self.sp_lead.valueChanged.connect(self._save_settings_from_ui)

        btn_test = QPushButton("Test Notification & Sound")
        btn_test.setObjectName("accent")
        btn_test.clicked.connect(self._test_notif)

        nl.addWidget(self.chk_notif, 0, 0, 1, 2)
        nl.addWidget(QLabel("Notification Lead Time:"), 1, 0)
        nl.addWidget(self.sp_lead, 1, 1)
        nl.addWidget(self.chk_rl, 2, 0, 1, 2)
        nl.addWidget(self.chk_sound, 3, 0, 1, 2)
        nl.addWidget(self.chk_tray, 4, 0, 1, 2)
        nl.addWidget(btn_test, 5, 0)
        lay.addWidget(ncard)

        # Mosque minute offsets
        ocard = QFrame()
        ocard.setObjectName("card")
        ol = QGridLayout(ocard)
        ol.setContentsMargins(16, 14, 16, 14)
        ol.addWidget(QLabel("Local Mosque Offsets (minutes):"), 0, 0, 1, 5)
        self.offset_spins: dict[str, QSpinBox] = {}
        for idx, name in enumerate(("Fajr", "Dhuhr", "Asr", "Maghrib", "Isha")):
            ol.addWidget(QLabel(name), 1, idx)
            sp = QSpinBox()
            sp.setRange(-30, 30)
            sp.setValue(int(s["offsets"].get(name, 0)))
            sp.valueChanged.connect(self._save_settings_from_ui)
            self.offset_spins[name] = sp
            ol.addWidget(sp, 2, idx)
        lay.addWidget(ocard)

        # Location & Prayer Calculation card
        loc = self._location()
        lcard = QFrame()
        lcard.setObjectName("card")
        lcl = QVBoxLayout(lcard)
        lcl.setContentsMargins(16, 14, 16, 14)
        lcl.setSpacing(8)

        l_title = QLabel(tr("card_location"))
        l_title.setStyleSheet("font-weight: 700; color: #38bdf8; font-size: 13.5px;")
        lcl.addWidget(l_title)

        self.lbl_current_loc = QLabel(self._format_location_label(loc))
        self.lbl_current_loc.setWordWrap(True)
        self.lbl_current_loc.setStyleSheet("color: #e2e8f0; font-size: 12.5px; font-weight: 600;")
        lcl.addWidget(self.lbl_current_loc)

        search_row = QHBoxLayout()
        self.btn_autodetect_loc = QPushButton(tr("btn_autodetect"))
        self.btn_autodetect_loc.setObjectName("accent")
        self.btn_autodetect_loc.clicked.connect(self._autodetect_location)
        self.txt_city_search = QLineEdit()
        self.txt_city_search.setPlaceholderText(tr("ph_city_search"))
        self.txt_city_search.returnPressed.connect(self._search_city)
        self.btn_city_search = QPushButton(tr("btn_search"))
        self.btn_city_search.setObjectName("primary")
        self.btn_city_search.clicked.connect(self._search_city)
        search_row.addWidget(self.btn_autodetect_loc)
        search_row.addWidget(self.txt_city_search, 1)
        search_row.addWidget(self.btn_city_search)
        lcl.addLayout(search_row)

        self.cmb_city_results = QComboBox()
        self.cmb_city_results.setVisible(False)
        self.cmb_city_results.currentIndexChanged.connect(self._on_city_result_selected)
        lcl.addWidget(self.cmb_city_results)

        self.lbl_loc_status = QLabel("")
        self.lbl_loc_status.setWordWrap(True)
        self.lbl_loc_status.setStyleSheet("color: #94a3b8; font-size: 11.5px;")
        lcl.addWidget(self.lbl_loc_status)

        calc_grid = QGridLayout()
        calc_grid.addWidget(QLabel(tr("lbl_method")), 0, 0)
        self.cmb_method = QComboBox()
        for mid, mlabel in ALADHAN_METHODS:
            self.cmb_method.addItem(f"{mid}: {mlabel}", mid)
        m_idx = self.cmb_method.findData(int(loc["method"]))
        if m_idx >= 0:
            self.cmb_method.setCurrentIndex(m_idx)
        self.cmb_method.currentIndexChanged.connect(self._save_location_prefs_from_ui)
        calc_grid.addWidget(self.cmb_method, 0, 1, 1, 3)

        calc_grid.addWidget(QLabel(tr("lbl_school")), 1, 0)
        self.cmb_school = QComboBox()
        for sid, slabel in ASR_SCHOOLS:
            self.cmb_school.addItem(slabel, sid)
        s_idx = self.cmb_school.findData(int(loc["school"]))
        if s_idx >= 0:
            self.cmb_school.setCurrentIndex(s_idx)
        self.cmb_school.currentIndexChanged.connect(self._save_location_prefs_from_ui)
        calc_grid.addWidget(self.cmb_school, 1, 1)

        calc_grid.addWidget(QLabel(tr("lbl_high_lat")), 1, 2)
        self.cmb_high_lat = QComboBox()
        for hid, hlabel in HIGH_LAT_METHODS:
            self.cmb_high_lat.addItem(hlabel, hid)
        h_idx = self.cmb_high_lat.findData(int(loc["high_lat_method"]))
        if h_idx >= 0:
            self.cmb_high_lat.setCurrentIndex(h_idx)
        self.cmb_high_lat.currentIndexChanged.connect(self._save_location_prefs_from_ui)
        calc_grid.addWidget(self.cmb_high_lat, 1, 3)

        calc_grid.addWidget(QLabel(tr("lbl_language")), 2, 0)
        self.cmb_language = QComboBox()
        for code, native_name, rtl_flag in SUPPORTED_LANGUAGES:
            suffix = " (RTL)" if rtl_flag else ""
            self.cmb_language.addItem(f"{native_name}{suffix}", code)
        lang_idx = self.cmb_language.findData(get_language())
        if lang_idx >= 0:
            self.cmb_language.setCurrentIndex(lang_idx)
        self.cmb_language.currentIndexChanged.connect(self._on_language_changed)
        calc_grid.addWidget(self.cmb_language, 2, 1, 1, 3)

        lcl.addLayout(calc_grid)
        lay.addWidget(lcard)

        # Updates card
        ucard = QFrame()
        ucard.setObjectName("card")
        ul = QVBoxLayout(ucard)
        ul.setContentsMargins(16, 14, 16, 14)
        ul.setSpacing(8)

        uhdr = QHBoxLayout()
        u_title = QLabel("Updates (GitHub Releases)")
        u_title.setStyleSheet("font-weight: 700; color: #38bdf8; font-size: 13.5px;")
        self.lbl_app_version = QLabel(f"Current Version: v{APP_VERSION}")
        self.lbl_app_version.setStyleSheet("color: #94a3b8; font-weight: 700; font-size: 12px;")
        uhdr.addWidget(u_title)
        uhdr.addStretch()
        uhdr.addWidget(self.lbl_app_version)
        ul.addLayout(uhdr)

        repo_row = QHBoxLayout()
        repo_row.addWidget(QLabel("GitHub Repo:"))
        self.txt_update_repo = QLineEdit(str(s.get("update_repo") or DEFAULT_GITHUB_REPO))
        self.txt_update_repo.setPlaceholderText("owner/repo")
        self.txt_update_repo.editingFinished.connect(self._save_settings_from_ui)
        repo_row.addWidget(self.txt_update_repo, 1)
        ul.addLayout(repo_row)

        self.chk_auto_update = QCheckBox("Auto-check for updates on startup (every 6h)")
        self.chk_auto_update.setChecked(bool(s.get("auto_check_updates", True)))
        self.chk_auto_update.toggled.connect(self._save_settings_from_ui)
        ul.addWidget(self.chk_auto_update)

        ubtns = QHBoxLayout()
        self.btn_check_update = QPushButton("Check for Updates")
        self.btn_check_update.setObjectName("primary")
        self.btn_check_update.clicked.connect(lambda: self._check_for_updates(silent=False))
        self.btn_rollback_update = QPushButton("Rollback Previous Version")
        self.btn_rollback_update.setObjectName("warn")
        self.btn_rollback_update.setEnabled(has_backup())
        self.btn_rollback_update.clicked.connect(self._rollback_update)
        ubtns.addWidget(self.btn_check_update)
        ubtns.addWidget(self.btn_rollback_update)
        ubtns.addStretch()
        ul.addLayout(ubtns)

        self.lbl_update_status = QLabel("")
        self.lbl_update_status.setWordWrap(True)
        self.lbl_update_status.setStyleSheet("color: #94a3b8; font-size: 12px;")
        ul.addWidget(self.lbl_update_status)
        lay.addWidget(ucard)

        # Backup card
        bcard = QFrame()
        bcard.setObjectName("card")
        bl = QHBoxLayout(bcard)
        bl.setContentsMargins(16, 14, 16, 14)
        lbl_path = QLabel(f"Data file: {DATA_FILE}")
        lbl_path.setStyleSheet("color: #94a3b8; font-size: 12px;")
        btn_exp = QPushButton("Export JSON")
        btn_exp.clicked.connect(self._export_json)
        btn_imp = QPushButton("Import JSON")
        btn_imp.clicked.connect(self._import_json)
        bl.addWidget(lbl_path, 1)
        bl.addWidget(btn_exp)
        bl.addWidget(btn_imp)
        lay.addWidget(bcard)

        self.lbl_tagline = QLabel(BRAND_TAGLINE)
        self.lbl_tagline.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.lbl_tagline.setStyleSheet("color: #64748b; font-size: 11px; padding: 6px 0 2px 0;")
        lay.addWidget(self.lbl_tagline)

        lay.addStretch()
        return outer

    # ---------------- System Tray ----------------

    def _setup_tray(self):
        self.tray = QSystemTrayIcon(self.app_icon, self)
        menu = QMenu()
        act_show = QAction(tr("tray_open"), self)
        act_show.triggered.connect(self._show_and_raise)
        act_timer = QAction(tr("tray_timer"), self)
        act_timer.triggered.connect(self._toggle_pomo)
        act_quit = QAction(tr("tray_quit"), self)
        act_quit.triggered.connect(self._quit_app)
        menu.addAction(act_show)
        menu.addAction(act_timer)
        menu.addSeparator()
        menu.addAction(act_quit)
        self.tray.setContextMenu(menu)
        self.tray.activated.connect(self._on_tray_click)
        self.tray.show()

    def _on_tray_click(self, reason):
        if reason == QSystemTrayIcon.ActivationReason.Trigger:
            if self.isVisible() and not self.isMinimized():
                self.hide()
            else:
                self._show_and_raise()

    def _show_and_raise(self):
        self.showNormal()
        self.raise_()
        self.activateWindow()

    def _prepare_clean_restart(self):
        self.stop_background_threads()
        self._release_focus_lock()
        if hasattr(self, "game_guard"):
            self.game_guard.shutdown()
        if hasattr(self, "bridge_server"):
            self.bridge_server.stop()
        if hasattr(self, "guard_tab"):
            self.guard_tab.shutdown()
        self._force_quit = True
        self.tray.hide()

    def _quit_app(self):
        self._prepare_clean_restart()
        QApplication.quit()

    def closeEvent(self, event):
        if not self._force_quit and self.data["settings"].get("minimize_to_tray", True):
            event.ignore()
            self.hide()
            if not self._tray_hint_shown:
                self._tray_hint_shown = True
                send_desktop_notification(
                    "Running in System Tray",
                    "Miqat stays active in the background for notifications & Focus Timer.",
                    tray=self.tray,
                )
        else:
            self.stop_background_threads()
            if hasattr(self, "game_guard"):
                self.game_guard.shutdown()
            self.tray.hide()
            event.accept()

    # ---------------- Schedule Rendering ----------------

    def _sync_work_week_ui(self):
        if not hasattr(self, "work_day_checks"):
            return
        sc = self.data.get("schedule_config", {})
        wd_set = set(sc.get("work_days", WORK_WEEK_PRESETS["sun_thu"]))
        for idx, cb in self.work_day_checks.items():
            cb.blockSignals(True)
            cb.setChecked(idx in wd_set if idx != 4 else False)
            cb.blockSignals(False)

    def _apply_work_week_days(self, days: list[int]):
        sc = self.data.setdefault("schedule_config", {})
        sc["work_days"] = list(days)
        sc["work_week_preset"] = detect_work_week_preset(days)
        self._sync_work_week_ui()
        today = date.today()
        if self.selected_date == today:
            self.viewing_day_type, _ = resolve_day_type(today, sc)
        self._save_data()
        self._refresh_today_prayers()
        self._render_schedule()

    def _on_work_day_checkbox_toggled(self):
        days = [idx for idx, cb in self.work_day_checks.items() if idx != 4 and cb.isChecked()]
        sc = self.data.setdefault("schedule_config", {})
        sc["work_days"] = days
        sc["work_week_preset"] = detect_work_week_preset(days)
        today = date.today()
        if self.selected_date == today:
            self.viewing_day_type, _ = resolve_day_type(today, sc)
        self._save_data()
        self._refresh_today_prayers()
        self._render_schedule()

    def _on_day_type_selected(self, day_type: str):
        if day_type in DAY_TYPES:
            self.viewing_day_type = day_type
            self._render_schedule()

    def _on_today_override_changed(self, day_type: object):
        today = date.today()
        ov_dt = day_type if day_type in DAY_TYPES else None
        set_today_override(self.data, ov_dt, today)
        self.selected_date = today
        self.viewing_day_type, _ = resolve_day_type(today, self.data.get("schedule_config"))
        self._save_data()
        self._refresh_today_prayers()
        self._render_schedule()

    def _back_to_today(self):
        today = date.today()
        self.selected_date = today
        self.viewing_day_type, _ = resolve_day_type(today, self.data.get("schedule_config"))
        self._render_schedule()
        self._fetch_prayers_async(today)

    def _open_presets_manager(self):
        dlg = PresetsManagerDialog(
            self.data,
            self.today_prayers,
            on_save=self._save_data,
            parent=self,
        )
        dlg.schedule_changed.connect(self._on_presets_changed)
        dlg.exec()

    def _on_presets_changed(self):
        self._sync_work_week_ui()
        today = date.today()
        if self.selected_date == today:
            self.viewing_day_type, _ = resolve_day_type(today, self.data.get("schedule_config"))
        self._refresh_today_prayers()
        self._render_schedule()
        self.prelock_tab.refresh_tasks()

    def should_show_first_run(self) -> bool:
        return not bool(self.data.get("first_run_complete", False))

    def run_first_run_wizard(self) -> bool:
        dlg = FirstRunWelcomeDialog(self.today_prayers, parent=self)
        accepted = dlg.exec() == dlg.DialogCode.Accepted
        if accepted:
            sc = self.data.setdefault("schedule_config", {})
            sc["work_days"] = dlg.selected_work_days()
            sc["work_week_preset"] = dlg.selected_work_week_preset()
            apply_preset(self.data, dlg.selected_preset())
        self.data["first_run_complete"] = True
        self._save_data()
        self._sync_work_week_ui()
        today = date.today()
        self.selected_date = today
        self.viewing_day_type, _ = resolve_day_type(today, self.data.get("schedule_config"))
        self._refresh_today_prayers()
        self._render_schedule()
        self.prelock_tab.refresh_tasks()
        return accepted

    def _load_date(self, d: date):
        self.selected_date = d
        self.viewing_day_type, _ = resolve_day_type(d, self.data.get("schedule_config"))
        self._render_schedule()
        self._fetch_prayers_async(d)

    def _render_schedule(self):
        d = self.selected_date
        today = date.today()
        if clear_stale_today_override(self.data, today):
            self._save_data()
        iso = d.isoformat()
        sc = self.data.get("schedule_config", {})
        auto_today_type, _ = resolve_day_type(today, {**sc, "today_override": {"date": None, "day_type": None}})
        active_today_type, is_today_ov = resolve_day_type(today, sc)
        ov_val = active_today_type if is_today_ov else None

        is_live_today = d == today and self.viewing_day_type == active_today_type
        prayers, live = self._get_prayers_sync(d)
        solved = self._solve_for_date(
            d,
            prayers,
            day_type=self.viewing_day_type,
            ignore_weekdays=(not is_live_today),
        )
        self.current_solved = solved
        self.current_blocks = solved.blocks

        self.day_type_bar.set_state(
            self.viewing_day_type,
            active_today_type,
            ov_val,
            auto_today_type,
        )
        tag = " (Today)" if d == today else ""
        self.lbl_date.setText(d.strftime("%a, %b %d, %Y") + tag)

        show_banner = (self.viewing_day_type != active_today_type) or (d != today)
        if show_banner:
            prof_lbl = DAY_TYPE_LABELS.get(self.viewing_day_type, self.viewing_day_type)
            active_lbl = DAY_TYPE_LABELS.get(active_today_type, active_today_type)
            self.lbl_profile_edit.setText(
                tr("editing_profile_banner", profile=prof_lbl, active=active_lbl)
            )
        self.profile_edit_banner.setVisible(show_banner)

        loc = self._location()
        src = tr("src_live") if live else tr("src_offline")
        self.lbl_prayers.setText(
            f"{tr_prayer('Fajr')} {fmt_min(prayers['Fajr'])}  •  "
            f"{tr_prayer('Sunrise')} {fmt_min(prayers['Sunrise'])}  •  "
            f"{tr_prayer('Dhuhr')} {fmt_min(prayers['Dhuhr'])}  •  "
            f"{tr_prayer('Asr')} {fmt_min(prayers['Asr'])}  •  "
            f"{tr_prayer('Maghrib')} {fmt_min(prayers['Maghrib'])}  •  "
            f"{tr_prayer('Isha')} {fmt_min(prayers['Isha'])}   [{loc['city']} • {src}]"
        )
        self.lbl_badges.setText("  |  ".join(solved.badges))

        self.collision_banner.set_collisions(solved.collisions)
        profile_tasks = get_profile_tasks(self.data, self.viewing_day_type)
        recs = generate_recommendations(
            solved.blocks,
            prayers,
            profile_tasks,
            target_date=d,
            bedtime=solved.bedtime,
            dismissed_ids=self.dismissed_rec_ids,
        )
        self.current_recommendations = recs
        self.rec_banner.set_recommendations(recs)

        rec = self._day_record(iso)
        now_m = datetime.now().hour * 60 + datetime.now().minute if is_live_today else -1
        today_now_m = datetime.now().hour * 60 + datetime.now().minute
        if hasattr(self, "prayer_arc"):
            today_prayers, today_live = self._get_prayers_sync(today)
            self.prayer_arc.set_state(today_prayers, today_now_m, location=loc, live=today_live, is_today=True)
        self.timeline.set_day(solved, rec, now_m)
        self._refresh_sidebar_footer()

        self.txt_reflection.blockSignals(True)
        self.txt_reflection.setText(rec.get("reflection", ""))
        self.txt_reflection.blockSignals(False)

    def _on_timeline_task_toggled(self, bid: str, checked: bool):
        self._toggle_block(self.selected_date.isoformat(), bid, checked)

    def _on_timeline_note_edited(self, bid: str, text: str):
        self._edit_note(self.selected_date.isoformat(), bid, text)

    def _add_task(self):
        dlg = TaskEditorDialog(None, parent=self, day_type=self.viewing_day_type)
        if dlg.exec() == dlg.DialogCode.Accepted:
            new_task = dlg.get_task_dict()
            self.data.setdefault("day_profiles", {}).setdefault(self.viewing_day_type, []).append(new_task)
            sync_legacy_tasks(self.data)
            self._save_data()
            self._refresh_today_prayers()
            self._render_schedule()
            self.prelock_tab.refresh_tasks()

    def _edit_task(self, task_id: str):
        tasks = self.data.setdefault("day_profiles", {}).setdefault(self.viewing_day_type, [])
        idx = next((i for i, t in enumerate(tasks) if t.get("id") == task_id), None)
        if idx is None:
            return
        dlg = TaskEditorDialog(tasks[idx], parent=self, day_type=self.viewing_day_type)
        if dlg.exec() == dlg.DialogCode.Accepted:
            tasks[idx] = dlg.get_task_dict()
            sync_legacy_tasks(self.data)
            self._save_data()
            self._refresh_today_prayers()
            self._render_schedule()
            self.prelock_tab.refresh_tasks()

    def _delete_task(self, task_id: str):
        tasks = self.data.setdefault("day_profiles", {}).setdefault(self.viewing_day_type, [])
        target = next((t for t in tasks if t.get("id") == task_id), None)
        if not target:
            return
        res = QMessageBox.question(
            self,
            tr("confirm_delete_title"),
            tr("confirm_delete_body", title=target.get("title", task_id)),
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
        )
        if res != QMessageBox.StandardButton.Yes:
            return
        self.data["day_profiles"][self.viewing_day_type] = [t for t in tasks if t.get("id") != task_id]
        sync_legacy_tasks(self.data)
        if not any(t.get("id") == task_id for t in get_all_profile_tasks(self.data)):
            self.data.get("block_workplaces", {}).pop(task_id, None)
        for ov in self.data.get("day_overrides", {}).values():
            if isinstance(ov, dict):
                ov.pop(task_id, None)
        self._save_data()
        self._refresh_today_prayers()
        self._render_schedule()
        self.prelock_tab.refresh_tasks()

    def _apply_rec_today(self, rec: Recommendation):
        rec.apply(self.data, scope="today", target_date=self.selected_date)
        self._save_data()
        self._refresh_today_prayers()
        self._render_schedule()

    def _apply_rec_permanent(self, rec: Recommendation):
        rec.apply(
            self.data,
            scope="permanent",
            target_date=self.selected_date,
            day_type=self.viewing_day_type,
        )
        sync_legacy_tasks(self.data)
        self._save_data()
        self._refresh_today_prayers()
        self._render_schedule()
        self.prelock_tab.refresh_tasks()

    def _dismiss_rec(self, rec: Recommendation):
        self.dismissed_rec_ids.add(rec.id)
        remaining = [r for r in self.current_recommendations if r.id not in self.dismissed_rec_ids]
        self.current_recommendations = remaining
        self.rec_banner.set_recommendations(remaining)

    def _toggle_block(self, iso: str, bid: str, checked: bool):
        self._day_record(iso)["done"][bid] = checked
        self._save_data()

    def _edit_note(self, iso: str, bid: str, text: str):
        self._day_record(iso)["notes"][bid] = text
        self._save_data()

    def _on_reflection_edited(self, text: str):
        self._day_record(self.selected_date.isoformat())["reflection"] = text
        self._save_data()

    # ---------------- Focus Timer ----------------

    def _launch_focus_for_block(self, blk: dict):
        self.pomo_linked_block = (blk["id"], blk["title"])
        self.lbl_pomo_link.setText(f"Linked block: {blk['title']}")
        self.tabs.setCurrentIndex(1)
        self._update_prayer_fit_button()

    def _apply_preset(self, work: int, rest: int, long_r: int):
        self.sp_work.setValue(work)
        self.sp_rest.setValue(rest)
        self.sp_long.setValue(long_r)
        if not self.pomo_running:
            self._reset_pomo()

    def _on_pomo_settings_changed(self):
        s = self.data["settings"]
        s["pomo_work"] = self.sp_work.value()
        s["pomo_rest"] = self.sp_rest.value()
        s["pomo_long"] = self.sp_long.value()
        s["pomo_cycles"] = self.sp_cycles.value()
        self._save_data()
        if not self.pomo_running:
            self._reset_pomo()

    def _phase_duration_sec(self) -> int:
        s = self.data["settings"]
        if self.pomo_phase == "work":
            return s["pomo_work"] * 60
        if self.pomo_phase == "rest":
            return s["pomo_rest"] * 60
        return s["pomo_long"] * 60

    def _release_focus_lock(self):
        if self.focus_lock.is_locked:
            self.focus_lock.unlock(restore=True)
        self.focus_hud.hide()
        self._locked_titles = []
        self._locked_title_rules = []

    def _auto_sync_local_extension(
        self,
        ext_dir: Path | None = None,
        notify: bool = True,
    ) -> bool:
        """Auto-upgrade an existing local unpacked Miqat Guard extension on version bump."""
        target = Path(ext_dir) if ext_dir is not None else X_GUARD_EXT_DIR
        manifest_path = target / "manifest.json"
        if not manifest_path.is_file():
            return False
        try:
            manifest_data = json.loads(manifest_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            return False
        installed_ver = str(manifest_data.get("version") or "0.0.0").strip()
        if not is_newer_version(X_GUARD_EXT_VERSION, installed_ver):
            return False

        settings = self.data.get("settings", {})
        cfg = self.data.get("content_guard") or {}
        tok = str(settings.get("bridge_token") or "").strip()
        port = int(settings.get("bridge_port", DEFAULT_BRIDGE_PORT))

        local_cfg_path = target / "local_config.json"
        if local_cfg_path.is_file():
            try:
                local_cfg = json.loads(local_cfg_path.read_text(encoding="utf-8"))
                if isinstance(local_cfg, dict):
                    saved_tok = str(local_cfg.get("bridge_token") or "").strip()
                    if saved_tok:
                        tok = saved_tok
                    saved_port = local_cfg.get("bridge_port")
                    if isinstance(saved_port, int) and not isinstance(saved_port, bool):
                        port = saved_port
            except (OSError, json.JSONDecodeError):
                pass

        try:
            install_x_guard_extension(
                mode=str(cfg.get("x_guard_mode", "hide_post")),
                target_dir=target,
                calm_levels=int(cfg.get("calm_gate_levels", 5)),
                local_bridge_token=tok or None,
                bridge_port=port,
            )
        except Exception:
            return False

        msg = (
            f"Miqat Guard extension auto-updated to v{X_GUARD_EXT_VERSION} "
            "— click Reload in popup."
        )
        if hasattr(self, "guard_tab"):
            self.guard_tab.refresh_status()
            self.guard_tab.lbl_x_ext_status.setText(msg)
            self.guard_tab.lbl_x_ext_status.setStyleSheet("color: #10b981; font-size: 12px;")
        if notify and settings.get("notifications", True):
            send_desktop_notification(
                "Miqat Guard Updated",
                msg,
                tray=getattr(self, "tray", None),
            )
        return True

    def _build_bridge_status(self) -> dict:
        """Thread-safe status snapshot served to the paired browser extension."""
        now = datetime.now()
        now_sec = now.hour * 3600 + now.minute * 60 + now.second
        now_m = now.hour * 60 + now.minute
        loc = dict(self.data.get("settings", {}).get("location") or DEFAULT_LOCATION)
        cfg = self.data.get("content_guard") or {}

        now_block = None
        for b in list(self.today_blocks):
            if int(b["start"]) <= now_m < int(b["end"]):
                rem_m = max(0, (int(b["end"]) * 60 - now_sec) // 60)
                now_block = {"title": str(b.get("title", "")), "ends_in_min": int(rem_m)}
                break

        next_prayer = None
        prayers_copy = dict(self.today_prayers)
        for p_name in ("Fajr", "Dhuhr", "Asr", "Maghrib", "Isha"):
            pt = prayers_copy.get(p_name)
            if pt is not None and int(pt) > now_m:
                in_min = max(0, (int(pt) * 60 - now_sec) // 60)
                next_prayer = {
                    "name": p_name,
                    "time": fmt_min(int(pt)),
                    "in_min": int(in_min),
                }
                break

        locked, rem_sec = is_strict_locked(cfg)
        until_epoch = int(datetime.now(timezone.utc).timestamp() + rem_sec) if locked else 0

        block_during_focus = bool(cfg.get("shorts_block_during_focus", True))
        block_before_prayer = bool(cfg.get("shorts_block_before_prayer", True))
        prayer_curfew_active = False
        if block_before_prayer:
            for p_name in ("Fajr", "Dhuhr", "Asr", "Maghrib", "Isha"):
                pt = prayers_copy.get(p_name)
                if pt is None:
                    continue
                delta_sec = int(pt) * 60 - now_sec
                if 0 < delta_sec <= 15 * 60:
                    prayer_curfew_active = True
                    break

        return {
            "app_version": APP_VERSION,
            "extension_version": X_GUARD_EXT_VERSION,
            "city": str(loc.get("city") or "Amman"),
            "now_block": now_block,
            "next_prayer": next_prayer,
            "prayer_curfew_active": bool(prayer_curfew_active),
            "shorts_policy": {
                "block_during_focus": block_during_focus,
                "block_before_prayer": block_before_prayer,
            },
            "focus_lock": {
                "active": bool(self.focus_lock.is_locked),
                "labels": list(self._locked_titles),
                "allowed_titles": list(self._locked_title_rules),
                "remaining_sec": int(self.pomo_left_sec) if self.pomo_running else 0,
            },
            "guard": {
                "strict_locked": bool(locked),
                "strict_until_epoch": until_epoch,
                "calm_levels": int(cfg.get("calm_gate_levels", 5)),
                "urges_defeated": int(cfg.get("urges_defeated", 0)),
            },
        }

    def _game_guard_context(self) -> dict:
        """Supply live prayers and Focus Lock state to GameGuardController."""
        return {
            "prayers": dict(self.today_prayers),
            "focus_lock_active": bool(self.focus_lock.is_locked),
        }

    def _record_shorts_usage_from_bridge(self, usage: dict) -> dict:
        """Persist sanitized short-form video watch seconds thread-safely."""
        with self._bridge_lock:
            cfg = self.data.setdefault("content_guard", {})
            stored = {
                "date": str(usage.get("date") or date.today().isoformat()),
                "youtube_shorts": max(0, int(usage.get("youtube_shorts", 0) or 0)),
                "instagram_reels": max(0, int(usage.get("instagram_reels", 0) or 0)),
                "tiktok": max(0, int(usage.get("tiktok", 0) or 0)),
                "facebook_reels": max(0, int(usage.get("facebook_reels", 0) or 0)),
            }
            cfg["shorts_usage_today"] = stored
            return dict(stored)

    @pyqtSlot(dict)
    def _on_bridge_shorts_usage(self, usage: dict):
        """Main-thread Qt slot saving synced Shorts/Reels usage and refreshing UI."""
        self._save_data()
        if hasattr(self, "guard_tab"):
            self.guard_tab.update_shorts_usage(usage)
        self._refresh_sidebar_footer()

    def _increment_urge_from_bridge(self) -> int:
        """Increment urges_defeated thread-safely when reported by the browser extension."""
        with self._bridge_lock:
            cfg = self.data.setdefault("content_guard", {})
            next_count = max(0, int(cfg.get("urges_defeated", 0))) + 1
            cfg["urges_defeated"] = next_count
            self.data.setdefault("guard", {})["urges_defeated"] = next_count
            return next_count

    def _on_bridge_urge_defeated(self, _count: int):
        """Main-thread Qt slot persisting updated urge count and refreshing badge."""
        self._save_data()
        if hasattr(self, "guard_tab"):
            self.guard_tab.refresh_urges_badge()
        self._refresh_sidebar_footer()

    def _request_early_unlock(self):
        if confirm_early_unlock(self.focus_hud, self.focus_strict_unlock):
            self._release_focus_lock()
            self.pomo_running = False
            self.btn_pomo_start.setText("▶ Start")
            self._show_and_raise()
            self._update_pomo_display()

    def _activate_prelock_dialog(self, block_id: str | None = None, block_title: str | None = None) -> bool:
        default_wps = get_block_workplace_ids(self.data, block_id)
        dlg = WindowPickerDialog(
            self.focus_lock,
            self.data,
            default_workplace_ids=default_wps,
            block_title=block_title,
            parent=self,
        )
        if dlg.exec() != dlg.DialogCode.Accepted:
            return False
        if not dlg.start_without_lock:
            self.focus_strict_unlock = dlg.strict_mode
            self._locked_titles = list(dlg.selected_labels)
            self._locked_title_rules = list(dlg.selected_titles_rules)
            self.hide()
            ok = self.focus_lock.lock_to_workspace(
                dlg.selected_ids,
                dlg.selected_apps,
                dlg.selected_titles_rules,
                dlg.restore_ids,
            )
            if ok:
                mm, ss = divmod(max(0, self.pomo_left_sec), 60)
                self.focus_hud.show_top_right(f"{mm:02d}:{ss:02d}", self._locked_titles)
            else:
                self._show_and_raise()
                QMessageBox.warning(self, "KWin Lock Failed", "Could not activate KWin script. Starting timer without lock.")
        return True

    def _handle_block_auto_lock(self, blk: dict):
        if self.pomo_running or self.focus_lock.is_locked:
            return
        mode = self.data.get("auto_lock_mode", "prompt")
        if mode == "off":
            return
        wp_ids = get_block_workplace_ids(self.data, blk["id"])
        if not wp_ids:
            return

        self.pomo_linked_block = (blk["id"], blk["title"])
        self.lbl_pomo_link.setText(f"Linked block: {blk['title']}")
        self.pomo_phase = "work"
        dur_min = max(5, min(180, blk["end"] - blk["start"]))
        self.pomo_total_sec = dur_min * 60
        self.pomo_left_sec = self.pomo_total_sec

        if mode == "instant":
            apps, titles, names = collect_rules(self.data, wp_ids)
            wins = self.focus_lock.list_windows()
            matched_ids = [w["id"] for w in wins if window_matches_rules(w, apps, titles)]
            if matched_ids:
                restore_ids = [w["id"] for w in wins if not w["minimized"] and w["id"] not in matched_ids]
                self.focus_strict_unlock = True
                self._locked_titles = list(names)
                self._locked_title_rules = list(titles)
                self.hide()
                if self.focus_lock.lock_to_workspace(matched_ids, apps, titles, restore_ids):
                    self.pomo_running = True
                    self.btn_pomo_start.setText("⏸ Pause")
                    mm, ss = divmod(self.pomo_left_sec, 60)
                    self.focus_hud.show_top_right(f"{mm:02d}:{ss:02d}", self._locked_titles)
                    self._update_pomo_display()
                    return

        # Prompt mode (or instant fallback if no matching app is open yet)
        self._show_and_raise()
        self.tabs.setCurrentIndex(1)
        if self._activate_prelock_dialog(blk["id"], blk["title"]):
            self.pomo_running = True
            self.btn_pomo_start.setText("⏸ Pause")
            self._update_pomo_display()

    def _toggle_pomo(self):
        if not self.pomo_running and self.pomo_phase == "work" and self.chk_window_lock.isChecked() and not self.focus_lock.is_locked:
            bid = self.pomo_linked_block[0] if self.pomo_linked_block else None
            btitle = self.pomo_linked_block[1] if self.pomo_linked_block else None
            if not self._activate_prelock_dialog(bid, btitle):
                return
        self.pomo_running = not self.pomo_running
        self.btn_pomo_start.setText("⏸ Pause" if self.pomo_running else "▶ Start")
        self._update_pomo_display()

    def _reset_pomo(self):
        self._release_focus_lock()
        self.pomo_running = False
        self.btn_pomo_start.setText("▶ Start")
        self.pomo_total_sec = self._phase_duration_sec()
        self.pomo_left_sec = self.pomo_total_sec
        self._update_pomo_display()

    def _skip_pomo_phase(self):
        self._release_focus_lock()
        self.pomo_running = False
        self.btn_pomo_start.setText("▶ Start")
        if self.pomo_phase == "work":
            cycles = self.data["settings"]["pomo_cycles"]
            self.pomo_phase = "long" if self.pomo_cycle >= cycles else "rest"
        else:
            if self.pomo_phase == "long":
                self.pomo_cycle = 1
            else:
                self.pomo_cycle += 1
            self.pomo_phase = "work"
        self.pomo_total_sec = self._phase_duration_sec()
        self.pomo_left_sec = self.pomo_total_sec
        self._update_pomo_display()

    def _complete_pomo_phase(self):
        s = self.data["settings"]
        if self.pomo_phase == "work":
            mins = max(1, round(self.pomo_total_sec / 60))
            iso = date.today().isoformat()
            rec = self._day_record(iso)
            rec["focus_min"] = rec.get("focus_min", 0) + mins
            if self.pomo_linked_block:
                bid, _ = self.pomo_linked_block
                prev = rec["notes"].get(bid, "").strip()
                tag = f"[{mins}m focus]"
                rec["notes"][bid] = f"{prev} {tag}".strip()
            self._save_data()
            if self.selected_date == date.today():
                self._render_schedule()

            if s["sound_enabled"]:
                play_chime("work")
            if s["notifications"]:
                send_desktop_notification(
                    "Focus Session Complete!",
                    f"Logged {mins}m. Time for a break.",
                    tray=self.tray,
                )
        else:
            if s["sound_enabled"]:
                play_chime("rest")
            if s["notifications"]:
                send_desktop_notification(
                    "Break Finished",
                    "Ready for the next work block.",
                    tray=self.tray,
                )
        self._skip_pomo_phase()

    def _update_prayer_fit_button(self):
        if self.pomo_phase != "work" or not self.today_prayers:
            self.btn_fit_prayer.hide()
            return
        now = datetime.now()
        now_m = now.hour * 60 + now.minute
        end_m = now_m + math.ceil(self.pomo_left_sec / 60)
        for p in ("Fajr", "Dhuhr", "Asr", "Maghrib", "Isha"):
            pt = self.today_prayers.get(p, -1)
            if now_m < pt <= end_m + 5:
                fit = pt - now_m - 5
                if fit >= 5:
                    self._fit_minutes = fit
                    self.btn_fit_prayer.setText(f"Fit before {p} ({fit}m — ends 5m before adhan)")
                    self.btn_fit_prayer.show()
                    return
        self.btn_fit_prayer.hide()

    def _fit_before_prayer(self):
        mins = getattr(self, "_fit_minutes", 15)
        self.pomo_total_sec = mins * 60
        self.pomo_left_sec = self.pomo_total_sec
        self._update_pomo_display()

    def _update_pomo_display(self):
        mm, ss = divmod(max(0, self.pomo_left_sec), 60)
        clock = f"{mm:02d}:{ss:02d}"
        self.lbl_pomo_clock.setText(clock)
        cycles = self.data["settings"]["pomo_cycles"]
        phase_label = {"work": "WORK SESSION", "rest": "SHORT REST", "long": "LONG REST"}[self.pomo_phase]
        self.lbl_pomo_phase.setText(f"{phase_label}  •  CYCLE {self.pomo_cycle}/{cycles}")
        pct = 0 if self.pomo_total_sec <= 0 else int(100 * (1 - self.pomo_left_sec / self.pomo_total_sec))
        self.pomo_bar.setValue(max(0, min(100, pct)))
        self._update_prayer_fit_button()

        if self.focus_lock.is_locked:
            self.focus_hud.update_time(clock, self._locked_titles)
        if self.pomo_running and self.tabs.currentIndex() != 1:
            self.lbl_mini.setText(f"⏱ {phase_label}: {clock} remaining")
            self.mini_bar.show()
        else:
            self.mini_bar.hide()

    # ---------------- Streaks & Log ----------------

    def _on_tab_changed(self, idx: int):
        if hasattr(self, "_nav_buttons"):
            for i, btn in enumerate(self._nav_buttons):
                btn.blockSignals(True)
                btn.setChecked(i == idx)
                btn.blockSignals(False)
        if idx == 1 and hasattr(self, "focus_subtabs") and self.focus_subtabs.currentIndex() == 2:
            self._render_streaks()
        self._update_pomo_display()
        self._refresh_sidebar_footer()

    def _day_completion_pct(self, iso: str) -> float:
        rec = self.data["days"].get(iso)
        if not rec or not rec.get("done"):
            return 0.0
        d = date.fromisoformat(iso)
        prayers, _ = self._get_prayers_sync(d)
        blks = self._solve_for_date(d, prayers, "auto").blocks
        done_cnt = sum(1 for b in blks if rec["done"].get(b["id"]))
        return (done_cnt / len(blks)) if blks else 0.0

    def _habit_done_on(self, iso: str, habit: str) -> bool:
        rec = self.data["days"].get(iso)
        if not rec or not rec.get("done"):
            return False
        d = date.fromisoformat(iso)
        prayers, _ = self._get_prayers_sync(d)
        blks = self._solve_for_date(d, prayers, "auto").blocks
        matching = [b["id"] for b in blks if b.get("habit") == habit]
        return any(rec["done"].get(bid) for bid in matching)

    def _calc_streak(self, check_fn) -> tuple[int, int]:
        today = date.today()
        cur = 0
        for i in range(365):
            iso = (today - timedelta(days=i)).isoformat()
            if check_fn(iso):
                cur += 1
            elif i == 0:
                continue  # Today still in progress
            else:
                break

        best = cur
        run = 0
        for i in range(365, -1, -1):
            iso = (today - timedelta(days=i)).isoformat()
            if check_fn(iso):
                run += 1
                best = max(best, run)
            else:
                run = 0
        return cur, best

    def _render_streaks(self):
        cur, best = self._calc_streak(lambda iso: self._day_completion_pct(iso) >= 0.6)
        total_focus = sum(v.get("focus_min", 0) for v in self.data["days"].values())
        self.lbl_streak_summary.setText(
            f"🔥 Current Streak (≥60%): {cur} days    •    🏆 Best Streak: {best} days    •    ⏱ Total Focus: {total_focus} min"
        )

        # Clear habit grid
        while self.habit_grid.count():
            it = self.habit_grid.takeAt(0)
            if it.widget():
                it.widget().deleteLater()

        habits = [
            ("Fajr Prayer", "fajr"),
            ("Jumu'ah", "jumuah"),
            ("Deep Work", "deep_work"),
            ("Reading", "reading"),
        ]
        seen_keys = {k for _, k in habits}
        for t in get_all_profile_tasks(self.data):
            hk = (t.get("habit_key") or "").strip()
            if hk and hk not in seen_keys:
                seen_keys.add(hk)
                habits.append((t.get("title", hk), hk))
        for idx, (label, key) in enumerate(habits):
            c, b = self._calc_streak(lambda iso, k=key: self._habit_done_on(iso, k))
            box = QLabel(f"{label}\n{c}d current  (best {b}d)")
            box.setStyleSheet(
                "background: #111620; border: 1px solid #253042; border-radius: 8px; padding: 8px; font-weight: 600;"
            )
            self.habit_grid.addWidget(box, idx // 3, idx % 3)

        # Clear heatmap
        while self.hm_grid.count():
            it = self.hm_grid.takeAt(0)
            if it.widget():
                it.widget().deleteLater()

        today = date.today()
        for i in range(30):
            d = today - timedelta(days=29 - i)
            pct = self._day_completion_pct(d.isoformat())
            color = "#1e293b"
            if pct >= 0.8:
                color = "#10b981"
            elif pct >= 0.5:
                color = "#0284c7"
            elif pct > 0:
                color = "#b45309"
            btn = QPushButton(d.strftime("%d"))
            btn.setToolTip(f"{d.isoformat()} — {int(pct * 100)}% done")
            btn.setStyleSheet(f"background: {color}; border-radius: 6px; padding: 6px; font-weight: 700;")
            btn.clicked.connect(lambda _, dt=d: (self._load_date(dt), self.tabs.setCurrentIndex(0)))
            self.hm_grid.addWidget(btn, i // 10, i % 10)

        self._render_log_only()

    def _render_log_only(self):
        q = self.txt_log_search.text().strip().lower()
        lines = []
        for iso in sorted(self.data["days"].keys(), reverse=True):
            rec = self.data["days"][iso]
            day_entries = []
            for bid, note in rec.get("notes", {}).items():
                if note.strip() and (not q or q in note.lower() or q in bid.lower() or q in iso):
                    day_entries.append(f"  • [{bid}] {note.strip()}")
            ref = rec.get("reflection", "").strip()
            if ref and (not q or q in ref.lower() or q in iso):
                day_entries.append(f"  ★ Reflection: {ref}")
            if day_entries:
                fmin = rec.get("focus_min", 0)
                hdr = f"=== {iso} ({fmin}m focus) ==="
                lines.append(hdr + "\n" + "\n".join(day_entries))
        self.txt_history.setPlainText("\n\n".join(lines) if lines else "No activity notes logged yet.")

    # ---------------- Settings & Backup ----------------

    def _save_settings_from_ui(self):
        s = self.data["settings"]
        s["notifications"] = self.chk_notif.isChecked()
        s["rl_cutoff_alert"] = self.chk_rl.isChecked()
        s["sound_enabled"] = self.chk_sound.isChecked()
        s["minimize_to_tray"] = self.chk_tray.isChecked()
        s["lead_minutes"] = self.sp_lead.value()
        s["auto_check_updates"] = self.chk_auto_update.isChecked()
        repo = self.txt_update_repo.text().strip()
        if repo:
            s["update_repo"] = repo
        for k, sp in self.offset_spins.items():
            s["offsets"][k] = sp.value()
        self._save_data()
        self._refresh_today_prayers()
        self._render_schedule()

    # ---------------- Location & Language ----------------

    def _format_location_label(self, loc: dict) -> str:
        return tr(
            "lbl_current_loc",
            city=loc.get("city", "Amman"),
            country=loc.get("country", "Jordan"),
            lat=float(loc.get("lat", AMMAN_LAT)),
            lon=float(loc.get("lon", AMMAN_LON)),
            tz=loc.get("timezone", "Asia/Amman"),
        )

    def _apply_new_location(self, new_loc: dict):
        loc = self._location()
        for k in ("city", "country", "country_code", "lat", "lon", "timezone", "method", "school", "high_lat_method"):
            if k in new_loc and new_loc[k] is not None:
                loc[k] = new_loc[k]
        ensure_location_config(self.data)
        self._save_data()
        self._sync_location_ui()
        self._update_window_title()
        self._refresh_today_prayers()
        self._render_schedule()
        self._fetch_prayers_async(self.selected_date)

    def _sync_location_ui(self):
        loc = self._location()
        self.lbl_current_loc.setText(self._format_location_label(loc))
        for combo, key in (
            (self.cmb_method, "method"),
            (self.cmb_school, "school"),
            (self.cmb_high_lat, "high_lat_method"),
        ):
            idx = combo.findData(int(loc[key]))
            if idx >= 0:
                combo.blockSignals(True)
                combo.setCurrentIndex(idx)
                combo.blockSignals(False)

    def _save_location_prefs_from_ui(self):
        loc = self._location()
        loc["method"] = int(self.cmb_method.currentData())
        loc["school"] = int(self.cmb_school.currentData())
        loc["high_lat_method"] = int(self.cmb_high_lat.currentData())
        self._save_data()
        self._sync_location_ui()
        self._refresh_today_prayers()
        self._render_schedule()
        self._fetch_prayers_async(self.selected_date)

    def _autodetect_location(self):
        if self._shutting_down or self._force_quit:
            return
        if _is_thread_running(self._loc_detector):
            return
        self.btn_autodetect_loc.setEnabled(False)
        self.lbl_loc_status.setStyleSheet("color: #38bdf8; font-size: 11.5px;")
        self.lbl_loc_status.setText("Detecting location via IP...")
        det = LocationAutoDetector(parent=self)
        det.detected.connect(self._on_location_detected)
        det.failed.connect(self._on_location_error)
        det.finished.connect(lambda: self.btn_autodetect_loc.setEnabled(True))
        self._track_thread(det, "_loc_detector")
        det.start()

    def _on_location_detected(self, info: dict):
        self._apply_new_location(info)
        self.lbl_loc_status.setStyleSheet("color: #10b981; font-size: 11.5px;")
        self.lbl_loc_status.setText(
            f"Detected: {info['city']}, {info['country']} (method {info['method']})"
        )

    def _search_city(self):
        if self._shutting_down or self._force_quit:
            return
        query = self.txt_city_search.text().strip()
        if not query:
            return
        if _is_thread_running(self._city_searcher):
            return
        self.btn_city_search.setEnabled(False)
        self.lbl_loc_status.setStyleSheet("color: #38bdf8; font-size: 11.5px;")
        self.lbl_loc_status.setText(f"Searching '{query}'...")
        searcher = CitySearcher(query, parent=self)
        searcher.results_ready.connect(self._on_city_results)
        searcher.failed.connect(self._on_location_error)
        searcher.finished.connect(lambda: self.btn_city_search.setEnabled(True))
        self._track_thread(searcher, "_city_searcher")
        searcher.start()

    def _on_city_results(self, results: list):
        self._city_search_results = list(results)
        self.cmb_city_results.blockSignals(True)
        self.cmb_city_results.clear()
        if not results:
            self.cmb_city_results.setVisible(False)
            self.lbl_loc_status.setStyleSheet("color: #f59e0b; font-size: 11.5px;")
            self.lbl_loc_status.setText("No matching cities found.")
            self.cmb_city_results.blockSignals(False)
            return
        self.cmb_city_results.addItem("Select a city...", None)
        for item in results:
            self.cmb_city_results.addItem(item.get("display_name", item.get("city", "")), item)
        self.cmb_city_results.setVisible(True)
        self.cmb_city_results.blockSignals(False)
        self.lbl_loc_status.setStyleSheet("color: #10b981; font-size: 11.5px;")
        self.lbl_loc_status.setText(f"Found {len(results)} result(s). Pick one from the dropdown.")

    def _on_city_result_selected(self, idx: int):
        item = self.cmb_city_results.itemData(idx)
        if not isinstance(item, dict):
            return
        self._apply_new_location(item)
        self.cmb_city_results.setVisible(False)
        self.lbl_loc_status.setStyleSheet("color: #10b981; font-size: 11.5px;")
        self.lbl_loc_status.setText(f"Location updated to {item['city']}, {item['country']}.")

    def _on_location_error(self, msg: str):
        self.lbl_loc_status.setStyleSheet("color: #f87171; font-size: 11.5px;")
        self.lbl_loc_status.setText(msg)

    def _on_language_changed(self):
        new_lang = str(self.cmb_language.currentData() or "en")
        old_lang = str(self.data["settings"].get("language", "en"))
        if new_lang == old_lang:
            return
        self.data["settings"]["language"] = new_lang
        self._save_data()
        set_language(new_lang)
        app_inst = QApplication.instance()
        if app_inst is not None:
            apply_qt_layout_direction(app_inst, new_lang)
        apply_qt_layout_direction(self, new_lang)
        self._update_window_title()
        self._render_schedule()

        restart = QMessageBox.question(
            self,
            tr("lang_restart_title"),
            tr("lang_restart_body"),
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
        )
        if restart == QMessageBox.StandardButton.Yes:
            self._prepare_clean_restart()
            os.execv(sys.executable, [sys.executable, str(Path(__file__).resolve())])

    # ---------------- Updates & Rollback ----------------

    def _maybe_auto_check_updates(self):
        if should_auto_check(self.data.get("settings", {})):
            self._check_for_updates(silent=True)

    def _check_for_updates(self, silent: bool = False):
        if self._shutting_down or self._force_quit:
            return
        if _is_thread_running(self._update_checker):
            return
        if _is_thread_running(self._update_installer):
            return

        repo = self.data["settings"].get("update_repo") or DEFAULT_GITHUB_REPO
        self.data["settings"]["last_update_check"] = datetime.now(timezone.utc).isoformat(timespec="seconds")
        self._save_data()

        if not silent:
            self.btn_check_update.setEnabled(False)
            self.lbl_update_status.setStyleSheet("color: #38bdf8; font-size: 12px;")
            self.lbl_update_status.setText(f"Checking {repo} for updates...")

        checker = UpdateChecker(repo=repo, current_version=APP_VERSION, silent=silent, parent=self)
        checker.update_available.connect(self._on_update_available)
        checker.up_to_date.connect(lambda v, s=silent: self._on_update_up_to_date(v, s))
        checker.check_failed.connect(lambda err, s=silent: self._on_update_check_failed(err, s))
        checker.finished.connect(self._cleanup_update_checker)
        self._track_thread(checker, "_update_checker")
        checker.start()

    def _cleanup_update_checker(self):
        self.btn_check_update.setEnabled(True)
        if self._update_checker is not None and not _is_thread_running(self._update_checker):
            self._update_checker = None

    def _on_update_available(self, rel: ReleaseInfo):
        self._available_release = rel
        self.update_banner.show_release(rel)
        self.lbl_update_status.setStyleSheet("color: #10b981; font-size: 12px; font-weight: 700;")
        self.lbl_update_status.setText(f"Update available: v{rel.version} (current: v{APP_VERSION})")

    def _on_update_up_to_date(self, latest_ver: str, silent: bool):
        if not silent:
            self.lbl_update_status.setStyleSheet("color: #10b981; font-size: 12px;")
            self.lbl_update_status.setText(f"Up to date (v{APP_VERSION}; latest: v{latest_ver}).")

    def _on_update_check_failed(self, err: str, silent: bool):
        if not silent:
            self.lbl_update_status.setStyleSheet("color: #f59e0b; font-size: 12px;")
            self.lbl_update_status.setText(err)

    def _show_release_notes(self, rel: ReleaseInfo):
        notes = rel.notes.strip() or "No release notes provided."
        body = f"Release: v{rel.version}\n"
        if rel.html_url:
            body += f"URL: {rel.html_url}\n"
        body += f"\n{notes}"
        QMessageBox.information(self, f"Release Notes — v{rel.version}", body)

    def _start_update_install(self, rel: ReleaseInfo):
        if self._shutting_down or self._force_quit:
            return
        if _is_thread_running(self._update_installer):
            return
        self.btn_check_update.setEnabled(False)
        self.btn_rollback_update.setEnabled(False)
        self.update_banner.set_installing(f"Downloading v{rel.version}...")
        self.lbl_update_status.setStyleSheet("color: #38bdf8; font-size: 12px;")
        self.lbl_update_status.setText(f"Downloading v{rel.version}...")

        installer = UpdateInstaller(rel, current_version=APP_VERSION, parent=self)
        installer.progress.connect(self._on_update_progress)
        installer.succeeded.connect(self._on_update_installed)
        installer.failed.connect(self._on_update_failed)
        self._track_thread(installer, "_update_installer")
        installer.start()

    def _on_update_progress(self, msg: str):
        self.update_banner.set_installing(msg)
        self.lbl_update_status.setText(msg)

    def _on_update_installed(self, version: str, backup_path: str):
        self._save_data()
        self.btn_rollback_update.setEnabled(has_backup())
        self._prepare_clean_restart()
        os.execv(sys.executable, [sys.executable, str(Path(__file__).resolve())])

    def _on_update_failed(self, err: str):
        self.btn_check_update.setEnabled(True)
        self.btn_rollback_update.setEnabled(has_backup())
        self.update_banner.set_error(err)
        self.lbl_update_status.setStyleSheet("color: #f87171; font-size: 12px;")
        self.lbl_update_status.setText(f"Update failed: {err}")
        QMessageBox.warning(self, "Update Failed", f"Could not install update:\n\n{err}")

    def _rollback_update(self):
        if not has_backup():
            self.btn_rollback_update.setEnabled(False)
            return
        res = QMessageBox.question(
            self,
            "Rollback Previous Version",
            "Restore the most recent backed-up version of Miqat? Your data.json will not be touched.",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
        )
        if res != QMessageBox.StandardButton.Yes:
            return
        try:
            bname, restored = rollback_last_update()
        except Exception as exc:
            self.lbl_update_status.setStyleSheet("color: #f87171; font-size: 12px;")
            self.lbl_update_status.setText(f"Rollback failed: {exc}")
            QMessageBox.warning(self, "Rollback Failed", str(exc))
            return

        self.btn_rollback_update.setEnabled(has_backup())
        self.lbl_update_status.setStyleSheet("color: #10b981; font-size: 12px;")
        self.lbl_update_status.setText(f"Restored {len(restored)} module(s) from backup '{bname}'. Restart to apply.")
        restart = QMessageBox.question(
            self,
            "Rollback Complete",
            f"Restored backup '{bname}' ({len(restored)} modules).\nRestart now to run the restored version?",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
        )
        if restart == QMessageBox.StandardButton.Yes:
            self._save_data()
            self._prepare_clean_restart()
            os.execv(sys.executable, [sys.executable, str(Path(__file__).resolve())])

    def _test_notif(self):
        if self.data["settings"]["sound_enabled"]:
            play_chime("work")
        send_desktop_notification(
            "Miqat",
            "Native KDE desktop notifications & audio chimes are working!",
            tray=self.tray,
        )

    def _export_json(self):
        path, _ = QFileDialog.getSaveFileName(self, "Export Schedule Backup", str(Path.home() / "miqat-backup.json"), "JSON (*.json)")
        if path:
            Path(path).write_text(json.dumps(self.data, indent=2, ensure_ascii=False), encoding="utf-8")
            QMessageBox.information(self, "Exported", f"Backup saved to {path}")

    def _import_json(self):
        path, _ = QFileDialog.getOpenFileName(self, "Import Schedule Backup", str(Path.home()), "JSON (*.json)")
        if path:
            try:
                loaded = json.loads(Path(path).read_text(encoding="utf-8"))
                changed = False
                if "days" in loaded:
                    self.data["days"].update(loaded["days"])
                    changed = True
                if "day_profiles" in loaded and isinstance(loaded["day_profiles"], dict):
                    self.data["day_profiles"] = loaded["day_profiles"]
                    ensure_tasks_config(self.data)
                    sync_legacy_tasks(self.data)
                    changed = True
                elif "tasks" in loaded and isinstance(loaded["tasks"], list):
                    self.data["tasks"] = loaded["tasks"]
                    self.data.setdefault("day_profiles", {})["work_day"] = list(loaded["tasks"])
                    ensure_tasks_config(self.data)
                    changed = True
                if "schedule_config" in loaded and isinstance(loaded["schedule_config"], dict):
                    self.data["schedule_config"] = loaded["schedule_config"]
                    ensure_tasks_config(self.data)
                    changed = True
                if "custom_presets" in loaded and isinstance(loaded["custom_presets"], dict):
                    self.data.setdefault("custom_presets", {}).update(loaded["custom_presets"])
                    changed = True
                if "day_overrides" in loaded and isinstance(loaded["day_overrides"], dict):
                    self.data.setdefault("day_overrides", {}).update(loaded["day_overrides"])
                    changed = True
                if "content_guard" in loaded and isinstance(loaded["content_guard"], dict):
                    self.data["content_guard"] = loaded["content_guard"]
                    ensure_guard_config(self.data)
                    changed = True
                if changed:
                    self._save_data()
                    self._sync_work_week_ui()
                    self._refresh_today_prayers()
                    self._render_schedule()
                    self.prelock_tab.refresh_tasks()
                    QMessageBox.information(self, "Imported", "Backup merged successfully.")
            except Exception as exc:
                QMessageBox.warning(self, "Import Failed", str(exc))

    # ---------------- 1-Second Ticker ----------------

    def _on_tick(self):
        now = datetime.now()
        today = date.today()
        if not self.today_blocks or (now.hour == 0 and now.minute == 0 and now.second < 2):
            if clear_stale_today_override(self.data, today):
                self._save_data()
            self._refresh_today_prayers()
            self._notified_keys.clear()
            if now.hour == 0 and now.minute == 0 and now.second < 2:
                self.selected_date = today
                self.viewing_day_type, _ = resolve_day_type(today, self.data.get("schedule_config"))
                self._render_schedule()

        now_sec = now.hour * 3600 + now.minute * 60 + now.second
        now_m = now.hour * 60 + now.minute

        cur_blk = None
        next_blk = None
        for b in self.today_blocks:
            if b["start"] <= now_m < b["end"]:
                cur_blk = b
            elif b["start"] > now_m and next_blk is None:
                next_blk = b

        if cur_blk:
            total = max(1, (cur_blk["end"] - cur_blk["start"]) * 60)
            elapsed = now_sec - cur_blk["start"] * 60
            rem_m = max(0, (cur_blk["end"] * 60 - now_sec) // 60)
            self.lbl_now.setText(tr("hero_now", title=cur_blk["title"], rem=rem_m))
            self.now_bar.setValue(max(0, min(100, int(100 * elapsed / total))))
        else:
            self.lbl_now.setText(tr("hero_now_free"))
            self.now_bar.setValue(0)

        city = str(self._location().get("city") or "Amman")
        if next_blk:
            wait_m = max(0, (next_blk["start"] * 60 - now_sec) // 60)
            h, m = divmod(wait_m, 60)
            eta = f"{h}h {m}m" if h else f"{m}m"
            self.lbl_next.setText(tr("hero_next", title=next_blk["title"], eta=eta, time=fmt_min(next_blk["start"])))
            tray_tip = f"{city} Schedule — {next_blk['title']} in {eta}"
        else:
            self.lbl_next.setText(tr("hero_done"))
            tray_tip = f"{city} Schedule — {tr('hero_done')}"

        # Zero-rebuild live indicator update (only when minute changes)
        if self.selected_date == today and now_m != self._last_tick_min:
            self._last_tick_min = now_m
            self.timeline.update_now(now_m)
            if hasattr(self, "prayer_arc"):
                self.prayer_arc.update_now(now_m)

        # Pomodoro tick
        if self.pomo_running:
            self.pomo_left_sec -= 1
            if self.pomo_left_sec <= 0:
                self._complete_pomo_phase()
            else:
                self._update_pomo_display()
                mm, ss = divmod(self.pomo_left_sec, 60)
                tray_tip = f"⏱ {mm:02d}:{ss:02d} ({self.pomo_phase.upper()}) | {tray_tip}"

        if tray_tip != self._last_tray_tip:
            self._last_tray_tip = tray_tip
            self.tray.setToolTip(tray_tip)

        # Desktop notifications check
        s = self.data["settings"]
        if s["notifications"]:
            lead = int(s["lead_minutes"])
            iso = today.isoformat()
            for b in self.today_blocks:
                # Upcoming block lead alert
                key_pre = f"{iso}:pre:{b['id']}"
                if lead > 0 and now_m == b["start"] - lead and key_pre not in self._notified_keys:
                    self._notified_keys.add(key_pre)
                    if s["sound_enabled"]:
                        play_chime("rest")
                    send_desktop_notification(
                        f"In {lead}m: {b['title']}",
                        f"{fmt_min(b['start'])} – {fmt_min(b['end'])} • {b['desc']}",
                        tray=self.tray,
                    )
                # Exact start alert
                key_start = f"{iso}:start:{b['id']}"
                if now_m == b["start"] and key_start not in self._notified_keys:
                    self._notified_keys.add(key_start)
                    if s["sound_enabled"]:
                        play_chime("work")
                    send_desktop_notification(
                        f"Now: {b['title']}",
                        b["desc"],
                        tray=self.tray,
                    )
                    self._handle_block_auto_lock(b)
                # Rocket League hard cutoff alert
                if s["rl_cutoff_alert"] and b["id"] == "rl":
                    key_rl = f"{iso}:rl_cut"
                    if now_m == b["end"] and key_rl not in self._notified_keys:
                        self._notified_keys.add(key_rl)
                        if s["sound_enabled"]:
                            play_chime("work")
                        send_desktop_notification(
                            "🛑 Rocket League Hard Cutoff!",
                            "Close the game now — time to read and protect Tahajjud & Fajr.",
                            urgency="critical",
                            tray=self.tray,
                        )


AmmanScheduleApp = MiqatApp


def main():
    try:
        export_app_icon_svg()
    except OSError:
        pass
    app = QApplication(sys.argv)
    app.setDesktopFileName("miqat")
    app.setApplicationName(BRAND_NAME)
    app.setStyleSheet(QSS)
    win = MiqatApp()
    if "--minimized" not in sys.argv:
        win.show()
        if win.should_show_first_run():
            win.run_first_run_wizard()
    sys.exit(app.exec())


if __name__ == "__main__":
    main()
