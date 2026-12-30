"""Visual Prayer-Anchored Timeline, Season Preview, Task CRUD Dialog & Banners.

PyQt6 UI components designed to plug into AmmanScheduleApp using the contract
exported by ``scheduler_engine``.
"""

from __future__ import annotations

import uuid
from datetime import date, timedelta

from PyQt6.QtCore import Qt, QTime, QTimer, pyqtSignal
from PyQt6.QtGui import QColor
from PyQt6.QtWidgets import (
    QButtonGroup,
    QCheckBox,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QFormLayout,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMessageBox,
    QProgressBar,
    QPushButton,
    QRadioButton,
    QScrollArea,
    QSizePolicy,
    QSlider,
    QSpinBox,
    QStackedWidget,
    QTimeEdit,
    QVBoxLayout,
    QWidget,
)

from i18n import tr, tr_prayer
from scheduler_engine import (
    ANCHOR_OPTIONS,
    CATEGORIES,
    DAY_NAMES,
    PRAYERS,
    PRAYER_WINDOWS,
    CollisionWarning,
    Recommendation,
    SolvedDay,
    fmt_min,
    format_hhmm,
    parse_hhmm,
)

# ---------------------------------------------------------------------------
# Palette & Visual Constants (matches amman-schedule.py dark theme)
# ---------------------------------------------------------------------------

COL_BG = "#11151c"
COL_RULER = "#0d1118"
COL_BAND_ALT = "#141a24"
COL_CARD = "#181f2c"
COL_ACTIVE = "#1a2639"
COL_BORDER = "#253042"
COL_GRID_HR = "#1e2838"
COL_GRID_HALF = "#171f2c"
COL_PRIMARY = "#38bdf8"
COL_CYAN_NOW = "#22d3ee"
COL_ACCENT = "#10b981"
COL_WARN = "#f59e0b"
COL_DANGER = "#ef4444"
COL_BEDTIME = "#818cf8"
COL_TEXT = "#e5e9f0"
COL_MUTED = "#94a3b8"

CATEGORY_COLORS: dict[str, str] = {
    "prayer": "#10b981",
    "uni": "#38bdf8",
    "work": "#8b5cf6",
    "routine": "#06b6d4",
    "rest": "#64748b",
    "family": "#f59e0b",
    "game": "#ec4899",
    "reading": "#a78bfa",
    "custom": "#94a3b8",
}

PRAYER_COLORS: dict[str, str] = {
    "Fajr": "#38bdf8",
    "Sunrise": "#f59e0b",
    "Dhuhr": "#eab308",
    "Asr": "#fb923c",
    "Maghrib": "#f43f5e",
    "Isha": "#818cf8",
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
    "sprechcard",
    "uni_study",
    "reading",
    "sleep_rl",
]


def _format_slot_range(slot: tuple[int, int]) -> str:
    return f"{fmt_min(slot[0])} – {fmt_min(slot[1])}"


def _doy_to_date(year: int, doy: int) -> date:
    """Convert 1-based day-of-year (1..365) to a date within ``year``."""
    doy = max(1, min(365, int(doy)))
    return date(year, 1, 1) + timedelta(days=doy - 1)


def _format_season_label(d: date) -> str:
    if (d.month, d.day) == (6, 21):
        base = "Jun 21 — Summer Solstice"
    elif (d.month, d.day) == (12, 21):
        base = "Dec 21 — Winter Solstice"
    elif (d.month, d.day) == (3, 21):
        base = "Mar 21 — Spring Equinox"
    else:
        base = d.strftime("%a, %b %d")
    if d == date.today():
        base += " (Today)"
    return base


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
# 3. SeasonPreviewBar
# ---------------------------------------------------------------------------

class SeasonPreviewBar(QWidget):
    """Quick seasonal date toggles paired with a debounced 365-day preview slider."""

    date_selected = pyqtSignal(object)  # emits datetime.date

    def __init__(self, initial_date: date | None = None, parent: QWidget | None = None):
        super().__init__(parent)
        self._current_date = initial_date or date.today()
        self._year = self._current_date.year
        self._pending_date: date | None = None

        self._debounce_timer = QTimer(self)
        self._debounce_timer.setSingleShot(True)
        self._debounce_timer.setInterval(120)
        self._debounce_timer.timeout.connect(self._flush_pending_date)

        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)

        outer = QFrame()
        outer.setObjectName("seasonBar")
        outer.setStyleSheet(
            f"""
            QFrame#seasonBar {{
                background-color: {COL_CARD};
                border: 1px solid {COL_BORDER};
                border-radius: 8px;
            }}
            QLabel {{
                background: transparent;
                border: none;
            }}
            QPushButton#seasonBtn {{
                background-color: #1e2736;
                border: 1px solid #2c3a50;
                color: {COL_TEXT};
                border-radius: 6px;
                padding: 3px 9px;
                font-size: 11.5px;
                font-weight: 600;
            }}
            QPushButton#seasonBtn:hover {{
                background-color: #27344a;
                border-color: #3c4f6b;
            }}
            QPushButton#seasonBtn:checked {{
                background-color: #0e3a56;
                border: 1px solid {COL_PRIMARY};
                color: {COL_PRIMARY};
            }}
            QSlider::groove:horizontal {{
                height: 5px;
                background: #0f141d;
                border: 1px solid #29364d;
                border-radius: 3px;
            }}
            QSlider::sub-page:horizontal {{
                background: #0284c7;
                border-radius: 3px;
            }}
            QSlider::handle:horizontal {{
                background: {COL_PRIMARY};
                border: 2px solid #0f172a;
                width: 13px;
                margin: -5px 0;
                border-radius: 7px;
            }}
            """
        )

        main = QHBoxLayout(self)
        main.setContentsMargins(0, 0, 0, 0)
        main.addWidget(outer)

        row = QHBoxLayout(outer)
        row.setContentsMargins(8, 5, 10, 5)
        row.setSpacing(6)

        self._btn_today = QPushButton(tr("btn_today"))
        self._btn_winter = QPushButton(tr("season_winter"))
        self._btn_winter.setToolTip("Dec 21 — Winter Solstice")
        self._btn_spring = QPushButton(tr("season_spring"))
        self._btn_spring.setToolTip("Mar 21 — Spring Equinox")
        self._btn_summer = QPushButton(tr("season_summer"))
        self._btn_summer.setToolTip("Jun 21 — Summer Solstice")

        self._buttons = (
            ("today", self._btn_today),
            ("winter", self._btn_winter),
            ("spring", self._btn_spring),
            ("summer", self._btn_summer),
        )
        for key, btn in self._buttons:
            btn.setObjectName("seasonBtn")
            btn.setCheckable(True)
            btn.setCursor(Qt.CursorShape.PointingHandCursor)
            btn.clicked.connect(lambda _checked, k=key: self._on_preset_clicked(k))
            row.addWidget(btn)

        self._slider = QSlider(Qt.Orientation.Horizontal)
        self._slider.setRange(1, 365)
        self._slider.setMinimumWidth(120)
        self._slider.valueChanged.connect(self._on_slider_changed)
        self._slider.sliderReleased.connect(self._flush_pending_date)
        row.addWidget(self._slider, 1)

        self._lbl_date = QLabel("")
        self._lbl_date.setMinimumWidth(170)
        self._lbl_date.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        self._lbl_date.setStyleSheet(f"color: {COL_PRIMARY}; font-weight: 700; font-size: 12px;")
        row.addWidget(self._lbl_date)

        self.set_date(self._current_date)

    def set_date(self, d: date) -> None:
        """Sync slider, label, and active preset button without emitting signals."""
        self._debounce_timer.stop()
        self._pending_date = None
        self._current_date = d
        self._year = d.year
        doy = max(1, min(365, d.timetuple().tm_yday))

        self._slider.blockSignals(True)
        self._slider.setValue(doy)
        self._slider.blockSignals(False)

        self._lbl_date.setText(_format_season_label(d))
        self._sync_button_highlights(d)

    def _sync_button_highlights(self, d: date) -> None:
        active_key: str | None = None
        if d == date.today():
            active_key = "today"
        elif (d.month, d.day) == (12, 21):
            active_key = "winter"
        elif (d.month, d.day) == (3, 21):
            active_key = "spring"
        elif (d.month, d.day) == (6, 21):
            active_key = "summer"

        for key, btn in self._buttons:
            btn.blockSignals(True)
            btn.setChecked(key == active_key)
            btn.blockSignals(False)

    def _on_preset_clicked(self, key: str) -> None:
        self._debounce_timer.stop()
        self._pending_date = None
        if key == "today":
            target = date.today()
        elif key == "winter":
            target = date(self._year, 12, 21)
        elif key == "spring":
            target = date(self._year, 3, 21)
        else:
            target = date(self._year, 6, 21)
        self.set_date(target)
        self.date_selected.emit(target)

    def _on_slider_changed(self, doy: int) -> None:
        target = _doy_to_date(self._year, doy)
        self._current_date = target
        self._pending_date = target
        # Instant lightweight label & button feedback; heavy rebuild is debounced 120ms
        self._lbl_date.setText(_format_season_label(target))
        self._sync_button_highlights(target)
        self._debounce_timer.start()

    def _flush_pending_date(self) -> None:
        self._debounce_timer.stop()
        if self._pending_date is not None:
            target = self._pending_date
            self._pending_date = None
            self.date_selected.emit(target)


# ---------------------------------------------------------------------------
# 4. TaskEditorDialog
# ---------------------------------------------------------------------------

class TaskEditorDialog(QDialog):
    """Create or edit a dynamic prayer-anchored or fixed-time task."""

    def __init__(self, task: dict | None = None, parent: QWidget | None = None):
        super().__init__(parent)
        self._orig = dict(task) if task is not None else None
        is_edit = self._orig is not None
        self.setWindowTitle("Edit Task" if is_edit else "New Task")
        self.setMinimumWidth(520)

        self.setStyleSheet(
            f"""
            QDialog {{
                background-color: {COL_BG};
                color: {COL_TEXT};
            }}
            QLabel {{
                color: {COL_TEXT};
                background: transparent;
            }}
            QFrame#modePanel {{
                background-color: {COL_CARD};
                border: 1px solid {COL_BORDER};
                border-radius: 9px;
            }}
            QPushButton#segBtn {{
                background-color: #182030;
                border: 1px solid {COL_BORDER};
                color: {COL_MUTED};
                padding: 8px 14px;
                font-weight: 700;
                border-radius: 7px;
            }}
            QPushButton#segBtn:checked {{
                background-color: #0e3a56;
                border: 1.5px solid {COL_PRIMARY};
                color: {COL_PRIMARY};
            }}
            QPushButton#dayPill {{
                background-color: #182030;
                border: 1px solid {COL_BORDER};
                color: {COL_MUTED};
                padding: 5px 0px;
                border-radius: 7px;
                font-weight: 700;
                min-width: 46px;
            }}
            QPushButton#dayPill:checked {{
                background-color: #064e3b;
                border: 1.5px solid {COL_ACCENT};
                color: #ecfdf5;
            }}
            QPushButton#quickDayBtn {{
                background-color: #1e293b;
                border: 1px solid #334155;
                color: {COL_TEXT};
                padding: 3px 9px;
                border-radius: 6px;
                font-size: 11.5px;
            }}
            QPushButton#quickDayBtn:hover {{
                background-color: #293548;
            }}
            QTimeEdit {{
                background-color: #111620;
                color: #e2e8f0;
                border: 1px solid #2c384e;
                border-radius: 6px;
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

        # Basic fields
        form = QFormLayout()
        form.setSpacing(8)
        form.setLabelAlignment(Qt.AlignmentFlag.AlignRight)

        self._txt_title = QLineEdit()
        self._txt_title.setPlaceholderText("e.g. SprechCard Morning Sprint")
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

        # Days of week selector
        days_lbl = QLabel("Active Days:")
        days_lbl.setStyleSheet("font-weight: 600;")
        main.addWidget(days_lbl)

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
        main.addLayout(days_row)

        quick_row = QHBoxLayout()
        quick_row.setSpacing(6)
        for label, indices in (
            ("All", [0, 1, 2, 3, 4, 5, 6]),
            ("Mon & Wed", [0, 2]),
            ("Open Days", [1, 3, 4, 5, 6]),
        ):
            qb = QPushButton(label)
            qb.setObjectName("quickDayBtn")
            qb.setCursor(Qt.CursorShape.PointingHandCursor)
            qb.clicked.connect(lambda _c, idxs=indices: self._set_selected_days(idxs))
            quick_row.addWidget(qb)
        quick_row.addStretch()
        main.addLayout(quick_row)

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

    def __init__(self, label: str, time_min: int, color: str, icon: str = "🕌", parent: QWidget | None = None):
        super().__init__(parent)
        self.minute = int(time_min)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.setFixedHeight(24)

        row = QHBoxLayout(self)
        row.setContentsMargins(2, 2, 2, 2)
        row.setSpacing(8)

        line_l = QFrame()
        line_l.setFixedHeight(1)
        line_l.setStyleSheet(f"background-color: {_hex_rgba(color, 120)}; border: none;")
        line_l.setFixedWidth(18)
        row.addWidget(line_l)

        pill = QLabel(f"{icon} {label}  •  {fmt_min(self.minute)}")
        pill.setStyleSheet(
            f"color: {color}; background-color: {_hex_rgba(color, 34)}; "
            f"border: 1px solid {_hex_rgba(color, 150)}; border-radius: 10px; "
            "padding: 1px 9px; font-size: 11px; font-weight: 700;"
        )
        row.addWidget(pill)

        line_r = QFrame()
        line_r.setFixedHeight(1)
        line_r.setStyleSheet(f"background-color: {_hex_rgba(color, 95)}; border: none;")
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
        lbl.setStyleSheet(f"color: #64748b; font-size: 10.5px; font-weight: 600; background: transparent; border: none;")
        lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        row.addWidget(lbl, 1)


class _NowMarkerRow(QWidget):
    """Live current-time marker updated in place without rebuilding the list."""

    def __init__(self, now_min: int, parent: QWidget | None = None):
        super().__init__(parent)
        self.minute = int(now_min)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.setFixedHeight(20)

        row = QHBoxLayout(self)
        row.setContentsMargins(2, 0, 2, 0)
        row.setSpacing(6)

        dot = QLabel("●")
        dot.setStyleSheet(f"color: {COL_CYAN_NOW}; font-size: 11px; background: transparent; border: none;")
        row.addWidget(dot)

        self._lbl = QLabel("")
        self._lbl.setStyleSheet(
            f"color: #0e131b; background-color: {COL_CYAN_NOW}; border-radius: 8px; "
            "padding: 0px 7px; font-size: 10.5px; font-weight: 800;"
        )
        row.addWidget(self._lbl)

        line = QFrame()
        line.setFixedHeight(2)
        line.setStyleSheet(f"background-color: {COL_CYAN_NOW}; border: none;")
        row.addWidget(line, 1)

        self.set_minute(now_min)

    def set_minute(self, now_min: int) -> None:
        self.minute = int(now_min)
        if 0 <= self.minute < 1440:
            self._lbl.setText(f"NOW • {fmt_min(self.minute)}")
            self.setVisible(True)
        else:
            self.setVisible(False)


class _AdaptiveTaskCard(QFrame):
    """Layout-driven task card that resizes cleanly without clipping."""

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
        self._is_active = bool(is_active)
        self._compact = bool(compact)
        self._accent = CATEGORY_COLORS.get(str(blk.get("cat", "custom")), CATEGORY_COLORS["custom"])
        self._is_collision = bool(blk.get("collision", False))

        bid = str(blk["id"])
        self.setObjectName("adaptiveTaskCard")
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)

        root = QHBoxLayout(self)
        root.setContentsMargins(0, 0, 10, 0)
        root.setSpacing(10)

        # Left color accent bar
        self._accent_bar = QFrame()
        self._accent_bar.setFixedWidth(4)
        self._accent_bar.setStyleSheet(
            f"background-color: {COL_DANGER if self._is_collision else self._accent}; "
            "border-top-left-radius: 8px; border-bottom-left-radius: 8px; border: none;"
        )
        root.addWidget(self._accent_bar)

        # Time rail
        time_col = QVBoxLayout()
        time_col.setContentsMargins(0, 6 if not compact else 4, 0, 6 if not compact else 4)
        time_col.setSpacing(1)
        self._lbl_time = QLabel(f"{fmt_min(self._start)} – {fmt_min(self._end)}")
        self._lbl_time.setMinimumWidth(122)
        self._lbl_time.setStyleSheet(
            f"color: {COL_PRIMARY if not self._is_collision else '#fca5a5'}; "
            "font-size: 11.5px; font-weight: 700; background: transparent; border: none;"
        )
        time_col.addWidget(self._lbl_time)

        self._lbl_dur = QLabel(_fmt_duration(self._end - self._start))
        self._lbl_dur.setStyleSheet(
            f"color: {COL_MUTED}; font-size: 10.5px; font-weight: 600; background: transparent; border: none;"
        )
        time_col.addWidget(self._lbl_dur)
        root.addLayout(time_col)

        # Body column
        body = QVBoxLayout()
        body.setContentsMargins(0, 6 if not compact else 4, 0, 6 if not compact else 4)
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

        # Badges
        if self._is_collision:
            b_col = QLabel(tr("badge_overlap"))
            b_col.setStyleSheet(_badge_style("#fecaca", "#450a0a", COL_DANGER))
            top.addWidget(b_col)

        if blk.get("overridden"):
            b_ov = QLabel(tr("badge_today"))
            b_ov.setStyleSheet(_badge_style("#fde68a", "#3b2a08", COL_WARN))
            top.addWidget(b_ov)

        mode = blk.get("mode", "prayer_window")
        if mode in ("prayer_relative", "prayer_window"):
            b_mode = QLabel(tr("badge_prayer"))
            b_mode.setToolTip("Moves automatically with prayer times")
            b_mode.setStyleSheet(_badge_style("#a7f3d0", "#063b2d", COL_ACCENT))
            top.addWidget(b_mode)
        elif mode == "fixed":
            b_mode = QLabel(tr("badge_fixed"))
            b_mode.setToolTip("Pinned to an exact clock time")
            b_mode.setStyleSheet(_badge_style("#bae6fd", "#0c3550", COL_PRIMARY))
            top.addWidget(b_mode)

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
        lbl_desc.setStyleSheet(f"color: {COL_MUTED}; font-size: 11.5px; background: transparent; border: none;")
        dr.addWidget(lbl_desc, 1)

        note = QLineEdit(note_text)
        note.setObjectName("tlNote")
        note.setPlaceholderText(tr("ph_note"))
        note.setMinimumWidth(140)
        note.setMaximumWidth(280)
        note.setFixedHeight(23)
        note.textEdited.connect(lambda txt, tid=bid: self.note_edited.emit(tid, txt))
        dr.addWidget(note)

        self._detail_row.setVisible(not self._compact)
        body.addWidget(self._detail_row)

        # Slim active progress bar (only visible while block is active)
        self._active_bar = QProgressBar()
        self._active_bar.setRange(0, 100)
        self._active_bar.setTextVisible(False)
        self._active_bar.setFixedHeight(3)
        self._active_bar.setStyleSheet(
            f"QProgressBar {{ background: #1e293b; border: none; border-radius: 1px; }}"
            f"QProgressBar::chunk {{ background: {COL_CYAN_NOW}; border-radius: 1px; }}"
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
        color = COL_MUTED if is_done else COL_TEXT
        strike = "text-decoration: line-through;" if is_done else ""
        self._lbl_title.setStyleSheet(
            f"color: {color}; font-size: 13px; font-weight: 700; {strike} background: transparent; border: none;"
        )

    def set_compact(self, compact: bool) -> None:
        self._compact = bool(compact)
        self._lbl_dur.setVisible(not self._compact)
        self._detail_row.setVisible(not self._compact)

    def update_now(self, now_min: int) -> None:
        """Update active styling and inline progress bar in place."""
        active = self._start <= now_min < self._end
        self._is_active = active

        if self._is_collision:
            bg = "#2a1920" if active else "#22161c"
            border = COL_DANGER
            bw = "1.5px"
        elif active:
            bg = "#1a283d"
            border = COL_PRIMARY
            bw = "1.5px"
        else:
            bg = COL_CARD
            border = COL_BORDER
            bw = "1px"

        self.setStyleSheet(
            f"""
            QFrame#adaptiveTaskCard {{
                background-color: {bg};
                border: {bw} solid {border};
                border-radius: 8px;
            }}
            QPushButton#tlAction {{
                background-color: #1f2a3c;
                border: 1px solid #30415c;
                color: {COL_TEXT};
                border-radius: 5px;
                padding: 1px 7px;
                font-size: 11px;
                font-weight: 600;
            }}
            QPushButton#tlAction:hover {{
                background-color: #2b3a52;
                border-color: #4b6182;
            }}
            QPushButton#tlDelete {{
                background-color: #1f2a3c;
                border: 1px solid #30415c;
                color: {COL_TEXT};
                border-radius: 5px;
                padding: 0px;
                font-size: 11px;
            }}
            QPushButton#tlDelete:hover {{
                background-color: #451a1d;
                border-color: {COL_DANGER};
                color: #fca5a5;
            }}
            QLineEdit#tlNote {{
                background-color: #0e131b;
                border: 1px solid #263246;
                border-radius: 5px;
                padding: 2px 7px;
                font-size: 11.5px;
                color: {COL_TEXT};
            }}
            QLineEdit#tlNote:focus {{
                border-color: {COL_PRIMARY};
            }}
            """
        )

        if active and self._end > self._start:
            pct = int(100 * (now_min - self._start) / (self._end - self._start))
            self._active_bar.setValue(max(0, min(100, pct)))
            self._active_bar.setVisible(True)
        else:
            self._active_bar.setVisible(False)


class PrayerTimelineWidget(QWidget):
    """Tight, adaptive card-timeline anchored to Amman prayer times."""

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
                border: 1px solid {COL_BORDER};
                border-radius: 10px;
                background: {COL_BG};
            }}
            """
        )

        self._container = QWidget()
        self._container.setStyleSheet(f"background: {COL_BG};")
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
                icon = "☀" if name == "Sunrise" else "🕌"
                events.append((int(prayers[name]), 0, "prayer", (tr_prayer(name), int(prayers[name]), PRAYER_COLORS.get(name, COL_PRIMARY), icon)))

        if solved_day.bedtime is not None and 0 <= int(solved_day.bedtime) < 1440:
            events.append((int(solved_day.bedtime), 0, "prayer", (tr_prayer("Bedtime"), int(solved_day.bedtime), COL_BEDTIME, "🌙")))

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
                    label, pm, color, icon = payload  # type: ignore[misc]
                    w = _PrayerDividerRow(label, pm, color, icon=icon, parent=self._container)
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


__all__ = [
    "RecommendationBanner",
    "CollisionBanner",
    "SeasonPreviewBar",
    "TaskEditorDialog",
    "PrayerTimelineWidget",
]
