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

from i18n import tr, tr_prayer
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
    MIQAT_APP_ICON_SVG,
    get_pixmap,
    render_svg_pixmap,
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
    return {
        "work_day": tr("day_work"),
        "friday": tr("day_friday"),
        "day_off": tr("day_off"),
    }.get(day_type, day_type)


def _day_type_single_label(day_type: str) -> str:
    return {
        "work_day": tr("day_work_single"),
        "friday": tr("day_friday_single"),
        "day_off": tr("day_off_single"),
    }.get(day_type, DAY_TYPE_LABELS.get(day_type, day_type))


def _preset_display_name(preset: dict[str, Any]) -> str:
    pid = str(preset.get("id") or "")
    key_map = {
        "balanced": "preset_balanced_name",
        "student": "preset_student_name",
        "developer": "preset_developer_name",
        "nine_to_five": "preset_nine_to_five_name",
        "blank": "preset_blank_name",
    }
    if pid in key_map:
        return tr(key_map[pid])
    return str(preset.get("name") or pid or "Custom Preset")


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
        self.setStyleSheet(
            f"""
            QFrame#recommendationBanner {{
                background-color: #142234;
                border: 1px solid #264869;
                border-left: 4px solid {COL_PRIMARY};
                border-radius: 9px;
            }}
            QLabel {{
                background: transparent;
                border: none;
            }}
            """
        )

        root = QHBoxLayout(self)
        root.setContentsMargins(12, 8, 12, 8)
        root.setSpacing(10)

        # Left text section
        info = QVBoxLayout()
        info.setSpacing(4)

        top = QHBoxLayout()
        top.setSpacing(8)

        self._lbl_header = QLabel("💡 Smart Suggestion")
        self._lbl_header.setStyleSheet(f"color: {COL_PRIMARY}; font-weight: 700; font-size: 12px;")
        top.addWidget(self._lbl_header)

        self._lbl_kind = QLabel("")
        self._lbl_kind.setStyleSheet(_badge_style(COL_PRIMARY, "#0f2940", "#1e4e79"))
        top.addWidget(self._lbl_kind)

        self._lbl_slot = QLabel("")
        self._lbl_slot.setStyleSheet(_badge_style("#e2e8f0", "#1e293b", "#334155"))
        top.addWidget(self._lbl_slot)

        top.addStretch()

        self._lbl_counter = QLabel("")
        self._lbl_counter.setStyleSheet(f"color: {COL_MUTED}; font-size: 11px; font-weight: 700;")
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
        self._lbl_reason.setStyleSheet(f"color: {COL_TEXT}; font-size: 12.5px;")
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

        self.hide()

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
        kind_lbl = REC_KIND_LABELS.get(rec.kind, rec.kind.replace("_", " ").title())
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


# ---------------------------------------------------------------------------
# 2. CollisionBanner
# ---------------------------------------------------------------------------

class CollisionBanner(QFrame):
    """Amber/red warning banner listing overlapping task collisions."""

    def __init__(self, parent: QWidget | None = None):
        super().__init__(parent)
        self.setObjectName("collisionBanner")
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Maximum)
        self.setStyleSheet(
            f"""
            QFrame#collisionBanner {{
                background-color: #29181b;
                border: 1px solid #7f1d1d;
                border-left: 4px solid {COL_DANGER};
                border-radius: 9px;
            }}
            QLabel {{
                background: transparent;
                border: none;
            }}
            """
        )

        lay = QVBoxLayout(self)
        lay.setContentsMargins(12, 8, 12, 8)
        lay.setSpacing(3)

        self._lbl_title = QLabel("")
        self._lbl_title.setStyleSheet(f"color: {COL_WARN}; font-weight: 700; font-size: 12.5px;")
        lay.addWidget(self._lbl_title)

        self._lbl_body = QLabel("")
        self._lbl_body.setWordWrap(True)
        self._lbl_body.setStyleSheet("color: #fecaca; font-size: 12px;")
        lay.addWidget(self._lbl_body)

        self.hide()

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

    def __init__(self, initial_day_type: str = "work_day", parent: QWidget | None = None):
        super().__init__(parent)
        self._viewing_type = initial_day_type if initial_day_type in DAY_TYPES else "work_day"
        self._active_today_type = self._viewing_type

        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)

        outer = QFrame()
        outer.setObjectName("dayTypeBar")
        outer.setStyleSheet(
            f"""
            QFrame#dayTypeBar {{
                background-color: {COL_TILE_BG};
                border: 1px solid {COL_CARD_BORDER};
                border-radius: 10px;
            }}
            QLabel {{
                background: transparent;
                border: none;
            }}
            QPushButton#dayTypeBtn {{
                background-color: {COL_CARD_BG};
                border: 1px solid rgba(255, 255, 255, 0.08);
                color: {COL_TEXT_SEC};
                border-radius: 8px;
                padding: 5px 12px;
                font-size: 11.5px;
                font-weight: 700;
            }}
            QPushButton#dayTypeBtn:hover {{
                background-color: #283348;
                color: {COL_TEXT};
            }}
            QPushButton#dayTypeBtn:checked {{
                background-color: {COL_JADE};
                border: 1.5px solid {COL_MINT};
                color: {COL_TEXT};
            }}
            QComboBox#overrideCombo {{
                background-color: {COL_CARD_BG};
                color: {COL_GOLD};
                border: 1px solid rgba(230, 194, 82, 0.35);
                border-radius: 8px;
                padding: 3px 8px;
                font-size: 11px;
                font-weight: 700;
                min-width: 145px;
            }}
            """
        )

        main = QHBoxLayout(self)
        main.setContentsMargins(0, 0, 0, 0)
        main.addWidget(outer)

        row = QHBoxLayout(outer)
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

        lbl_ov = QLabel(tr("override_today_lbl"))
        lbl_ov.setStyleSheet(f"color: {COL_TEXT_SEC}; font-size: 11px; font-weight: 600;")
        row.addWidget(lbl_ov)

        self.cmb_override = QComboBox()
        self.cmb_override.setObjectName("overrideCombo")
        self.cmb_override.addItem(tr("override_auto", day_type=_day_type_single_label("work_day")), None)
        self.cmb_override.addItem(tr("day_work_single"), "work_day")
        self.cmb_override.addItem(tr("day_friday_single"), "friday")
        self.cmb_override.addItem(tr("day_off_single"), "day_off")
        self.cmb_override.currentIndexChanged.connect(self._on_override_index_changed)
        row.addWidget(self.cmb_override)

        self.set_state(self._viewing_type, self._active_today_type, None, self._active_today_type)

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

        for dt, btn in self._buttons.items():
            base = _day_type_tab_label(dt)
            is_active_today = dt == self._active_today_type
            btn.setText(f"● {base}" if is_active_today else base)
            btn.setToolTip(tr("badge_active_today") if is_active_today else base)
            btn.blockSignals(True)
            btn.setChecked(dt == self._viewing_type)
            btn.blockSignals(False)

        self.cmb_override.blockSignals(True)
        self.cmb_override.setItemText(0, tr("override_auto", day_type=_day_type_single_label(auto_dt)))
        target_val = override_day_type if override_day_type in DAY_TYPES else None
        idx = self.cmb_override.findData(target_val)
        self.cmb_override.setCurrentIndex(idx if idx >= 0 else 0)
        self.cmb_override.blockSignals(False)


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
    ):
        super().__init__(parent)
        self._orig = dict(task) if task is not None else None
        self._day_type = day_type if day_type in DAY_TYPES else None
        is_edit = self._orig is not None
        self.setWindowTitle("Edit Task" if is_edit else "New Task")
        self.setMinimumWidth(520)

        self.setStyleSheet(
            f"""
            QDialog {{
                background-color: {COL_WINDOW_BG};
                color: {COL_TEXT};
            }}
            QLabel {{
                color: {COL_TEXT};
                background: transparent;
            }}
            QFrame#modePanel {{
                background-color: {COL_CARD_BG};
                border: 1px solid {COL_CARD_BORDER};
                border-radius: 12px;
            }}
            QPushButton#segBtn {{
                background-color: {COL_TILE_BG};
                border: 1px solid {COL_CARD_BORDER};
                color: {COL_TEXT_SEC};
                padding: 8px 14px;
                font-weight: 700;
                border-radius: 9px;
            }}
            QPushButton#segBtn:checked {{
                background-color: {COL_JADE};
                border: 1.5px solid {COL_MINT};
                color: {COL_TEXT};
            }}
            QPushButton#dayPill {{
                background-color: {COL_TILE_BG};
                border: 1px solid {COL_CARD_BORDER};
                color: {COL_TEXT_SEC};
                padding: 5px 0px;
                border-radius: 7px;
                font-weight: 700;
                min-width: 46px;
            }}
            QPushButton#dayPill:checked {{
                background-color: {COL_JADE};
                border: 1.5px solid {COL_MINT};
                color: {COL_TEXT};
            }}
            QPushButton#quickDayBtn {{
                background-color: {COL_TILE_BG};
                border: 1px solid {COL_CARD_BORDER};
                color: {COL_TEXT};
                padding: 3px 9px;
                border-radius: 6px;
                font-size: 11.5px;
            }}
            QPushButton#quickDayBtn:hover {{
                background-color: #2A364C;
            }}
            QTimeEdit {{
                background-color: #131926;
                color: {COL_TEXT};
                border: 1px solid rgba(255, 255, 255, 0.12);
                border-radius: 8px;
                padding: 5px 8px;
            }}
            QRadioButton {{
                color: {COL_TEXT};
                spacing: 6px;
                font-weight: 600;
            }}
            """
        )

        main = QVBoxLayout(self)
        main.setContentsMargins(16, 14, 16, 14)
        main.setSpacing(12)

        if self._day_type is not None:
            prof_pill = QLabel(f"Profile: {_day_type_tab_label(self._day_type)}")
            prof_pill.setStyleSheet(_badge_style(COL_GOLD, COL_GOLD_SOFT, "rgba(230, 194, 82, 0.45)"))
            prof_pill.setSizePolicy(QSizePolicy.Policy.Maximum, QSizePolicy.Policy.Fixed)
            main.addWidget(prof_pill)

        # Basic fields
        form = QFormLayout()
        form.setSpacing(8)
        form.setLabelAlignment(Qt.AlignmentFlag.AlignRight)

        self._txt_title = QLineEdit()
        self._txt_title.setPlaceholderText("e.g. Morning Deep Work")
        form.addRow("Title:", self._txt_title)

        self._txt_desc = QLineEdit()
        self._txt_desc.setPlaceholderText("Optional details or goal...")
        form.addRow("Description:", self._txt_desc)

        cat_dur_row = QHBoxLayout()
        self._cmb_category = QComboBox()
        for cat in CATEGORIES:
            self._cmb_category.addItem(cat.replace("_", " ").title(), cat)
        self._sp_duration = QSpinBox()
        self._sp_duration.setRange(5, 720)
        self._sp_duration.setSingleStep(5)
        self._sp_duration.setSuffix(" min")
        cat_dur_row.addWidget(self._cmb_category, 1)
        cat_dur_row.addWidget(QLabel("Duration:"))
        cat_dur_row.addWidget(self._sp_duration)
        form.addRow("Category:", cat_dur_row)

        main.addLayout(form)

        # Segmented scheduling mode toggle
        seg_row = QHBoxLayout()
        seg_row.setSpacing(8)
        self._btn_mode_prayer = QPushButton("🌊 Move with Prayer")
        self._btn_mode_prayer.setObjectName("segBtn")
        self._btn_mode_prayer.setCheckable(True)
        self._btn_mode_fixed = QPushButton("📌 Pin to Fixed Clock Time")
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
        self._rb_relative = QRadioButton("Relative to Prayer")
        self._rb_window = QRadioButton("Inside Prayer Window")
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
        for anc in ANCHOR_OPTIONS:
            self._cmb_anchor.addItem(anc, anc)
        self._sp_offset = QSpinBox()
        self._sp_offset.setRange(-180, 240)
        self._sp_offset.setSingleStep(5)
        self._sp_offset.setSuffix(" min")
        hint = QLabel("Negative = before prayer/bedtime; positive = after.")
        hint.setStyleSheet(f"color: {COL_MUTED}; font-size: 11px;")
        rel_f.addRow("Anchor:", self._cmb_anchor)
        rel_f.addRow("Offset:", self._sp_offset)
        rel_f.addRow("", hint)
        self._prayer_sub_stack.addWidget(rel_w)

        # Sub-page 1: Inside Prayer Window
        win_w = QWidget()
        win_f = QFormLayout(win_w)
        win_f.setContentsMargins(4, 4, 4, 0)
        self._cmb_window = QComboBox()
        for key, label in PRAYER_WINDOWS:
            self._cmb_window.addItem(label, key)
        self._sp_priority = QSpinBox()
        self._sp_priority.setRange(1, 10)
        self._sp_priority.setValue(2)
        self._sp_priority.setSuffix("  (1 = highest)")
        win_f.addRow("Window:", self._cmb_window)
        win_f.addRow("Priority:", self._sp_priority)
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
        fix_f.addRow("Start Time:", self._time_start)
        fix_f.addRow("End Time:", self._time_end)
        fix_hint = QLabel("Duration updates automatically when start or end time changes.")
        fix_hint.setStyleSheet(f"color: {COL_MUTED}; font-size: 11px;")
        fix_f.addRow("", fix_hint)
        self._mode_stack.addWidget(fixed_page)

        # Days of week selector (compact; preserves legacy per-weekday rules when edited)
        self._days_container = QWidget()
        dc_lay = QVBoxLayout(self._days_container)
        dc_lay.setContentsMargins(0, 0, 0, 0)
        dc_lay.setSpacing(6)
        days_lbl = QLabel("Active Days (optional filter):")
        days_lbl.setStyleSheet(f"font-weight: 600; color: {COL_TEXT_SEC}; font-size: 11.5px;")
        dc_lay.addWidget(days_lbl)

        days_row = QHBoxLayout()
        days_row.setSpacing(6)
        self._day_buttons: list[QPushButton] = []
        for idx, dname in enumerate(DAY_NAMES):
            btn = QPushButton(dname)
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
            ("All", [0, 1, 2, 3, 4, 5, 6]),
            ("Sun–Thu", WORK_WEEK_PRESETS["sun_thu"]),
            ("Mon–Fri", WORK_WEEK_PRESETS["mon_fri"]),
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
        self._chk_focusable = QCheckBox("Focusable (show Focus button)")
        self._chk_flexible = QCheckBox("Flexible (allow smart recommendations)")
        self._chk_flexible.setChecked(True)
        opt_grid.addWidget(self._chk_focusable)
        opt_grid.addWidget(self._chk_flexible)
        main.addLayout(opt_grid)

        bottom_row = QHBoxLayout()
        bottom_row.addWidget(QLabel("Habit Key:"))
        self._cmb_habit = QComboBox()
        self._cmb_habit.setEditable(True)
        self._cmb_habit.addItems(HABIT_KEY_CHOICES)
        self._cmb_habit.setMinimumWidth(160)
        bottom_row.addWidget(self._cmb_habit)
        bottom_row.addStretch()
        self._chk_enabled = QCheckBox("Enabled")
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
            btn_save.setText("Save Task")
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

        self._txt_title.setText(str(task.get("title", "")))
        self._txt_desc.setText(str(task.get("desc", "")))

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
            QMessageBox.warning(self, "Missing Title", "Please enter a title for the task.")
            self._txt_title.setFocus()
            return

        selected_days = [i for i, b in enumerate(self._day_buttons) if b.isChecked()]
        if not selected_days:
            QMessageBox.warning(self, "No Days Selected", "Select at least one day of the week.")
            return

        if self._btn_mode_fixed.isChecked():
            sm = self._time_start.time().hour() * 60 + self._time_start.time().minute()
            em = self._time_end.time().hour() * 60 + self._time_end.time().minute()
            if em <= sm:
                QMessageBox.warning(
                    self,
                    "Invalid Fixed Time",
                    "End time must be later than start time.",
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

        return {
            "id": task_id,
            "title": self._txt_title.text().strip(),
            "desc": self._txt_desc.text().strip(),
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
        lbl = QLabel(f"·  {_fmt_duration(gap)} open ({fmt_min(start_min)} – {fmt_min(end_min)})  ·")
        lbl.setStyleSheet(
            f"color: {COL_TEXT_MUTED}; font-size: 10.5px; font-weight: 600; background: transparent; border: none;"
        )
        lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        row.addWidget(lbl, 1)


class _NowMarkerRow(QWidget):
    """Live Champagne Gold current-time marker updated in place without rebuilding cards."""

    def __init__(self, now_min: int, parent: QWidget | None = None):
        super().__init__(parent)
        self.minute = int(now_min)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.setFixedHeight(20)

        row = QHBoxLayout(self)
        row.setContentsMargins(2, 0, 2, 0)
        row.setSpacing(6)

        dot = QLabel("●")
        dot.setStyleSheet(f"color: {COL_GOLD}; font-size: 11px; background: transparent; border: none;")
        row.addWidget(dot)

        self._lbl = QLabel("")
        self._lbl.setStyleSheet(
            f"color: {COL_WINDOW_BG}; background-color: {COL_GOLD}; border-radius: 8px; "
            "padding: 1px 8px; font-size: 10px; font-weight: 800;"
        )
        row.addWidget(self._lbl)

        line = QFrame()
        line.setFixedHeight(2)
        line.setStyleSheet(
            f"background: qlineargradient(x1:0, y1:0, x2:1, y2:0, stop:0 {COL_GOLD}, stop:1 rgba(230, 194, 82, 0.15)); border: none;"
        )
        row.addWidget(line, 1)

        self.set_minute(now_min)

    def set_minute(self, now_min: int) -> None:
        self.minute = int(now_min)
        if 0 <= self.minute < 1440:
            self._lbl.setText(f"NOW · {fmt_min(self.minute)}")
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

        self._lbl_dur = QLabel(_fmt_duration(self._end - self._start))
        self._lbl_dur.setStyleSheet(
            f"color: {COL_TEXT_SEC}; font-size: 10.5px; font-weight: 600; background: transparent; border: none;"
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
            f"color: {COL_WINDOW_BG}; background-color: {COL_GOLD}; border: none; "
            "border-radius: 9px; padding: 2px 9px; font-size: 10.5px; font-weight: 800;"
        )
        self._lbl_active_pill.setVisible(False)
        top.addWidget(self._lbl_active_pill)

        if self._is_collision:
            b_col = QLabel(tr("badge_overlap"))
            b_col.setStyleSheet(_badge_style("#FECACA", COL_CRIMSON_SOFT, COL_CRIMSON))
            top.addWidget(b_col)

        if blk.get("overridden"):
            b_ov = QLabel(tr("badge_today"))
            b_ov.setStyleSheet(_badge_style("#FDE68A", COL_AMBER_SOFT, COL_AMBER))
            top.addWidget(b_ov)

        dur_label = _fmt_duration(self._end - self._start)
        if self._is_floating:
            self._lbl_mode_badge = QLabel(f"Floating · {dur_label}")
            self._lbl_mode_badge.setToolTip("Moves automatically with prayer times")
            self._lbl_mode_badge.setStyleSheet(
                _badge_style(COL_MINT, "rgba(0, 229, 153, 0.14)", "rgba(0, 229, 153, 0.40)")
            )
            top.addWidget(self._lbl_mode_badge)
        else:
            self._lbl_mode_badge = QLabel("Fixed · Locked")
            self._lbl_mode_badge.setToolTip("Pinned to an exact clock time")
            self._lbl_mode_badge.setStyleSheet(
                _badge_style(COL_TEXT_SEC, "rgba(255, 255, 255, 0.06)", "rgba(255, 255, 255, 0.12)")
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
        be.setToolTip("Edit task")
        be.setFixedSize(24, 22)
        be.setCursor(Qt.CursorShape.PointingHandCursor)
        be.clicked.connect(lambda _c, tid=bid: self.edit_requested.emit(tid))
        top.addWidget(be)

        bd = QPushButton("🗑")
        bd.setObjectName("tlDelete")
        bd.setToolTip("Delete task")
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
        lbl_desc = QLabel(desc_txt)
        lbl_desc.setWordWrap(True)
        lbl_desc.setStyleSheet(
            f"color: {COL_TEXT_SEC}; font-size: 11px; background: transparent; border: none;"
        )
        dr.addWidget(lbl_desc, 1)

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

        # Slim Champagne Gold active progress bar (only visible while active)
        self._active_bar = QProgressBar()
        self._active_bar.setRange(0, 100)
        self._active_bar.setTextVisible(False)
        self._active_bar.setFixedHeight(3)
        self._active_bar.setStyleSheet(
            f"QProgressBar {{ background: rgba(255, 255, 255, 0.08); border: none; border-radius: 1px; }}"
            f"QProgressBar::chunk {{ background: {COL_GOLD}; border-radius: 1px; }}"
        )
        body.addWidget(self._active_bar)

        root.addLayout(body, 1)

        self.set_compact(self._compact)
        self.update_now(now_min)

    @property
    def start_min(self) -> int:
        return self._start

    @property
    def end_min(self) -> int:
        return self._end

    def _on_toggled(self, tid: str, checked: bool) -> None:
        self._apply_done_style(checked)
        self.toggled.emit(tid, checked)

    def _apply_done_style(self, is_done: bool) -> None:
        color = COL_TEXT_SEC if is_done else COL_TEXT
        strike = "text-decoration: line-through;" if is_done else ""
        self._lbl_title.setStyleSheet(
            f"color: {color}; font-size: 13px; font-weight: 700; {strike} background: transparent; border: none;"
        )

    def set_compact(self, compact: bool) -> None:
        self._compact = bool(compact)
        self._lbl_dur.setVisible(not self._compact)
        self._detail_row.setVisible(not self._compact)

    def update_now(self, now_min: int) -> None:
        """Update active styling, gold countdown pill, and progress bar in place."""
        active = self._start <= now_min < self._end
        self._is_active = active

        if self._is_collision:
            bg = "rgba(239, 68, 68, 0.20)" if active else COL_CRIMSON_SOFT
            border = COL_CRIMSON
            bar_color = COL_CRIMSON
            bw = "1.5px"
            time_color = "#FCA5A5"
        elif active:
            bg = "#1D2824"
            border = COL_GOLD
            bar_color = COL_GOLD
            bw = "1.5px"
            time_color = COL_GOLD
        elif self._is_floating:
            bg = COL_JADE
            border = "rgba(34, 197, 94, 0.35)"
            bar_color = COL_MINT
            bw = "1px"
            time_color = COL_MINT
        else:
            bg = COL_TILE_BG
            border = COL_CARD_BORDER
            bar_color = "#64748B"
            bw = "1px"
            time_color = COL_TEXT_SEC

        self._accent_bar.setStyleSheet(
            f"background-color: {bar_color}; "
            "border-top-left-radius: 11px; border-bottom-left-radius: 11px; border: none;"
        )
        self._lbl_time.setStyleSheet(
            f"color: {time_color}; font-size: 11.5px; font-weight: 700; background: transparent; border: none;"
        )

        self.setStyleSheet(
            f"""
            QFrame#adaptiveTaskCard {{
                background-color: {bg};
                border: {bw} solid {border};
                border-radius: 11px;
            }}
            QPushButton#tlAction {{
                background-color: rgba(17, 22, 34, 0.55);
                border: 1px solid rgba(255, 255, 255, 0.12);
                color: {COL_TEXT};
                border-radius: 6px;
                padding: 1px 7px;
                font-size: 11px;
                font-weight: 600;
            }}
            QPushButton#tlAction:hover {{
                background-color: rgba(0, 229, 153, 0.18);
                border-color: {COL_MINT};
            }}
            QPushButton#tlDelete {{
                background-color: rgba(17, 22, 34, 0.55);
                border: 1px solid rgba(255, 255, 255, 0.12);
                color: {COL_TEXT};
                border-radius: 6px;
                padding: 0px;
                font-size: 11px;
            }}
            QPushButton#tlDelete:hover {{
                background-color: {COL_CRIMSON_SOFT};
                border-color: {COL_CRIMSON};
                color: #FCA5A5;
            }}
            QLineEdit#tlNote {{
                background-color: rgba(17, 22, 34, 0.65);
                border: 1px solid rgba(255, 255, 255, 0.08);
                border-radius: 6px;
                padding: 2px 7px;
                font-size: 11px;
                color: {COL_TEXT};
            }}
            QLineEdit#tlNote:focus {{
                border-color: {COL_MINT};
            }}
            """
        )

        if active and self._end > self._start:
            rem = max(0, self._end - now_min)
            self._lbl_active_pill.setText(f"Active · {rem}m left")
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
        self._lbl_summary.setStyleSheet(f"color: {COL_MUTED}; font-size: 11.5px; font-weight: 600;")
        bar.addWidget(self._lbl_summary)

        bar.addStretch()

        self._btn_jump_now = QPushButton(tr("btn_now"))
        self._btn_jump_now.setCursor(Qt.CursorShape.PointingHandCursor)
        self._btn_jump_now.setFixedHeight(24)
        self._btn_jump_now.setStyleSheet(
            f"QPushButton {{ background: #162233; border: 1px solid #264869; color: {COL_CYAN_NOW}; "
            f"border-radius: 6px; padding: 1px 9px; font-size: 11px; font-weight: 700; }}"
            f"QPushButton:hover {{ background: #1e324a; }}"
        )
        self._btn_jump_now.clicked.connect(self._jump_to_now)
        self._btn_jump_now.setVisible(False)
        bar.addWidget(self._btn_jump_now)

        self._btn_compact = QPushButton(tr("btn_compact"))
        self._btn_compact.setCheckable(True)
        self._btn_compact.setCursor(Qt.CursorShape.PointingHandCursor)
        self._btn_compact.setFixedHeight(24)
        self._btn_compact.setStyleSheet(
            f"QPushButton {{ background: #1b2434; border: 1px solid #2b384e; color: {COL_TEXT}; "
            f"border-radius: 6px; padding: 1px 9px; font-size: 11px; font-weight: 600; }}"
            f"QPushButton:hover {{ background: #243045; }}"
            f"QPushButton:checked {{ background: #0e3a56; border-color: {COL_PRIMARY}; color: {COL_PRIMARY}; }}"
        )
        self._btn_compact.toggled.connect(self._on_compact_toggled)
        bar.addWidget(self._btn_compact)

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

    def set_day(self, solved_day: SolvedDay, day_record: dict, now_min: int = -1) -> None:
        """Render the chronological card-timeline for ``solved_day``."""
        self._clear_children()

        self._solved = solved_day
        self._day_record = day_record or {}
        self._now_min = int(now_min)

        prayers = solved_day.prayers or {}
        blocks = sorted(list(solved_day.blocks or []), key=lambda b: (int(b["start"]), int(b["end"])))
        done_map = self._day_record.get("done", {}) or {}
        notes_map = self._day_record.get("notes", {}) or {}

        total_min = sum(max(0, int(b["end"]) - int(b["start"])) for b in blocks if b.get("id") != "sleep")
        overlaps = len(solved_day.collisions or [])
        summary = f"{len(blocks)} tasks  •  {_fmt_duration(total_min)} scheduled"
        if overlaps:
            summary += f"  •  ⚠ {overlaps} overlap{'s' if overlaps != 1 else ''}"
        self._lbl_summary.setText(summary)
        self._btn_jump_now.setVisible(0 <= self._now_min < 1440)

        # Build interleaved chronological event stream: (minute, sort_order, kind, payload)
        # sort_order: 0=prayer/bedtime, 1=gap, 2=now, 3=task
        events: list[tuple[int, int, str, object]] = []

        for name in PRAYERS:
            if name in prayers:
                events.append((int(prayers[name]), 0, "prayer", (tr_prayer(name), int(prayers[name]), PRAYER_COLORS.get(name, COL_GOLD), name)))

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
        self._location_line: str = "Amman, Jordan · 31.95° N · AlAdhan Method"
        self._is_today: bool = True

    def set_state(
        self,
        prayers: dict[str, int],
        now_min: int,
        location: dict | None = None,
        live: bool = False,
        is_today: bool = True,
    ) -> None:
        self._prayers = {k: int(v) for k, v in (prayers or {}).items() if k in self.ARC_PRAYERS}
        self._now_min = int(now_min)
        self._is_today = bool(is_today)
        loc = location or {}
        city = str(loc.get("city") or "Amman")
        country = str(loc.get("country") or "Jordan")
        lat = float(loc.get("lat") or 31.95)
        ns = "N" if lat >= 0 else "S"
        src = "AlAdhan Live" if live else "AlAdhan Method"
        self._location_line = f"{city}, {country} · {abs(lat):.2f}° {ns} · {src}"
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
        if not self._prayers:
            return "Loading prayer times..."
        if self._now_min < 0 or not self._is_today:
            f_t = self._prayers.get("Fajr")
            i_t = self._prayers.get("Isha")
            if f_t is not None and i_t is not None:
                return f"Fajr {fmt_min(f_t)}  →  Isha {fmt_min(i_t)}"
            return "Prayer Times Preview"

        ordered = [(p, self._prayers[p]) for p in self.ARC_PRAYERS if p in self._prayers]
        for idx, (name, pt) in enumerate(ordered):
            if self._now_min < pt:
                prev_name = ordered[idx - 1][0] if idx > 0 else "Tahajjud"
                rem = max(0, pt - self._now_min)
                h, m = divmod(rem, 60)
                eta = f"{h}h {m}m" if h else f"{m}m"
                return f"{tr_prayer(prev_name)} → {tr_prayer(name)} · {tr_prayer(name)} in {eta} ({fmt_min(pt)})"
        last_name, last_pt = ordered[-1]
        return f"After {tr_prayer(last_name)} · {fmt_min(last_pt)}"

    def paintEvent(self, event) -> None:
        super().paintEvent(event)
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        w = float(self.width())
        h = float(self.height())

        # Subtle nocturnal emerald horizon glow
        glow = QRadialGradient(QPointF(w * 0.5, 42.0), max(160.0, w * 0.34))
        glow.setColorAt(0.0, QColor(18, 78, 53, 130))
        glow.setColorAt(0.55, QColor(0, 229, 153, 24))
        glow.setColorAt(1.0, QColor(26, 33, 48, 0))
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
        track_pen = QPen(QColor(148, 163, 184, 58), 2.0, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap)
        p.setPen(track_pen)
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawPath(track)

        # Elapsed gradient arc (#124E35 -> #00E599 -> #E6C252)
        prog = self._progress_t()
        if prog > 0.002 and self._is_today and 0 <= self._now_min < 1440:
            prog_path = QPainterPath()
            p_steps = max(4, int(steps * prog))
            for i in range(p_steps + 1):
                t = (i / p_steps) * prog
                pt = self._arc_point(t, w, h)
                if i == 0:
                    prog_path.moveTo(pt)
                else:
                    prog_path.lineTo(pt)
            grad = QLinearGradient(self._arc_point(0.0, w, h), self._arc_point(prog, w, h))
            grad.setColorAt(0.0, QColor(COL_JADE))
            grad.setColorAt(0.55, QColor(COL_MINT))
            grad.setColorAt(1.0, QColor(COL_GOLD))
            p.setPen(QPen(grad, 3.2, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
            p.drawPath(prog_path)

            # Glowing Champagne Gold orb at current time
            orb_pt = self._arc_point(prog, w, h)
            orb_glow = QRadialGradient(orb_pt, 18.0)
            orb_glow.setColorAt(0.0, QColor(230, 194, 82, 220))
            orb_glow.setColorAt(0.45, QColor(230, 194, 82, 75))
            orb_glow.setColorAt(1.0, QColor(230, 194, 82, 0))
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(orb_glow)
            p.drawEllipse(orb_pt, 18.0, 18.0)
            p.setBrush(QColor(COL_GOLD))
            p.drawEllipse(orb_pt, 5.5, 5.5)
            p.setBrush(QColor("#FFF8DC"))
            p.drawEllipse(orb_pt, 2.2, 2.2)

        # Prayer nodes with duotone SVG icons, names, and tabular times
        n_prayers = len(self.ARC_PRAYERS)
        for idx, name in enumerate(self.ARC_PRAYERS):
            t = idx / (n_prayers - 1)
            node_pt = self._arc_point(t, w, h)
            pt_min = self._prayers.get(name)
            passed = self._is_today and pt_min is not None and self._now_min >= pt_min

            dot_col = QColor(COL_GOLD if passed else "#94A3B8")
            p.setPen(QPen(QColor(COL_WINDOW_BG), 1.5))
            p.setBrush(dot_col)
            p.drawEllipse(node_pt, 4.0, 4.0)

            pm = get_pixmap(name, size=16, active=passed, color=COL_GOLD if passed else "#CBD5E1")
            p.drawPixmap(int(node_pt.x() - 8), int(node_pt.y() - 23), pm)

            # Prayer label above icon
            name_font = QFont(self.font())
            name_font.setPointSize(9)
            name_font.setBold(passed)
            p.setFont(name_font)
            p.setPen(QColor(COL_TEXT if passed else COL_TEXT_SEC))
            p.drawText(
                QRectF(node_pt.x() - 48, node_pt.y() - 40, 96, 16),
                Qt.AlignmentFlag.AlignCenter,
                tr_prayer(name),
            )

            # Time label below node
            if pt_min is not None:
                t_font = QFont(self.font())
                t_font.setPointSize(9)
                t_font.setBold(True)
                p.setFont(t_font)
                p.setPen(QColor(COL_GOLD if passed else COL_TEXT_MUTED))
                p.drawText(
                    QRectF(node_pt.x() - 46, node_pt.y() + 8, 92, 16),
                    Qt.AlignmentFlag.AlignCenter,
                    fmt_min(pt_min),
                )

        # Centered Champagne Gold status pill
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
        p.setBrush(QColor(COL_GOLD))
        p.drawRoundedRect(pill_rect, 14.0, 14.0)
        p.setPen(QColor(COL_WINDOW_BG))
        p.drawText(pill_rect, Qt.AlignmentFlag.AlignCenter, pill_text)

        # Subtle location subtitle
        sub_font = QFont(self.font())
        sub_font.setPointSize(9)
        p.setFont(sub_font)
        p.setPen(QColor(COL_TEXT_SEC))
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

        # Soft outer aura
        aura = QRadialGradient(QPointF(cx, cy), r + 11.0)
        aura.setColorAt(0.0, QColor(0, 229, 153, int(45 + 35 * pulse)))
        aura.setColorAt(0.7, QColor(230, 194, 82, int(25 + 20 * pulse)))
        aura.setColorAt(1.0, QColor(26, 33, 48, 0))
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(aura)
        p.drawEllipse(QPointF(cx, cy), r + 11.0, r + 11.0)

        # Conical glowing ring (#00E599 -> #38BDF8 -> #E6C252 -> #00E599)
        ring = QConicalGradient(QPointF(cx, cy), 90.0 - math.degrees(self._phase))
        ring.setColorAt(0.0, QColor(COL_MINT))
        ring.setColorAt(0.35, QColor("#38BDF8"))
        ring.setColorAt(0.68, QColor(COL_GOLD))
        ring.setColorAt(1.0, QColor(COL_MINT))

        p.setBrush(Qt.BrushStyle.NoBrush)
        p.setPen(QPen(ring, 5.5, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
        p.drawEllipse(QPointF(cx, cy), r, r)

        p.setPen(QPen(QColor(18, 78, 53, 190), 1.5))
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
        ic = QLabel()
        ic.setPixmap(get_pixmap("calm_gate", size=18, color=COL_MINT))
        title = QLabel("Calm Gate")
        title.setStyleSheet(f"color: {COL_TEXT}; font-size: 13.5px; font-weight: 800;")
        hdr.addWidget(ic)
        hdr.addWidget(title)
        hdr.addStretch()
        lay.addLayout(hdr)

        body = QHBoxLayout()
        body.setSpacing(14)

        self._ring = _MiniBreathRing(self)
        body.addWidget(self._ring)

        info = QVBoxLayout()
        info.setSpacing(5)
        lbl_breath = QLabel("4-2-6 Breathing")
        lbl_breath.setStyleSheet(f"color: {COL_TEXT}; font-size: 12.5px; font-weight: 700;")
        info.addWidget(lbl_breath)

        self.lbl_urges = QLabel("Urges Overcome: 0")
        self.lbl_urges.setStyleSheet(
            f"color: {COL_GOLD}; background-color: {COL_GOLD_SOFT}; "
            f"border: 1px solid rgba(230, 194, 82, 0.45); border-radius: 9px; "
            "padding: 2px 9px; font-size: 11px; font-weight: 800;"
        )
        self.lbl_urges.setSizePolicy(QSizePolicy.Policy.Maximum, QSizePolicy.Policy.Fixed)
        info.addWidget(self.lbl_urges)

        self.lbl_strict = QLabel("Strict Cooldown: Ready")
        self.lbl_strict.setStyleSheet(f"color: {COL_TEXT_SEC}; font-size: 11.5px; font-weight: 600;")
        info.addWidget(self.lbl_strict)

        self.btn_test = QPushButton("Test Calm Gate")
        self.btn_test.setFixedHeight(27)
        self.btn_test.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_test.clicked.connect(self.test_requested)
        info.addWidget(self.btn_test)

        body.addLayout(info, 1)
        lay.addLayout(body)

    def update_state(self, urges_count: int, strict_locked: bool, strict_rem_text: str = "") -> None:
        self.lbl_urges.setText(f"Urges Overcome: {max(0, int(urges_count))}")
        if strict_locked:
            suffix = f" ({strict_rem_text})" if strict_rem_text else ""
            self.lbl_strict.setText(f"Strict Cooldown: Active{suffix}")
            self.lbl_strict.setStyleSheet(f"color: {COL_MINT}; font-size: 11.5px; font-weight: 700;")
        else:
            self.lbl_strict.setText("Strict Cooldown: Ready")
            self.lbl_strict.setStyleSheet(f"color: {COL_TEXT_SEC}; font-size: 11.5px; font-weight: 600;")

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
        ic = QLabel()
        ic.setPixmap(get_pixmap("game_guard", size=18, color=COL_GOLD))
        title = QLabel("Game Guard — Steam & Epic")
        title.setStyleSheet(f"color: {COL_TEXT}; font-size: 13.5px; font-weight: 800;")
        btn_cfg = QPushButton("Manage")
        btn_cfg.setFixedHeight(22)
        btn_cfg.setStyleSheet("padding: 1px 8px; font-size: 10.5px;")
        btn_cfg.setCursor(Qt.CursorShape.PointingHandCursor)
        btn_cfg.clicked.connect(self.open_requested)
        hdr.addWidget(ic)
        hdr.addWidget(title, 1)
        hdr.addWidget(btn_cfg)
        lay.addLayout(hdr)

        self.lbl_summary = QLabel("Budget & Schedule · Off")
        self.lbl_summary.setStyleSheet(f"color: {COL_TEXT_SEC}; font-size: 11.5px; font-weight: 600;")
        lay.addWidget(self.lbl_summary)

        self.bar_budget = QProgressBar()
        self.bar_budget.setRange(0, 100)
        self.bar_budget.setTextVisible(False)
        self.bar_budget.setFixedHeight(5)
        lay.addWidget(self.bar_budget)

        tiles = QHBoxLayout()
        tiles.setSpacing(8)
        self._tile_steam, self._lbl_steam_state = self._make_launcher_tile("steam", "Steam")
        self._tile_epic, self._lbl_epic_state = self._make_launcher_tile("epic", "Epic Games")
        tiles.addWidget(self._tile_steam, 1)
        tiles.addWidget(self._tile_epic, 1)
        lay.addLayout(tiles)

        self.lbl_warn = QLabel("⚠ 5 min & 1 min warnings active")
        self.lbl_warn.setStyleSheet(
            f"color: #FCD34D; background-color: {COL_AMBER_SOFT}; "
            f"border: 1px solid rgba(245, 158, 11, 0.45); border-radius: 8px; "
            "padding: 4px 8px; font-size: 11px; font-weight: 700;"
        )
        lay.addWidget(self.lbl_warn)

        btns = QHBoxLayout()
        btns.setSpacing(8)
        self.btn_reset = QPushButton("Reset Today")
        self.btn_reset.setFixedHeight(27)
        self.btn_reset.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_reset.clicked.connect(self.reset_requested)
        self.btn_extend = QPushButton("+15m Extension")
        self.btn_extend.setObjectName("primary")
        self.btn_extend.setFixedHeight(27)
        self.btn_extend.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_extend.clicked.connect(self.extend_requested)
        btns.addWidget(self.btn_reset, 1)
        btns.addWidget(self.btn_extend, 1)
        lay.addLayout(btns)

    def _make_launcher_tile(self, icon_name: str, label: str) -> tuple[QFrame, QLabel]:
        tile = QFrame()
        tl = QHBoxLayout(tile)
        tl.setContentsMargins(9, 7, 9, 7)
        tl.setSpacing(7)
        ic = QLabel()
        ic.setPixmap(get_pixmap(icon_name, size=18, color=COL_TEXT))
        tl.addWidget(ic)

        col = QVBoxLayout()
        col.setSpacing(1)
        lbl_name = QLabel(label)
        lbl_name.setStyleSheet(f"color: {COL_TEXT}; font-size: 11.5px; font-weight: 700;")
        lbl_state = QLabel("Idle")
        lbl_state.setStyleSheet(f"color: {COL_TEXT_SEC}; font-size: 10.5px; font-weight: 600;")
        col.addWidget(lbl_name)
        col.addWidget(lbl_state)
        tl.addLayout(col, 1)
        return tile, lbl_state

    def _style_tile(self, tile: QFrame, lbl: QLabel, state: str, text: str) -> None:
        lbl.setText(text)
        if state == "blocked":
            tile.setStyleSheet(
                f"QFrame {{ background-color: {COL_CRIMSON_SOFT}; border: 1px solid {COL_CRIMSON}; border-radius: 10px; }}"
            )
            lbl.setStyleSheet("color: #FCA5A5; font-size: 10.5px; font-weight: 700;")
        elif state == "active":
            tile.setStyleSheet(
                f"QFrame {{ background-color: {COL_JADE}; border: 1px solid rgba(0, 229, 153, 0.55); border-radius: 10px; }}"
            )
            lbl.setStyleSheet(f"color: {COL_MINT}; font-size: 10.5px; font-weight: 700;")
        else:
            tile.setStyleSheet(
                f"QFrame {{ background-color: {COL_TILE_BG}; border: 1px solid {COL_CARD_BORDER}; border-radius: 10px; }}"
            )
            lbl.setStyleSheet(f"color: {COL_TEXT_SEC}; font-size: 10.5px; font-weight: 600;")

    def update_state(self, cfg: dict, status: dict) -> None:
        mode = str(cfg.get("mode", "off"))
        used_sec = int(status.get("used_seconds", cfg.get("used_seconds", 0)) or 0)
        budget_sec = int(status.get("budget_sec", int(cfg.get("daily_budget_min", 60)) * 60) or 0)
        rem_sec = int(status.get("remaining_sec", max(0, budget_sec - used_sec)) or 0)
        should_block = bool(status.get("should_block", False))
        reason = str(status.get("reason", ""))

        used_m = used_sec // 60
        budget_m = budget_sec // 60
        if mode == "off":
            self.lbl_summary.setText("Monitoring paused · Click Manage to enable")
            self.bar_budget.setValue(0)
        elif mode == "hard_block":
            self.lbl_summary.setText("Hard Block Mode · Launchers blocked all day")
            self.bar_budget.setValue(100)
        else:
            self.lbl_summary.setText(f"Budget & Schedule · Used: {used_m}m / {budget_m}m daily limit")
            pct = int(100 * used_sec / max(1, budget_sec)) if budget_sec > 0 else 100
            self.bar_budget.setValue(max(0, min(100, pct)))

        for enabled_key, tile, lbl in (
            ("block_steam", self._tile_steam, self._lbl_steam_state),
            ("block_epic", self._tile_epic, self._lbl_epic_state),
        ):
            enabled = bool(cfg.get(enabled_key, True))
            if mode == "off" or not enabled:
                self._style_tile(tile, lbl, "off", "Off")
            elif mode == "hard_block" or should_block:
                tag = reason.replace("_", " ").title() if reason and reason != "hard_block" else "Blocked"
                self._style_tile(tile, lbl, "blocked", f"Blocked ({tag})")
            else:
                self._style_tile(tile, lbl, "active", f"Active ({rem_sec // 60}m left)")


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
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        rect = QRectF(8, 8, self.width() - 16, self.height() - 16)

        p.setBrush(Qt.BrushStyle.NoBrush)
        p.setPen(QPen(QColor(255, 255, 255, 22), 7.0, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
        p.drawEllipse(rect)

        ratio = min(1.0, self._used_sec / float(self._budget_sec))
        if ratio > 0.005:
            grad = QLinearGradient(0, 0, self.width(), self.height())
            grad.setColorAt(0.0, QColor(COL_MINT))
            grad.setColorAt(1.0, QColor(COL_GOLD if ratio >= 0.8 else COL_MINT))
            p.setPen(QPen(grad, 7.0, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
            p.drawArc(rect, 90 * 16, int(-ratio * 360 * 16))

        mm, ss = divmod(self._used_sec, 60)
        bm = self._budget_sec // 60
        f_main = QFont(self.font())
        f_main.setPointSize(11)
        f_main.setBold(True)
        p.setFont(f_main)
        p.setPen(QColor(COL_GOLD if ratio >= 0.8 else COL_TEXT))
        p.drawText(QRectF(0, 22, self.width(), 22), Qt.AlignmentFlag.AlignCenter, f"{mm:02d}:{ss:02d}")

        f_sub = QFont(self.font())
        f_sub.setPointSize(8)
        p.setFont(f_sub)
        p.setPen(QColor(COL_TEXT_SEC))
        p.drawText(QRectF(0, 44, self.width(), 16), Qt.AlignmentFlag.AlignCenter, f"{bm}:00 limit")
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
        ic = QLabel()
        ic.setPixmap(get_pixmap("shorts_regulator", size=18, color=COL_MINT))
        title = QLabel("Shorts Regulator")
        title.setStyleSheet(f"color: {COL_TEXT}; font-size: 13.5px; font-weight: 800;")
        self.lbl_bridge_pill = QLabel("● Bridge Offline")
        self.lbl_bridge_pill.setStyleSheet(
            _badge_style(COL_TEXT_SEC, COL_TILE_BG, COL_CARD_BORDER)
        )
        hdr.addWidget(ic)
        hdr.addWidget(title)
        hdr.addStretch()
        hdr.addWidget(self.lbl_bridge_pill)
        lay.addLayout(hdr)

        mid = QHBoxLayout()
        mid.setSpacing(10)

        grid = QGridLayout()
        grid.setSpacing(6)
        self._plat_labels: dict[str, QLabel] = {}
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
            ln.setStyleSheet(f"color: {COL_TEXT_SEC}; font-size: 10px; font-weight: 600;")
            lv = QLabel("00:00")
            lv.setStyleSheet(f"color: {COL_TEXT}; font-size: 12.5px; font-weight: 800;")
            tl.addWidget(ln)
            tl.addWidget(lv)
            grid.addWidget(tile, idx // 2, idx % 2)
            self._plat_labels[key] = lv

        mid.addLayout(grid, 1)

        gauge_col = QVBoxLayout()
        gauge_col.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._gauge = _CircularBudgetGauge(self)
        gauge_col.addWidget(self._gauge)
        lbl_wind = QLabel("80% used:\nGrayscale Wind-Down")
        lbl_wind.setAlignment(Qt.AlignmentFlag.AlignCenter)
        lbl_wind.setStyleSheet(f"color: {COL_TEXT_MUTED}; font-size: 9.5px;")
        gauge_col.addWidget(lbl_wind)
        mid.addLayout(gauge_col)
        lay.addLayout(mid)

        foot = QHBoxLayout()
        self.lbl_foot = QLabel("Desktop Bridge · 127.0.0.1:48731")
        self.lbl_foot.setStyleSheet(f"color: {COL_TEXT_MUTED}; font-size: 10.5px;")
        self.btn_manage = QPushButton("Extension & Rules")
        self.btn_manage.setFixedHeight(26)
        self.btn_manage.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_manage.clicked.connect(self.open_requested)
        foot.addWidget(self.lbl_foot, 1)
        foot.addWidget(self.btn_manage)
        lay.addLayout(foot)

    def update_state(
        self,
        usage: dict | None,
        bridge_running: bool,
        bridge_port: int = 48731,
        daily_budget_min: int = 15,
    ) -> None:
        u = usage if isinstance(usage, dict) else {}
        total = 0
        for key, lbl in self._plat_labels.items():
            sec = max(0, int(u.get(key, 0) or 0)) if not isinstance(u.get(key), bool) else 0
            total += sec
            mm, ss = divmod(sec, 60)
            lbl.setText(f"{mm:02d}:{ss:02d}")
        self._gauge.set_values(total, max(1, int(daily_budget_min)) * 60)
        if bridge_running:
            self.lbl_bridge_pill.setText("● Bridge Connected")
            self.lbl_bridge_pill.setStyleSheet(
                _badge_style(COL_MINT, COL_MINT_SOFT, "rgba(0, 229, 153, 0.45)")
            )
            self.lbl_foot.setText(f"Connected Desktop Bridge · 127.0.0.1:{bridge_port}")
        else:
            self.lbl_bridge_pill.setText("● Standalone")
            self.lbl_bridge_pill.setStyleSheet(
                _badge_style(COL_TEXT_SEC, COL_TILE_BG, COL_CARD_BORDER)
            )
            self.lbl_foot.setText(f"Desktop Bridge offline · port {bridge_port}")


def _render_preview_blocks(
    list_widget: QListWidget,
    prayers: dict[str, int],
    tasks: list[dict[str, Any]],
    day_type: str,
) -> None:
    """Populate a read-only preview QListWidget with solved blocks."""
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
        list_widget.addItem("No tasks in this profile yet.")
        return
    for blk in solved.blocks:
        mode = blk.get("mode", "prayer_window")
        badge = "Fixed" if mode == "fixed" else "Prayer"
        line = f"{fmt_min(blk['start'])} – {fmt_min(blk['end'])}   {blk['title']}   [{badge}]"
        item = QListWidgetItem(line)
        list_widget.addItem(item)


# ---------------------------------------------------------------------------
# 8. FirstRunWelcomeDialog (Onboarding Preset Picker)
# ---------------------------------------------------------------------------

class FirstRunWelcomeDialog(QDialog):
    """Nocturnal Emerald onboarding dialog for new installs."""

    def __init__(self, prayers: dict[str, int], parent: QWidget | None = None):
        super().__init__(parent)
        self._prayers = dict(prayers or {})
        self._presets = get_starter_presets()
        self._selected_preset_id = "balanced"
        self._selected_week_preset = "sun_thu"

        self.setWindowTitle(tr("welcome_title"))
        self.setMinimumSize(820, 560)
        self.setStyleSheet(
            f"""
            QDialog {{
                background-color: {COL_WINDOW_BG};
                color: {COL_TEXT};
            }}
            QFrame#welcomeHero {{
                background-color: {COL_SIDEBAR};
                border: 1px solid rgba(0, 229, 153, 0.25);
                border-radius: 14px;
            }}
            QFrame#welcomeCard {{
                background-color: {COL_CARD_BG};
                border: 1px solid {COL_CARD_BORDER};
                border-radius: 14px;
            }}
            QPushButton#weekBtn {{
                background-color: {COL_TILE_BG};
                color: {COL_TEXT_SEC};
                border: 1px solid {COL_CARD_BORDER};
                border-radius: 9px;
                padding: 8px 16px;
                font-weight: 700;
            }}
            QPushButton#weekBtn:checked {{
                background-color: {COL_JADE};
                border: 1.5px solid {COL_MINT};
                color: {COL_TEXT};
            }}
            QListWidget {{
                background-color: #131926;
                border: 1px solid {COL_CARD_BORDER};
                border-radius: 10px;
                padding: 4px;
                color: {COL_TEXT};
            }}
            QListWidget::item {{
                padding: 8px 10px;
                border-radius: 7px;
                margin-bottom: 3px;
            }}
            QListWidget::item:selected {{
                background-color: {COL_JADE};
                border: 1px solid {COL_MINT};
                color: {COL_TEXT};
            }}
            """
        )

        root = QVBoxLayout(self)
        root.setContentsMargins(18, 16, 18, 16)
        root.setSpacing(14)

        # Emerald Hero Header
        hero = QFrame()
        hero.setObjectName("welcomeHero")
        hl = QHBoxLayout(hero)
        hl.setContentsMargins(18, 14, 18, 14)
        hl.setSpacing(14)
        emblem = QLabel()
        emblem.setPixmap(render_svg_pixmap(MIQAT_APP_ICON_SVG, 44))
        hl.addWidget(emblem)
        hcol = QVBoxLayout()
        hcol.setSpacing(3)
        title = QLabel(tr("welcome_title"))
        title.setStyleSheet(f"color: {COL_GOLD}; font-size: 20px; font-weight: 800;")
        sub = QLabel(tr("welcome_subtitle"))
        sub.setWordWrap(True)
        sub.setStyleSheet(f"color: {COL_TEXT}; font-size: 12.5px;")
        hcol.addWidget(title)
        hcol.addWidget(sub)
        hl.addLayout(hcol, 1)
        root.addWidget(hero)

        # Step 1: Work Week
        week_card = QFrame()
        week_card.setObjectName("welcomeCard")
        wl = QHBoxLayout(week_card)
        wl.setContentsMargins(16, 12, 16, 12)
        wl.setSpacing(10)
        wl_lbl = QLabel(tr("welcome_step_week"))
        wl_lbl.setStyleSheet(f"color: {COL_TEXT}; font-weight: 700; font-size: 13px;")
        wl.addWidget(wl_lbl)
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

        # Step 2: Preset Picker + Live 3-Day Preview
        cols = QHBoxLayout()
        cols.setSpacing(12)

        left = QFrame()
        left.setObjectName("welcomeCard")
        ll = QVBoxLayout(left)
        ll.setContentsMargins(14, 12, 14, 12)
        ll.setSpacing(8)
        ll_lbl = QLabel(tr("welcome_step_preset"))
        ll_lbl.setStyleSheet(f"color: {COL_TEXT}; font-weight: 700; font-size: 13px;")
        ll.addWidget(ll_lbl)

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
        self.lbl_preset_desc.setStyleSheet(f"color: {COL_TEXT_SEC}; font-size: 11.5px;")
        ll.addWidget(self.lbl_preset_desc)
        cols.addWidget(left, 4)

        right = QFrame()
        right.setObjectName("welcomeCard")
        rl = QVBoxLayout(right)
        rl.setContentsMargins(14, 12, 14, 12)
        rl.setSpacing(8)
        rl_lbl = QLabel(tr("welcome_preview"))
        rl_lbl.setStyleSheet(f"color: {COL_MINT}; font-weight: 700; font-size: 13px;")
        rl.addWidget(rl_lbl)

        self.preview_tabs = QTabWidget()
        self._preview_lists: dict[str, QListWidget] = {}
        for dt in DAY_TYPES:
            lw = QListWidget()
            lw.setSelectionMode(QListWidget.SelectionMode.NoSelection)
            self._preview_lists[dt] = lw
            self.preview_tabs.addTab(lw, _day_type_tab_label(dt))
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

        self._refresh_preview()

    def _on_preset_row_changed(self, row: int) -> None:
        item = self.list_presets.item(row)
        if item is not None:
            self._selected_preset_id = str(item.data(Qt.ItemDataRole.UserRole) or "balanced")
        self._refresh_preview()

    def _refresh_preview(self) -> None:
        preset = self.selected_preset()
        self.lbl_preset_desc.setText(str(preset.get("description") or ""))
        profiles = preset.get("day_profiles", {})
        for dt in DAY_TYPES:
            _render_preview_blocks(self._preview_lists[dt], self._prayers, profiles.get(dt, []), dt)

    def selected_work_week_preset(self) -> str:
        return self._selected_week_preset

    def selected_work_days(self) -> list[int]:
        return list(WORK_WEEK_PRESETS.get(self._selected_week_preset, WORK_WEEK_PRESETS["sun_thu"]))

    def selected_preset(self) -> dict[str, Any]:
        preset = get_starter_preset(self._selected_preset_id)
        if preset is not None:
            return preset
        balanced = get_starter_preset("balanced")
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
        self.setStyleSheet(
            f"""
            QDialog {{
                background-color: {COL_WINDOW_BG};
                color: {COL_TEXT};
            }}
            QFrame#presetCard {{
                background-color: {COL_CARD_BG};
                border: 1px solid {COL_CARD_BORDER};
                border-radius: 14px;
            }}
            QListWidget {{
                background-color: #131926;
                border: 1px solid {COL_CARD_BORDER};
                border-radius: 9px;
                padding: 4px;
                color: {COL_TEXT};
            }}
            QListWidget::item {{
                padding: 7px 9px;
                border-radius: 6px;
                margin-bottom: 2px;
            }}
            QListWidget::item:selected {{
                background-color: {COL_JADE};
                border: 1px solid {COL_MINT};
                color: {COL_TEXT};
            }}
            """
        )

        root = QVBoxLayout(self)
        root.setContentsMargins(16, 14, 16, 14)
        root.setSpacing(12)

        hdr = QLabel(tr("presets_title"))
        hdr.setStyleSheet(f"color: {COL_GOLD}; font-size: 17px; font-weight: 800;")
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

        self.preview_tabs = QTabWidget()
        self._preview_lists: dict[str, QListWidget] = {}
        for dt in DAY_TYPES:
            lw = QListWidget()
            lw.setSelectionMode(QListWidget.SelectionMode.NoSelection)
            self._preview_lists[dt] = lw
            self.preview_tabs.addTab(lw, _day_type_tab_label(dt))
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
        for idx, dname in enumerate(DAY_NAMES):
            label = f"{dname} (Jumu'ah)" if idx == 4 else dname
            cb = QCheckBox(label)
            if idx == 4:
                cb.setEnabled(False)
                cb.setToolTip(tr("work_week_friday_note"))
            else:
                cb.toggled.connect(self._on_work_day_toggled)
            self._wk_checks[idx] = cb
            cb_row.addWidget(cb)
        cb_row.addStretch()
        wl.addLayout(cb_row)

        note = QLabel(tr("work_week_friday_note"))
        note.setStyleSheet(f"color: {COL_TEXT_MUTED}; font-size: 11px;")
        wl.addWidget(note)
        root.addWidget(wk_card)

        close_row = QHBoxLayout()
        close_row.addStretch()
        btn_close = QPushButton("Close")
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
        for preset in get_starter_presets():
            item = QListWidgetItem(_preset_display_name(preset))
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
        sc = self._data.get("schedule_config", {})
        wd_set = set(sc.get("work_days", WORK_WEEK_PRESETS["sun_thu"]))
        for idx, cb in self._wk_checks.items():
            cb.blockSignals(True)
            cb.setChecked(idx in wd_set if idx != 4 else False)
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
        days = [idx for idx, cb in self._wk_checks.items() if idx != 4 and cb.isChecked()]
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
        preset = get_starter_preset(pid)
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
            f"Replace your Work Days, Friday, and Days Off profiles with '{_preset_display_name(self._selected_preset)}'?\n\nYour history, notes, streaks, and guard settings are preserved.",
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
        name, ok = QInputDialog.getText(self, tr("presets_save_current"), "Preset name:")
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
        QMessageBox.information(self, "Exported", f"Preset saved to {path}")

    def _import_preset(self) -> None:
        path, _ = QFileDialog.getOpenFileName(self, tr("presets_import"), str(Path.home()), "JSON (*.json)")
        if not path:
            return
        try:
            preset = import_preset_json(Path(path).read_text(encoding="utf-8"))
        except Exception as exc:
            QMessageBox.warning(self, "Import Failed", str(exc))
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
        QMessageBox.information(self, "Imported", f"Imported preset '{preset['name']}'.")


__all__ = [
    "RecommendationBanner",
    "CollisionBanner",
    "DayTypeBar",
    "TaskEditorDialog",
    "FirstRunWelcomeDialog",
    "PresetsManagerDialog",
    "PrayerTimelineWidget",
    "CelestialPrayerArcWidget",
    "CalmGateBentoCard",
    "GameGuardBentoCard",
    "ShortsRegulatorBentoCard",
]
