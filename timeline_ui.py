"""Visual Prayer-Anchored Timeline, 3-Day-Type Bar, Presets & Onboarding Dialogs.

PyQt6 UI components designed to plug into MiqatApp using the contract
exported by ``scheduler_engine``.
"""

from __future__ import annotations

import copy
import math
import uuid
from datetime import date
from pathlib import Path
from typing import Any, Callable

from PyQt6.QtCore import QPointF, QRectF, Qt, QTime, QTimer, pyqtSignal
from PyQt6.QtGui import (
    QColor,
    QConicalGradient,
    QFont,
    QLinearGradient,
    QPainter,
    QPainterPath,
    QPen,
    QRadialGradient,
)
from PyQt6.QtWidgets import (
    QButtonGroup,
    QCheckBox,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QFileDialog,
    QFormLayout,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QInputDialog,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMessageBox,
    QProgressBar,
    QPushButton,
    QRadioButton,
    QScrollArea,
    QSizePolicy,
    QSpinBox,
    QStackedWidget,
    QTabWidget,
    QTimeEdit,
    QVBoxLayout,
    QWidget,
)

from i18n import (
    get_anchor_mode,
    tr,
    tr_anchor,
    tr_category,
    tr_day_type,
    tr_prayer,
    tr_weekday,
    tr_window,
)
from location_prayer import (
    ANCHOR_MODES,
    DEFAULT_FIXED_ANCHORS,
    FIXED_ANCHOR_PRESETS,
    calc_circadian_anchors,
    calc_fixed_anchors,
    normalize_anchor_mode,
)
from scheduler_engine import (
    ANCHOR_OPTIONS,
    CATEGORIES,
    DAY_NAMES,
    DAY_TYPES,
    DAY_TYPE_LABELS,
    PRAYERS,
    PRAYER_WINDOWS,
    WORK_WEEK_PRESETS,
    CollisionWarning,
    Recommendation,
    SolvedDay,
    apply_preset,
    delete_custom_preset,
    detect_work_week_preset,
    export_preset_json,
    fmt_min,
    format_hhmm,
    get_starter_preset,
    get_starter_presets,
    import_preset_json,
    parse_hhmm,
    save_custom_preset,
    solve_day,
)
from ui_theme import (
    COL_AMBER,
    COL_AMBER_SOFT,
    COL_CARD_BG,
    COL_CARD_BORDER,
    COL_CARD_BORDER_HEX,
    COL_CRIMSON,
    COL_CRIMSON_SOFT,
    COL_GOLD,
    COL_GOLD_SOFT,
    COL_JADE,
    COL_JADE_BORDER,
    COL_MINT,
    COL_MINT_SOFT,
    COL_SIDEBAR,
    COL_TEXT as THEME_TEXT,
    COL_TEXT_MUTED,
    COL_TEXT_SEC,
    COL_TILE_BG,
    COL_TILE_BORDER,
    COL_WINDOW_BG,
    DEFAULT_THEME_ID,
    MIQAT_APP_ICON_SVG,
    THEME_ORDER,
    THEMES,
    build_app_icon_svg,
    get_active_theme_id,
    get_pixmap,
    get_theme,
    render_svg_pixmap,
    resolve_theme_id,
)

# ---------------------------------------------------------------------------
# Palette & Visual Constants (Miqat Design System)
# ---------------------------------------------------------------------------

COL_BG = COL_WINDOW_BG
COL_RULER = "#0D131E"
COL_BAND_ALT = "#151C2B"
COL_CARD = COL_CARD_BG
COL_ACTIVE = "#1D2824"
COL_BORDER = COL_CARD_BORDER_HEX
COL_GRID_HR = "#1E2838"
COL_GRID_HALF = "#171F2C"
COL_PRIMARY = COL_MINT
COL_CYAN_NOW = COL_GOLD
COL_ACCENT = COL_MINT
COL_WARN = COL_AMBER
COL_DANGER = COL_CRIMSON
COL_BEDTIME = "#818CF8"
COL_TEXT = THEME_TEXT
COL_MUTED = COL_TEXT_SEC

CATEGORY_COLORS: dict[str, str] = {
    "prayer": COL_MINT,
    "uni": "#60A5FA",
    "work": "#A78BFA",
    "routine": "#2DD4BF",
    "rest": COL_TEXT_MUTED,
    "family": COL_GOLD,
    "game": "#F472B6",
    "reading": "#C4B5FD",
    "custom": COL_TEXT_SEC,
}

PRAYER_COLORS: dict[str, str] = {
    "Fajr": "#60A5FA",
    "Sunrise": COL_AMBER,
    "Dhuhr": COL_GOLD,
    "Asr": "#FBBF24",
    "Maghrib": "#FB7185",
    "Isha": "#818CF8",
}

REC_KIND_LABELS: dict[str, str] = {
    "prayer_split": "Prayer Split",
    "late_drift": "Late-Night Drift",
    "dead_gap": "Dead Gap",
}

HABIT_KEY_CHOICES = [
    "",
    "fajr",
    "tahajjud",
    "jumuah",
    "deep_work",
    "study",
    "reading",
    "exercise",
    "sleep",
]


def _format_slot_range(slot: tuple[int, int]) -> str:
    return f"{fmt_min(slot[0])} – {fmt_min(slot[1])}"


def _day_type_tab_label(day_type: str) -> str:
    return tr_day_type(day_type, single=False)


def _day_type_single_label(day_type: str) -> str:
    return tr_day_type(day_type, single=True)


def _rec_kind_label(kind: str) -> str:
    key_map = {
        "prayer_split": "rec_kind_prayer_split",
        "late_drift": "rec_kind_late_drift",
        "dead_gap": "rec_kind_dead_gap",
    }
    k = key_map.get(kind)
    return tr(k) if k else kind.replace("_", " ").title()


def _preset_display_name(preset: dict[str, Any], anchor_mode: str | None = None) -> str:
    pid = str(preset.get("id") or "")
    mode = get_anchor_mode() if anchor_mode is None else normalize_anchor_mode(anchor_mode)
    key_map = {
        "balanced": "preset_balanced_name",
        "student": "preset_student_name",
        "developer": "preset_developer_name",
        "nine_to_five": "preset_nine_to_five_name",
        "blank": "preset_blank_name" if mode == "prayer" else "preset_blank_name_secular",
    }
    if pid in key_map:
        return tr(key_map[pid])
    return str(preset.get("name") or pid or tr("presets_custom"))


def _badge_style(fg: str, bg: str, border: str) -> str:
    return (
        f"color: {fg}; background-color: {bg}; border: 1px solid {border}; "
        "border-radius: 9px; padding: 1px 7px; font-size: 10.5px; font-weight: 700;"
    )


def _hex_rgba(hex_color: str, alpha: int) -> str:
    c = QColor(hex_color)
    return f"rgba({c.red()}, {c.green()}, {c.blue()}, {alpha / 255.0:.2f})"


# ---------------------------------------------------------------------------
# 1. RecommendationBanner
# ---------------------------------------------------------------------------

class RecommendationBanner(QFrame):
    """Compact actionable card displaying smart schedule recommendations."""

    apply_today = pyqtSignal(object)
    apply_permanent = pyqtSignal(object)
    dismissed = pyqtSignal(object)

    def __init__(self, parent: QWidget | None = None):
        super().__init__(parent)
        self._recs: list[Recommendation] = []
        self._index = 0

        self.setObjectName("recommendationBanner")
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Maximum)

        root = QHBoxLayout(self)
        root.setContentsMargins(12, 8, 12, 8)
        root.setSpacing(10)

        # Left text section
        info = QVBoxLayout()
        info.setSpacing(4)

        top = QHBoxLayout()
        top.setSpacing(8)

        self._lbl_header = QLabel(f"💡 {tr('rec_header_default')}")
        top.addWidget(self._lbl_header)

        self._lbl_kind = QLabel("")
        top.addWidget(self._lbl_kind)

        self._lbl_slot = QLabel("")
        top.addWidget(self._lbl_slot)

        top.addStretch()

        self._lbl_counter = QLabel("")
        top.addWidget(self._lbl_counter)

        self._btn_prev = QPushButton("◀")
        self._btn_prev.setFixedSize(24, 22)
        self._btn_prev.setStyleSheet("padding: 0px; font-size: 10px;")
        self._btn_prev.clicked.connect(self._on_prev)
        top.addWidget(self._btn_prev)

        self._btn_next = QPushButton("▶")
        self._btn_next.setFixedSize(24, 22)
        self._btn_next.setStyleSheet("padding: 0px; font-size: 10px;")
        self._btn_next.clicked.connect(self._on_next)
        top.addWidget(self._btn_next)

        info.addLayout(top)

        self._lbl_reason = QLabel("")
        self._lbl_reason.setWordWrap(True)
        info.addWidget(self._lbl_reason)

        root.addLayout(info, 1)

        # Right action buttons
        actions = QHBoxLayout()
        actions.setSpacing(6)

        self._btn_today = QPushButton(tr("rec_move_today"))
        self._btn_today.setObjectName("primary")
        self._btn_today.setCursor(Qt.CursorShape.PointingHandCursor)
        self._btn_today.clicked.connect(self._emit_today)

        self._btn_perm = QPushButton(tr("rec_move_perm"))
        self._btn_perm.setObjectName("accent")
        self._btn_perm.setCursor(Qt.CursorShape.PointingHandCursor)
        self._btn_perm.clicked.connect(self._emit_permanent)

        self._btn_dismiss = QPushButton(tr("rec_dismiss"))
        self._btn_dismiss.setCursor(Qt.CursorShape.PointingHandCursor)
        self._btn_dismiss.clicked.connect(self._emit_dismiss)

        actions.addWidget(self._btn_today)
        actions.addWidget(self._btn_perm)
        actions.addWidget(self._btn_dismiss)
        root.addLayout(actions)

        self.apply_theme()
        self.hide()

    def apply_theme(self, theme_id: str | None = None) -> None:
        t = get_theme(theme_id)
        self.setStyleSheet(
            f"""
            QFrame#recommendationBanner {{
                background-color: {t["floating_bg"]};
                border: 1px solid {t["accent_border"]};
                border-left: 4px solid {t["accent"]};
                border-radius: 10px;
            }}
            QLabel {{
                background: transparent;
                border: none;
            }}
            """
        )
        self._lbl_header.setStyleSheet(f"color: {t['info_text']}; font-weight: 700; font-size: 12px;")
        self._lbl_kind.setStyleSheet(_badge_style(t["info_text"], t["accent_soft"], t["accent_border"]))
        self._lbl_slot.setStyleSheet(_badge_style(t["text"], t["surface"], t["border_hex"]))
        self._lbl_counter.setStyleSheet(f"color: {t['text_muted']}; font-size: 11px; font-weight: 700;")
        self._lbl_reason.setStyleSheet(f"color: {t['text']}; font-size: 12.5px;")

    def set_recommendations(self, recs: list[Recommendation]) -> None:
        self._recs = list(recs or [])
        if not self._recs:
            self._index = 0
            self.hide()
            return
        self._index = max(0, min(self._index, len(self._recs) - 1))
        self._refresh()
        self.show()

    def _current(self) -> Recommendation | None:
        if 0 <= self._index < len(self._recs):
            return self._recs[self._index]
        return None

    def _refresh(self) -> None:
        rec = self._current()
        if rec is None:
            self.hide()
            return
        kind_lbl = _rec_kind_label(rec.kind)
        self._lbl_header.setText(f"💡 {rec.task_title}")
        self._lbl_kind.setText(kind_lbl)
        cur_txt = _format_slot_range(rec.current_slot)
        sug_txt = _format_slot_range(rec.suggested_slot)
        self._lbl_slot.setText(f"{cur_txt}  →  {sug_txt}")
        self._lbl_reason.setText(rec.reason)

        multi = len(self._recs) > 1
        self._lbl_counter.setText(f"{self._index + 1}/{len(self._recs)}")
        self._lbl_counter.setVisible(multi)
        self._btn_prev.setVisible(multi)
        self._btn_next.setVisible(multi)

    def _on_prev(self) -> None:
        if not self._recs:
            return
        self._index = (self._index - 1) % len(self._recs)
        self._refresh()

    def _on_next(self) -> None:
        if not self._recs:
            return
        self._index = (self._index + 1) % len(self._recs)
        self._refresh()

    def _emit_today(self) -> None:
        rec = self._current()
        if rec is not None:
            self.apply_today.emit(rec)

    def _emit_permanent(self) -> None:
        rec = self._current()
        if rec is not None:
            self.apply_permanent.emit(rec)

    def _emit_dismiss(self) -> None:
        rec = self._current()
        if rec is not None:
            self.dismissed.emit(rec)

    def retranslate(self) -> None:
        self._btn_today.setText(tr("rec_move_today"))
        self._btn_perm.setText(tr("rec_move_perm"))
        self._btn_dismiss.setText(tr("rec_dismiss"))
        if self._current() is not None:
            self._refresh()
        else:
            self._lbl_header.setText(f"💡 {tr('rec_header_default')}")


# ---------------------------------------------------------------------------
# 2. CollisionBanner
# ---------------------------------------------------------------------------

class CollisionBanner(QFrame):
    """Amber/red warning banner listing overlapping task collisions."""

    def __init__(self, parent: QWidget | None = None):
        super().__init__(parent)
        self.setObjectName("collisionBanner")
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Maximum)

        lay = QVBoxLayout(self)
        lay.setContentsMargins(12, 8, 12, 8)
        lay.setSpacing(3)

        self._lbl_title = QLabel("")
        lay.addWidget(self._lbl_title)

        self._lbl_body = QLabel("")
        self._lbl_body.setWordWrap(True)
        lay.addWidget(self._lbl_body)

        self.apply_theme()
        self.hide()

    def apply_theme(self, theme_id: str | None = None) -> None:
        t = get_theme(theme_id)
        self.setStyleSheet(
            f"""
            QFrame#collisionBanner {{
                background-color: {t["danger_soft"]};
                border: 1px solid {t["danger"]};
                border-left: 4px solid {t["danger"]};
                border-radius: 10px;
            }}
            QLabel {{
                background: transparent;
                border: none;
            }}
            """
        )
        self._lbl_title.setStyleSheet(f"color: {t['warning_text']}; font-weight: 700; font-size: 12.5px;")
        self._lbl_body.setStyleSheet(f"color: {t['danger_text']}; font-size: 12px;")

    def set_collisions(self, collisions: list[CollisionWarning]) -> None:
        items = list(collisions or [])
        if not items:
            self._lbl_title.setText("")
            self._lbl_body.setText("")
            self.hide()
            return
        self._lbl_title.setText(f"⚠️ {tr('collision_title', count=len(items))}")
        self._lbl_body.setText("\n".join(f"• {c.message}" for c in items))
        self.show()


# ---------------------------------------------------------------------------
# 3. DayTypeBar (Work Days / Friday / Days Off + Today Override)
# ---------------------------------------------------------------------------

class DayTypeBar(QWidget):
    """Segmented 3-day-type profile switcher paired with a 1-click Today Override."""

    day_type_selected = pyqtSignal(str)
    today_override_changed = pyqtSignal(object)  # emits str | None

    def __init__(
        self,
        initial_day_type: str = "work_day",
        parent: QWidget | None = None,
        anchor_mode: str | None = None,
    ):
        super().__init__(parent)
        self._anchor_mode = (
            get_anchor_mode() if anchor_mode is None else normalize_anchor_mode(anchor_mode)
        )
        self._viewing_type = initial_day_type if initial_day_type in DAY_TYPES else "work_day"
        self._active_today_type = self._viewing_type

        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)

        self._outer = QFrame()
        self._outer.setObjectName("dayTypeBar")

        main = QHBoxLayout(self)
        main.setContentsMargins(0, 0, 0, 0)
        main.addWidget(self._outer)

        row = QHBoxLayout(self._outer)
        row.setContentsMargins(8, 6, 8, 6)
        row.setSpacing(6)

        self._group = QButtonGroup(self)
        self._group.setExclusive(True)
        self._buttons: dict[str, QPushButton] = {}

        for idx, dt in enumerate(DAY_TYPES):
            btn = QPushButton(_day_type_tab_label(dt))
            btn.setObjectName("dayTypeBtn")
            btn.setCheckable(True)
            btn.setCursor(Qt.CursorShape.PointingHandCursor)
            self._group.addButton(btn, idx)
            self._buttons[dt] = btn
            row.addWidget(btn)

        self._group.idClicked.connect(self._on_group_clicked)

        row.addStretch()

        self._lbl_ov = QLabel(tr("override_today_lbl"))
        row.addWidget(self._lbl_ov)

        self.cmb_override = QComboBox()
        self.cmb_override.setObjectName("overrideCombo")
        self.cmb_override.addItem(tr("override_auto", day_type=_day_type_single_label("work_day")), None)
        self.cmb_override.addItem(tr("day_work_single"), "work_day")
        self.cmb_override.addItem(tr("day_friday_single"), "friday")
        self.cmb_override.addItem(tr("day_off_single"), "day_off")
        self.cmb_override.currentIndexChanged.connect(self._on_override_index_changed)
        row.addWidget(self.cmb_override)

        self._last_override: str | None = None
        self._last_auto_type: str = self._active_today_type
        self.apply_theme()
        self.set_anchor_mode(self._anchor_mode)
        self.set_state(self._viewing_type, self._active_today_type, None, self._active_today_type)

    def set_anchor_mode(self, anchor_mode: str) -> None:
        """Show Friday tab/override only in 'prayer' mode."""
        self._anchor_mode = normalize_anchor_mode(anchor_mode)
        show_fri = self._anchor_mode == "prayer"
        if "friday" in self._buttons:
            self._buttons["friday"].setVisible(show_fri)
        self._rebuild_override_combo()

    def _rebuild_override_combo(self) -> None:
        self.cmb_override.blockSignals(True)
        self.cmb_override.clear()
        auto_dt = self._last_auto_type if self._last_auto_type in DAY_TYPES else "work_day"
        self.cmb_override.addItem(tr("override_auto", day_type=_day_type_single_label(auto_dt)), None)
        self.cmb_override.addItem(tr("day_work_single"), "work_day")
        if self._anchor_mode == "prayer":
            self.cmb_override.addItem(tr("day_friday_single"), "friday")
        self.cmb_override.addItem(tr("day_off_single"), "day_off")
        idx = self.cmb_override.findData(self._last_override)
        self.cmb_override.setCurrentIndex(idx if idx >= 0 else 0)
        self.cmb_override.blockSignals(False)

    def apply_theme(self, theme_id: str | None = None) -> None:
        t = get_theme(theme_id)
        self._outer.setStyleSheet(
            f"""
            QFrame#dayTypeBar {{
                background-color: {t["surface"]};
                border: 1px solid {t["border"]};
                border-radius: 10px;
            }}
            QLabel {{
                background: transparent;
                border: none;
            }}
            QPushButton#dayTypeBtn {{
                background-color: {t["card"]};
                border: 1px solid {t["border"]};
                color: {t["text_secondary"]};
                border-radius: 8px;
                padding: 5px 12px;
                font-size: 11.5px;
                font-weight: 700;
            }}
            QPushButton#dayTypeBtn:hover {{
                background-color: {t["hover_bg"]};
                color: {t["text"]};
            }}
            QPushButton#dayTypeBtn:checked {{
                background-color: {t["floating_bg"]};
                border: 1.5px solid {t["accent"]};
                color: {t["on_floating"]};
            }}
            QComboBox#overrideCombo {{
                background-color: {t["card"]};
                color: {t["primary"]};
                border: 1px solid {t["primary_border"]};
                border-radius: 8px;
                padding: 3px 8px;
                font-size: 11px;
                font-weight: 700;
                min-width: 145px;
            }}
            """
        )
        self._lbl_ov.setStyleSheet(f"color: {t['text_secondary']}; font-size: 11px; font-weight: 600;")

    def _on_group_clicked(self, idx: int) -> None:
        if 0 <= idx < len(DAY_TYPES):
            dt = DAY_TYPES[idx]
            self._viewing_type = dt
            self.day_type_selected.emit(dt)

    def _on_override_index_changed(self, _idx: int) -> None:
        self.today_override_changed.emit(self.cmb_override.currentData())

    def set_state(
        self,
        viewing_day_type: str,
        active_today_type: str,
        override_day_type: str | None = None,
        auto_today_type: str | None = None,
    ) -> None:
        """Sync buttons and Override Today combo without emitting signals."""
        self._viewing_type = viewing_day_type if viewing_day_type in DAY_TYPES else "work_day"
        self._active_today_type = active_today_type if active_today_type in DAY_TYPES else "work_day"
        auto_dt = auto_today_type if auto_today_type in DAY_TYPES else self._active_today_type
        self._last_override = override_day_type if override_day_type in DAY_TYPES else None
        self._last_auto_type = auto_dt

        for dt, btn in self._buttons.items():
            base = _day_type_tab_label(dt)
            is_active_today = dt == self._active_today_type
            btn.setText(f"● {base}" if is_active_today else base)
            btn.setToolTip(tr("badge_active_today") if is_active_today else base)
            btn.blockSignals(True)
            btn.setChecked(dt == self._viewing_type)
            btn.blockSignals(False)

        self._rebuild_override_combo()

    def retranslate(self) -> None:
        self._lbl_ov.setText(tr("override_today_lbl"))
        self.set_state(
            self._viewing_type,
            self._active_today_type,
            self._last_override,
            self._last_auto_type,
        )


# ---------------------------------------------------------------------------
# 4. TaskEditorDialog
# ---------------------------------------------------------------------------

class TaskEditorDialog(QDialog):
    """Create or edit a dynamic prayer-anchored or fixed-time task."""

    def __init__(
        self,
        task: dict | None = None,
        parent: QWidget | None = None,
        day_type: str | None = None,
        anchor_mode: str | None = None,
    ):
        super().__init__(parent)
        self._orig = dict(task) if task is not None else None
        self._day_type = day_type if day_type in DAY_TYPES else None
        self._anchor_mode = (
            get_anchor_mode() if anchor_mode is None else normalize_anchor_mode(anchor_mode)
        )
        self._is_secular = self._anchor_mode != "prayer"
        is_edit = self._orig is not None
        self.setWindowTitle(tr("task_dlg_edit") if is_edit else tr("task_dlg_new"))
        self.setMinimumWidth(520)

        t = get_theme()
        self.setStyleSheet(
            f"""
            QDialog {{
                background-color: {t["bg"]};
                color: {t["text"]};
            }}
            QLabel {{
                color: {t["text"]};
                background: transparent;
            }}
            QFrame#modePanel {{
                background-color: {t["card"]};
                border: 1px solid {t["border"]};
                border-radius: 12px;
            }}
            QPushButton#segBtn {{
                background-color: {t["surface"]};
                border: 1px solid {t["border"]};
                color: {t["text_secondary"]};
                padding: 8px 14px;
                font-weight: 700;
                border-radius: 9px;
            }}
            QPushButton#segBtn:checked {{
                background-color: {t["floating_bg"]};
                border: 1.5px solid {t["accent"]};
                color: {t["on_floating"]};
            }}
            QPushButton#dayPill {{
                background-color: {t["surface"]};
                border: 1px solid {t["border"]};
                color: {t["text_secondary"]};
                padding: 5px 0px;
                border-radius: 7px;
                font-weight: 700;
                min-width: 46px;
            }}
            QPushButton#dayPill:checked {{
                background-color: {t["floating_bg"]};
                border: 1.5px solid {t["accent"]};
                color: {t["on_floating"]};
            }}
            QPushButton#quickDayBtn {{
                background-color: {t["surface"]};
                border: 1px solid {t["border"]};
                color: {t["text"]};
                padding: 3px 9px;
                border-radius: 6px;
                font-size: 11.5px;
            }}
            QPushButton#quickDayBtn:hover {{
                background-color: {t["hover_bg"]};
            }}
            QTimeEdit {{
                background-color: {t["input_bg"]};
                color: {t["text"]};
                border: 1px solid {t["border_strong"]};
                border-radius: 8px;
                padding: 5px 8px;
            }}
            QRadioButton {{
                color: {t["text"]};
                spacing: 6px;
                font-weight: 600;
            }}
            """
        )

        main = QVBoxLayout(self)
        main.setContentsMargins(16, 14, 16, 14)
        main.setSpacing(12)

        if self._day_type is not None:
            prof_pill = QLabel(tr("task_profile_pill", profile=_day_type_tab_label(self._day_type)))
            prof_pill.setStyleSheet(_badge_style(t["primary"], t["primary_soft"], t["primary_border"]))
            prof_pill.setSizePolicy(QSizePolicy.Policy.Maximum, QSizePolicy.Policy.Fixed)
            main.addWidget(prof_pill)

        # Basic fields
        form = QFormLayout()
        form.setSpacing(8)
        form.setLabelAlignment(Qt.AlignmentFlag.AlignRight)

        self._txt_title = QLineEdit()
        self._txt_title.setPlaceholderText(tr("task_ph_title"))
        form.addRow(tr("task_lbl_title"), self._txt_title)

        self._txt_desc = QLineEdit()
        self._txt_desc.setPlaceholderText(tr("task_ph_desc"))
        form.addRow(tr("task_lbl_desc"), self._txt_desc)

        cat_dur_row = QHBoxLayout()
        self._cmb_category = QComboBox()
        for cat in CATEGORIES:
            self._cmb_category.addItem(tr_category(cat), cat)
        self._sp_duration = QSpinBox()
        self._sp_duration.setRange(5, 720)
        self._sp_duration.setSingleStep(5)
        self._sp_duration.setSuffix(tr("min_suffix"))
        cat_dur_row.addWidget(self._cmb_category, 1)
        cat_dur_row.addWidget(QLabel(tr("task_lbl_dur")))
        cat_dur_row.addWidget(self._sp_duration)
        form.addRow(tr("task_lbl_cat"), cat_dur_row)

        main.addLayout(form)

        # Segmented scheduling mode toggle
        seg_row = QHBoxLayout()
        seg_row.setSpacing(8)
        self._btn_mode_prayer = QPushButton(tr("task_mode_anchor") if self._is_secular else tr("task_mode_prayer"))
        self._btn_mode_prayer.setObjectName("segBtn")
        self._btn_mode_prayer.setCheckable(True)
        self._btn_mode_fixed = QPushButton(tr("task_mode_fixed"))
        self._btn_mode_fixed.setObjectName("segBtn")
        self._btn_mode_fixed.setCheckable(True)

        self._mode_group = QButtonGroup(self)
        self._mode_group.setExclusive(True)
        self._mode_group.addButton(self._btn_mode_prayer, 0)
        self._mode_group.addButton(self._btn_mode_fixed, 1)
        self._mode_group.idClicked.connect(self._on_mode_changed)

        seg_row.addWidget(self._btn_mode_prayer, 1)
        seg_row.addWidget(self._btn_mode_fixed, 1)
        main.addLayout(seg_row)

        # Mode stack inside styled card
        mode_card = QFrame()
        mode_card.setObjectName("modePanel")
        mc_lay = QVBoxLayout(mode_card)
        mc_lay.setContentsMargins(12, 10, 12, 10)
        self._mode_stack = QStackedWidget()
        mc_lay.addWidget(self._mode_stack)
        main.addWidget(mode_card)

        # Page 0: Move with Prayer
        prayer_page = QWidget()
        pp_lay = QVBoxLayout(prayer_page)
        pp_lay.setContentsMargins(0, 0, 0, 0)
        pp_lay.setSpacing(8)

        sub_row = QHBoxLayout()
        self._rb_relative = QRadioButton(tr("task_rb_relative_secular") if self._is_secular else tr("task_rb_relative"))
        self._rb_window = QRadioButton(tr("task_rb_window_secular") if self._is_secular else tr("task_rb_window"))
        self._sub_group = QButtonGroup(self)
        self._sub_group.setExclusive(True)
        self._sub_group.addButton(self._rb_relative, 0)
        self._sub_group.addButton(self._rb_window, 1)
        self._sub_group.idClicked.connect(self._prayer_sub_stack_switch)
        sub_row.addWidget(self._rb_relative)
        sub_row.addWidget(self._rb_window)
        sub_row.addStretch()
        pp_lay.addLayout(sub_row)

        self._prayer_sub_stack = QStackedWidget()

        # Sub-page 0: Relative to Prayer
        rel_w = QWidget()
        rel_f = QFormLayout(rel_w)
        rel_f.setContentsMargins(4, 4, 4, 0)
        self._cmb_anchor = QComboBox()
        orig_anc = str(self._orig.get("anchor_prayer") or "") if self._orig else ""
        for anc in ANCHOR_OPTIONS:
            if self._is_secular and anc == "Sunrise" and orig_anc != "Sunrise":
                continue
            self._cmb_anchor.addItem(tr_anchor(anc, self._anchor_mode), anc)
        self._sp_offset = QSpinBox()
        self._sp_offset.setRange(-180, 240)
        self._sp_offset.setSingleStep(5)
        self._sp_offset.setSuffix(tr("min_suffix"))
        hint = QLabel(tr("task_offset_hint"))
        hint.setStyleSheet(f"color: {COL_MUTED}; font-size: 11px;")
        rel_f.addRow(tr("task_lbl_anchor_secular") if self._is_secular else tr("task_lbl_anchor"), self._cmb_anchor)
        rel_f.addRow(tr("task_lbl_offset"), self._sp_offset)
        rel_f.addRow("", hint)
        self._prayer_sub_stack.addWidget(rel_w)

        # Sub-page 1: Inside Prayer / Anchor Window
        win_w = QWidget()
        win_f = QFormLayout(win_w)
        win_f.setContentsMargins(4, 4, 4, 0)
        self._cmb_window = QComboBox()
        orig_win = str(self._orig.get("window") or "") if self._orig else ""
        for key, _label in PRAYER_WINDOWS:
            if self._is_secular and key == "sunrise_to_dhuhr" and orig_win != "sunrise_to_dhuhr":
                continue
            self._cmb_window.addItem(tr_window(key, self._anchor_mode), key)
        self._sp_priority = QSpinBox()
        self._sp_priority.setRange(1, 10)
        self._sp_priority.setValue(2)
        self._sp_priority.setSuffix(tr("task_priority_suffix"))
        win_f.addRow(tr("task_lbl_window_secular") if self._is_secular else tr("task_lbl_window"), self._cmb_window)
        win_f.addRow(tr("task_lbl_priority"), self._sp_priority)
        self._prayer_sub_stack.addWidget(win_w)

        pp_lay.addWidget(self._prayer_sub_stack)
        self._mode_stack.addWidget(prayer_page)

        # Page 1: Fixed Clock Time
        fixed_page = QWidget()
        fix_f = QFormLayout(fixed_page)
        fix_f.setContentsMargins(4, 6, 4, 4)
        self._time_start = QTimeEdit()
        self._time_start.setDisplayFormat("h:mm AP")
        self._time_start.setTime(QTime(9, 0))
        self._time_end = QTimeEdit()
        self._time_end.setDisplayFormat("h:mm AP")
        self._time_end.setTime(QTime(10, 0))
        self._time_start.timeChanged.connect(self._on_fixed_time_changed)
        self._time_end.timeChanged.connect(self._on_fixed_time_changed)
        fix_f.addRow(tr("task_lbl_start"), self._time_start)
        fix_f.addRow(tr("task_lbl_end"), self._time_end)
        fix_hint = QLabel(tr("task_fixed_hint"))
        fix_hint.setStyleSheet(f"color: {COL_MUTED}; font-size: 11px;")
        fix_f.addRow("", fix_hint)
        self._mode_stack.addWidget(fixed_page)

        # Days of week selector (compact; preserves legacy per-weekday rules when edited)
        self._days_container = QWidget()
        dc_lay = QVBoxLayout(self._days_container)
        dc_lay.setContentsMargins(0, 0, 0, 0)
        dc_lay.setSpacing(6)
        days_lbl = QLabel(tr("task_lbl_days"))
        days_lbl.setStyleSheet(f"font-weight: 600; color: {COL_TEXT_SEC}; font-size: 11.5px;")
        dc_lay.addWidget(days_lbl)

        days_row = QHBoxLayout()
        days_row.setSpacing(6)
        self._day_buttons: list[QPushButton] = []
        for idx in range(len(DAY_NAMES)):
            btn = QPushButton(tr_weekday(idx))
            btn.setObjectName("dayPill")
            btn.setCheckable(True)
            btn.setChecked(True)
            btn.setCursor(Qt.CursorShape.PointingHandCursor)
            self._day_buttons.append(btn)
            days_row.addWidget(btn, 1)
        dc_lay.addLayout(days_row)

        quick_row = QHBoxLayout()
        quick_row.setSpacing(6)
        for label, indices in (
            (tr("task_all_days"), [0, 1, 2, 3, 4, 5, 6]),
            (tr("work_week_sun_thu"), WORK_WEEK_PRESETS["sun_thu"]),
            (tr("work_week_mon_fri"), WORK_WEEK_PRESETS["mon_fri"]),
        ):
            qb = QPushButton(label)
            qb.setObjectName("quickDayBtn")
            qb.setCursor(Qt.CursorShape.PointingHandCursor)
            qb.clicked.connect(lambda _c, idxs=indices: self._set_selected_days(idxs))
            quick_row.addWidget(qb)
        quick_row.addStretch()
        dc_lay.addLayout(quick_row)

        has_subset_days = (
            self._orig is not None
            and isinstance(self._orig.get("days_of_week"), list)
            and set(int(d) for d in self._orig["days_of_week"]) != {0, 1, 2, 3, 4, 5, 6}
        )
        if self._day_type is not None and not has_subset_days:
            self._days_container.setVisible(False)
        main.addWidget(self._days_container)

        # Options & Habit Key
        opt_grid = QHBoxLayout()
        self._chk_focusable = QCheckBox(tr("task_chk_focusable"))
        self._chk_flexible = QCheckBox(tr("task_chk_flexible"))
        self._chk_flexible.setChecked(True)
        opt_grid.addWidget(self._chk_focusable)
        opt_grid.addWidget(self._chk_flexible)
        main.addLayout(opt_grid)

        bottom_row = QHBoxLayout()
        bottom_row.addWidget(QLabel(tr("task_lbl_habit")))
        self._cmb_habit = QComboBox()
        self._cmb_habit.setEditable(True)
        self._cmb_habit.addItems(HABIT_KEY_CHOICES)
        self._cmb_habit.setMinimumWidth(160)
        bottom_row.addWidget(self._cmb_habit)
        bottom_row.addStretch()
        self._chk_enabled = QCheckBox(tr("task_chk_enabled"))
        self._chk_enabled.setChecked(True)
        bottom_row.addWidget(self._chk_enabled)
        main.addLayout(bottom_row)

        # Dialog Buttons
        bbox = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Cancel | QDialogButtonBox.StandardButton.Save
        )
        btn_save = bbox.button(QDialogButtonBox.StandardButton.Save)
        if btn_save is not None:
            btn_save.setObjectName("primary")
            btn_save.setText(tr("task_btn_save"))
        bbox.accepted.connect(self._on_accept)
        bbox.rejected.connect(self.reject)
        main.addWidget(bbox)

        self._populate(self._orig)

    def _on_mode_changed(self, mode_id: int) -> None:
        self._mode_stack.setCurrentIndex(mode_id)

    def _prayer_sub_stack_switch(self, sub_id: int) -> None:
        self._prayer_sub_stack.setCurrentIndex(sub_id)

    def _set_selected_days(self, indices: list[int]) -> None:
        s = set(indices)
        for idx, btn in enumerate(self._day_buttons):
            btn.setChecked(idx in s)

    def _on_fixed_time_changed(self) -> None:
        if not self._btn_mode_fixed.isChecked():
            return
        start_m = self._time_start.time().hour() * 60 + self._time_start.time().minute()
        end_m = self._time_end.time().hour() * 60 + self._time_end.time().minute()
        diff = end_m - start_m
        if 5 <= diff <= 720:
            self._sp_duration.blockSignals(True)
            self._sp_duration.setValue(diff)
            self._sp_duration.blockSignals(False)

    def _populate(self, task: dict | None) -> None:
        if not task:
            self._btn_mode_prayer.setChecked(True)
            self._mode_stack.setCurrentIndex(0)
            self._rb_window.setChecked(True)
            self._prayer_sub_stack.setCurrentIndex(1)
            self._sp_duration.setValue(60)
            self._sp_priority.setValue(2)
            self._cmb_category.setCurrentIndex(max(0, self._cmb_category.findData("work")))
            return

        self._orig_title_shown = str(task.get("title", ""))
        self._orig_desc_shown = str(task.get("desc", ""))
        self._txt_title.setText(self._orig_title_shown)
        self._txt_desc.setText(self._orig_desc_shown)

        cat_idx = self._cmb_category.findData(task.get("category", "custom"))
        if cat_idx >= 0:
            self._cmb_category.setCurrentIndex(cat_idx)

        self._sp_duration.setValue(max(5, min(720, int(task.get("duration_min", 60)))))

        days = task.get("days_of_week")
        if isinstance(days, list):
            self._set_selected_days([int(d) for d in days])

        self._chk_focusable.setChecked(bool(task.get("focusable", False)))
        self._chk_flexible.setChecked(bool(task.get("flexible", False)))
        self._chk_enabled.setChecked(bool(task.get("enabled", True)))

        habit = task.get("habit_key") or ""
        self._cmb_habit.setCurrentText(str(habit))

        anchor = task.get("anchor_prayer") or "Fajr"
        anc_idx = self._cmb_anchor.findData(anchor)
        if anc_idx >= 0:
            self._cmb_anchor.setCurrentIndex(anc_idx)
        self._sp_offset.setValue(max(-180, min(240, int(task.get("offset_min", 0)))))

        win = task.get("window") or PRAYER_WINDOWS[0][0]
        win_idx = self._cmb_window.findData(win)
        if win_idx >= 0:
            self._cmb_window.setCurrentIndex(win_idx)
        self._sp_priority.setValue(max(1, min(10, int(task.get("priority", 2)))))

        f_start = task.get("fixed_start")
        f_end = task.get("fixed_end")
        self._time_start.blockSignals(True)
        self._time_end.blockSignals(True)
        if f_start:
            sm = parse_hhmm(str(f_start))
            self._time_start.setTime(QTime(sm // 60, sm % 60))
        if f_end:
            em = parse_hhmm(str(f_end))
            self._time_end.setTime(QTime(em // 60, em % 60))
        self._time_start.blockSignals(False)
        self._time_end.blockSignals(False)

        mode = task.get("mode", "prayer_window")
        if mode == "fixed":
            self._btn_mode_fixed.setChecked(True)
            self._mode_stack.setCurrentIndex(1)
        elif mode == "prayer_relative":
            self._btn_mode_prayer.setChecked(True)
            self._mode_stack.setCurrentIndex(0)
            self._rb_relative.setChecked(True)
            self._prayer_sub_stack.setCurrentIndex(0)
        else:
            self._btn_mode_prayer.setChecked(True)
            self._mode_stack.setCurrentIndex(0)
            self._rb_window.setChecked(True)
            self._prayer_sub_stack.setCurrentIndex(1)

    def _on_accept(self) -> None:
        title = self._txt_title.text().strip()
        if not title:
            QMessageBox.warning(self, tr("task_missing_title"), tr("task_missing_title_body"))
            self._txt_title.setFocus()
            return

        selected_days = [i for i, b in enumerate(self._day_buttons) if b.isChecked()]
        if not selected_days:
            QMessageBox.warning(self, tr("task_no_days"), tr("task_no_days_body"))
            return

        if self._btn_mode_fixed.isChecked():
            sm = self._time_start.time().hour() * 60 + self._time_start.time().minute()
            em = self._time_end.time().hour() * 60 + self._time_end.time().minute()
            if em <= sm:
                QMessageBox.warning(
                    self,
                    tr("task_invalid_time"),
                    tr("task_invalid_time_body"),
                )
                return

        self.accept()

    def get_task_dict(self) -> dict:
        """Return a schema-compliant task dict matching scheduler_engine."""
        task_id = (
            self._orig["id"]
            if self._orig and self._orig.get("id")
            else "task_" + uuid.uuid4().hex[:6]
        )
        habit_raw = self._cmb_habit.currentText().strip()
        days = [i for i, b in enumerate(self._day_buttons) if b.isChecked()]

        if self._btn_mode_fixed.isChecked():
            mode = "fixed"
            sm = self._time_start.time().hour() * 60 + self._time_start.time().minute()
            em = self._time_end.time().hour() * 60 + self._time_end.time().minute()
            fixed_start: str | None = format_hhmm(sm)
            fixed_end: str | None = format_hhmm(em)
            duration_min = max(5, min(720, em - sm))
            anchor_prayer: str | None = None
            offset_min = 0
            window: str | None = None
            priority = 1
        elif self._rb_relative.isChecked():
            mode = "prayer_relative"
            anchor_prayer = str(self._cmb_anchor.currentData())
            offset_min = int(self._sp_offset.value())
            window = None
            priority = 1
            fixed_start = None
            fixed_end = None
            duration_min = int(self._sp_duration.value())
        else:
            mode = "prayer_window"
            anchor_prayer = None
            offset_min = 0
            window = str(self._cmb_window.currentData())
            priority = int(self._sp_priority.value())
            fixed_start = None
            fixed_end = None
            duration_min = int(self._sp_duration.value())

        out_title = self._txt_title.text().strip()
        out_desc = self._txt_desc.text().strip()
        res: dict[str, Any] = {
            "id": task_id,
            "title": out_title,
            "desc": out_desc,
            "category": str(self._cmb_category.currentData()),
            "duration_min": duration_min,
            "days_of_week": sorted(days),
            "focusable": self._chk_focusable.isChecked(),
            "habit_key": habit_raw if habit_raw else None,
            "mode": mode,
            "anchor_prayer": anchor_prayer,
            "offset_min": offset_min,
            "window": window,
            "priority": priority,
            "fixed_start": fixed_start,
            "fixed_end": fixed_end,
            "flexible": self._chk_flexible.isChecked(),
            "enabled": self._chk_enabled.isChecked(),
        }
        # Preserve starter localization keys only if user left the text untouched
        if self._orig:
            if self._orig.get("title_key") and out_title == getattr(self, "_orig_title_shown", None):
                res["title_key"] = self._orig["title_key"]
            if self._orig.get("desc_key") and out_desc == getattr(self, "_orig_desc_shown", None):
                res["desc_key"] = self._orig["desc_key"]
        return res


# ---------------------------------------------------------------------------
# 5. PrayerTimelineWidget (Adaptive Card-Timeline with zero-rebuild live ticks)
# ---------------------------------------------------------------------------

def _fmt_duration(minutes: int) -> str:
    m = max(0, int(minutes))
    h, r = divmod(m, 60)
    if h and r:
        return f"{h}h {r}m"
    if h:
        return f"{h}h"
    return f"{r}m"


class _PrayerDividerRow(QWidget):
    """Crisp pinned horizontal divider representing a prayer or bedtime anchor."""

    def __init__(
        self,
        label: str,
        time_min: int,
        color: str,
        icon_name: str = "Fajr",
        parent: QWidget | None = None,
    ):
        super().__init__(parent)
        self.minute = int(time_min)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.setFixedHeight(26)

        row = QHBoxLayout(self)
        row.setContentsMargins(2, 2, 2, 2)
        row.setSpacing(8)

        line_l = QFrame()
        line_l.setFixedHeight(1)
        line_l.setStyleSheet(f"background-color: {_hex_rgba(color, 110)}; border: none;")
        line_l.setFixedWidth(18)
        row.addWidget(line_l)

        pill_frame = QFrame()
        pill_frame.setStyleSheet(
            f"QFrame {{ background-color: {_hex_rgba(color, 26)}; "
            f"border: 1px solid {_hex_rgba(color, 125)}; border-radius: 10px; }}"
        )
        pl = QHBoxLayout(pill_frame)
        pl.setContentsMargins(8, 1, 9, 1)
        pl.setSpacing(5)

        ic_lbl = QLabel()
        ic_lbl.setPixmap(get_pixmap(icon_name, size=14, color=color))
        ic_lbl.setStyleSheet("background: transparent; border: none;")
        pl.addWidget(ic_lbl)

        pill = QLabel(f"{label}  ·  {fmt_min(self.minute)}")
        pill.setStyleSheet(
            f"color: {color}; background: transparent; border: none; "
            "font-size: 11px; font-weight: 700;"
        )
        pl.addWidget(pill)
        row.addWidget(pill_frame)

        line_r = QFrame()
        line_r.setFixedHeight(1)
        line_r.setStyleSheet(f"background-color: {_hex_rgba(color, 75)}; border: none;")
        row.addWidget(line_r, 1)


class _GapDividerRow(QWidget):
    """Subtle inline divider for open windows longer than 30 minutes."""

    def __init__(self, start_min: int, end_min: int, parent: QWidget | None = None):
        super().__init__(parent)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.setFixedHeight(19)

        row = QHBoxLayout(self)
        row.setContentsMargins(12, 0, 12, 0)
        row.setSpacing(8)

        gap = max(0, int(end_min) - int(start_min))
        t = get_theme()
        lbl = QLabel(f"·  {tr('gap_open', dur=_fmt_duration(gap))} ({fmt_min(start_min)} – {fmt_min(end_min)})  ·")
        lbl.setStyleSheet(
            f"color: {t['text_muted']}; font-size: 10.5px; font-weight: 600; background: transparent; border: none;"
        )
        lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        row.addWidget(lbl, 1)


class _NowMarkerRow(QWidget):
    """Live primary-accent current-time marker updated in place without rebuilding cards."""

    def __init__(self, now_min: int, parent: QWidget | None = None):
        super().__init__(parent)
        self.minute = int(now_min)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.setFixedHeight(20)

        row = QHBoxLayout(self)
        row.setContentsMargins(2, 0, 2, 0)
        row.setSpacing(6)

        self._dot = QLabel("●")
        row.addWidget(self._dot)

        self._lbl = QLabel("")
        row.addWidget(self._lbl)

        self._line = QFrame()
        self._line.setFixedHeight(2)
        row.addWidget(self._line, 1)

        self.apply_theme()
        self.set_minute(now_min)

    def apply_theme(self, theme_id: str | None = None) -> None:
        t = get_theme(theme_id)
        self._dot.setStyleSheet(f"color: {t['primary']}; font-size: 11px; background: transparent; border: none;")
        self._lbl.setStyleSheet(
            f"color: {t['on_primary']}; background-color: {t['primary']}; border-radius: 8px; "
            "padding: 1px 8px; font-size: 10px; font-weight: 800;"
        )
        self._line.setStyleSheet(
            f"background: qlineargradient(x1:0, y1:0, x2:1, y2:0, stop:0 {t['primary']}, stop:1 {_hex_rgba(t['primary'], 38)}); border: none;"
        )

    def set_minute(self, now_min: int) -> None:
        self.minute = int(now_min)
        if 0 <= self.minute < 1440:
            self._lbl.setText(tr("now_marker", time=fmt_min(self.minute)))
            self.setVisible(True)
        else:
            self.setVisible(False)


class _AdaptiveTaskCard(QFrame):
    """Miqat Design System timeline card (Deep Jade floating, slate fixed, gold active)."""

    toggled = pyqtSignal(str, bool)
    note_edited = pyqtSignal(str, str)
    focus_requested = pyqtSignal(dict)
    edit_requested = pyqtSignal(str)
    delete_requested = pyqtSignal(str)

    def __init__(
        self,
        blk: dict,
        is_done: bool,
        note_text: str,
        is_active: bool,
        compact: bool,
        now_min: int,
        parent: QWidget | None = None,
    ):
        super().__init__(parent)
        self._blk = dict(blk)
        self._start = int(blk["start"])
        self._end = int(blk["end"])
        self._mode = str(blk.get("mode", "prayer_window"))
        self._is_floating = self._mode in ("prayer_relative", "prayer_window")
        self._is_active = bool(is_active)
        self._compact = bool(compact)
        self._is_collision = bool(blk.get("collision", False))

        bid = str(blk["id"])
        self.setObjectName("adaptiveTaskCard")
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)

        root = QHBoxLayout(self)
        root.setContentsMargins(0, 0, 12, 0)
        root.setSpacing(10)

        # Left rail indicator bar
        self._accent_bar = QFrame()
        self._accent_bar.setFixedWidth(4)
        root.addWidget(self._accent_bar)

        # Time rail + prayer phase icon
        time_col = QVBoxLayout()
        time_col.setContentsMargins(0, 7 if not compact else 4, 0, 7 if not compact else 4)
        time_col.setSpacing(2)

        t_top = QHBoxLayout()
        t_top.setSpacing(5)
        anchor_prayer = str(blk.get("anchor_prayer") or "")
        if anchor_prayer in ("Fajr", "Sunrise", "Dhuhr", "Asr", "Maghrib", "Isha"):
            ic_phase = QLabel()
            ic_phase.setPixmap(get_pixmap(anchor_prayer, size=14, color=COL_GOLD if is_active else COL_MINT))
            ic_phase.setStyleSheet("background: transparent; border: none;")
            t_top.addWidget(ic_phase)
        elif not self._is_floating:
            ic_lock = QLabel()
            ic_lock.setPixmap(get_pixmap("lock", size=13, color=COL_GOLD))
            ic_lock.setStyleSheet("background: transparent; border: none;")
            t_top.addWidget(ic_lock)

        self._lbl_time = QLabel(f"{fmt_min(self._start)} – {fmt_min(self._end)}")
        self._lbl_time.setMinimumWidth(112)
        t_top.addWidget(self._lbl_time)
        t_top.addStretch()
        time_col.addLayout(t_top)

        t = get_theme()
        self._is_done = bool(is_done)
        self._lbl_dur = QLabel(_fmt_duration(self._end - self._start))
        self._lbl_dur.setStyleSheet(
            f"color: {t['text_secondary']}; font-size: 10.5px; font-weight: 600; background: transparent; border: none;"
        )
        time_col.addWidget(self._lbl_dur)
        root.addLayout(time_col)

        # Body column
        body = QVBoxLayout()
        body.setContentsMargins(0, 7 if not compact else 4, 0, 7 if not compact else 4)
        body.setSpacing(4)

        top = QHBoxLayout()
        top.setSpacing(7)

        self._cb = QCheckBox()
        self._cb.setChecked(is_done)
        self._cb.setCursor(Qt.CursorShape.PointingHandCursor)
        self._cb.toggled.connect(lambda checked, tid=bid: self._on_toggled(tid, checked))
        top.addWidget(self._cb)

        self._lbl_title = QLabel(str(blk.get("title", "")))
        self._lbl_title.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
        self._lbl_title.setWordWrap(False)
        self._apply_done_style(is_done)
        top.addWidget(self._lbl_title, 1)

        # Active countdown pill (updated in place on 1s/1m tick)
        self._lbl_active_pill = QLabel("")
        self._lbl_active_pill.setStyleSheet(
            f"color: {t['on_primary']}; background-color: {t['primary']}; border: none; "
            "border-radius: 9px; padding: 2px 9px; font-size: 10.5px; font-weight: 800;"
        )
        self._lbl_active_pill.setVisible(False)
        top.addWidget(self._lbl_active_pill)

        if self._is_collision:
            b_col = QLabel(tr("badge_overlap"))
            b_col.setStyleSheet(_badge_style(t["danger_text"], t["danger_soft"], t["danger"]))
            top.addWidget(b_col)

        if blk.get("overridden"):
            b_ov = QLabel(tr("badge_today"))
            b_ov.setStyleSheet(_badge_style(t["warning_text"], t["warning_soft"], t["warning"]))
            top.addWidget(b_ov)

        dur_label = _fmt_duration(self._end - self._start)
        if self._is_floating:
            self._lbl_mode_badge = QLabel(tr("task_floating_badge", dur=dur_label))
            self._lbl_mode_badge.setToolTip(
                tr("task_mode_prayer") if get_anchor_mode() == "prayer" else tr("task_mode_anchor")
            )
            self._lbl_mode_badge.setStyleSheet(
                _badge_style(t["info_text"], t["accent_soft"], t["accent_border"])
            )
            top.addWidget(self._lbl_mode_badge)
        else:
            self._lbl_mode_badge = QLabel(tr("task_fixed_locked"))
            self._lbl_mode_badge.setToolTip(tr("task_mode_fixed"))
            self._lbl_mode_badge.setStyleSheet(
                _badge_style(t["text_secondary"], t["surface"], t["border"])
            )
            top.addWidget(self._lbl_mode_badge)

        # Compact action buttons
        if blk.get("focusable"):
            bf = QPushButton(tr("btn_focus"))
            bf.setObjectName("tlAction")
            bf.setFixedHeight(22)
            bf.setCursor(Qt.CursorShape.PointingHandCursor)
            bf.clicked.connect(lambda _c, b=dict(blk): self.focus_requested.emit(b))
            top.addWidget(bf)

        be = QPushButton("✎")
        be.setObjectName("tlAction")
        be.setToolTip(tr("btn_edit"))
        be.setFixedSize(24, 22)
        be.setCursor(Qt.CursorShape.PointingHandCursor)
        be.clicked.connect(lambda _c, tid=bid: self.edit_requested.emit(tid))
        top.addWidget(be)

        bd = QPushButton("🗑")
        bd.setObjectName("tlDelete")
        bd.setToolTip(tr("tip_delete"))
        bd.setFixedSize(24, 22)
        bd.setCursor(Qt.CursorShape.PointingHandCursor)
        bd.clicked.connect(lambda _c, tid=bid: self.delete_requested.emit(tid))
        top.addWidget(bd)

        body.addLayout(top)

        # Secondary detail row (hidden in compact mode)
        self._detail_row = QWidget()
        self._detail_row.setStyleSheet("background: transparent; border: none;")
        dr = QHBoxLayout(self._detail_row)
        dr.setContentsMargins(24, 0, 0, 0)
        dr.setSpacing(10)

        desc_txt = str(blk.get("desc", "")).strip()
        self._lbl_desc = QLabel(desc_txt)
        self._lbl_desc.setWordWrap(True)
        self._lbl_desc.setStyleSheet(
            f"color: {t['text_secondary']}; font-size: 11px; background: transparent; border: none;"
        )
        dr.addWidget(self._lbl_desc, 1)

        note = QLineEdit(note_text)
        note.setObjectName("tlNote")
        note.setPlaceholderText(tr("ph_note"))
        note.setMinimumWidth(130)
        note.setMaximumWidth(250)
        note.setFixedHeight(23)
        note.textEdited.connect(lambda txt, tid=bid: self.note_edited.emit(tid, txt))
        dr.addWidget(note)

        self._detail_row.setVisible(not self._compact)
        body.addWidget(self._detail_row)

        # Slim primary-accent active progress bar (only visible while active)
        self._active_bar = QProgressBar()
        self._active_bar.setRange(0, 100)
        self._active_bar.setTextVisible(False)
        self._active_bar.setFixedHeight(3)
        self._active_bar.setStyleSheet(
            f"QProgressBar {{ background: {t['border']}; border: none; border-radius: 1px; }}"
            f"QProgressBar::chunk {{ background: {t['primary']}; border-radius: 1px; }}"
        )
        body.addWidget(self._active_bar)

        root.addLayout(body, 1)

        self._last_now_min = now_min
        self.set_compact(self._compact)
        self.update_now(now_min)

    @property
    def start_min(self) -> int:
        return self._start

    @property
    def end_min(self) -> int:
        return self._end

    def _on_toggled(self, tid: str, checked: bool) -> None:
        self._is_done = bool(checked)
        self._apply_done_style(checked)
        self.toggled.emit(tid, checked)

    def _apply_done_style(self, is_done: bool) -> None:
        t = get_theme()
        color = t["text_secondary"] if is_done else t["text"]
        strike = "text-decoration: line-through;" if is_done else ""
        self._lbl_title.setStyleSheet(
            f"color: {color}; font-size: 13px; font-weight: 700; {strike} background: transparent; border: none;"
        )

    def apply_theme(self, theme_id: str | None = None) -> None:
        t = get_theme(theme_id)
        self._lbl_dur.setStyleSheet(
            f"color: {t['text_secondary']}; font-size: 10.5px; font-weight: 600; background: transparent; border: none;"
        )
        self._lbl_desc.setStyleSheet(
            f"color: {t['text_secondary']}; font-size: 11px; background: transparent; border: none;"
        )
        self._lbl_active_pill.setStyleSheet(
            f"color: {t['on_primary']}; background-color: {t['primary']}; border: none; "
            "border-radius: 9px; padding: 2px 9px; font-size: 10.5px; font-weight: 800;"
        )
        self._active_bar.setStyleSheet(
            f"QProgressBar {{ background: {t['border']}; border: none; border-radius: 1px; }}"
            f"QProgressBar::chunk {{ background: {t['primary']}; border-radius: 1px; }}"
        )
        if self._is_floating:
            self._lbl_mode_badge.setStyleSheet(
                _badge_style(t["info_text"], t["accent_soft"], t["accent_border"])
            )
        else:
            self._lbl_mode_badge.setStyleSheet(
                _badge_style(t["text_secondary"], t["surface"], t["border"])
            )
        self._apply_done_style(self._is_done)
        self.update_now(self._last_now_min, theme_id=theme_id)

    def set_compact(self, compact: bool) -> None:
        self._compact = bool(compact)
        self._lbl_dur.setVisible(not self._compact)
        self._detail_row.setVisible(not self._compact)

    def update_now(self, now_min: int, theme_id: str | None = None) -> None:
        """Update active styling, countdown pill, and progress bar in place."""
        self._last_now_min = int(now_min)
        t = get_theme(theme_id)
        active = self._start <= now_min < self._end
        self._is_active = active

        if self._is_collision:
            bg = _hex_rgba(t["danger"], 52) if active else t["danger_soft"]
            border = t["danger"]
            bar_color = t["danger"]
            bw = "1.5px"
            time_color = t["danger_text"]
        elif active:
            bg = t["active_card_bg"]
            border = t["primary"]
            bar_color = t["primary"]
            bw = "1.5px"
            time_color = t["primary"]
        elif self._is_floating:
            bg = t["floating_bg"]
            border = t["accent_border"]
            bar_color = t["floating_border"]
            bw = "1px"
            time_color = t["info_text"]
        else:
            bg = t["surface"]
            border = t["border"]
            bar_color = t["text_muted"]
            bw = "1px"
            time_color = t["text_secondary"]

        self._accent_bar.setStyleSheet(
            f"background-color: {bar_color}; "
            "border-top-left-radius: 11px; border-bottom-left-radius: 11px; border: none;"
        )
        self._lbl_time.setStyleSheet(
            f"color: {time_color}; font-size: 11.5px; font-weight: 700; background: transparent; border: none;"
        )

        act_bg = _hex_rgba(t["card"], 190) if not t["is_light"] else t["card"]
        self.setStyleSheet(
            f"""
            QFrame#adaptiveTaskCard {{
                background-color: {bg};
                border: {bw} solid {border};
                border-radius: 11px;
            }}
            QPushButton#tlAction {{
                background-color: {act_bg};
                border: 1px solid {t["border_strong"]};
                color: {t["text"]};
                border-radius: 6px;
                padding: 1px 7px;
                font-size: 11px;
                font-weight: 600;
            }}
            QPushButton#tlAction:hover {{
                background-color: {t["accent_soft"]};
                border-color: {t["accent"]};
            }}
            QPushButton#tlDelete {{
                background-color: {act_bg};
                border: 1px solid {t["border_strong"]};
                color: {t["text"]};
                border-radius: 6px;
                padding: 0px;
                font-size: 11px;
            }}
            QPushButton#tlDelete:hover {{
                background-color: {t["danger_soft"]};
                border-color: {t["danger"]};
                color: {t["danger_text"]};
            }}
            QLineEdit#tlNote {{
                background-color: {t["input_bg"]};
                border: 1px solid {t["border"]};
                border-radius: 6px;
                padding: 2px 7px;
                font-size: 11px;
                color: {t["text"]};
            }}
            QLineEdit#tlNote:focus {{
                border-color: {t["accent"]};
            }}
            """
        )

        if active and self._end > self._start:
            rem = max(0, self._end - now_min)
            self._lbl_active_pill.setText(tr("task_active_left", rem=rem))
            self._lbl_active_pill.setVisible(True)
            self._lbl_mode_badge.setVisible(False)
            pct = int(100 * (now_min - self._start) / (self._end - self._start))
            self._active_bar.setValue(max(0, min(100, pct)))
            self._active_bar.setVisible(True)
        else:
            self._lbl_active_pill.setVisible(False)
            self._lbl_mode_badge.setVisible(True)
            self._active_bar.setVisible(False)


class PrayerTimelineWidget(QWidget):
    """Tight, adaptive card-timeline anchored to local prayer times (Miqat)."""

    task_toggled = pyqtSignal(str, bool)
    task_note_edited = pyqtSignal(str, str)
    task_focus_requested = pyqtSignal(dict)
    task_edit_requested = pyqtSignal(str)
    task_delete_requested = pyqtSignal(str)

    def __init__(self, parent: QWidget | None = None):
        super().__init__(parent)
        self._solved: SolvedDay | None = None
        self._day_record: dict = {}
        self._now_min = -1
        self._compact = False
        self._anchor_mode = get_anchor_mode()
        self._block_cards: list[_AdaptiveTaskCard] = []
        self._row_widgets: list[QWidget] = []
        self._now_marker: _NowMarkerRow | None = None

        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)

        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(5)

        # Compact toolbar
        bar = QHBoxLayout()
        bar.setContentsMargins(2, 0, 2, 0)
        bar.setSpacing(8)

        self._lbl_summary = QLabel("")
        bar.addWidget(self._lbl_summary)

        bar.addStretch()

        self._btn_jump_now = QPushButton(tr("btn_now"))
        self._btn_jump_now.setCursor(Qt.CursorShape.PointingHandCursor)
        self._btn_jump_now.setFixedHeight(24)
        self._btn_jump_now.clicked.connect(self._jump_to_now)
        self._btn_jump_now.setVisible(False)
        bar.addWidget(self._btn_jump_now)

        self._btn_compact = QPushButton(tr("btn_compact"))
        self._btn_compact.setCheckable(True)
        self._btn_compact.setCursor(Qt.CursorShape.PointingHandCursor)
        self._btn_compact.setFixedHeight(24)
        self._btn_compact.toggled.connect(self._on_compact_toggled)
        bar.addWidget(self._btn_compact)

        self.apply_theme()

        root.addLayout(bar)

        self._scroll = QScrollArea()
        self._scroll.setWidgetResizable(True)
        self._scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self._scroll.setStyleSheet(
            f"""
            QScrollArea {{
                border: none;
                border-radius: 10px;
                background: transparent;
            }}
            """
        )

        self._container = QWidget()
        self._container.setStyleSheet("background: transparent;")
        self._list_layout = QVBoxLayout(self._container)
        self._list_layout.setContentsMargins(8, 8, 8, 10)
        self._list_layout.setSpacing(6)
        self._scroll.setWidget(self._container)
        root.addWidget(self._scroll, 1)

    def _on_compact_toggled(self, checked: bool) -> None:
        self._compact = bool(checked)
        self._list_layout.setSpacing(4 if self._compact else 6)
        for card in self._block_cards:
            card.set_compact(self._compact)

    def _jump_to_now(self) -> None:
        target: QWidget | None = None
        for card in self._block_cards:
            if card.start_min <= self._now_min < card.end_min:
                target = card
                break
        if target is None:
            target = self._now_marker
        if target is not None:
            self._scroll.ensureWidgetVisible(target, 0, 80)

    def set_anchor_mode(self, anchor_mode: str) -> None:
        self._anchor_mode = normalize_anchor_mode(anchor_mode)
        if self._solved is not None:
            self.set_day(self._solved, self._day_record, now_min=self._now_min, anchor_mode=self._anchor_mode)

    def set_day(
        self,
        solved_day: SolvedDay,
        day_record: dict,
        now_min: int = -1,
        anchor_mode: str | None = None,
    ) -> None:
        """Render the chronological card-timeline for ``solved_day``."""
        self._clear_children()

        if anchor_mode is not None:
            self._anchor_mode = normalize_anchor_mode(anchor_mode)
        self._solved = solved_day
        self._day_record = day_record or {}
        self._now_min = int(now_min)

        prayers = solved_day.prayers or {}
        blocks = sorted(list(solved_day.blocks or []), key=lambda b: (int(b["start"]), int(b["end"])))
        done_map = self._day_record.get("done", {}) or {}
        notes_map = self._day_record.get("notes", {}) or {}

        total_min = sum(max(0, int(b["end"]) - int(b["start"])) for b in blocks if b.get("id") != "sleep")
        overlaps = len(solved_day.collisions or [])
        dur_str = _fmt_duration(total_min)
        if overlaps:
            summary = tr("timeline_summary_overlaps", count=len(blocks), dur=dur_str, overlaps=overlaps)
        else:
            summary = tr("timeline_summary", count=len(blocks), dur=dur_str)
        self._lbl_summary.setText(summary)
        self._btn_jump_now.setVisible(0 <= self._now_min < 1440)

        # Build interleaved chronological event stream: (minute, sort_order, kind, payload)
        # sort_order: 0=prayer/bedtime, 1=gap, 2=now, 3=task
        events: list[tuple[int, int, str, object]] = []

        slot_seq = PRAYERS if self._anchor_mode == "prayer" else ("Fajr", "Dhuhr", "Asr", "Maghrib", "Isha")
        for name in slot_seq:
            if name in prayers:
                events.append((int(prayers[name]), 0, "prayer", (tr_anchor(name, self._anchor_mode), int(prayers[name]), PRAYER_COLORS.get(name, COL_GOLD), name)))

        if solved_day.bedtime is not None and 0 <= int(solved_day.bedtime) < 1440:
            events.append((int(solved_day.bedtime), 0, "prayer", (tr_prayer("Bedtime"), int(solved_day.bedtime), COL_BEDTIME, "Bedtime")))

        prev_end: int | None = None
        for blk in blocks:
            bs = int(blk["start"])
            be = int(blk["end"])
            if prev_end is not None and bs - prev_end > 30:
                events.append((prev_end, 1, "gap", (prev_end, bs)))
            events.append((bs, 3, "task", blk))
            prev_end = max(prev_end, be) if prev_end is not None else be

        if 0 <= self._now_min < 1440:
            events.append((self._now_min, 2, "now", self._now_min))

        events.sort(key=lambda item: (item[0], item[1]))

        if not events:
            empty = QLabel(tr("no_tasks"))
            empty.setAlignment(Qt.AlignmentFlag.AlignCenter)
            empty.setStyleSheet(f"color: {COL_MUTED}; padding: 28px; font-size: 13px;")
            self._list_layout.addWidget(empty)
            self._row_widgets.append(empty)
        else:
            for _m, _order, kind, payload in events:
                if kind == "prayer":
                    label, pm, color, icon_name = payload  # type: ignore[misc]
                    w = _PrayerDividerRow(label, pm, color, icon_name=icon_name, parent=self._container)
                    self._list_layout.addWidget(w)
                    self._row_widgets.append(w)
                elif kind == "gap":
                    gs, ge = payload  # type: ignore[misc]
                    w = _GapDividerRow(gs, ge, parent=self._container)
                    self._list_layout.addWidget(w)
                    self._row_widgets.append(w)
                elif kind == "now":
                    marker = _NowMarkerRow(int(payload), parent=self._container)  # type: ignore[arg-type]
                    self._now_marker = marker
                    self._list_layout.addWidget(marker)
                    self._row_widgets.append(marker)
                else:
                    blk = payload  # type: ignore[assignment]
                    is_done = bool(done_map.get(blk["id"], False))
                    note_txt = str(notes_map.get(blk["id"], ""))
                    is_active = int(blk["start"]) <= self._now_min < int(blk["end"])
                    card = _AdaptiveTaskCard(
                        blk=blk,
                        is_done=is_done,
                        note_text=note_txt,
                        is_active=is_active,
                        compact=self._compact,
                        now_min=self._now_min,
                        parent=self._container,
                    )
                    card.toggled.connect(self.task_toggled)
                    card.note_edited.connect(self.task_note_edited)
                    card.focus_requested.connect(self.task_focus_requested)
                    card.edit_requested.connect(self.task_edit_requested)
                    card.delete_requested.connect(self.task_delete_requested)
                    self._list_layout.addWidget(card)
                    self._block_cards.append(card)
                    self._row_widgets.append(card)

        self._list_layout.addStretch(1)

    def update_now(self, now_min: int) -> None:
        """Update active highlight, progress bar, and NOW marker without rebuilding cards."""
        new_min = int(now_min)
        if new_min == self._now_min:
            return
        self._now_min = new_min
        self._btn_jump_now.setVisible(0 <= self._now_min < 1440)
        if self._now_marker is not None:
            self._now_marker.set_minute(self._now_min)
        for card in self._block_cards:
            card.update_now(self._now_min)

    def scroll_to_minute(self, m: int) -> None:
        """Scroll the viewport to the card nearest minute ``m``."""
        target: QWidget | None = None
        for card in self._block_cards:
            if card.start_min <= m < card.end_min or card.start_min >= m:
                target = card
                break
        if target is None and self._block_cards:
            target = self._block_cards[-1]
        if target is not None:
            self._scroll.ensureWidgetVisible(target, 0, 80)

    def apply_theme(self, theme_id: str | None = None) -> None:
        t = get_theme(theme_id)
        self._lbl_summary.setStyleSheet(f"color: {t['text_secondary']}; font-size: 11.5px; font-weight: 600;")
        self._btn_jump_now.setStyleSheet(
            f"QPushButton {{ background: {t['primary_soft']}; border: 1px solid {t['primary_border']}; color: {t['primary']}; "
            f"border-radius: 6px; padding: 1px 9px; font-size: 11px; font-weight: 700; }}"
            f"QPushButton:hover {{ background: {t['hover_bg']}; }}"
        )
        self._btn_compact.setStyleSheet(
            f"QPushButton {{ background: {t['surface']}; border: 1px solid {t['border']}; color: {t['text']}; "
            f"border-radius: 6px; padding: 1px 9px; font-size: 11px; font-weight: 600; }}"
            f"QPushButton:hover {{ background: {t['hover_bg']}; }}"
            f"QPushButton:checked {{ background: {t['accent_soft']}; border-color: {t['accent']}; color: {t['info_text']}; }}"
        )
        if self._now_marker is not None:
            self._now_marker.apply_theme(theme_id)
        for card in self._block_cards:
            card.apply_theme(theme_id)

    def retranslate(self) -> None:
        self._btn_jump_now.setText(tr("btn_now"))
        self._btn_compact.setText(tr("btn_compact"))
        if self._solved is not None:
            self.set_day(self._solved, self._day_record, now_min=self._now_min)

    def _clear_children(self) -> None:
        self._now_marker = None
        self._block_cards.clear()
        self._row_widgets.clear()
        while self._list_layout.count():
            item = self._list_layout.takeAt(0)
            w = item.widget()
            if w is not None:
                w.hide()
                w.setParent(None)
                w.deleteLater()


# ---------------------------------------------------------------------------
# 6. Celestial Prayer Arc Hero Widget
# ---------------------------------------------------------------------------

class CelestialPrayerArcWidget(QFrame):
    """Smooth curved horizon prayer arc (Fajr -> Dhuhr -> Asr -> Maghrib -> Isha)."""

    ARC_PRAYERS = ("Fajr", "Dhuhr", "Asr", "Maghrib", "Isha")

    def __init__(self, parent: QWidget | None = None):
        super().__init__(parent)
        self.setObjectName("bentoCard")
        self.setFixedHeight(156)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self._prayers: dict[str, int] = {}
        self._now_min: int = -1
        self._anchor_mode: str = get_anchor_mode()
        self._location: dict[str, Any] = {}
        self._live: bool = False
        self._location_line: str = tr(
            "arc_location_sub",
            city="Amman",
            country="Jordan",
            lat=31.95,
            ns="N",
            source=tr("arc_src_method"),
        )
        self._is_today: bool = True

    def set_anchor_mode(self, anchor_mode: str) -> None:
        self._anchor_mode = normalize_anchor_mode(anchor_mode)
        self._refresh_location_line()
        self.update()

    def set_state(
        self,
        prayers: dict[str, int],
        now_min: int,
        location: dict | None = None,
        live: bool = False,
        is_today: bool = True,
        anchor_mode: str | None = None,
    ) -> None:
        if anchor_mode is not None:
            self._anchor_mode = normalize_anchor_mode(anchor_mode)
        self._prayers = {k: int(v) for k, v in (prayers or {}).items() if k in self.ARC_PRAYERS}
        self._now_min = int(now_min)
        self._is_today = bool(is_today)
        self._location = dict(location or {})
        self._live = bool(live)
        self._refresh_location_line()
        self.update()

    def _refresh_location_line(self) -> None:
        loc = self._location
        city = str(loc.get("city") or "Amman")
        country = str(loc.get("country") or "Jordan")
        lat = float(loc.get("lat") or 31.95)
        ns = "N" if lat >= 0 else "S"
        if self._anchor_mode == "circadian":
            src = tr("arc_src_circadian")
        elif self._anchor_mode == "fixed":
            src = tr("arc_src_fixed")
        else:
            src = tr("arc_src_live") if self._live else tr("arc_src_method")
        self._location_line = tr(
            "arc_location_sub",
            city=city,
            country=country,
            lat=abs(lat),
            ns=ns,
            source=src,
        )

    def apply_theme(self, theme_id: str | None = None) -> None:
        self.update()

    def retranslate(self) -> None:
        self._refresh_location_line()
        self.update()

    def update_now(self, now_min: int) -> None:
        """Zero-rebuild update of the glowing orb and countdown pill."""
        nm = int(now_min)
        if nm != self._now_min:
            self._now_min = nm
            self.update()

    def _arc_point(self, t: float, w: float, h: float) -> QPointF:
        pad_x = max(56.0, w * 0.085)
        x = pad_x + (w - 2.0 * pad_x) * t
        y_edge = 92.0
        y_peak = 36.0
        # Smooth parabolic horizon arch
        u = 2.0 * t - 1.0
        y = y_peak + (y_edge - y_peak) * (u * u)
        return QPointF(x, y)

    def _progress_t(self) -> float:
        if not self._prayers or self._now_min < 0:
            return 0.0
        pts = [self._prayers.get(p) for p in self.ARC_PRAYERS]
        if any(v is None for v in pts):
            return 0.0
        vals = [int(v) for v in pts if v is not None]
        if self._now_min <= vals[0]:
            return 0.0
        if self._now_min >= vals[-1]:
            return 1.0
        n_seg = len(vals) - 1
        for i in range(n_seg):
            a, b = vals[i], vals[i + 1]
            if a <= self._now_min <= b:
                frac = (self._now_min - a) / max(1, b - a)
                return (i + frac) / n_seg
        return 0.0

    def _status_pill_text(self) -> str:
        secular = self._anchor_mode != "prayer"
        if not self._prayers:
            return tr("arc_loading_secular") if secular else tr("arc_loading")
        if self._now_min < 0 or not self._is_today:
            f_t = self._prayers.get("Fajr")
            i_t = self._prayers.get("Isha")
            if f_t is not None and i_t is not None:
                return f"{tr_anchor('Fajr', self._anchor_mode)} {fmt_min(f_t)}  →  {tr_anchor('Isha', self._anchor_mode)} {fmt_min(i_t)}"
            return tr("arc_preview_secular") if secular else tr("arc_preview")

        ordered = [(p, self._prayers[p]) for p in self.ARC_PRAYERS if p in self._prayers]
        for idx, (name, pt) in enumerate(ordered):
            if self._now_min < pt:
                prev_name = ordered[idx - 1][0] if idx > 0 else "Isha"
                rem = max(0, pt - self._now_min)
                h, m = divmod(rem, 60)
                eta = f"{h}h {m}m" if h else f"{m}m"
                return tr(
                    "arc_next_pill",
                    prev=tr_anchor(prev_name, self._anchor_mode),
                    next=tr_anchor(name, self._anchor_mode),
                    eta=eta,
                    time=fmt_min(pt),
                )
        last_name, last_pt = ordered[-1]
        return tr("arc_after_last", prayer=tr_anchor(last_name, self._anchor_mode), time=fmt_min(last_pt))

    def paintEvent(self, event) -> None:
        super().paintEvent(event)
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        w = float(self.width())
        h = float(self.height())

        t = get_theme()
        col_bg = QColor(t["bg"])
        col_primary = QColor(t["primary"])
        col_accent = QColor(t["accent"])
        col_float = QColor(t["floating_bg"])
        col_text = QColor(t["text"])
        col_sec = QColor(t["text_secondary"])
        col_muted = QColor(t["text_muted"])

        # Subtle theme-tinted horizon glow
        glow = QRadialGradient(QPointF(w * 0.5, 42.0), max(160.0, w * 0.34))
        g0 = QColor(col_float)
        g0.setAlpha(135 if not t["is_light"] else 90)
        g1 = QColor(col_accent)
        g1.setAlpha(30 if not t["is_light"] else 26)
        g2 = QColor(t["card"])
        g2.setAlpha(0)
        glow.setColorAt(0.0, g0)
        glow.setColorAt(0.55, g1)
        glow.setColorAt(1.0, g2)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(glow)
        p.drawRoundedRect(QRectF(1, 1, w - 2, h - 2), 13, 13)

        # Base horizon arc track
        steps = 80
        track = QPainterPath()
        for i in range(steps + 1):
            pt = self._arc_point(i / steps, w, h)
            if i == 0:
                track.moveTo(pt)
            else:
                track.lineTo(pt)
        track_col = QColor(col_sec)
        track_col.setAlpha(72 if t["is_light"] else 58)
        track_pen = QPen(track_col, 2.0, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap)
        p.setPen(track_pen)
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawPath(track)

        # Elapsed gradient arc
        prog = self._progress_t()
        if prog > 0.002 and self._is_today and 0 <= self._now_min < 1440:
            prog_path = QPainterPath()
            p_steps = max(4, int(steps * prog))
            for i in range(p_steps + 1):
                tf = (i / p_steps) * prog
                pt = self._arc_point(tf, w, h)
                if i == 0:
                    prog_path.moveTo(pt)
                else:
                    prog_path.lineTo(pt)
            grad = QLinearGradient(self._arc_point(0.0, w, h), self._arc_point(prog, w, h))
            grad.setColorAt(0.0, col_float if not t["is_light"] else col_accent)
            grad.setColorAt(0.55, col_accent)
            grad.setColorAt(1.0, col_primary)
            p.setPen(QPen(grad, 3.2, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
            p.drawPath(prog_path)

            # Glowing primary orb at current time
            orb_pt = self._arc_point(prog, w, h)
            orb_glow = QRadialGradient(orb_pt, 18.0)
            og0 = QColor(col_primary)
            og0.setAlpha(210)
            og1 = QColor(col_primary)
            og1.setAlpha(70)
            og2 = QColor(col_primary)
            og2.setAlpha(0)
            orb_glow.setColorAt(0.0, og0)
            orb_glow.setColorAt(0.45, og1)
            orb_glow.setColorAt(1.0, og2)
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(orb_glow)
            p.drawEllipse(orb_pt, 18.0, 18.0)
            p.setBrush(col_primary)
            p.drawEllipse(orb_pt, 5.5, 5.5)
            p.setBrush(QColor("#FFFFFF"))
            p.drawEllipse(orb_pt, 2.2, 2.2)

        # Prayer nodes with duotone SVG icons, names, and tabular times
        n_prayers = len(self.ARC_PRAYERS)
        inactive_node = t["text_secondary"] if t["is_light"] else "#CBD5E1"
        for idx, name in enumerate(self.ARC_PRAYERS):
            tf = idx / (n_prayers - 1)
            node_pt = self._arc_point(tf, w, h)
            pt_min = self._prayers.get(name)
            passed = self._is_today and pt_min is not None and self._now_min >= pt_min

            dot_col = col_primary if passed else col_sec
            p.setPen(QPen(col_bg, 1.5))
            p.setBrush(dot_col)
            p.drawEllipse(node_pt, 4.0, 4.0)

            pm = get_pixmap(name, size=16, active=passed, color=t["primary"] if passed else inactive_node)
            p.drawPixmap(int(node_pt.x() - 8), int(node_pt.y() - 23), pm)

            # Prayer label above icon
            name_font = QFont(self.font())
            name_font.setPointSize(9)
            name_font.setBold(passed)
            p.setFont(name_font)
            p.setPen(col_text if passed else col_sec)
            p.drawText(
                QRectF(node_pt.x() - 48, node_pt.y() - 40, 96, 16),
                Qt.AlignmentFlag.AlignCenter,
                tr_anchor(name, self._anchor_mode),
            )

            # Time label below node
            if pt_min is not None:
                t_font = QFont(self.font())
                t_font.setPointSize(9)
                t_font.setBold(True)
                p.setFont(t_font)
                p.setPen(col_primary if passed else col_muted)
                p.drawText(
                    QRectF(node_pt.x() - 46, node_pt.y() + 8, 92, 16),
                    Qt.AlignmentFlag.AlignCenter,
                    fmt_min(pt_min),
                )

        # Centered Primary status pill
        pill_text = self._status_pill_text()
        pill_font = QFont(self.font())
        pill_font.setPointSize(10)
        pill_font.setBold(True)
        p.setFont(pill_font)
        fm = p.fontMetrics()
        pill_w = min(w - 40.0, float(fm.horizontalAdvance(pill_text)) + 34.0)
        pill_h = 28.0
        pill_rect = QRectF((w - pill_w) / 2.0, 97.0, pill_w, pill_h)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(col_primary)
        p.drawRoundedRect(pill_rect, 14.0, 14.0)
        p.setPen(QColor(t["on_primary"]))
        p.drawText(pill_rect, Qt.AlignmentFlag.AlignCenter, pill_text)

        # Subtle location subtitle
        sub_font = QFont(self.font())
        sub_font.setPointSize(9)
        p.setFont(sub_font)
        p.setPen(col_sec)
        p.drawText(
            QRectF(20.0, 129.0, w - 40.0, 20.0),
            Qt.AlignmentFlag.AlignCenter,
            self._location_line,
        )
        p.end()


# ---------------------------------------------------------------------------
# 7. Right-Column Bento Cards (Calm Gate, Game Guard, Shorts Regulator)
# ---------------------------------------------------------------------------

class _MiniBreathRing(QWidget):
    """Compact concentric glowing emerald-cyan-gold breathing ring."""

    def __init__(self, parent: QWidget | None = None):
        super().__init__(parent)
        self.setFixedSize(76, 76)
        self._phase = 0.0
        self._timer = QTimer(self)
        self._timer.setInterval(80)
        self._timer.timeout.connect(self._step)
        self._timer.start()

    def stop_animation(self) -> None:
        if self._timer.isActive():
            self._timer.stop()

    def _step(self) -> None:
        if not self.isVisible():
            return
        self._phase = (self._phase + 0.045) % (2.0 * math.pi)
        self.update()

    def paintEvent(self, event) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        cx, cy = self.width() / 2.0, self.height() / 2.0
        pulse = 0.5 + 0.5 * math.sin(self._phase)
        r = 25.0 + 4.5 * pulse

        t = get_theme()
        col_accent = QColor(t["accent"])
        col_mid = QColor(t["ring_mid"])
        col_primary = QColor(t["primary"])
        col_float = QColor(t["floating_bg"])

        # Soft outer aura
        aura = QRadialGradient(QPointF(cx, cy), r + 11.0)
        a0 = QColor(col_accent)
        a0.setAlpha(int(45 + 35 * pulse))
        a1 = QColor(col_primary)
        a1.setAlpha(int(25 + 20 * pulse))
        a2 = QColor(t["card"])
        a2.setAlpha(0)
        aura.setColorAt(0.0, a0)
        aura.setColorAt(0.7, a1)
        aura.setColorAt(1.0, a2)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(aura)
        p.drawEllipse(QPointF(cx, cy), r + 11.0, r + 11.0)

        # Conical glowing ring (accent -> secondary_glow -> primary -> accent)
        ring = QConicalGradient(QPointF(cx, cy), 90.0 - math.degrees(self._phase))
        ring.setColorAt(0.0, col_accent)
        ring.setColorAt(0.35, col_mid)
        ring.setColorAt(0.68, col_primary)
        ring.setColorAt(1.0, col_accent)

        p.setBrush(Qt.BrushStyle.NoBrush)
        p.setPen(QPen(ring, 5.5, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
        p.drawEllipse(QPointF(cx, cy), r, r)

        inner_pen_col = QColor(col_float if not t["is_light"] else col_accent)
        inner_pen_col.setAlpha(190 if not t["is_light"] else 120)
        p.setPen(QPen(inner_pen_col, 1.5))
        p.drawEllipse(QPointF(cx, cy), r - 7.0, r - 7.0)
        p.end()


class CalmGateBentoCard(QFrame):
    """Dashboard Bento Card summarizing Calm Gate breathing, urges & strict lock."""

    test_requested = pyqtSignal()

    def __init__(self, parent: QWidget | None = None):
        super().__init__(parent)
        self.setObjectName("bentoCard")
        lay = QVBoxLayout(self)
        lay.setContentsMargins(14, 12, 14, 12)
        lay.setSpacing(10)

        hdr = QHBoxLayout()
        hdr.setSpacing(7)
        self._ic = QLabel()
        self._lbl_title = QLabel(tr("bento_calm_title"))
        hdr.addWidget(self._ic)
        hdr.addWidget(self._lbl_title)
        hdr.addStretch()
        lay.addLayout(hdr)

        body = QHBoxLayout()
        body.setSpacing(14)

        self._ring = _MiniBreathRing(self)
        body.addWidget(self._ring)

        info = QVBoxLayout()
        info.setSpacing(5)
        self._lbl_breath = QLabel(tr("bento_calm_breath"))
        info.addWidget(self._lbl_breath)

        self._last_urges = 0
        self._last_strict_locked = False
        self._last_strict_rem = ""

        self.lbl_urges = QLabel(tr("urges_overcome", count=0))
        self.lbl_urges.setSizePolicy(QSizePolicy.Policy.Maximum, QSizePolicy.Policy.Fixed)
        info.addWidget(self.lbl_urges)

        self.lbl_strict = QLabel(tr("bento_strict_ready"))
        info.addWidget(self.lbl_strict)

        self.btn_test = QPushButton(tr("btn_test_calm_gate"))
        self.btn_test.setFixedHeight(27)
        self.btn_test.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_test.clicked.connect(self.test_requested)
        info.addWidget(self.btn_test)

        body.addLayout(info, 1)
        lay.addLayout(body)
        self.apply_theme()

    def apply_theme(self, theme_id: str | None = None) -> None:
        t = get_theme(theme_id)
        self._ic.setPixmap(get_pixmap("calm_gate", size=18, color=t["accent"], theme_id=theme_id))
        self._lbl_title.setStyleSheet(f"color: {t['text']}; font-size: 13.5px; font-weight: 800;")
        self._lbl_breath.setStyleSheet(f"color: {t['text']}; font-size: 12.5px; font-weight: 700;")
        self.lbl_urges.setStyleSheet(
            f"color: {t['primary']}; background-color: {t['primary_soft']}; "
            f"border: 1px solid {t['primary_border']}; border-radius: 9px; "
            "padding: 2px 9px; font-size: 11px; font-weight: 800;"
        )
        self._ring.update()
        self.update_state(self._last_urges, self._last_strict_locked, self._last_strict_rem)

    def update_state(self, urges_count: int, strict_locked: bool, strict_rem_text: str = "") -> None:
        t = get_theme()
        self._last_urges = max(0, int(urges_count))
        self._last_strict_locked = bool(strict_locked)
        self._last_strict_rem = str(strict_rem_text or "")
        self.lbl_urges.setText(tr("urges_overcome", count=self._last_urges))
        if self._last_strict_locked:
            suffix = f" ({self._last_strict_rem})" if self._last_strict_rem else ""
            self.lbl_strict.setText(tr("bento_strict_active", suffix=suffix))
            self.lbl_strict.setStyleSheet(f"color: {t['info_text']}; font-size: 11.5px; font-weight: 700;")
        else:
            self.lbl_strict.setText(tr("bento_strict_ready"))
            self.lbl_strict.setStyleSheet(f"color: {t['text_secondary']}; font-size: 11.5px; font-weight: 600;")

    def retranslate(self) -> None:
        self._lbl_title.setText(tr("bento_calm_title"))
        self._lbl_breath.setText(tr("bento_calm_breath"))
        self.btn_test.setText(tr("btn_test_calm_gate"))
        self.update_state(self._last_urges, self._last_strict_locked, self._last_strict_rem)

    def stop_animation(self) -> None:
        self._ring.stop_animation()


class GameGuardBentoCard(QFrame):
    """Dashboard Bento Card for Steam & Epic Games daily budget and status tiles."""

    reset_requested = pyqtSignal()
    extend_requested = pyqtSignal()
    open_requested = pyqtSignal()

    def __init__(self, parent: QWidget | None = None):
        super().__init__(parent)
        self.setObjectName("bentoCard")
        lay = QVBoxLayout(self)
        lay.setContentsMargins(14, 12, 14, 12)
        lay.setSpacing(8)

        hdr = QHBoxLayout()
        hdr.setSpacing(7)
        self._ic = QLabel()
        self._lbl_title = QLabel(tr("bento_gg_title"))
        self._btn_cfg = QPushButton(tr("btn_manage"))
        self._btn_cfg.setFixedHeight(22)
        self._btn_cfg.setStyleSheet("padding: 1px 8px; font-size: 10.5px;")
        self._btn_cfg.setCursor(Qt.CursorShape.PointingHandCursor)
        self._btn_cfg.clicked.connect(self.open_requested)
        hdr.addWidget(self._ic)
        hdr.addWidget(self._lbl_title, 1)
        hdr.addWidget(self._btn_cfg)
        lay.addLayout(hdr)

        self._last_cfg: dict = {}
        self._last_status: dict = {}

        self.lbl_summary = QLabel(tr("bento_gg_paused"))
        lay.addWidget(self.lbl_summary)

        self.bar_budget = QProgressBar()
        self.bar_budget.setRange(0, 100)
        self.bar_budget.setTextVisible(False)
        self.bar_budget.setFixedHeight(5)
        lay.addWidget(self.bar_budget)

        tiles = QHBoxLayout()
        tiles.setSpacing(8)
        self._tile_steam, self._ic_steam, self._lbl_steam_name, self._lbl_steam_state = self._make_launcher_tile("steam", "Steam")
        self._tile_epic, self._ic_epic, self._lbl_epic_name, self._lbl_epic_state = self._make_launcher_tile("epic", "Epic Games")
        tiles.addWidget(self._tile_steam, 1)
        tiles.addWidget(self._tile_epic, 1)
        lay.addLayout(tiles)

        self.lbl_warn = QLabel(tr("bento_gg_warn"))
        lay.addWidget(self.lbl_warn)

        btns = QHBoxLayout()
        btns.setSpacing(8)
        self.btn_reset = QPushButton(tr("btn_reset_today"))
        self.btn_reset.setFixedHeight(27)
        self.btn_reset.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_reset.clicked.connect(self.reset_requested)
        self.btn_extend = QPushButton(tr("btn_extend_15m"))
        self.btn_extend.setObjectName("primary")
        self.btn_extend.setFixedHeight(27)
        self.btn_extend.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_extend.clicked.connect(self.extend_requested)
        btns.addWidget(self.btn_reset, 1)
        btns.addWidget(self.btn_extend, 1)
        lay.addLayout(btns)
        self.apply_theme()

    def _make_launcher_tile(self, icon_name: str, label: str) -> tuple[QFrame, QLabel, QLabel, QLabel]:
        tile = QFrame()
        tl = QHBoxLayout(tile)
        tl.setContentsMargins(9, 7, 9, 7)
        tl.setSpacing(7)
        ic = QLabel()
        tl.addWidget(ic)

        col = QVBoxLayout()
        col.setSpacing(1)
        lbl_name = QLabel(label)
        lbl_state = QLabel(tr("gg_state_off"))
        col.addWidget(lbl_name)
        col.addWidget(lbl_state)
        tl.addLayout(col, 1)
        return tile, ic, lbl_name, lbl_state

    def apply_theme(self, theme_id: str | None = None) -> None:
        t = get_theme(theme_id)
        self._ic.setPixmap(get_pixmap("game_guard", size=18, color=t["primary"], theme_id=theme_id))
        self._lbl_title.setStyleSheet(f"color: {t['text']}; font-size: 13.5px; font-weight: 800;")
        self.lbl_summary.setStyleSheet(f"color: {t['text_secondary']}; font-size: 11.5px; font-weight: 600;")
        self._ic_steam.setPixmap(get_pixmap("steam", size=18, color=t["text"], theme_id=theme_id))
        self._ic_epic.setPixmap(get_pixmap("epic", size=18, color=t["text"], theme_id=theme_id))
        self._lbl_steam_name.setStyleSheet(f"color: {t['text']}; font-size: 11.5px; font-weight: 700;")
        self._lbl_epic_name.setStyleSheet(f"color: {t['text']}; font-size: 11.5px; font-weight: 700;")
        self.lbl_warn.setStyleSheet(
            f"color: {t['warning_text']}; background-color: {t['warning_soft']}; "
            f"border: 1px solid {_hex_rgba(t['warning'], 115)}; border-radius: 8px; "
            "padding: 4px 8px; font-size: 11px; font-weight: 700;"
        )
        self.update_state(self._last_cfg, self._last_status)

    def _style_tile(self, tile: QFrame, lbl: QLabel, state: str, text: str) -> None:
        t = get_theme()
        lbl.setText(text)
        if state == "blocked":
            tile.setStyleSheet(
                f"QFrame {{ background-color: {t['danger_soft']}; border: 1px solid {t['danger']}; border-radius: 10px; }}"
            )
            lbl.setStyleSheet(f"color: {t['danger_text']}; font-size: 10.5px; font-weight: 700;")
        elif state == "active":
            tile.setStyleSheet(
                f"QFrame {{ background-color: {t['floating_bg']}; border: 1px solid {t['accent_border']}; border-radius: 10px; }}"
            )
            lbl.setStyleSheet(f"color: {t['info_text']}; font-size: 10.5px; font-weight: 700;")
        else:
            tile.setStyleSheet(
                f"QFrame {{ background-color: {t['surface']}; border: 1px solid {t['border']}; border-radius: 10px; }}"
            )
            lbl.setStyleSheet(f"color: {t['text_secondary']}; font-size: 10.5px; font-weight: 600;")

    def update_state(self, cfg: dict, status: dict) -> None:
        self._last_cfg = dict(cfg or {})
        self._last_status = dict(status or {})
        mode = str(cfg.get("mode", "off"))
        used_sec = int(status.get("used_seconds", cfg.get("used_seconds", 0)) or 0)
        budget_sec = int(status.get("budget_sec", int(cfg.get("daily_budget_min", 60)) * 60) or 0)
        rem_sec = int(status.get("remaining_sec", max(0, budget_sec - used_sec)) or 0)
        should_block = bool(status.get("should_block", False))
        reason = str(status.get("reason", ""))

        used_m = used_sec // 60
        budget_m = budget_sec // 60
        if mode == "off":
            self.lbl_summary.setText(tr("bento_gg_paused"))
            self.bar_budget.setValue(0)
        elif mode == "hard_block":
            self.lbl_summary.setText(tr("bento_gg_hard"))
            self.bar_budget.setValue(100)
        else:
            self.lbl_summary.setText(tr("bento_gg_budget", used=used_m, limit=budget_m))
            pct = int(100 * used_sec / max(1, budget_sec)) if budget_sec > 0 else 100
            self.bar_budget.setValue(max(0, min(100, pct)))

        for enabled_key, tile, lbl in (
            ("block_steam", self._tile_steam, self._lbl_steam_state),
            ("block_epic", self._tile_epic, self._lbl_epic_state),
        ):
            enabled = bool(cfg.get(enabled_key, True))
            if mode == "off" or not enabled:
                self._style_tile(tile, lbl, "off", tr("gg_state_off"))
            elif mode == "hard_block" or should_block:
                tag = reason.replace("_", " ").title() if reason and reason != "hard_block" else tr("gg_badge_blocked")
                self._style_tile(tile, lbl, "blocked", tr("gg_state_blocked", reason=tag))
            else:
                self._style_tile(tile, lbl, "active", tr("gg_state_active", mins=rem_sec // 60))

    def retranslate(self) -> None:
        self._lbl_title.setText(tr("bento_gg_title"))
        self._btn_cfg.setText(tr("btn_manage"))
        self.lbl_warn.setText(tr("bento_gg_warn"))
        self.btn_reset.setText(tr("btn_reset_today"))
        self.btn_extend.setText(tr("btn_extend_15m"))
        self.update_state(self._last_cfg, self._last_status)


class _CircularBudgetGauge(QWidget):
    """Circular gradient usage gauge (#00E599 -> #E6C252) with tabular MM:SS center."""

    def __init__(self, parent: QWidget | None = None):
        super().__init__(parent)
        self.setFixedSize(84, 84)
        self._used_sec = 0
        self._budget_sec = 900

    def set_values(self, used_sec: int, budget_sec: int = 900) -> None:
        self._used_sec = max(0, int(used_sec))
        self._budget_sec = max(1, int(budget_sec))
        self.update()

    def paintEvent(self, event) -> None:
        t = get_theme()
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        rect = QRectF(8, 8, self.width() - 16, self.height() - 16)

        track_col = QColor(t["text"])
        track_col.setAlpha(28 if t["is_light"] else 22)
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.setPen(QPen(track_col, 7.0, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
        p.drawEllipse(rect)

        ratio = min(1.0, self._used_sec / float(self._budget_sec))
        if ratio > 0.005:
            grad = QLinearGradient(0, 0, self.width(), self.height())
            grad.setColorAt(0.0, QColor(t["accent"]))
            grad.setColorAt(1.0, QColor(t["primary"] if ratio >= 0.8 else t["accent"]))
            p.setPen(QPen(grad, 7.0, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
            p.drawArc(rect, 90 * 16, int(-ratio * 360 * 16))

        mm, ss = divmod(self._used_sec, 60)
        bm = self._budget_sec // 60
        f_main = QFont(self.font())
        f_main.setPointSize(11)
        f_main.setBold(True)
        p.setFont(f_main)
        p.setPen(QColor(t["primary"] if ratio >= 0.8 else t["text"]))
        p.drawText(QRectF(0, 22, self.width(), 22), Qt.AlignmentFlag.AlignCenter, f"{mm:02d}:{ss:02d}")

        f_sub = QFont(self.font())
        f_sub.setPointSize(8)
        p.setFont(f_sub)
        p.setPen(QColor(t["text_secondary"]))
        p.drawText(QRectF(0, 44, self.width(), 16), Qt.AlignmentFlag.AlignCenter, tr("bento_shorts_limit", mins=bm))
        p.end()


class ShortsRegulatorBentoCard(QFrame):
    """Dashboard Bento Card for synced Short-Form Video usage + circular gauge."""

    open_requested = pyqtSignal()

    def __init__(self, parent: QWidget | None = None):
        super().__init__(parent)
        self.setObjectName("bentoCard")
        lay = QVBoxLayout(self)
        lay.setContentsMargins(14, 12, 14, 12)
        lay.setSpacing(8)

        hdr = QHBoxLayout()
        hdr.setSpacing(7)
        self._ic = QLabel()
        self._lbl_title = QLabel(tr("bento_shorts_title"))
        self.lbl_bridge_pill = QLabel(tr("bento_bridge_standalone"))
        hdr.addWidget(self._ic)
        hdr.addWidget(self._lbl_title)
        hdr.addStretch()
        hdr.addWidget(self.lbl_bridge_pill)
        lay.addLayout(hdr)

        self._last_usage: dict = {}
        self._last_bridge_running = False
        self._last_bridge_port = 48731
        self._last_budget_min = 15

        mid = QHBoxLayout()
        mid.setSpacing(10)

        grid = QGridLayout()
        grid.setSpacing(6)
        self._plat_labels: dict[str, QLabel] = {}
        self._plat_name_labels: list[QLabel] = []
        for idx, (key, name) in enumerate((
            ("youtube_shorts", "YouTube Shorts"),
            ("instagram_reels", "Instagram Reels"),
            ("tiktok", "TikTok"),
            ("facebook_reels", "Facebook Reels"),
        )):
            tile = QFrame()
            tile.setObjectName("innerTile")
            tl = QVBoxLayout(tile)
            tl.setContentsMargins(8, 6, 8, 6)
            tl.setSpacing(1)
            ln = QLabel(name)
            lv = QLabel("00:00")
            tl.addWidget(ln)
            tl.addWidget(lv)
            grid.addWidget(tile, idx // 2, idx % 2)
            self._plat_name_labels.append(ln)
            self._plat_labels[key] = lv

        mid.addLayout(grid, 1)

        gauge_col = QVBoxLayout()
        gauge_col.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._gauge = _CircularBudgetGauge(self)
        gauge_col.addWidget(self._gauge)
        self._lbl_wind = QLabel(tr("bento_shorts_winddown"))
        self._lbl_wind.setAlignment(Qt.AlignmentFlag.AlignCenter)
        gauge_col.addWidget(self._lbl_wind)
        mid.addLayout(gauge_col)
        lay.addLayout(mid)

        foot = QHBoxLayout()
        self.lbl_foot = QLabel(tr("bento_shorts_foot_off", port=48731))
        self.btn_manage = QPushButton(tr("btn_ext_rules"))
        self.btn_manage.setFixedHeight(26)
        self.btn_manage.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_manage.clicked.connect(self.open_requested)
        foot.addWidget(self.lbl_foot, 1)
        foot.addWidget(self.btn_manage)
        lay.addLayout(foot)
        self.apply_theme()

    def apply_theme(self, theme_id: str | None = None) -> None:
        t = get_theme(theme_id)
        self._ic.setPixmap(get_pixmap("shorts_regulator", size=18, color=t["accent"], theme_id=theme_id))
        self._lbl_title.setStyleSheet(f"color: {t['text']}; font-size: 13.5px; font-weight: 800;")
        for ln in self._plat_name_labels:
            ln.setStyleSheet(f"color: {t['text_secondary']}; font-size: 10px; font-weight: 600;")
        for lv in self._plat_labels.values():
            lv.setStyleSheet(f"color: {t['text']}; font-size: 12.5px; font-weight: 800;")
        self._lbl_wind.setStyleSheet(f"color: {t['text_muted']}; font-size: 9.5px;")
        self.lbl_foot.setStyleSheet(f"color: {t['text_muted']}; font-size: 10.5px;")
        self._gauge.update()
        self.update_state(
            self._last_usage,
            self._last_bridge_running,
            bridge_port=self._last_bridge_port,
            daily_budget_min=self._last_budget_min,
        )

    def update_state(
        self,
        usage: dict | None,
        bridge_running: bool,
        bridge_port: int = 48731,
        daily_budget_min: int = 15,
    ) -> None:
        t = get_theme()
        today_str = date.today().isoformat()
        raw_usage = dict(usage) if isinstance(usage, dict) else {}
        raw_date = str(raw_usage.get("date", "") or "").strip()
        if raw_date and raw_date != today_str:
            raw_usage = {
                "date": today_str,
                "youtube_shorts": 0,
                "instagram_reels": 0,
                "tiktok": 0,
                "facebook_reels": 0,
                "bonusMin": 0,
                "blockedToday": 0,
            }
        self._last_usage = raw_usage
        self._last_bridge_running = bool(bridge_running)
        self._last_bridge_port = int(bridge_port)
        self._last_budget_min = int(daily_budget_min)
        u = self._last_usage
        total = 0
        for key, lbl in self._plat_labels.items():
            sec = max(0, int(u.get(key, 0) or 0)) if not isinstance(u.get(key), bool) else 0
            total += sec
            mm, ss = divmod(sec, 60)
            lbl.setText(f"{mm:02d}:{ss:02d}")
        self._gauge.set_values(total, max(1, int(daily_budget_min)) * 60)
        if bridge_running:
            self.lbl_bridge_pill.setText(tr("bento_bridge_connected"))
            self.lbl_bridge_pill.setStyleSheet(
                _badge_style(t["info_text"], t["accent_soft"], t["accent_border"])
            )
            self.lbl_foot.setText(tr("bento_shorts_foot_on", port=bridge_port))
        else:
            self.lbl_bridge_pill.setText(tr("bento_bridge_standalone"))
            self.lbl_bridge_pill.setStyleSheet(
                _badge_style(t["text_secondary"], t["surface"], t["border"])
            )
            self.lbl_foot.setText(tr("bento_shorts_foot_off", port=bridge_port))

    def retranslate(self) -> None:
        self._lbl_title.setText(tr("bento_shorts_title"))
        self._lbl_wind.setText(tr("bento_shorts_winddown"))
        self.btn_manage.setText(tr("btn_ext_rules"))
        self.update_state(
            self._last_usage,
            self._last_bridge_running,
            bridge_port=self._last_bridge_port,
            daily_budget_min=self._last_budget_min,
        )


def _render_preview_blocks(
    list_widget: QListWidget,
    prayers: dict[str, int],
    tasks: list[dict[str, Any]],
    day_type: str,
    anchor_mode: str | None = None,
) -> None:
    """Populate a read-only preview QListWidget with solved blocks."""
    mode = get_anchor_mode() if anchor_mode is None else normalize_anchor_mode(anchor_mode)
    list_widget.clear()
    if not prayers or not {"Fajr", "Sunrise", "Dhuhr", "Asr", "Maghrib", "Isha"}.issubset(prayers):
        fallback_p = {"Fajr": 320, "Sunrise": 400, "Dhuhr": 720, "Asr": 900, "Maghrib": 1030, "Isha": 1110}
    else:
        fallback_p = prayers
    solved = solve_day(
        date.today(),
        fallback_p,
        tasks,
        day_type=day_type,
        ignore_weekdays=True,
    )
    if not solved.blocks:
        list_widget.addItem(tr("presets_empty_profile"))
        return
    for blk in solved.blocks:
        bmode = blk.get("mode", "prayer_window")
        badge = tr("badge_fixed") if bmode == "fixed" else tr("badge_prayer" if mode == "prayer" else "badge_anchor")
        line = f"{fmt_min(blk['start'])} – {fmt_min(blk['end'])}   {blk['title']}   [{badge}]"
        item = QListWidgetItem(line)
        list_widget.addItem(item)


# ---------------------------------------------------------------------------
# 7b. Visual Theme Swatch Picker (3x2 grid in Settings & compact onboarding)
# ---------------------------------------------------------------------------

class ThemeSwatchCard(QFrame):
    """Clickable visual swatch card representing one Miqat theme."""

    clicked = pyqtSignal(str)

    def __init__(self, theme_id: str, compact: bool = False, parent: QWidget | None = None):
        super().__init__(parent)
        self.theme_id = resolve_theme_id(theme_id)
        self._compact = bool(compact)
        self._selected = False
        self.setObjectName("themeSwatchCard")
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)

        pal = THEMES[self.theme_id]
        lay = QVBoxLayout(self)
        lay.setContentsMargins(10, 8 if compact else 10, 10, 8 if compact else 10)
        lay.setSpacing(6 if compact else 8)

        # Mini color swatch dots (sidebar, bg, primary, accent)
        swatch_row = QHBoxLayout()
        swatch_row.setSpacing(6)
        dot_size = 14 if compact else 18
        for col in (pal["sidebar"], pal["bg"], pal["primary"], pal["accent"]):
            dot = QLabel()
            dot.setFixedSize(dot_size, dot_size)
            dot.setStyleSheet(
                f"background-color: {col}; border-radius: {dot_size // 2}px; "
                f"border: 1px solid {'rgba(15,23,42,0.22)' if pal['is_light'] else 'rgba(255,255,255,0.24)'};"
            )
            swatch_row.addWidget(dot)
        swatch_row.addStretch()

        self._lbl_badge = QLabel("")
        swatch_row.addWidget(self._lbl_badge)
        lay.addLayout(swatch_row)

        name_row = QHBoxLayout()
        name_row.setSpacing(6)
        self._lbl_name = QLabel(tr(pal["name_key"]))
        name_row.addWidget(self._lbl_name, 1)
        self._lbl_active = QLabel("")
        name_row.addWidget(self._lbl_active)
        lay.addLayout(name_row)

        self.set_selected(False)
        self.retranslate()

    def mousePressEvent(self, event) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            self.clicked.emit(self.theme_id)
        super().mousePressEvent(event)

    def set_selected(self, selected: bool, host_theme_id: str | None = None) -> None:
        self._selected = bool(selected)
        self.apply_theme(host_theme_id)

    def apply_theme(self, host_theme_id: str | None = None) -> None:
        t = get_theme(host_theme_id)
        pal = THEMES[self.theme_id]
        if self._selected:
            bg = t["active_card_bg"]
            border = f"2px solid {t['primary']}"
        else:
            bg = t["surface"]
            border = f"1px solid {t['border']}"
        self.setStyleSheet(
            f"""
            QFrame#themeSwatchCard {{
                background-color: {bg};
                border: {border};
                border-radius: 11px;
            }}
            QFrame#themeSwatchCard:hover {{
                border: 1.5px solid {t['accent']};
            }}
            QLabel {{
                background: transparent;
                border: none;
            }}
            """
        )
        self._lbl_name.setStyleSheet(
            f"color: {t['text']}; font-size: {'11px' if self._compact else '12.5px'}; font-weight: 700;"
        )
        mode_bg = t["card"]
        self._lbl_badge.setStyleSheet(
            f"color: {t['text_secondary']}; background-color: {mode_bg}; "
            f"border: 1px solid {t['border']}; border-radius: 7px; padding: 1px 6px; "
            "font-size: 9.5px; font-weight: 700;"
        )
        if self._selected:
            self._lbl_active.setText(f"✓ {tr('theme_active_badge')}")
            self._lbl_active.setStyleSheet(
                f"color: {t['on_primary']}; background-color: {t['primary']}; "
                "border-radius: 7px; padding: 1px 6px; font-size: 9.5px; font-weight: 800;"
            )
            self._lbl_active.setVisible(True)
        else:
            self._lbl_active.setVisible(False)
        self._lbl_badge.setText(tr("theme_light_badge" if pal["is_light"] else "theme_dark_badge"))

    def retranslate(self) -> None:
        pal = THEMES[self.theme_id]
        self._lbl_name.setText(tr(pal["name_key"]))
        self._lbl_badge.setText(tr("theme_light_badge" if pal["is_light"] else "theme_dark_badge"))
        if self._selected:
            self._lbl_active.setText(f"✓ {tr('theme_active_badge')}")


class ThemePickerWidget(QWidget):
    """Grid of clickable ThemeSwatchCard widgets for all 6 Miqat themes."""

    theme_selected = pyqtSignal(str)

    def __init__(
        self,
        current_theme: str = DEFAULT_THEME_ID,
        columns: int = 3,
        compact: bool = False,
        parent: QWidget | None = None,
    ):
        super().__init__(parent)
        self._current = resolve_theme_id(current_theme)
        self._cards: dict[str, ThemeSwatchCard] = {}

        grid = QGridLayout(self)
        grid.setContentsMargins(0, 0, 0, 0)
        grid.setSpacing(8 if compact else 10)

        cols = max(1, int(columns))
        for idx, tid in enumerate(THEME_ORDER):
            card = ThemeSwatchCard(tid, compact=compact, parent=self)
            card.clicked.connect(self._on_card_clicked)
            self._cards[tid] = card
            grid.addWidget(card, idx // cols, idx % cols)

        self.set_current_theme(self._current)

    def _on_card_clicked(self, theme_id: str) -> None:
        tid = resolve_theme_id(theme_id)
        self._current = tid
        self.apply_theme()
        self.theme_selected.emit(tid)

    def current_theme(self) -> str:
        return self._current

    def set_current_theme(self, theme_id: str, host_theme_id: str | None = None) -> None:
        self._current = resolve_theme_id(theme_id)
        self.apply_theme(host_theme_id)

    def apply_theme(self, host_theme_id: str | None = None) -> None:
        for tid, card in self._cards.items():
            card.set_selected(tid == self._current, host_theme_id=host_theme_id)

    def retranslate(self) -> None:
        for card in self._cards.values():
            card.retranslate()


# ---------------------------------------------------------------------------
# 8. FirstRunWelcomeDialog (Onboarding Preset Picker)
# ---------------------------------------------------------------------------

class FirstRunWelcomeDialog(QDialog):
    """Multi-theme onboarding dialog for new installs."""

    theme_changed = pyqtSignal(str)

    def __init__(
        self,
        prayers: dict[str, int],
        parent: QWidget | None = None,
        location: dict[str, Any] | None = None,
    ):
        super().__init__(parent)
        self._prayers = dict(prayers or {})
        self._location = dict(location or {})
        self._selected_anchor_mode = "prayer"
        self._selected_fixed_anchors: dict[str, str] = dict(DEFAULT_FIXED_ANCHORS)
        self._presets = get_starter_presets(anchor_mode=self._selected_anchor_mode)
        self._selected_preset_id = "balanced"
        self._selected_week_preset = "sun_thu"
        self._selected_theme_id = get_active_theme_id()

        self.setWindowTitle(tr("welcome_title"))
        self.setMinimumSize(880, 680)

        root = QVBoxLayout(self)
        root.setContentsMargins(18, 16, 18, 16)
        root.setSpacing(10)

        # Hero Header
        hero = QFrame()
        hero.setObjectName("welcomeHero")
        hl = QHBoxLayout(hero)
        hl.setContentsMargins(18, 12, 18, 12)
        hl.setSpacing(14)
        self._emblem = QLabel()
        hl.addWidget(self._emblem)
        hcol = QVBoxLayout()
        hcol.setSpacing(3)
        self._lbl_title = QLabel(tr("welcome_title"))
        self._lbl_sub = QLabel(tr("welcome_subtitle"))
        self._lbl_sub.setWordWrap(True)
        hcol.addWidget(self._lbl_title)
        hcol.addWidget(self._lbl_sub)
        hl.addLayout(hcol, 1)
        root.addWidget(hero)

        # Step 1: Choose Your Rhythm (Prayer / Circadian / Fixed)
        rhythm_card = QFrame()
        rhythm_card.setObjectName("welcomeCard")
        rhl = QVBoxLayout(rhythm_card)
        rhl.setContentsMargins(14, 10, 14, 10)
        rhl.setSpacing(8)
        self._lbl_rhythm_step = QLabel(tr("welcome_step_rhythm"))
        rhl.addWidget(self._lbl_rhythm_step)

        r_row = QHBoxLayout()
        r_row.setSpacing(8)
        self._rhythm_group = QButtonGroup(self)
        self._rhythm_group.setExclusive(True)
        self._rhythm_btns: dict[str, QPushButton] = {}
        rhythm_specs = (
            ("prayer", "rhythm_prayer_title", "rhythm_prayer_desc"),
            ("circadian", "rhythm_circadian_title", "rhythm_circadian_desc"),
            ("fixed", "rhythm_fixed_title", "rhythm_fixed_desc"),
        )
        for idx, (mode_id, tkey, dkey) in enumerate(rhythm_specs):
            btn = QPushButton(f"{tr(tkey)}\n{tr(dkey)}")
            btn.setObjectName("weekBtn")
            btn.setCheckable(True)
            btn.setChecked(mode_id == "prayer")
            btn.setCursor(Qt.CursorShape.PointingHandCursor)
            self._rhythm_group.addButton(btn, idx)
            self._rhythm_btns[mode_id] = btn
            r_row.addWidget(btn, 1)
        self._rhythm_group.idClicked.connect(self._on_rhythm_btn_clicked)
        rhl.addLayout(r_row)

        # Compact Fixed Clock quick-fill row (visible only when 'fixed' is selected)
        self._fixed_quick_row = QWidget()
        fq_lay = QHBoxLayout(self._fixed_quick_row)
        fq_lay.setContentsMargins(0, 2, 0, 0)
        fq_lay.setSpacing(6)
        self._lbl_fq = QLabel(tr("fixed_presets_lbl"))
        fq_lay.addWidget(self._lbl_fq)
        self._fq_group = QButtonGroup(self)
        self._fq_group.setExclusive(True)
        for idx, (pkey, tkey) in enumerate((
            ("early_bird", "fixed_preset_early"),
            ("standard", "fixed_preset_standard"),
            ("night_owl", "fixed_preset_night"),
        )):
            qb = QPushButton(tr(tkey))
            qb.setObjectName("weekBtn")
            qb.setCheckable(True)
            qb.setChecked(pkey == "standard")
            qb.clicked.connect(lambda _c, pk=pkey: self._select_fixed_preset(pk))
            self._fq_group.addButton(qb, idx)
            fq_lay.addWidget(qb)
        fq_lay.addStretch()
        self._fixed_quick_row.setVisible(False)
        rhl.addWidget(self._fixed_quick_row)
        root.addWidget(rhythm_card)

        # Step 2: Work Week
        week_card = QFrame()
        week_card.setObjectName("welcomeCard")
        wl = QHBoxLayout(week_card)
        wl.setContentsMargins(16, 10, 16, 10)
        wl.setSpacing(10)
        self._wl_lbl = QLabel(tr("welcome_step_week"))
        wl.addWidget(self._wl_lbl)
        wl.addStretch()

        self._week_group = QButtonGroup(self)
        self._week_group.setExclusive(True)
        self._btn_sun_thu = QPushButton(tr("work_week_sun_thu"))
        self._btn_sun_thu.setObjectName("weekBtn")
        self._btn_sun_thu.setCheckable(True)
        self._btn_sun_thu.setChecked(True)
        self._btn_mon_fri = QPushButton(tr("work_week_mon_fri"))
        self._btn_mon_fri.setObjectName("weekBtn")
        self._btn_mon_fri.setCheckable(True)
        self._week_group.addButton(self._btn_sun_thu, 0)
        self._week_group.addButton(self._btn_mon_fri, 1)
        self._week_group.idClicked.connect(
            lambda idx: setattr(self, "_selected_week_preset", "sun_thu" if idx == 0 else "mon_fri")
        )
        wl.addWidget(self._btn_sun_thu)
        wl.addWidget(self._btn_mon_fri)
        root.addWidget(week_card)

        # Compact Theme Picker
        theme_card = QFrame()
        theme_card.setObjectName("welcomeCard")
        th_l = QVBoxLayout(theme_card)
        th_l.setContentsMargins(14, 10, 14, 10)
        th_l.setSpacing(6)
        self._lbl_theme_step = QLabel(tr("welcome_step_theme"))
        th_l.addWidget(self._lbl_theme_step)
        self.theme_picker = ThemePickerWidget(
            current_theme=self._selected_theme_id, columns=3, compact=True, parent=theme_card
        )
        self.theme_picker.theme_selected.connect(self._on_theme_picked)
        th_l.addWidget(self.theme_picker)
        root.addWidget(theme_card)

        # Step 2: Preset Picker + Live 3-Day Preview
        cols = QHBoxLayout()
        cols.setSpacing(12)

        left = QFrame()
        left.setObjectName("welcomeCard")
        ll = QVBoxLayout(left)
        ll.setContentsMargins(14, 12, 14, 12)
        ll.setSpacing(8)
        self._ll_lbl = QLabel(tr("welcome_step_preset"))
        ll.addWidget(self._ll_lbl)

        self.list_presets = QListWidget()
        for preset in self._presets:
            item = QListWidgetItem(_preset_display_name(preset))
            item.setData(Qt.ItemDataRole.UserRole, preset["id"])
            item.setToolTip(preset.get("description", ""))
            self.list_presets.addItem(item)
        self.list_presets.setCurrentRow(0)
        self.list_presets.currentRowChanged.connect(self._on_preset_row_changed)
        ll.addWidget(self.list_presets, 1)

        self.lbl_preset_desc = QLabel("")
        self.lbl_preset_desc.setWordWrap(True)
        ll.addWidget(self.lbl_preset_desc)
        cols.addWidget(left, 4)

        right = QFrame()
        right.setObjectName("welcomeCard")
        rl = QVBoxLayout(right)
        rl.setContentsMargins(14, 12, 14, 12)
        rl.setSpacing(8)
        self._rl_lbl = QLabel(tr("welcome_preview"))
        rl.addWidget(self._rl_lbl)

        self.preview_tabs = QTabWidget()
        self._preview_lists: dict[str, QListWidget] = {}
        for dt in DAY_TYPES:
            lw = QListWidget()
            lw.setSelectionMode(QListWidget.SelectionMode.NoSelection)
            self._preview_lists[dt] = lw
            self.preview_tabs.addTab(lw, _day_type_tab_label(dt))
        if self._selected_anchor_mode != "prayer":
            fri_idx = self.preview_tabs.indexOf(self._preview_lists["friday"])
            if fri_idx >= 0:
                self.preview_tabs.setTabVisible(fri_idx, False)
        rl.addWidget(self.preview_tabs, 1)
        cols.addWidget(right, 6)
        root.addLayout(cols, 1)

        # Action buttons
        btn_row = QHBoxLayout()
        self.btn_skip = QPushButton(tr("welcome_btn_skip"))
        self.btn_skip.clicked.connect(self.reject)
        self.btn_start = QPushButton(tr("welcome_btn_start"))
        self.btn_start.setObjectName("goldBtn")
        self.btn_start.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_start.clicked.connect(self.accept)
        btn_row.addWidget(self.btn_skip)
        btn_row.addStretch()
        btn_row.addWidget(self.btn_start)
        root.addLayout(btn_row)

        self.apply_theme(self._selected_theme_id)
        self._refresh_preview()

    def _on_theme_picked(self, theme_id: str) -> None:
        self._selected_theme_id = resolve_theme_id(theme_id)
        self.apply_theme(self._selected_theme_id)
        self.theme_changed.emit(self._selected_theme_id)

    def apply_theme(self, theme_id: str | None = None) -> None:
        tid = resolve_theme_id(theme_id or self._selected_theme_id)
        t = get_theme(tid)
        self.setStyleSheet(
            f"""
            QDialog {{
                background-color: {t["bg"]};
                color: {t["text"]};
            }}
            QFrame#welcomeHero {{
                background-color: {t["sidebar"]};
                border: 1px solid {t["accent_border"]};
                border-radius: 14px;
            }}
            QFrame#welcomeCard {{
                background-color: {t["card"]};
                border: 1px solid {t["border"]};
                border-radius: 14px;
            }}
            QPushButton#weekBtn {{
                background-color: {t["surface"]};
                color: {t["text_secondary"]};
                border: 1px solid {t["border"]};
                border-radius: 9px;
                padding: 8px 16px;
                font-weight: 700;
            }}
            QPushButton#weekBtn:checked {{
                background-color: {t["floating_bg"]};
                border: 1.5px solid {t["accent"]};
                color: {t["on_floating"]};
            }}
            QListWidget {{
                background-color: {t["input_bg"]};
                border: 1px solid {t["border"]};
                border-radius: 10px;
                padding: 4px;
                color: {t["text"]};
            }}
            QListWidget::item {{
                padding: 8px 10px;
                border-radius: 7px;
                margin-bottom: 3px;
            }}
            QListWidget::item:selected {{
                background-color: {t["floating_bg"]};
                border: 1px solid {t["accent"]};
                color: {t["on_floating"]};
            }}
            """
        )
        self._emblem.setPixmap(render_svg_pixmap(build_app_icon_svg(tid), 44))
        self._lbl_title.setStyleSheet(f"color: {t['primary']}; font-size: 20px; font-weight: 800;")
        self._lbl_sub.setStyleSheet(f"color: {t['sidebar_text']}; font-size: 12.5px;")
        self._lbl_rhythm_step.setStyleSheet(f"color: {t['text']}; font-weight: 700; font-size: 13px;")
        self._lbl_fq.setStyleSheet(f"color: {t['text_secondary']}; font-size: 11.5px; font-weight: 600;")
        self._wl_lbl.setStyleSheet(f"color: {t['text']}; font-weight: 700; font-size: 13px;")
        self._lbl_theme_step.setStyleSheet(f"color: {t['text']}; font-weight: 700; font-size: 13px;")
        self._ll_lbl.setStyleSheet(f"color: {t['text']}; font-weight: 700; font-size: 13px;")
        self.lbl_preset_desc.setStyleSheet(f"color: {t['text_secondary']}; font-size: 11.5px;")
        self._rl_lbl.setStyleSheet(f"color: {t['info_text']}; font-weight: 700; font-size: 13px;")
        self.theme_picker.set_current_theme(tid, host_theme_id=tid)

    def _on_rhythm_btn_clicked(self, idx: int) -> None:
        if 0 <= idx < len(ANCHOR_MODES):
            self.set_anchor_mode(ANCHOR_MODES[idx])

    def _select_fixed_preset(self, preset_key: str) -> None:
        if preset_key in FIXED_ANCHOR_PRESETS:
            self._selected_fixed_anchors = dict(FIXED_ANCHOR_PRESETS[preset_key])
            self._refresh_preview()

    def set_anchor_mode(self, mode: str) -> None:
        m = normalize_anchor_mode(mode)
        self._selected_anchor_mode = m
        self._fixed_quick_row.setVisible(m == "fixed")
        self._lbl_sub.setText(tr("welcome_subtitle" if m == "prayer" else "welcome_subtitle_secular"))
        for mid, btn in self._rhythm_btns.items():
            btn.blockSignals(True)
            btn.setChecked(mid == m)
            btn.blockSignals(False)

        # Default secular users to Mon-Fri and prayer users to Sun-Thu
        if m == "prayer":
            self._selected_week_preset = "sun_thu"
            self._btn_sun_thu.setChecked(True)
        else:
            self._selected_week_preset = "mon_fri"
            self._btn_mon_fri.setChecked(True)

        # Show/hide Friday tab in preview
        fri_idx = self.preview_tabs.indexOf(self._preview_lists["friday"])
        if fri_idx >= 0:
            self.preview_tabs.setTabVisible(fri_idx, m == "prayer")

        # Reload starter presets for the selected rhythm mode
        self._presets = get_starter_presets(anchor_mode=m)
        cur_row = max(0, self.list_presets.currentRow())
        self.list_presets.blockSignals(True)
        self.list_presets.clear()
        for preset in self._presets:
            item = QListWidgetItem(_preset_display_name(preset, anchor_mode=m))
            item.setData(Qt.ItemDataRole.UserRole, preset["id"])
            item.setToolTip(preset.get("description", ""))
            self.list_presets.addItem(item)
        self.list_presets.setCurrentRow(min(cur_row, max(0, self.list_presets.count() - 1)))
        self.list_presets.blockSignals(False)
        self._refresh_preview()

    def _on_preset_row_changed(self, row: int) -> None:
        item = self.list_presets.item(row)
        if item is not None:
            self._selected_preset_id = str(item.data(Qt.ItemDataRole.UserRole) or "balanced")
        self._refresh_preview()

    def _preview_anchors(self) -> dict[str, int]:
        if self._selected_anchor_mode == "circadian":
            lat = float(self._location.get("lat") or 31.9539)
            lon = float(self._location.get("lon") or 35.9106)
            tz = str(self._location.get("timezone") or "Asia/Amman")
            return calc_circadian_anchors(date.today(), lat, lon, tz)
        if self._selected_anchor_mode == "fixed":
            return calc_fixed_anchors(self._selected_fixed_anchors)
        return self._prayers

    def _refresh_preview(self) -> None:
        preset = self.selected_preset()
        self.lbl_preset_desc.setText(str(preset.get("description") or ""))
        profiles = preset.get("day_profiles", {})
        anchors = self._preview_anchors()
        for dt in DAY_TYPES:
            _render_preview_blocks(
                self._preview_lists[dt],
                anchors,
                profiles.get(dt, []),
                dt,
                anchor_mode=self._selected_anchor_mode,
            )

    def selected_anchor_mode(self) -> str:
        return self._selected_anchor_mode

    def selected_fixed_anchors(self) -> dict[str, str]:
        return dict(self._selected_fixed_anchors)

    def selected_work_week_preset(self) -> str:
        return self._selected_week_preset

    def selected_work_days(self) -> list[int]:
        return list(WORK_WEEK_PRESETS.get(self._selected_week_preset, WORK_WEEK_PRESETS["sun_thu"]))

    def selected_theme_id(self) -> str:
        return self._selected_theme_id

    def selected_preset(self) -> dict[str, Any]:
        preset = get_starter_preset(self._selected_preset_id, anchor_mode=self._selected_anchor_mode)
        if preset is not None:
            return preset
        balanced = get_starter_preset("balanced", anchor_mode=self._selected_anchor_mode)
        assert balanced is not None
        return balanced


# ---------------------------------------------------------------------------
# 9. PresetsManagerDialog (Starter + Custom Presets + Portable JSON)
# ---------------------------------------------------------------------------

class PresetsManagerDialog(QDialog):
    """Manage 3-day starter presets, custom saved presets, export/import, and work week."""

    schedule_changed = pyqtSignal()

    def __init__(
        self,
        data: dict[str, Any],
        prayers: dict[str, int],
        on_save: Callable[[], None] | None = None,
        parent: QWidget | None = None,
    ):
        super().__init__(parent)
        self._data = data
        self._prayers = dict(prayers or {})
        self._on_save = on_save
        self._selected_preset: dict[str, Any] | None = None

        self.setWindowTitle(tr("presets_title"))
        self.setMinimumSize(860, 600)
        t = get_theme()
        self.setStyleSheet(
            f"""
            QDialog {{
                background-color: {t["bg"]};
                color: {t["text"]};
            }}
            QFrame#presetCard {{
                background-color: {t["card"]};
                border: 1px solid {t["border"]};
                border-radius: 14px;
            }}
            QListWidget {{
                background-color: {t["input_bg"]};
                border: 1px solid {t["border"]};
                border-radius: 9px;
                padding: 4px;
                color: {t["text"]};
            }}
            QListWidget::item {{
                padding: 7px 9px;
                border-radius: 6px;
                margin-bottom: 2px;
            }}
            QListWidget::item:selected {{
                background-color: {t["floating_bg"]};
                border: 1px solid {t["accent"]};
                color: {t["on_floating"]};
            }}
            """
        )

        root = QVBoxLayout(self)
        root.setContentsMargins(16, 14, 16, 14)
        root.setSpacing(12)

        hdr = QLabel(tr("presets_title"))
        hdr.setStyleSheet(f"color: {t['primary']}; font-size: 17px; font-weight: 800;")
        root.addWidget(hdr)

        cols = QHBoxLayout()
        cols.setSpacing(12)

        # Left pane: built-in + custom preset lists + actions
        left = QFrame()
        left.setObjectName("presetCard")
        ll = QVBoxLayout(left)
        ll.setContentsMargins(14, 12, 14, 12)
        ll.setSpacing(8)

        lbl_bi = QLabel(tr("presets_builtin"))
        lbl_bi.setStyleSheet(f"color: {COL_MINT}; font-weight: 700; font-size: 12px;")
        ll.addWidget(lbl_bi)
        self.list_builtin = QListWidget()
        self.list_builtin.currentRowChanged.connect(self._on_builtin_selected)
        ll.addWidget(self.list_builtin, 5)

        lbl_cu = QLabel(tr("presets_custom"))
        lbl_cu.setStyleSheet(f"color: {COL_GOLD}; font-weight: 700; font-size: 12px;")
        ll.addWidget(lbl_cu)
        self.list_custom = QListWidget()
        self.list_custom.currentRowChanged.connect(self._on_custom_selected)
        ll.addWidget(self.list_custom, 4)

        self.lbl_custom_empty = QLabel(tr("presets_none_custom"))
        self.lbl_custom_empty.setStyleSheet(f"color: {COL_TEXT_MUTED}; font-size: 11px;")
        ll.addWidget(self.lbl_custom_empty)

        btn_grid = QGridLayout()
        btn_grid.setSpacing(6)
        self.btn_apply = QPushButton(tr("presets_apply"))
        self.btn_apply.setObjectName("primary")
        self.btn_apply.clicked.connect(self._apply_selected)
        self.btn_save_cur = QPushButton(tr("presets_save_current"))
        self.btn_save_cur.setObjectName("accent")
        self.btn_save_cur.clicked.connect(self._save_current)
        self.btn_delete = QPushButton(tr("presets_delete"))
        self.btn_delete.setObjectName("danger")
        self.btn_delete.clicked.connect(self._delete_selected_custom)
        self.btn_export = QPushButton(tr("presets_export"))
        self.btn_export.clicked.connect(self._export_selected)
        self.btn_import = QPushButton(tr("presets_import"))
        self.btn_import.clicked.connect(self._import_preset)

        btn_grid.addWidget(self.btn_apply, 0, 0, 1, 2)
        btn_grid.addWidget(self.btn_save_cur, 1, 0, 1, 2)
        btn_grid.addWidget(self.btn_export, 2, 0)
        btn_grid.addWidget(self.btn_import, 2, 1)
        btn_grid.addWidget(self.btn_delete, 3, 0, 1, 2)
        ll.addLayout(btn_grid)
        cols.addWidget(left, 4)

        # Right pane: 3-day preview
        right = QFrame()
        right.setObjectName("presetCard")
        rl = QVBoxLayout(right)
        rl.setContentsMargins(14, 12, 14, 12)
        rl.setSpacing(8)

        self.lbl_preview_title = QLabel(tr("welcome_preview"))
        self.lbl_preview_title.setStyleSheet(f"color: {COL_TEXT}; font-weight: 800; font-size: 13.5px;")
        rl.addWidget(self.lbl_preview_title)
        self.lbl_preview_desc = QLabel("")
        self.lbl_preview_desc.setWordWrap(True)
        self.lbl_preview_desc.setStyleSheet(f"color: {COL_TEXT_SEC}; font-size: 11.5px;")
        rl.addWidget(self.lbl_preview_desc)

        self._anchor_mode = normalize_anchor_mode(self._data.get("anchor_mode"))
        self.preview_tabs = QTabWidget()
        self._preview_lists: dict[str, QListWidget] = {}
        for dt in DAY_TYPES:
            lw = QListWidget()
            lw.setSelectionMode(QListWidget.SelectionMode.NoSelection)
            self._preview_lists[dt] = lw
            self.preview_tabs.addTab(lw, _day_type_tab_label(dt))
        if self._anchor_mode != "prayer":
            fri_idx = self.preview_tabs.indexOf(self._preview_lists["friday"])
            if fri_idx >= 0:
                self.preview_tabs.setTabVisible(fri_idx, False)
        rl.addWidget(self.preview_tabs, 1)
        cols.addWidget(right, 6)
        root.addLayout(cols, 1)

        # Bottom strip: Work-Week configuration
        wk_card = QFrame()
        wk_card.setObjectName("presetCard")
        wl = QVBoxLayout(wk_card)
        wl.setContentsMargins(14, 10, 14, 10)
        wl.setSpacing(6)

        wk_top = QHBoxLayout()
        wk_lbl = QLabel(tr("work_week_card"))
        wk_lbl.setStyleSheet(f"color: {COL_MINT}; font-weight: 700; font-size: 12.5px;")
        wk_top.addWidget(wk_lbl)
        wk_top.addStretch()
        btn_sun_thu = QPushButton(tr("work_week_sun_thu"))
        btn_sun_thu.clicked.connect(lambda: self._set_work_days(WORK_WEEK_PRESETS["sun_thu"]))
        btn_mon_fri = QPushButton(tr("work_week_mon_fri"))
        btn_mon_fri.clicked.connect(lambda: self._set_work_days(WORK_WEEK_PRESETS["mon_fri"]))
        wk_top.addWidget(btn_sun_thu)
        wk_top.addWidget(btn_mon_fri)
        wl.addLayout(wk_top)

        cb_row = QHBoxLayout()
        cb_row.setSpacing(10)
        self._wk_checks: dict[int, QCheckBox] = {}
        is_prayer = self._anchor_mode == "prayer"
        for idx in range(len(DAY_NAMES)):
            dname = tr_weekday(idx)
            label = tr("wd_fri_jumuah", day=dname) if (idx == 4 and is_prayer) else dname
            cb = QCheckBox(label)
            if idx == 4 and is_prayer:
                cb.setEnabled(False)
                cb.setToolTip(tr("work_week_friday_note"))
            else:
                cb.toggled.connect(self._on_work_day_toggled)
            self._wk_checks[idx] = cb
            cb_row.addWidget(cb)
        cb_row.addStretch()
        wl.addLayout(cb_row)

        note = QLabel(tr("work_week_friday_note" if is_prayer else "work_week_secular_note"))
        note.setStyleSheet(f"color: {COL_TEXT_MUTED}; font-size: 11px;")
        wl.addWidget(note)
        root.addWidget(wk_card)

        close_row = QHBoxLayout()
        close_row.addStretch()
        btn_close = QPushButton(tr("btn_close"))
        btn_close.clicked.connect(self.accept)
        close_row.addWidget(btn_close)
        root.addLayout(close_row)

        self._populate_lists()
        self._sync_work_week_checks()
        if self.list_builtin.count() > 0:
            self.list_builtin.setCurrentRow(0)

    def _populate_lists(self) -> None:
        self.list_builtin.blockSignals(True)
        self.list_builtin.clear()
        for preset in get_starter_presets(anchor_mode=self._anchor_mode):
            item = QListWidgetItem(_preset_display_name(preset, anchor_mode=self._anchor_mode))
            item.setData(Qt.ItemDataRole.UserRole, preset["id"])
            self.list_builtin.addItem(item)
        self.list_builtin.blockSignals(False)

        self.list_custom.blockSignals(True)
        self.list_custom.clear()
        custom_map = self._data.get("custom_presets", {})
        if isinstance(custom_map, dict):
            for pid, preset in custom_map.items():
                if not isinstance(preset, dict):
                    continue
                item = QListWidgetItem(str(preset.get("name") or pid))
                item.setData(Qt.ItemDataRole.UserRole, pid)
                self.list_custom.addItem(item)
        self.list_custom.blockSignals(False)
        self.lbl_custom_empty.setVisible(self.list_custom.count() == 0)

    def _sync_work_week_checks(self) -> None:
        is_prayer = self._anchor_mode == "prayer"
        sc = self._data.get("schedule_config", {})
        wd_set = set(sc.get("work_days", WORK_WEEK_PRESETS["sun_thu" if is_prayer else "mon_fri"]))
        for idx, cb in self._wk_checks.items():
            cb.blockSignals(True)
            cb.setChecked(idx in wd_set if (idx != 4 or not is_prayer) else False)
            cb.blockSignals(False)

    def _set_work_days(self, days: list[int]) -> None:
        sc = self._data.setdefault("schedule_config", {})
        sc["work_days"] = list(days)
        sc["work_week_preset"] = detect_work_week_preset(days)
        self._sync_work_week_checks()
        if self._on_save:
            self._on_save()
        self.schedule_changed.emit()

    def _on_work_day_toggled(self) -> None:
        is_prayer = self._anchor_mode == "prayer"
        days = [idx for idx, cb in self._wk_checks.items() if (idx != 4 or not is_prayer) and cb.isChecked()]
        sc = self._data.setdefault("schedule_config", {})
        sc["work_days"] = days
        sc["work_week_preset"] = detect_work_week_preset(days)
        if self._on_save:
            self._on_save()
        self.schedule_changed.emit()

    def _on_builtin_selected(self, row: int) -> None:
        if row < 0:
            return
        self.list_custom.blockSignals(True)
        self.list_custom.clearSelection()
        self.list_custom.setCurrentRow(-1)
        self.list_custom.blockSignals(False)
        item = self.list_builtin.item(row)
        pid = str(item.data(Qt.ItemDataRole.UserRole)) if item else "balanced"
        preset = get_starter_preset(pid, anchor_mode=self._anchor_mode)
        self._set_preview_preset(preset)
        self.btn_delete.setEnabled(False)

    def _on_custom_selected(self, row: int) -> None:
        if row < 0:
            return
        self.list_builtin.blockSignals(True)
        self.list_builtin.clearSelection()
        self.list_builtin.setCurrentRow(-1)
        self.list_builtin.blockSignals(False)
        item = self.list_custom.item(row)
        pid = str(item.data(Qt.ItemDataRole.UserRole)) if item else ""
        preset = self._data.get("custom_presets", {}).get(pid)
        self._set_preview_preset(copy.deepcopy(preset) if isinstance(preset, dict) else None)
        self.btn_delete.setEnabled(isinstance(preset, dict))

    def _set_preview_preset(self, preset: dict[str, Any] | None) -> None:
        self._selected_preset = preset
        if preset is None:
            self.lbl_preview_title.setText(tr("welcome_preview"))
            self.lbl_preview_desc.setText("")
            for dt in DAY_TYPES:
                self._preview_lists[dt].clear()
            return
        self.lbl_preview_title.setText(_preset_display_name(preset))
        self.lbl_preview_desc.setText(str(preset.get("description") or ""))
        profiles = preset.get("day_profiles", {})
        for dt in DAY_TYPES:
            _render_preview_blocks(self._preview_lists[dt], self._prayers, profiles.get(dt, []), dt)

    def _apply_selected(self) -> None:
        if self._selected_preset is None:
            return
        res = QMessageBox.question(
            self,
            tr("presets_apply"),
            tr("presets_apply_confirm", name=_preset_display_name(self._selected_preset)),
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
        )
        if res != QMessageBox.StandardButton.Yes:
            return
        apply_preset(self._data, self._selected_preset)
        self._sync_work_week_checks()
        if self._on_save:
            self._on_save()
        self.schedule_changed.emit()

    def _save_current(self) -> None:
        name, ok = QInputDialog.getText(self, tr("presets_save_current"), tr("presets_save_prompt"))
        if not ok or not name.strip():
            return
        preset = save_custom_preset(self._data, name.strip())
        if self._on_save:
            self._on_save()
        self._populate_lists()
        for i in range(self.list_custom.count()):
            it = self.list_custom.item(i)
            if it and it.data(Qt.ItemDataRole.UserRole) == preset["id"]:
                self.list_custom.setCurrentRow(i)
                break
        self.schedule_changed.emit()

    def _delete_selected_custom(self) -> None:
        item = self.list_custom.currentItem()
        if item is None:
            return
        pid = str(item.data(Qt.ItemDataRole.UserRole) or "")
        if delete_custom_preset(self._data, pid):
            if self._on_save:
                self._on_save()
            self._populate_lists()
            if self.list_builtin.count() > 0:
                self.list_builtin.setCurrentRow(0)
            self.schedule_changed.emit()

    def _export_selected(self) -> None:
        target = self._selected_preset or {
            "id": str(self._data.get("schedule_config", {}).get("active_preset_id") or "custom"),
            "name": "My Miqat Schedule",
            "description": "Exported 3-day Miqat preset.",
            "day_profiles": self._data.get("day_profiles", {}),
        }
        default_name = f"miqat-preset-{target.get('id', 'custom')}.json"
        path, _ = QFileDialog.getSaveFileName(
            self,
            tr("presets_export"),
            str(Path.home() / default_name),
            "JSON (*.json)",
        )
        if not path:
            return
        raw = export_preset_json(target, work_days=self._data.get("schedule_config", {}).get("work_days"))
        Path(path).write_text(raw, encoding="utf-8")
        QMessageBox.information(self, tr("presets_exported_title"), tr("presets_exported_body", path=path))

    def _import_preset(self) -> None:
        path, _ = QFileDialog.getOpenFileName(self, tr("presets_import"), str(Path.home()), "JSON (*.json)")
        if not path:
            return
        try:
            preset = import_preset_json(Path(path).read_text(encoding="utf-8"))
        except Exception as exc:
            QMessageBox.warning(self, tr("presets_import_failed"), str(exc))
            return
        self._data.setdefault("custom_presets", {})[preset["id"]] = preset
        if self._on_save:
            self._on_save()
        self._populate_lists()
        for i in range(self.list_custom.count()):
            it = self.list_custom.item(i)
            if it and it.data(Qt.ItemDataRole.UserRole) == preset["id"]:
                self.list_custom.setCurrentRow(i)
                break
        QMessageBox.information(self, tr("presets_imported_title"), tr("presets_imported_body", name=preset["name"]))


__all__ = [
    "RecommendationBanner",
    "CollisionBanner",
    "DayTypeBar",
    "TaskEditorDialog",
    "ThemeSwatchCard",
    "ThemePickerWidget",
    "FirstRunWelcomeDialog",
    "PresetsManagerDialog",
    "PrayerTimelineWidget",
    "CelestialPrayerArcWidget",
    "CalmGateBentoCard",
    "GameGuardBentoCard",
    "ShortsRegulatorBentoCard",
]
