#!/usr/bin/env python3
import atexit
import json
import os
import signal
import sys
import uuid
from pathlib import Path

from PyQt6.QtCore import QEventLoop, QObject, Qt, QTimer, pyqtClassInfo, pyqtSignal, pyqtSlot
try:
    from PyQt6.QtDBus import QDBusConnection, QDBusMessage  # type: ignore[import-not-found]

    HAS_QT_DBUS = True
except Exception:
    QDBusConnection = None  # type: ignore[assignment]
    QDBusMessage = None  # type: ignore[assignment]
    HAS_QT_DBUS = False
from PyQt6.QtWidgets import (
    QApplication,
    QCheckBox,
    QComboBox,
    QDialog,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QInputDialog,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMessageBox,
    QPushButton,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)
from i18n import tr
from platform_utils import IS_WINDOWS, get_data_dir
from ui_theme import get_theme

APP_DIR = get_data_dir()
BRIDGE_IFACE = "org.ammanschedule.FocusBridge"
BRIDGE_PATH = "/Bridge"
LIST_PLUGIN = "amman_focus_list"
LOCK_PLUGIN = "amman_focus_lock"
UNLOCK_PLUGIN = "amman_focus_unlock"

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


def is_browser_window_class(cls: str) -> bool:
    """Return True if a window class or process name belongs to a protected browser."""
    low = str(cls or "").strip().lower()
    if not low:
        return False
    return any(tok in low for tok in PROTECTED_BROWSER_PROCESSES)

DEFAULT_WORKPLACES = [
    {
        "id": "sprechcard",
        "name": "SprechCard Dev",
        "apps": ["code", "antigravity", "konsole", "alacritty", "kitty"],
        "titles": ["sprechcard", "localhost", "127.0.0.1"],
    },
    {
        "id": "video",
        "name": "Video Making",
        "apps": ["resolve", "kdenlive", "obs"],
        "titles": ["davinci", "sprechcard"],
    },
    {
        "id": "uni_pdfs",
        "name": "Uni PDFs & Notes",
        "apps": ["okular", "evince", "libreoffice", "obsidian", "anki"],
        "titles": [".pdf", "anatomy", "physiology", "microbiology", "chemistry"],
    },
    {
        "id": "ai_browser",
        "name": "AI & Study Browser",
        "apps": [],
        "titles": ["gemini", "chatgpt", "claude", "scholar", "wikipedia", "pdf"],
    },
    {
        "id": "reading",
        "name": "Reading",
        "apps": ["okular", "calibre", "foliate", "evince"],
        "titles": [".pdf", ".epub"],
    },
]

DEFAULT_BLOCK_ASSIGNMENTS = {
    "sprech_am": ["sprechcard"],
    "sprech_pm": ["sprechcard", "video"],
    "flex_pm": ["sprechcard"],
    "uni_study": ["uni_pdfs", "ai_browser"],
    "afternoon": ["uni_pdfs", "ai_browser", "sprechcard"],
    "reading": ["reading"],
}

ASSIGNABLE_BLOCKS = [
    ("sprech_am", "SprechCard (Morning Deep Work)"),
    ("sprech_pm", "SprechCard (Evening Dev / Video)"),
    ("flex_pm", "SprechCard / Evening Flex"),
    ("uni_study", "Uni Studying"),
    ("afternoon", "Afternoon (Uni / SprechCard)"),
    ("reading", "Reading a Book"),
]


def ensure_workspace_config(data: dict) -> None:
    if "workplaces" not in data or not isinstance(data["workplaces"], list):
        data["workplaces"] = json.loads(json.dumps(DEFAULT_WORKPLACES))
    if "block_workplaces" not in data or not isinstance(data["block_workplaces"], dict):
        data["block_workplaces"] = json.loads(json.dumps(DEFAULT_BLOCK_ASSIGNMENTS))
    data.setdefault("auto_lock_mode", "prompt")  # "prompt" | "instant" | "off"


def get_block_workplace_ids(data: dict, block_id: str | None) -> list[str]:
    ensure_workspace_config(data)
    if not block_id:
        return []
    valid = {wp["id"] for wp in data["workplaces"]}
    return [wid for wid in data["block_workplaces"].get(block_id, []) if wid in valid]


def collect_rules(data: dict, workplace_ids: list[str]) -> tuple[list[str], list[str], list[str]]:
    """Return (apps, titles, names) merged across all selected working places."""
    ensure_workspace_config(data)
    wp_map = {wp["id"]: wp for wp in data["workplaces"]}
    apps: list[str] = []
    titles: list[str] = []
    names: list[str] = []
    for wid in workplace_ids:
        wp = wp_map.get(wid)
        if not wp:
            continue
        names.append(wp["name"])
        for a in wp.get("apps", []):
            a = a.strip().lower()
            if a and a not in apps:
                apps.append(a)
        for t in wp.get("titles", []):
            t = t.strip().lower()
            if t and t not in titles:
                titles.append(t)
    return apps, titles, names


def window_matches_rules(win: dict, apps: list[str], titles: list[str]) -> bool:
    cls = (win.get("app") or "").lower()
    cap = (win.get("title") or "").lower()
    if any(a in cls for a in apps):
        return True
    if any(t in cap for t in titles):
        return True
    return False


# ---------------------------------------------------------------------------
# KWin D-Bus Bridge & Enforcer
# ---------------------------------------------------------------------------

@pyqtClassInfo("D-Bus Interface", BRIDGE_IFACE)
class _KWinBridge(QObject):
    windows_received = pyqtSignal(list)

    @pyqtSlot(str)
    def receiveWindows(self, payload: str):
        try:
            data = json.loads(payload)
            if isinstance(data, list):
                self.windows_received.emit(data)
                return
        except Exception:
            pass
        self.windows_received.emit([])


class KWinFocusManager(QObject):
    """Lists open windows and enforces Window + Working Place rules via KWin D-Bus."""

    def __init__(self, parent=None):
        super().__init__(parent)
        APP_DIR.mkdir(parents=True, exist_ok=True)
        self.bus = None
        self.service_name = f"org.ammanschedule.FocusBridge.p{os.getpid()}"
        self.bridge = _KWinBridge()
        if not IS_WINDOWS and HAS_QT_DBUS and QDBusConnection is not None:
            try:
                bus = QDBusConnection.sessionBus()
                if bus is not None and bus.isConnected():
                    self.bus = bus
                    self.bus.registerService(self.service_name)
                    self.bus.registerObject(
                        BRIDGE_PATH,
                        self.bridge,
                        QDBusConnection.RegisterOption.ExportAllSlots,
                    )
            except Exception:
                self.bus = None
        self.is_locked = False
        self._lock_script_id: int | None = None
        self._restore_ids: list[str] = []
        atexit.register(self.unlock)

    def _dbus_call(self, path: str, iface: str, method: str, args: list | None = None):
        if self.bus is None or QDBusMessage is None:
            return None
        msg = QDBusMessage.createMethodCall("org.kde.KWin", path, iface, method)
        if args:
            msg.setArguments(args)
        return self.bus.call(msg)

    def _unload_script(self, plugin_name: str, script_id: int | None = None):
        if self.bus is None:
            return
        if script_id is not None and script_id >= 0:
            self._dbus_call(f"/Scripting/Script{script_id}", "org.kde.kwin.Script", "stop")
        self._dbus_call("/Scripting", "org.kde.kwin.Scripting", "unloadScript", [plugin_name])

    def _load_and_run_js(self, js_code: str, filename: str, plugin_name: str) -> int:
        if self.bus is None or QDBusMessage is None:
            return -1
        self._unload_script(plugin_name)
        js_path = APP_DIR / filename
        js_path.write_text(js_code, encoding="utf-8")

        reply = self._dbus_call(
            "/Scripting", "org.kde.kwin.Scripting", "loadScript", [str(js_path), plugin_name]
        )
        if reply is None or reply.type() == QDBusMessage.MessageType.ErrorMessage or not reply.arguments():
            return -1

        script_id = int(reply.arguments()[0])
        if script_id < 0:
            return -1

        run_reply = self._dbus_call(f"/Scripting/Script{script_id}", "org.kde.kwin.Script", "run")
        if run_reply is not None and run_reply.type() == QDBusMessage.MessageType.ErrorMessage:
            alt = self._dbus_call(f"/{script_id}", "org.kde.kwin.Script", "run")
            if alt is not None and alt.type() == QDBusMessage.MessageType.ErrorMessage:
                self._dbus_call("/Scripting", "org.kde.kwin.Scripting", "start")
        return script_id

    def list_windows(self, timeout_ms: int = 1200) -> list[dict]:
        if self.bus is None:
            return []
        self_pid = os.getpid()
        js = f"""
        (function () {{
            var SELF_PID = {self_pid};
            var wins = (typeof workspace.windowList === "function")
                ? workspace.windowList()
                : workspace.clientList();
            var out = [];
            for (var i = 0; i < wins.length; i++) {{
                var w = wins[i];
                if (!w || !w.normalWindow || w.specialWindow || w.skipTaskbar) continue;
                var title = String(w.caption || "");
                var cls = String(w.resourceClass || "");
                var clsLower = cls.toLowerCase();
                if (!title && !cls) continue;
                if (typeof w.pid === "number" && w.pid === SELF_PID) continue;
                if (clsLower.indexOf("miqat") !== -1 || clsLower.indexOf("amman-schedule") !== -1) continue;
                if (title.indexOf("Miqat") !== -1) continue;
                if (title.indexOf("Miqat Focus HUD") !== -1) continue;
                if (title.indexOf("Amman Prayer-Anchored Schedule") !== -1) continue;
                if (title.indexOf("Amman Focus HUD") !== -1) continue;
                if (title.indexOf("Pre-Lock-In") !== -1) continue;
                out.push({{
                    id: String(w.internalId),
                    title: title,
                    app: cls,
                    minimized: !!w.minimized
                }});
            }}
            callDBus(
                {json.dumps(self.service_name)},
                {json.dumps(BRIDGE_PATH)},
                {json.dumps(BRIDGE_IFACE)},
                "receiveWindows",
                JSON.stringify(out)
            );
        }})();
        """
        result: list[dict] = []
        loop = QEventLoop()

        def on_recv(wins):
            result.extend(wins)
            if loop.isRunning():
                loop.quit()

        self.bridge.windows_received.connect(on_recv)
        timer = QTimer()
        timer.setSingleShot(True)
        timer.timeout.connect(loop.quit)
        timer.start(timeout_ms)

        sid = self._load_and_run_js(js, "kwin_list.js", LIST_PLUGIN)
        if sid >= 0:
            loop.exec()
            self._unload_script(LIST_PLUGIN, sid)

        try:
            self.bridge.windows_received.disconnect(on_recv)
        except Exception:
            pass
        return result

    def lock_to_workspace(
        self,
        allowed_ids: list[str],
        allowed_apps: list[str],
        allowed_titles: list[str],
        restore_ids: list[str],
    ) -> bool:
        if not allowed_ids and not allowed_apps and not allowed_titles:
            return False
        self.unlock(restore=False)
        self._restore_ids = list(restore_ids)

        clean_apps = [a.strip().lower() for a in allowed_apps if a.strip()]
        clean_titles = [t.strip().lower() for t in allowed_titles if t.strip()]

        self_pid = os.getpid()
        js = f"""
        (function () {{
            var SELF_PID = {self_pid};
            var ALLOWED_IDS = {json.dumps(allowed_ids)};
            var ALLOWED_APPS = {json.dumps(clean_apps)};
            var ALLOWED_TITLES = {json.dumps(clean_titles)};
            var active = true;
            var busy = false;
            var watched = {{}};

            function getWins() {{
                return (typeof workspace.windowList === "function")
                    ? workspace.windowList()
                    : workspace.clientList();
            }}

            function isHudOrSystem(w) {{
                var cap = String(w.caption || "");
                var clsLower = String(w.resourceClass || "").toLowerCase();
                if (typeof w.pid === "number" && w.pid === SELF_PID) return true;
                if (clsLower.indexOf("miqat") !== -1 || clsLower.indexOf("amman-schedule") !== -1) return true;
                if (cap.indexOf("Miqat Focus HUD") !== -1) return true;
                if (cap.indexOf("Miqat") !== -1) return true;
                if (cap.indexOf("Amman Prayer-Anchored Schedule") !== -1) return true;
                if (cap.indexOf("Amman Focus HUD") !== -1) return true;
                if (cap.indexOf("Unlock Focus Early") !== -1) return true;
                if (!w.normalWindow || w.specialWindow || w.skipTaskbar) return true;
                if (w.popupWindow || w.utility) return true;
                return false;
            }}

            function matchesRule(w) {{
                var cls = String(w.resourceClass || "").toLowerCase();
                var cap = String(w.caption || "").toLowerCase();
                for (var i = 0; i < ALLOWED_APPS.length; i++) {{
                    if (cls.indexOf(ALLOWED_APPS[i]) !== -1) return true;
                }}
                if (ALLOWED_TITLES.length > 0) {{
                    if (cap.indexOf("new tab") !== -1 || cap.indexOf("about:blank") !== -1) {{
                        if (cls.indexOf("edge") !== -1 || cls.indexOf("firefox") !== -1 || cls.indexOf("chrom") !== -1 || cls.indexOf("brave") !== -1) {{
                            return true;
                        }}
                    }}
                    for (var j = 0; j < ALLOWED_TITLES.length; j++) {{
                        if (cap.indexOf(ALLOWED_TITLES[j]) !== -1) return true;
                    }}
                }}
                return false;
            }}

            function isAllowed(w) {{
                if (!w) return true;
                if (isHudOrSystem(w)) return true;
                if (ALLOWED_IDS.indexOf(String(w.internalId)) !== -1) return true;
                if (matchesRule(w)) return true;
                if (w.transientFor && isAllowed(w.transientFor)) return true;
                return false;
            }}

            function findPrimary(wins) {{
                for (var i = 0; i < wins.length; i++) {{
                    if (!isHudOrSystem(wins[i]) && isAllowed(wins[i])) return wins[i];
                }}
                return null;
            }}

            function watchWindow(w) {{
                if (!w || !w.internalId) return;
                var id = String(w.internalId);
                if (watched[id]) return;
                watched[id] = true;
                if (ALLOWED_TITLES.length > 0 && w.captionChanged) {{
                    w.captionChanged.connect(function () {{ enforce(); }});
                }}
            }}

            function enforce() {{
                if (!active || busy) return;
                busy = true;
                try {{
                    var wins = getWins();
                    for (var k = 0; k < wins.length; k++) watchWindow(wins[k]);
                    var primary = findPrimary(wins);
                    if (!primary && ALLOWED_APPS.length === 0 && ALLOWED_TITLES.length === 0) {{
                        active = false;
                        return;
                    }}
                    // Focus Lock only minimizes non-allowed desktop windows.
                    // Never close or kill browser processes (tab closing is delegated
                    // to the Miqat Guard MV3 extension over the localhost bridge).
                    for (var i = 0; i < wins.length; i++) {{
                        var w = wins[i];
                        if (!isAllowed(w) && !w.minimized) {{
                            w.minimized = true;
                        }}
                    }}
                    var cur = workspace.activeWindow;
                    if (primary && (!cur || !isAllowed(cur))) {{
                        if (primary.minimized) primary.minimized = false;
                        workspace.activeWindow = primary;
                    }}
                }} finally {{
                    busy = false;
                }}
            }}

            if (workspace.windowActivated) {{
                workspace.windowActivated.connect(function () {{ enforce(); }});
            }}
            if (workspace.windowAdded) {{
                workspace.windowAdded.connect(function (w) {{
                    watchWindow(w);
                    enforce();
                }});
            }}
            enforce();
        }})();
        """
        sid = self._load_and_run_js(js, "kwin_lock.js", LOCK_PLUGIN)
        if sid < 0:
            return False
        self._lock_script_id = sid
        self.is_locked = True
        return True

    def unlock(self, restore: bool = True):
        if not self.is_locked and self._lock_script_id is None:
            return
        self._unload_script(LOCK_PLUGIN, self._lock_script_id)
        self._lock_script_id = None
        self.is_locked = False

        if restore and self._restore_ids:
            restore_js = f"""
            (function () {{
                var RESTORE = {json.dumps(self._restore_ids)};
                var wins = (typeof workspace.windowList === "function")
                    ? workspace.windowList()
                    : workspace.clientList();
                for (var i = 0; i < wins.length; i++) {{
                    var w = wins[i];
                    if (RESTORE.indexOf(String(w.internalId)) !== -1) {{
                        w.minimized = false;
                    }}
                }}
            }})();
            """
            sid = self._load_and_run_js(restore_js, "kwin_unlock.js", UNLOCK_PLUGIN)
            if sid >= 0:
                QTimer.singleShot(300, lambda s=sid: self._unload_script(UNLOCK_PLUGIN, s))
        self._restore_ids = []


# ---------------------------------------------------------------------------
# Pre-Lock-In Dialog (Multi-Workspace + Specific Windows)
# ---------------------------------------------------------------------------

class WindowPickerDialog(QDialog):
    """Pre-Lock-In screen: select 1+ Working Places and/or specific open windows."""

    def __init__(
        self,
        manager: KWinFocusManager,
        data: dict,
        default_workplace_ids: list[str] | None = None,
        block_title: str | None = None,
        parent=None,
    ):
        super().__init__(parent)
        ensure_workspace_config(data)
        self.manager = manager
        self.data = data
        self.setWindowTitle("Pre-Lock-In — Choose Working Places & Windows")
        self.setMinimumSize(720, 580)

        self.selected_workplace_ids: list[str] = list(default_workplace_ids or [])
        self.manual_window_ids: list[str] = []
        self.selected_ids: list[str] = []
        self.selected_apps: list[str] = []
        self.selected_titles_rules: list[str] = []
        self.selected_labels: list[str] = []
        self.restore_ids: list[str] = []
        self.start_without_lock = False
        self.strict_mode = True
        self._windows: list[dict] = []

        lay = QVBoxLayout(self)
        lay.setSpacing(10)

        title_txt = (
            f"Pre-Lock-In for: {block_title}"
            if block_title
            else "Pre-Lock-In — Choose Your Working Place(s)"
        )
        t = get_theme()
        hdr = QLabel(title_txt)
        hdr.setStyleSheet(f"font-size: 16px; font-weight: 800; color: {t['text']};")
        lay.addWidget(hdr)

        sub = QLabel(
            "Select one or more Working Places below (auto-allows matching apps/tabs even if opened mid-session), "
            "and optionally add extra open windows."
        )
        sub.setWordWrap(True)
        sub.setStyleSheet(f"color: {t['text_secondary']}; font-size: 12px;")
        lay.addWidget(sub)

        # Section 1: Working Places (multi-select)
        wp_lbl = QLabel("1. Working Places (select 1 or more):")
        wp_lbl.setStyleSheet(f"font-weight: 700; color: {t['accent']};")
        lay.addWidget(wp_lbl)

        self.wp_frame = QFrame()
        self.wp_frame.setObjectName("card")
        self.wp_grid = QGridLayout(self.wp_frame)
        self.wp_grid.setSpacing(7)
        self.wp_grid.setContentsMargins(10, 10, 10, 10)
        lay.addWidget(self.wp_frame)
        self._render_workplaces()

        # Section 2: Open Windows
        win_hdr = QHBoxLayout()
        wl = QLabel("2. Currently Open Windows (auto-matched + manual picks):")
        wl.setStyleSheet(f"font-weight: 700; color: {t['accent']};")
        self.txt_filter = QLineEdit()
        self.txt_filter.setPlaceholderText("Filter windows...")
        self.txt_filter.setMaximumWidth(210)
        self.txt_filter.textChanged.connect(self._render_cards)
        btn_ref = QPushButton("↻ Refresh")
        btn_ref.clicked.connect(self.refresh_windows)
        win_hdr.addWidget(wl)
        win_hdr.addStretch()
        win_hdr.addWidget(self.txt_filter)
        win_hdr.addWidget(btn_ref)
        lay.addLayout(win_hdr)

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        self.grid_widget = QWidget()
        self.grid = QGridLayout(self.grid_widget)
        self.grid.setSpacing(8)
        self.grid.setAlignment(Qt.AlignmentFlag.AlignTop)
        scroll.setWidget(self.grid_widget)
        lay.addWidget(scroll, 1)

        # Strict mode + buttons
        self.chk_strict = QCheckBox('Strict Unlock (require typing "break focus" to unlock early)')
        self.chk_strict.setChecked(True)
        lay.addWidget(self.chk_strict)

        btns = QHBoxLayout()
        btn_nolock = QPushButton("Start Without Lock")
        btn_nolock.clicked.connect(self._accept_no_lock)
        btn_cancel = QPushButton("Cancel")
        btn_cancel.clicked.connect(self.reject)
        self.btn_lock = QPushButton("🔒 Lock In & Start")
        self.btn_lock.setObjectName("primary")
        self.btn_lock.clicked.connect(self._accept_locked)

        btns.addWidget(btn_nolock)
        btns.addStretch()
        btns.addWidget(btn_cancel)
        btns.addWidget(self.btn_lock)
        lay.addLayout(btns)

        self.refresh_windows()

    def _wp_style(self, active: bool) -> str:
        t = get_theme()
        if active:
            return (
                "text-align: left; padding: 8px 10px; border-radius: 8px; "
                f"background-color: {t['floating_bg']}; border: 2px solid {t['accent']}; color: {t['on_floating']}; font-weight: 700;"
            )
        return (
            "text-align: left; padding: 8px 10px; border-radius: 8px; "
            f"background-color: {t['surface']}; border: 1px solid {t['border']}; color: {t['text_secondary']};"
        )

    def _render_workplaces(self):
        while self.wp_grid.count():
            it = self.wp_grid.takeAt(0)
            if it.widget():
                it.widget().deleteLater()

        wps = self.data["workplaces"]
        for idx, wp in enumerate(wps):
            active = wp["id"] in self.selected_workplace_ids
            summary_parts = []
            if wp.get("apps"):
                summary_parts.append("apps: " + ", ".join(wp["apps"][:3]))
            if wp.get("titles"):
                summary_parts.append("titles: " + ", ".join(wp["titles"][:3]))
            sub = " • ".join(summary_parts) or "No rules set"
            if len(sub) > 46:
                sub = sub[:43] + "..."

            btn = QPushButton(f"{'✓ ' if active else ''}{wp['name']}\n{sub}")
            btn.setCheckable(True)
            btn.setChecked(active)
            btn.setStyleSheet(self._wp_style(active))
            btn.toggled.connect(lambda checked, wid=wp["id"]: self._toggle_workplace(wid, checked))
            self.wp_grid.addWidget(btn, idx // 3, idx % 3)

    def _toggle_workplace(self, wid: str, checked: bool):
        if checked and wid not in self.selected_workplace_ids:
            self.selected_workplace_ids.append(wid)
        elif not checked and wid in self.selected_workplace_ids:
            self.selected_workplace_ids.remove(wid)
        self._render_workplaces()
        self._render_cards()

    def refresh_windows(self):
        self._windows = self.manager.list_windows()
        self._render_cards()

    def _card_style(self, matched: bool, manual: bool) -> str:
        t = get_theme()
        if matched:
            return (
                "text-align: left; padding: 9px 11px; border-radius: 9px; "
                f"background-color: {t['floating_bg']}; border: 2px solid {t['ok']}; color: {t['on_floating']}; font-weight: 700;"
            )
        if manual:
            return (
                "text-align: left; padding: 9px 11px; border-radius: 9px; "
                f"background-color: {t['primary_soft']}; border: 2px solid {t['primary']}; color: {t['text']}; font-weight: 700;"
            )
        return (
            "text-align: left; padding: 9px 11px; border-radius: 9px; "
            f"background-color: {t['surface']}; border: 1px solid {t['border']}; color: {t['text_secondary']};"
        )

    def _render_cards(self):
        while self.grid.count():
            it = self.grid.takeAt(0)
            if it.widget():
                it.widget().deleteLater()

        apps, titles, _ = collect_rules(self.data, self.selected_workplace_ids)
        q = self.txt_filter.text().strip().lower()
        shown = [
            w for w in self._windows
            if not q or q in w["title"].lower() or q in w["app"].lower()
        ]

        if not shown:
            lbl = QLabel(
                "No open windows detected yet.\n"
                "You can still Lock In using your selected Working Place rules and open your app right after."
            )
            lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
            lbl.setStyleSheet(f"color: {get_theme()['text_secondary']}; padding: 24px;")
            self.grid.addWidget(lbl, 0, 0)
            self._update_lock_btn()
            return

        for idx, w in enumerate(shown):
            matched = window_matches_rules(w, apps, titles)
            manual = w["id"] in self.manual_window_ids
            app_name = (w["app"].split(".")[-1] if w["app"] else "Window").upper()
            title = w["title"] if len(w["title"]) <= 44 else w["title"][:41] + "..."
            badge = "  ✓ AUTO-MATCHED" if matched else ("  ✓ PICKED" if manual else "")
            btn = QPushButton(f"{app_name}{badge}\n{title}")
            btn.setCheckable(True)
            btn.setChecked(matched or manual)
            btn.setMinimumHeight(68)
            btn.setStyleSheet(self._card_style(matched, manual))
            btn.toggled.connect(
                lambda checked, wid=w["id"], is_m=matched: self._toggle_manual_window(wid, checked, is_m)
            )
            self.grid.addWidget(btn, idx // 2, idx % 2)

        self._update_lock_btn()

    def _toggle_manual_window(self, wid: str, checked: bool, is_matched: bool):
        if is_matched:
            self._render_cards()
            return
        if checked and wid not in self.manual_window_ids:
            self.manual_window_ids.append(wid)
        elif not checked and wid in self.manual_window_ids:
            self.manual_window_ids.remove(wid)
        self._render_cards()

    def _update_lock_btn(self):
        n_wp = len(self.selected_workplace_ids)
        n_win = len(self.manual_window_ids)
        ok = (n_wp > 0) or (n_win > 0)
        self.btn_lock.setEnabled(ok)
        parts = []
        if n_wp:
            parts.append(f"{n_wp} Working Place{'s' if n_wp != 1 else ''}")
        if n_win:
            parts.append(f"+{n_win} Window{'s' if n_win != 1 else ''}")
        self.btn_lock.setText(f"🔒 Lock In ({' '.join(parts)})" if ok else "🔒 Select a Working Place or Window")

    def _accept_no_lock(self):
        self.start_without_lock = True
        self.accept()

    def _accept_locked(self):
        self.strict_mode = self.chk_strict.isChecked()
        apps, titles, wp_names = collect_rules(self.data, self.selected_workplace_ids)
        self.selected_apps = apps
        self.selected_titles_rules = titles

        matched_ids = [
            w["id"] for w in self._windows if window_matches_rules(w, apps, titles)
        ]
        self.selected_ids = list(dict.fromkeys(matched_ids + self.manual_window_ids))

        id_map = {w["id"]: w for w in self._windows}
        extra_labels = [
            (id_map[wid]["app"] or id_map[wid]["title"])
            for wid in self.manual_window_ids
            if wid in id_map
        ]
        self.selected_labels = wp_names + extra_labels
        self.restore_ids = [
            w["id"]
            for w in self._windows
            if not w["minimized"] and w["id"] not in self.selected_ids
        ]
        self.accept()


# ---------------------------------------------------------------------------
# Pre-Lock-In & Workspaces Configuration Tab
# ---------------------------------------------------------------------------

class PreLockInTab(QWidget):
    """Manage custom Working Places and auto-assign 1+ Working Places per schedule block."""

    def __init__(self, data: dict, manager: KWinFocusManager, on_save, parent=None):
        super().__init__(parent)
        ensure_workspace_config(data)
        self.data = data
        self.manager = manager
        self.on_save = on_save
        self._current_wp_id: str | None = None

        lay = QVBoxLayout(self)
        lay.setSpacing(10)

        # Top Bar: Auto-Lock Behavior
        top_card = QFrame()
        top_card.setObjectName("heroCard")
        tl = QHBoxLayout(top_card)
        tl.setContentsMargins(12, 10, 12, 10)
        self._lbl_when_start = QLabel(tr("fl_when_start"))
        tl.addWidget(self._lbl_when_start)
        self.cmb_autolock = QComboBox()
        self.cmb_autolock.addItems([
            tr("fl_mode_prompt"),
            tr("fl_mode_instant"),
            tr("fl_mode_manual"),
        ])
        mode_idx = {"prompt": 0, "instant": 1, "off": 2}.get(self.data.get("auto_lock_mode", "prompt"), 0)
        self.cmb_autolock.setCurrentIndex(mode_idx)
        self.cmb_autolock.currentIndexChanged.connect(self._on_autolock_changed)
        tl.addWidget(self.cmb_autolock)
        tl.addStretch()
        lay.addWidget(top_card)

        # Middle: Working Places Editor
        mid = QHBoxLayout()
        mid.setSpacing(10)

        # Left list
        left = QFrame()
        left.setObjectName("card")
        ll = QVBoxLayout(left)
        ll.setContentsMargins(10, 10, 10, 10)
        self._lbl_your_wps = QLabel(tr("fl_your_wps"))
        ll.addWidget(self._lbl_your_wps)
        self.lst_wp = QListWidget()
        self.lst_wp.currentItemChanged.connect(self._on_select_wp)
        ll.addWidget(self.lst_wp, 1)

        lb = QHBoxLayout()
        self._btn_add_wp = QPushButton(tr("fl_btn_new"))
        self._btn_add_wp.setObjectName("accent")
        self._btn_add_wp.clicked.connect(self._add_wp)
        self._btn_del_wp = QPushButton(tr("fl_btn_delete"))
        self._btn_del_wp.clicked.connect(self._delete_wp)
        lb.addWidget(self._btn_add_wp)
        lb.addWidget(self._btn_del_wp)
        ll.addLayout(lb)
        mid.addWidget(left, 1)

        # Right editor
        right = QFrame()
        right.setObjectName("card")
        rl = QVBoxLayout(right)
        rl.setContentsMargins(12, 10, 12, 10)
        rl.setSpacing(8)
        self._lbl_edit_wp = QLabel(tr("fl_edit_wp"))
        rl.addWidget(self._lbl_edit_wp)

        self.txt_wp_name = QLineEdit()
        self.txt_wp_name.setPlaceholderText(tr("fl_ph_name"))
        self._lbl_wp_name = QLabel(tr("fl_lbl_name"))
        rl.addWidget(self._lbl_wp_name)
        rl.addWidget(self.txt_wp_name)

        self.txt_wp_apps = QLineEdit()
        self.txt_wp_apps.setPlaceholderText(tr("fl_ph_apps"))
        self._lbl_wp_apps = QLabel(tr("fl_lbl_apps"))
        rl.addWidget(self._lbl_wp_apps)
        rl.addWidget(self.txt_wp_apps)

        self.txt_wp_titles = QLineEdit()
        self.txt_wp_titles.setPlaceholderText(tr("fl_ph_titles"))
        self._lbl_wp_titles = QLabel(tr("fl_lbl_titles"))
        rl.addWidget(self._lbl_wp_titles)
        rl.addWidget(self.txt_wp_titles)

        eb = QHBoxLayout()
        self._btn_grab = QPushButton(tr("fl_btn_grab"))
        self._btn_grab.clicked.connect(self._grab_from_open)
        self._btn_save_wp = QPushButton(tr("fl_btn_save_wp"))
        self._btn_save_wp.setObjectName("primary")
        self._btn_save_wp.clicked.connect(self._save_current_wp)
        eb.addWidget(self._btn_grab)
        eb.addStretch()
        eb.addWidget(self._btn_save_wp)
        rl.addLayout(eb)
        rl.addStretch()
        mid.addWidget(right, 2)
        lay.addLayout(mid, 1)

        # Bottom: Block Auto-Assignments
        self._lbl_assign = QLabel(tr("fl_assign_lbl"))
        self._lbl_assign.setStyleSheet(f"font-weight: 700; color: {get_theme()['primary']};")
        lay.addWidget(self._lbl_assign)

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        self.assign_box = QWidget()
        self.assign_layout = QVBoxLayout(self.assign_box)
        self.assign_layout.setSpacing(6)
        self.assign_layout.setContentsMargins(2, 2, 6, 2)
        scroll.setWidget(self.assign_box)
        lay.addWidget(scroll, 1)

        self._refresh_wp_list()
        self._refresh_assignments()
        self.apply_theme()

    def apply_theme(self, theme_id: str | None = None) -> None:
        t = get_theme(theme_id)
        self._lbl_assign.setStyleSheet(f"font-weight: 700; color: {t['primary']};")

    def _on_autolock_changed(self, idx: int):
        self.data["auto_lock_mode"] = ("prompt", "instant", "off")[idx]
        self.on_save()

    def _refresh_wp_list(self, select_id: str | None = None):
        self.lst_wp.blockSignals(True)
        self.lst_wp.clear()
        target_row = 0
        for i, wp in enumerate(self.data["workplaces"]):
            item = QListWidgetItem(wp["name"])
            item.setData(Qt.ItemDataRole.UserRole, wp["id"])
            self.lst_wp.addItem(item)
            if select_id and wp["id"] == select_id:
                target_row = i
        self.lst_wp.blockSignals(False)
        if self.lst_wp.count() > 0:
            self.lst_wp.setCurrentRow(target_row)
            self._on_select_wp(self.lst_wp.currentItem(), None)

    def _on_select_wp(self, cur: QListWidgetItem | None, _prev):
        if not cur:
            self._current_wp_id = None
            return
        wid = cur.data(Qt.ItemDataRole.UserRole)
        self._current_wp_id = wid
        wp = next((w for w in self.data["workplaces"] if w["id"] == wid), None)
        if not wp:
            return
        self.txt_wp_name.setText(wp.get("name", ""))
        self.txt_wp_apps.setText(", ".join(wp.get("apps", [])))
        self.txt_wp_titles.setText(", ".join(wp.get("titles", [])))

    def _add_wp(self):
        new_id = "wp_" + uuid.uuid4().hex[:6]
        self.data["workplaces"].append({
            "id": new_id,
            "name": "New Working Place",
            "apps": [],
            "titles": [],
        })
        self.on_save()
        self._refresh_wp_list(select_id=new_id)
        self._refresh_assignments()
        self.txt_wp_name.setFocus()
        self.txt_wp_name.selectAll()

    def _delete_wp(self):
        if not self._current_wp_id:
            return
        self.data["workplaces"] = [w for w in self.data["workplaces"] if w["id"] != self._current_wp_id]
        for bid, lst in self.data["block_workplaces"].items():
            self.data["block_workplaces"][bid] = [x for x in lst if x != self._current_wp_id]
        self.on_save()
        self._refresh_wp_list()
        self._refresh_assignments()

    def _save_current_wp(self):
        if not self._current_wp_id:
            return
        wp = next((w for w in self.data["workplaces"] if w["id"] == self._current_wp_id), None)
        if not wp:
            return
        wp["name"] = self.txt_wp_name.text().strip() or "Unnamed"
        wp["apps"] = [x.strip().lower() for x in self.txt_wp_apps.text().split(",") if x.strip()]
        wp["titles"] = [x.strip().lower() for x in self.txt_wp_titles.text().split(",") if x.strip()]
        self.on_save()
        self._refresh_wp_list(select_id=self._current_wp_id)
        self._refresh_assignments()

    def _grab_from_open(self):
        wins = self.manager.list_windows()
        if not wins:
            QMessageBox.information(self, "No Windows", "Open the app you want to add, then try again.")
            return
        choices = [f"{w['app']}  —  {w['title'][:48]}" for w in wins]
        pick, ok = QInputDialog.getItem(
            self,
            "Grab App Class",
            "Select an open window to add its app class to Allowed Apps:",
            choices,
            0,
            False,
        )
        if ok and pick:
            app_cls = pick.split("  —  ")[0].strip().lower()
            cur = [x.strip().lower() for x in self.txt_wp_apps.text().split(",") if x.strip()]
            if app_cls and app_cls not in cur:
                cur.append(app_cls)
                self.txt_wp_apps.setText(", ".join(cur))

    def refresh_tasks(self):
        self._refresh_assignments()

    def retranslate(self):
        self._lbl_when_start.setText(tr("fl_when_start"))
        self.cmb_autolock.blockSignals(True)
        for i, key in enumerate(("fl_mode_prompt", "fl_mode_instant", "fl_mode_manual")):
            self.cmb_autolock.setItemText(i, tr(key))
        self.cmb_autolock.blockSignals(False)
        self._lbl_your_wps.setText(tr("fl_your_wps"))
        self._btn_add_wp.setText(tr("fl_btn_new"))
        self._btn_del_wp.setText(tr("fl_btn_delete"))
        self._lbl_edit_wp.setText(tr("fl_edit_wp"))
        self._lbl_wp_name.setText(tr("fl_lbl_name"))
        self.txt_wp_name.setPlaceholderText(tr("fl_ph_name"))
        self._lbl_wp_apps.setText(tr("fl_lbl_apps"))
        self.txt_wp_apps.setPlaceholderText(tr("fl_ph_apps"))
        self._lbl_wp_titles.setText(tr("fl_lbl_titles"))
        self.txt_wp_titles.setPlaceholderText(tr("fl_ph_titles"))
        self._btn_grab.setText(tr("fl_btn_grab"))
        self._btn_save_wp.setText(tr("fl_btn_save_wp"))
        self._lbl_assign.setText(tr("fl_assign_lbl"))
        self._refresh_assignments()

    def _refresh_assignments(self):
        while self.assign_layout.count():
            it = self.assign_layout.takeAt(0)
            if it.widget():
                it.widget().deleteLater()

        wps = self.data["workplaces"]
        try:
            from scheduler_engine import get_all_profile_tasks
            tasks = get_all_profile_tasks(self.data)
        except Exception:
            tasks = self.data.get("tasks", [])
        if tasks:
            assignable = [
                (t["id"], t.get("title", t["id"]))
                for t in tasks
                if t.get("enabled", True) and t.get("focusable", False)
            ]
        else:
            assignable = list(ASSIGNABLE_BLOCKS)

        if not assignable:
            empty = QLabel(tr("fl_no_focusable"))
            empty.setStyleSheet("color: #94a3b8; padding: 12px;")
            self.assign_layout.addWidget(empty)
            self.assign_layout.addStretch()
            return

        for bid, btitle in assignable:
            card = QFrame()
            card.setObjectName("card")
            hl = QHBoxLayout(card)
            hl.setContentsMargins(10, 7, 10, 7)

            lbl = QLabel(btitle)
            lbl.setStyleSheet("font-weight: 700; min-width: 220px;")
            hl.addWidget(lbl)

            assigned = self.data["block_workplaces"].setdefault(bid, [])
            for wp in wps:
                cb = QCheckBox(wp["name"])
                cb.setChecked(wp["id"] in assigned)
                cb.toggled.connect(
                    lambda checked, b=bid, w=wp["id"]: self._toggle_assignment(b, w, checked)
                )
                hl.addWidget(cb)
            hl.addStretch()
            self.assign_layout.addWidget(card)
        self.assign_layout.addStretch()

    def _toggle_assignment(self, bid: str, wid: str, checked: bool):
        lst = self.data["block_workplaces"].setdefault(bid, [])
        if checked and wid not in lst:
            lst.append(wid)
        elif not checked and wid in lst:
            lst.remove(wid)
        self.on_save()


# ---------------------------------------------------------------------------
# Floating Corner HUD Pill & Early Unlock Prompt
# ---------------------------------------------------------------------------

class FocusHudPill(QFrame):
    """Tiny draggable floating countdown pill visible during Focus Lock."""

    def __init__(self, on_unlock):
        super().__init__(
            None,
            Qt.WindowType.Tool
            | Qt.WindowType.WindowStaysOnTopHint
            | Qt.WindowType.FramelessWindowHint,
        )
        self.setWindowTitle("Miqat Focus HUD")
        self._drag_pos = None
        lay = QHBoxLayout(self)
        lay.setContentsMargins(12, 6, 8, 6)
        lay.setSpacing(10)

        self.lbl = QLabel(tr("fl_hud_locked"))
        self._btn_unlock = QPushButton(tr("fl_hud_unlock"))
        self._btn_unlock.clicked.connect(on_unlock)
        lay.addWidget(self.lbl)
        lay.addWidget(self._btn_unlock)
        self.apply_theme()

    def apply_theme(self, theme_id: str | None = None) -> None:
        t = get_theme(theme_id)
        self.setStyleSheet(
            f"QFrame {{ background-color: {t['card']}; border: 1.5px solid {t['accent']}; border-radius: 14px; }}"
            f"QLabel {{ color: {t['text']}; font-weight: 700; font-size: 12.5px; border: none; }}"
            f"QPushButton {{ background: {t['danger_soft']}; color: {t['danger_text']}; border: 1px solid {t['danger']}; "
            "border-radius: 7px; padding: 3px 8px; font-size: 11px; font-weight: 700; }"
            f"QPushButton:hover {{ background: {t['danger']}; color: #FFFFFF; }}"
        )

    def retranslate(self):
        self._btn_unlock.setText(tr("fl_hud_unlock"))
        if not self.isVisible():
            self.lbl.setText(tr("fl_hud_locked"))

    def show_top_right(self, clock: str, titles: list[str]):
        self.update_time(clock, titles)
        self.adjustSize()
        scr = QApplication.primaryScreen()
        if scr:
            geo = scr.availableGeometry()
            self.move(geo.right() - self.width() - 18, geo.top() + 18)
        self.show()

    def update_time(self, clock: str, titles: list[str]):
        name = " + ".join(titles[:2]) if titles else "Locked"
        if len(titles) > 2:
            name += f" (+{len(titles) - 2})"
        if len(name) > 28:
            name = name[:25] + "..."
        self.lbl.setText(f"🔒 {clock}  •  {name}")
        self.adjustSize()

    def mousePressEvent(self, e):
        if e.button() == Qt.MouseButton.LeftButton:
            self._drag_pos = e.globalPosition().toPoint() - self.frameGeometry().topLeft()

    def mouseMoveEvent(self, e):
        if self._drag_pos and e.buttons() & Qt.MouseButton.LeftButton:
            self.move(e.globalPosition().toPoint() - self._drag_pos)

    def mouseReleaseEvent(self, e):
        self._drag_pos = None


def confirm_early_unlock(parent, strict: bool) -> bool:
    if strict:
        text, ok = QInputDialog.getText(
            parent,
            tr("fl_early_title"),
            tr("fl_early_strict_prompt"),
        )
        return ok and text.strip().lower() == "break focus"
    res = QMessageBox.question(
        parent,
        tr("fl_early_title"),
        tr("fl_early_confirm"),
        "End Focus Lock and restore your other windows?",
        QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
    )
    return res == QMessageBox.StandardButton.Yes
