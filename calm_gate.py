#!/usr/bin/env python3
"""Miqat Calm Gate: soothing color-and-sound cognitive cool-down dialog.

Uses only Python stdlib and PyQt6.
  - Synthesizes & caches 7 warm pentatonic/wooden .wav tones
  - Stage 1: Breath Anchor (2 cycles, Inhale 4s / Hold 2s / Exhale 6s)
  - Stage 2: Slow Color-Tone Echo (3..7 levels, enforced slow playback)
  - Stage 3: Self-Control Checkpoint (Keep Guard On vs. 5s-delayed Unlock)
"""

from __future__ import annotations

import math
import random
import struct
import subprocess
import wave
from pathlib import Path

from PyQt6.QtCore import QPointF, Qt, QTimer
from PyQt6.QtGui import QColor, QFont, QPainter, QRadialGradient
from ui_theme import get_theme
from PyQt6.QtWidgets import (
    QDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)
from i18n import tr

RESULT_CANCEL = 0
RESULT_UNLOCK = 1
RESULT_KEPT_GUARD = 2

CALM_SOUNDS_DIR = Path.home() / ".local" / "share" / "miqat" / "calm_sounds"

# Low-stimulation calming pads + pentatonic bell frequencies
CALM_PADS: tuple[dict, ...] = (
    {"id": 0, "name": "Ocean Teal", "base": "#1f6f78", "glow": "#38b2ac", "freq": 261.63, "file": "pad_0_c4.wav"},
    {"id": 1, "name": "Sage Green", "base": "#2d6a4f", "glow": "#52b788", "freq": 293.66, "file": "pad_1_d4.wav"},
    {"id": 2, "name": "Twilight Indigo", "base": "#3b4c8b", "glow": "#6c83d6", "freq": 329.63, "file": "pad_2_e4.wav"},
    {"id": 3, "name": "Warm Amber", "base": "#9c6b30", "glow": "#e0a458", "freq": 392.00, "file": "pad_3_g4.wav"},
    {"id": 4, "name": "Dusty Plum", "base": "#6b4c7a", "glow": "#a97ec2", "freq": 440.00, "file": "pad_4_a4.wav"},
)

BREATH_INHALE_SEC = 4.0
BREATH_HOLD_SEC = 2.0
BREATH_EXHALE_SEC = 6.0
BREATH_CYCLE_SEC = BREATH_INHALE_SEC + BREATH_HOLD_SEC + BREATH_EXHALE_SEC
BREATH_CYCLES = 2

PLAYBACK_GLOW_MS = 700
PLAYBACK_GAP_MS = 250
CHECKPOINT_WAIT_SEC = 5


# ---------------------------------------------------------------------------
# Synthesized Calming Audio (stdlib wave + struct + math)
# ---------------------------------------------------------------------------

def _write_wav(path: Path, samples: list[float], sample_rate: int = 22050) -> None:
    frames = bytearray()
    for s in samples:
        clamped = max(-0.98, min(0.98, s))
        frames += struct.pack("<h", int(clamped * 32767))
    with wave.open(str(path), "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(sample_rate)
        wf.writeframes(frames)


def _synth_bell_tone(freq: float, duration: float = 1.4, sample_rate: int = 22050) -> list[float]:
    """Warm pentatonic bell/pad tone with cosine attack, long decay, and soft octave overtone."""
    total = int(duration * sample_rate)
    attack = max(1, int(0.06 * sample_rate))
    out: list[float] = []
    for i in range(total):
        t = i / sample_rate
        if i < attack:
            env = 0.5 * (1.0 - math.cos(math.pi * i / attack))
        else:
            progress = (i - attack) / max(1, total - attack)
            env = math.exp(-3.2 * progress) * (1.0 - progress * 0.15)
        fundamental = math.sin(2.0 * math.pi * freq * t)
        overtone = 0.18 * math.sin(2.0 * math.pi * (freq * 2.0) * t) * math.exp(-5.0 * t)
        sub = 0.10 * math.sin(2.0 * math.pi * (freq * 0.5) * t)
        out.append(0.38 * env * (fundamental + overtone + sub))
    return out


def _synth_wooden_reset(freq: float = 174.0, duration: float = 0.55, sample_rate: int = 22050) -> list[float]:
    """Gentle low wooden tone for calm resets (never a harsh buzzer)."""
    total = int(duration * sample_rate)
    attack = max(1, int(0.025 * sample_rate))
    out: list[float] = []
    for i in range(total):
        t = i / sample_rate
        if i < attack:
            env = 0.5 * (1.0 - math.cos(math.pi * i / attack))
        else:
            progress = (i - attack) / max(1, total - attack)
            env = math.exp(-5.5 * progress)
        tone = math.sin(2.0 * math.pi * freq * t) + 0.12 * math.sin(2.0 * math.pi * (freq * 1.5) * t)
        out.append(0.34 * env * tone)
    return out


def _synth_completion_chord(duration: float = 2.1, sample_rate: int = 22050) -> list[float]:
    """Soft arpeggiated warm chord chime (C4 + E4 + G4 + C5) for completion."""
    chord = ((261.63, 0.0), (329.63, 0.12), (392.00, 0.24), (523.25, 0.36))
    total = int(duration * sample_rate)
    buf = [0.0] * total
    for freq, delay in chord:
        start = int(delay * sample_rate)
        note_dur = max(0.3, duration - delay)
        note = _synth_bell_tone(freq, duration=note_dur, sample_rate=sample_rate)
        for idx, val in enumerate(note):
            pos = start + idx
            if pos < total:
                buf[pos] += val * 0.45
    return buf


def ensure_calm_sounds(sound_dir: Path | None = None) -> dict[str, Path]:
    """Generate and cache all 7 calming WAV tones; return key -> Path mapping."""
    target = Path(sound_dir) if sound_dir is not None else CALM_SOUNDS_DIR
    target.mkdir(parents=True, exist_ok=True)
    mapping: dict[str, Path] = {}

    for pad in CALM_PADS:
        p = target / pad["file"]
        if not p.is_file() or p.stat().st_size == 0:
            _write_wav(p, _synth_bell_tone(float(pad["freq"])))
        mapping[f"pad_{pad['id']}"] = p

    reset_path = target / "reset_174hz.wav"
    if not reset_path.is_file() or reset_path.stat().st_size == 0:
        _write_wav(reset_path, _synth_wooden_reset(174.0))
    mapping["reset"] = reset_path

    complete_path = target / "complete_chime.wav"
    if not complete_path.is_file() or complete_path.stat().st_size == 0:
        _write_wav(complete_path, _synth_completion_chord())
    mapping["complete"] = complete_path

    return mapping


def play_calm_sound(key: str, sound_paths: dict[str, Path], muted: bool = False) -> None:
    """Play a synthesized WAV tone asynchronously without blocking the UI."""
    if muted:
        return
    path = sound_paths.get(key)
    if path is None or not path.is_file():
        return
    p_str = str(path)
    for cmd in (["pw-play", p_str], ["paplay", p_str], ["aplay", "-q", p_str]):
        try:
            subprocess.Popen(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            return
        except FileNotFoundError:
            continue
        except Exception:
            return


# ---------------------------------------------------------------------------
# Stage 1: Animated Breathing Circle
# ---------------------------------------------------------------------------

class _BreathCanvas(QWidget):
    """Smooth glowing teal/indigo breathing circle (Inhale 4s, Hold 2s, Exhale 6s)."""

    def __init__(self, parent: QWidget | None = None):
        super().__init__(parent)
        self.setMinimumSize(320, 250)
        self._phase_label = tr("cg_inhale")
        self._phase_sec_left = int(BREATH_INHALE_SEC)
        self._cycle = 1
        self._total_cycles = BREATH_CYCLES
        self._scale = 0.45  # 0.42 (contracted) .. 0.92 (expanded)

    def set_state(self, elapsed_sec: float, total_cycles: int = BREATH_CYCLES) -> bool:
        """Update animation state from elapsed seconds. Return True when complete."""
        self._total_cycles = max(1, int(total_cycles))
        total_dur = self._total_cycles * BREATH_CYCLE_SEC
        if elapsed_sec >= total_dur:
            self._cycle = self._total_cycles
            self._phase_label = tr("cg_status_ready")
            self._phase_sec_left = 0
            self._scale = 0.55
            self.update()
            return True

        cycle_idx = int(elapsed_sec // BREATH_CYCLE_SEC)
        in_cycle = elapsed_sec % BREATH_CYCLE_SEC
        self._cycle = cycle_idx + 1

        if in_cycle < BREATH_INHALE_SEC:
            p = in_cycle / BREATH_INHALE_SEC
            eased = 0.5 * (1.0 - math.cos(math.pi * p))
            self._scale = 0.42 + 0.50 * eased
            self._phase_label = tr("cg_inhale")
            self._phase_sec_left = max(1, math.ceil(BREATH_INHALE_SEC - in_cycle))
        elif in_cycle < BREATH_INHALE_SEC + BREATH_HOLD_SEC:
            self._scale = 0.92
            self._phase_label = tr("cg_hold")
            self._phase_sec_left = max(1, math.ceil(BREATH_INHALE_SEC + BREATH_HOLD_SEC - in_cycle))
        else:
            ex = in_cycle - (BREATH_INHALE_SEC + BREATH_HOLD_SEC)
            p = ex / BREATH_EXHALE_SEC
            eased = 0.5 * (1.0 - math.cos(math.pi * p))
            self._scale = 0.92 - 0.50 * eased
            self._phase_label = tr("cg_exhale")
            self._phase_sec_left = max(1, math.ceil(BREATH_EXHALE_SEC - ex))

        self.update()
        return False

    def paintEvent(self, event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        w, h = self.width(), self.height()
        center = QPointF(w / 2.0, h / 2.0)
        max_r = min(w, h) * 0.44
        radius = max_r * self._scale

        t = get_theme()
        ac = QColor(t["accent"])
        pc = QColor(t["primary"])
        bgc = QColor(t["bg"])
        flc = QColor(t["floating_bg"])
        sbc = QColor(t["sidebar"])

        # Outer soft theme aura
        grad_outer = QRadialGradient(center, radius * 1.38)
        grad_outer.setColorAt(0.0, QColor(ac.red(), ac.green(), ac.blue(), 95))
        grad_outer.setColorAt(0.55, QColor(pc.red(), pc.green(), pc.blue(), 42))
        grad_outer.setColorAt(1.0, QColor(bgc.red(), bgc.green(), bgc.blue(), 0))
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(grad_outer)
        painter.drawEllipse(center, radius * 1.38, radius * 1.38)

        # Core glowing orb
        grad_core = QRadialGradient(center, radius)
        core_inner = flc.lighter(128) if not t["is_light"] else flc.lighter(108)
        core_outer = sbc if not t["sidebar_is_light"] else flc.darker(108)
        grad_core.setColorAt(0.0, core_inner)
        grad_core.setColorAt(0.65, flc)
        grad_core.setColorAt(1.0, core_outer)
        painter.setBrush(grad_core)
        painter.drawEllipse(center, radius, radius)

        # Crisp accent ring
        painter.setPen(QColor(ac.red(), ac.green(), ac.blue(), 190))
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.drawEllipse(center, radius, radius)

        # Centered label
        font_main = QFont(self.font())
        font_main.setPointSize(16)
        font_main.setBold(True)
        painter.setFont(font_main)
        painter.setPen(QColor(t["on_floating"]))
        painter.drawText(
            self.rect().adjusted(0, -18, 0, -10),
            Qt.AlignmentFlag.AlignCenter,
            self._phase_label,
        )

        font_sub = QFont(self.font())
        font_sub.setPointSize(11)
        painter.setFont(font_sub)
        sub_c = QColor(t["text_secondary"]) if t["is_light"] else QColor(t["on_floating"])
        if not t["is_light"]:
            sub_c.setAlpha(210)
        painter.setPen(sub_c)
        sub_txt = (
            tr("cg_breath_meta", sec=self._phase_sec_left, cur=self._cycle, total=self._total_cycles)
            if self._phase_sec_left > 0
            else tr("cg_moving_echo")
        )
        painter.drawText(
            self.rect().adjusted(0, 22, 0, 18),
            Qt.AlignmentFlag.AlignCenter,
            sub_txt,
        )
        painter.end()


# ---------------------------------------------------------------------------
# Calm Gate Dialog (3 Stages)
# ---------------------------------------------------------------------------

class CalmGateDialog(QDialog):
    """3-stage calming cool-down dialog required before disabling Content Guard."""

    def __init__(
        self,
        levels: int = 5,
        action_label: str = "disable protection",
        preview_mode: bool = False,
        sound_dir: Path | None = None,
        parent: QWidget | None = None,
    ):
        super().__init__(parent)
        self.total_levels = max(3, min(7, int(levels)))
        self.action_label = action_label
        self.preview_mode = preview_mode
        self._muted = False
        self._sound_paths = ensure_calm_sounds(sound_dir)

        self.current_level = 1
        self._sequence: list[int] = []
        self._input_pos = 0
        self._input_locked = True
        self._playback_idx = 0
        self._breath_elapsed = 0.0
        self._checkpoint_left = CHECKPOINT_WAIT_SEC
        self._pad_buttons: list[QPushButton] = []

        self.setWindowTitle(tr("cg_win_title"))
        self.setMinimumSize(540, 480)
        t = get_theme()
        self.setStyleSheet(
            f"""
            QDialog {{ background-color: {t["bg"]}; color: {t["text"]}; }}
            QLabel {{ background: transparent; border: none; color: {t["text"]}; }}
            QFrame#calmCard {{
                background-color: {t["card"]};
                border: 1px solid {t["border"]};
                border-radius: 14px;
            }}
            """
        )

        # Timers (stopped in done()/closeEvent())
        self._breath_timer = QTimer(self)
        self._breath_timer.setInterval(33)
        self._breath_timer.timeout.connect(self._on_breath_tick)

        self._playback_timer = QTimer(self)
        self._playback_timer.setSingleShot(True)
        self._playback_timer.timeout.connect(self._playback_step_on)

        self._playback_off_timer = QTimer(self)
        self._playback_off_timer.setSingleShot(True)
        self._playback_off_timer.timeout.connect(self._playback_step_off)

        self._pad_flash_timer = QTimer(self)
        self._pad_flash_timer.setSingleShot(True)
        self._pad_flash_timer.timeout.connect(self._clear_all_pad_glow)

        self._checkpoint_timer = QTimer(self)
        self._checkpoint_timer.setInterval(1000)
        self._checkpoint_timer.timeout.connect(self._on_checkpoint_tick)

        self._build_ui()
        self._breath_timer.start()

    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(20, 16, 20, 16)
        root.setSpacing(12)

        # Top header + mute toggle
        hdr = QHBoxLayout()
        t = get_theme()
        title = QLabel(tr("cg_title_preview") if self.preview_mode else tr("cg_title_cooldown"))
        title.setStyleSheet(f"font-size: 16px; font-weight: 800; color: {t['text']};")
        self.btn_mute = QPushButton(tr("cg_sound_on"))
        self.btn_mute.setFixedHeight(28)
        self.btn_mute.setStyleSheet(
            f"QPushButton {{ background: {t['surface']}; border: 1px solid {t['border_strong']}; color: {t['text_secondary']}; "
            f"border-radius: 7px; padding: 2px 10px; font-size: 12px; font-weight: 600; }}"
            f"QPushButton:hover {{ background: {t['hover_bg']}; color: {t['text']}; }}"
        )
        self.btn_mute.clicked.connect(self._toggle_mute)
        hdr.addWidget(title)
        hdr.addStretch()
        hdr.addWidget(self.btn_mute)
        root.addLayout(hdr)

        self.stack = QStackedWidget()
        root.addWidget(self.stack, 1)

        # Stage 1: Breath Anchor
        p1 = QFrame()
        p1.setObjectName("calmCard")
        l1 = QVBoxLayout(p1)
        l1.setContentsMargins(18, 16, 18, 16)
        l1.setSpacing(8)
        b_intro = QLabel(tr("cg_intro", action=self.action_label))
        b_intro.setAlignment(Qt.AlignmentFlag.AlignCenter)
        b_intro.setWordWrap(True)
        b_intro.setStyleSheet(f"color: {t['text_secondary']}; font-size: 13px;")
        l1.addWidget(b_intro)
        self._breath_canvas = _BreathCanvas()
        l1.addWidget(self._breath_canvas, 1)
        self.stack.addWidget(p1)

        # Stage 2: Slow Color-Tone Echo
        p2 = QFrame()
        p2.setObjectName("calmCard")
        l2 = QVBoxLayout(p2)
        l2.setContentsMargins(18, 16, 18, 16)
        l2.setSpacing(12)

        self.lbl_level = QLabel(tr("cg_level", cur=1, total=self.total_levels))
        self.lbl_level.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.lbl_level.setStyleSheet(f"color: {t['primary']}; font-size: 14px; font-weight: 700;")
        l2.addWidget(self.lbl_level)

        self.lbl_dots = QLabel("")
        self.lbl_dots.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.lbl_dots.setStyleSheet(f"color: {t['accent']}; font-size: 16px; letter-spacing: 6px;")
        l2.addWidget(self.lbl_dots)

        self.lbl_echo_status = QLabel(tr("cg_watch_listen"))
        self.lbl_echo_status.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.lbl_echo_status.setWordWrap(True)
        self.lbl_echo_status.setStyleSheet(f"color: {t['text_secondary']}; font-size: 13px;")
        l2.addWidget(self.lbl_echo_status)

        # 5 large rounded pads (3 top, 2 bottom centered)
        row_top = QHBoxLayout()
        row_top.setSpacing(14)
        row_bot = QHBoxLayout()
        row_bot.setSpacing(14)
        row_bot.addStretch(1)

        for pad in CALM_PADS:
            pid = int(pad["id"])
            btn = QPushButton(tr(f"cg_pad_{pid}"))
            btn.clicked.connect(lambda _c, idx=pid: self._on_pad_clicked(idx))
            self._pad_buttons.append(btn)
            self._style_pad(pid, glowing=False)
            if pid < 3:
                row_top.addWidget(btn, 1)
            else:
                row_bot.addWidget(btn, 2)
        row_bot.addStretch(1)

        l2.addStretch(1)
        l2.addLayout(row_top)
        l2.addLayout(row_bot)
        l2.addStretch(1)
        self.stack.addWidget(p2)

        # Stage 3: Self-Control Checkpoint
        p3 = QFrame()
        p3.setObjectName("calmCard")
        l3 = QVBoxLayout(p3)
        l3.setContentsMargins(24, 28, 24, 24)
        l3.setSpacing(16)
        l3.addStretch(1)

        done_icon = QLabel("🌿")
        done_icon.setAlignment(Qt.AlignmentFlag.AlignCenter)
        done_icon.setStyleSheet("font-size: 40px;")
        l3.addWidget(done_icon)

        self.lbl_clear = QLabel(tr("cg_mind_clear"))
        self.lbl_clear.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.lbl_clear.setWordWrap(True)
        self.lbl_clear.setStyleSheet(f"font-size: 18px; font-weight: 800; color: {t['text']};")
        l3.addWidget(self.lbl_clear)

        sub = QLabel(tr("cg_checkpoint_sub"))
        sub.setAlignment(Qt.AlignmentFlag.AlignCenter)
        sub.setWordWrap(True)
        sub.setStyleSheet(f"color: {t['text_secondary']}; font-size: 13px;")
        l3.addWidget(sub)

        self.btn_keep_guard = QPushButton(tr("cg_keep_guard"))
        self.btn_keep_guard.setMinimumHeight(48)
        self.btn_keep_guard.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_keep_guard.setStyleSheet(
            "QPushButton { background-color: #059669; border: 1.5px solid #10b981; "
            "color: #ffffff; border-radius: 10px; font-size: 15px; font-weight: 800; padding: 8px 18px; }"
            "QPushButton:hover { background-color: #047857; }"
        )
        self.btn_keep_guard.clicked.connect(lambda: self.done(RESULT_KEPT_GUARD))
        l3.addWidget(self.btn_keep_guard)

        unlock_row = QHBoxLayout()
        unlock_row.addStretch()
        self.btn_proceed_unlock = QPushButton(f"{tr('cg_proceed_unlock')} ({CHECKPOINT_WAIT_SEC}s)")
        self.btn_proceed_unlock.setEnabled(False)
        self.btn_proceed_unlock.setStyleSheet(
            f"QPushButton {{ background-color: {t['surface']}; border: 1px solid {t['border_strong']}; "
            f"color: {t['text_secondary']}; border-radius: 7px; font-size: 12px; padding: 5px 14px; }}"
            f"QPushButton:hover:enabled {{ background-color: {t['hover_bg']}; color: {t['text']}; }}"
            f"QPushButton:disabled {{ color: {t['text_muted']}; }}"
        )
        self.btn_proceed_unlock.clicked.connect(lambda: self.done(RESULT_UNLOCK))
        unlock_row.addWidget(self.btn_proceed_unlock)
        unlock_row.addStretch()
        l3.addLayout(unlock_row)

        l3.addStretch(1)
        self.stack.addWidget(p3)

        # Bottom cancel link (always keeps guard active)
        foot = QHBoxLayout()
        foot.addStretch()
        btn_cancel = QPushButton(tr("cg_cancel_keep"))
        btn_cancel.setStyleSheet(
            f"QPushButton {{ background: transparent; border: none; color: {t['text_muted']}; font-size: 12px; }}"
            f"QPushButton:hover {{ color: {t['text']}; }}"
        )
        btn_cancel.clicked.connect(self.reject)
        foot.addWidget(btn_cancel)
        foot.addStretch()
        root.addLayout(foot)

    def set_muted(self, muted: bool) -> None:
        self._muted = bool(muted)
        self.btn_mute.setText(tr("cg_muted") if self._muted else tr("cg_sound_on"))

    def _toggle_mute(self) -> None:
        self.set_muted(not self._muted)

    def _style_pad(self, pad_id: int, glowing: bool) -> None:
        pad = CALM_PADS[pad_id]
        bg = pad["glow"] if glowing else pad["base"]
        border = "#f8fafc" if glowing else "rgba(255, 255, 255, 0.14)"
        bw = "2.5px" if glowing else "1px"
        text_col = "#0e131b" if glowing else "#eef6f5"
        self._pad_buttons[pad_id].setStyleSheet(
            f"QPushButton {{ background-color: {bg}; border: {bw} solid {border}; "
            f"border-radius: 16px; color: {text_col}; font-size: 13px; font-weight: 700; }}"
            f"QPushButton:hover {{ border-color: {pad['glow']}; }}"
        )

    def _clear_all_pad_glow(self) -> None:
        for i in range(len(self._pad_buttons)):
            self._style_pad(i, glowing=False)

    # -- Stage 1 -> Stage 2 --

    def _on_breath_tick(self) -> None:
        self._breath_elapsed += 0.033
        if self._breath_canvas.set_state(self._breath_elapsed, BREATH_CYCLES):
            self._breath_timer.stop()
            self.start_echo_stage()

    def start_echo_stage(self) -> None:
        """Transition immediately into Stage 2 (Color-Tone Echo)."""
        self._breath_timer.stop()
        self.current_level = 1
        self.stack.setCurrentIndex(1)
        self._start_level(self.current_level, autoplay=True)

    def _generate_sequence(self, length: int) -> list[int]:
        seq: list[int] = []
        for _ in range(length):
            choices = [0, 1, 2, 3, 4]
            if seq and len(choices) > 1:
                # Gently reduce triple repeats while keeping randomness
                if len(seq) >= 2 and seq[-1] == seq[-2]:
                    choices.remove(seq[-1])
            seq.append(random.choice(choices))
        return seq

    def _update_level_dots(self) -> None:
        self.lbl_level.setText(tr("cg_level", cur=self.current_level, total=self.total_levels))
        dots = [
            "●" if i < self.current_level else "○"
            for i in range(1, self.total_levels + 1)
        ]
        if self.current_level > 1:
            dots[self.current_level - 1] = "◉"
        else:
            dots[0] = "◉"
        self.lbl_dots.setText(" ".join(dots))

    def _start_level(self, level: int, autoplay: bool = True) -> None:
        self.current_level = level
        seq_len = level + 2  # L1=3, L2=4, L3=5, L4=6, L5=7
        self._sequence = self._generate_sequence(seq_len)
        self._input_pos = 0
        self._update_level_dots()
        if autoplay:
            self._begin_playback(tr("cg_watch_listen"))

    def _begin_playback(self, message: str | None = None) -> None:
        self._clear_all_pad_glow()
        self._input_locked = True
        self._playback_idx = 0
        self._input_pos = 0
        t = get_theme()
        self.lbl_echo_status.setStyleSheet(f"color: {t['text_secondary']}; font-size: 13px;")
        self.lbl_echo_status.setText(message or tr("cg_watch_listen"))
        self._playback_timer.start(450)

    def _playback_step_on(self) -> None:
        if self._playback_idx >= len(self._sequence):
            self._input_locked = False
            t = get_theme()
            self.lbl_echo_status.setStyleSheet(f"color: {t['ok_text']}; font-size: 13px; font-weight: 700;")
            self.lbl_echo_status.setText(tr("cg_your_turn", count=len(self._sequence)))
            return
        pad_id = self._sequence[self._playback_idx]
        self._style_pad(pad_id, glowing=True)
        play_calm_sound(f"pad_{pad_id}", self._sound_paths, muted=self._muted)
        self._playback_off_timer.start(PLAYBACK_GLOW_MS)

    def _playback_step_off(self) -> None:
        self._clear_all_pad_glow()
        self._playback_idx += 1
        self._playback_timer.start(PLAYBACK_GAP_MS)

    def _on_pad_clicked(self, pad_id: int) -> None:
        if self._input_locked or self.stack.currentIndex() != 1:
            return
        self._clear_all_pad_glow()
        self._style_pad(pad_id, glowing=True)
        play_calm_sound(f"pad_{pad_id}", self._sound_paths, muted=self._muted)
        self._pad_flash_timer.start(260)
        self.handle_pad_input(pad_id)

    def handle_pad_input(self, pad_id: int, autoplay_next: bool = True) -> str:
        """Validate a user pad tap. Returns 'correct', 'level_up', 'complete', or 'wrong'."""
        if not self._sequence or self._input_pos >= len(self._sequence):
            return "ignored"
        expected = self._sequence[self._input_pos]
        if pad_id != expected:
            self._input_pos = 0
            self._input_locked = True
            play_calm_sound("reset", self._sound_paths, muted=self._muted)
            t = get_theme()
            self.lbl_echo_status.setStyleSheet(f"color: {t['warning_text']}; font-size: 13px; font-weight: 600;")
            self.lbl_echo_status.setText(tr("cg_try_again"))
            if autoplay_next:
                self._playback_idx = 0
                self._playback_timer.start(950)
            return "wrong"

        self._input_pos += 1
        if self._input_pos < len(self._sequence):
            return "correct"

        if self.current_level >= self.total_levels:
            play_calm_sound("complete", self._sound_paths, muted=self._muted)
            self.enter_checkpoint_stage()
            return "complete"

        next_lvl = self.current_level + 1
        self._input_locked = True
        self._start_level(next_lvl, autoplay=autoplay_next)
        return "level_up"

    # -- Stage 3: Self-Control Checkpoint --

    def enter_checkpoint_stage(self) -> None:
        """Transition into Stage 3 with 5-second quiet wait before Unlock enables."""
        self._stop_all_timers()
        self.stack.setCurrentIndex(2)
        self._checkpoint_left = CHECKPOINT_WAIT_SEC
        label = tr("cg_close_preview") if self.preview_mode else tr("cg_proceed_unlock")
        self.btn_proceed_unlock.setEnabled(False)
        self.btn_proceed_unlock.setText(f"{label} ({self._checkpoint_left}s)")
        self._checkpoint_timer.start()

    def _on_checkpoint_tick(self) -> None:
        self._checkpoint_left -= 1
        label = tr("cg_close_preview") if self.preview_mode else tr("cg_proceed_unlock")
        if self._checkpoint_left <= 0:
            self._checkpoint_timer.stop()
            self.btn_proceed_unlock.setText(label)
            self.btn_proceed_unlock.setEnabled(True)
        else:
            self.btn_proceed_unlock.setText(f"{label} ({self._checkpoint_left}s)")

    # -- Lifecycle --

    def _stop_all_timers(self) -> None:
        for t in (
            self._breath_timer,
            self._playback_timer,
            self._playback_off_timer,
            self._pad_flash_timer,
            self._checkpoint_timer,
        ):
            t.stop()

    def done(self, result: int) -> None:
        self._stop_all_timers()
        super().done(result)

    def closeEvent(self, event) -> None:
        self._stop_all_timers()
        super().closeEvent(event)


__all__ = [
    "RESULT_CANCEL",
    "RESULT_UNLOCK",
    "RESULT_KEPT_GUARD",
    "CALM_SOUNDS_DIR",
    "CALM_PADS",
    "ensure_calm_sounds",
    "play_calm_sound",
    "CalmGateDialog",
]
