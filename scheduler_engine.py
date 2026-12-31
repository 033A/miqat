"""Dynamic Task & Recommendation Engine for Miqat.

Stdlib-only scheduler that solves daily blocks around prayer times, detects
collisions and unplaced window tasks, and generates actionable schedule
recommendations (prayer splits, late-night drift, dead gaps).
"""

from __future__ import annotations

import copy
import json
import re
import uuid
from dataclasses import dataclass
from datetime import date
from typing import Any

# ---------------------------------------------------------------------------
# Public Constants
# ---------------------------------------------------------------------------

PRAYERS: tuple[str, ...] = ("Fajr", "Sunrise", "Dhuhr", "Asr", "Maghrib", "Isha")
ADHAN_PRAYERS: tuple[str, ...] = ("Fajr", "Dhuhr", "Asr", "Maghrib", "Isha")
ANCHOR_OPTIONS: tuple[str, ...] = (
    "Fajr",
    "Sunrise",
    "Dhuhr",
    "Asr",
    "Maghrib",
    "Isha",
    "Bedtime",
)
PRAYER_WINDOWS: list[tuple[str, str]] = [
    ("fajr_to_dhuhr", "Fajr → Dhuhr"),
    ("sunrise_to_dhuhr", "Sunrise → Dhuhr"),
    ("dhuhr_to_asr", "Dhuhr → Asr"),
    ("asr_to_maghrib", "Asr → Maghrib"),
    ("maghrib_to_isha", "Maghrib → Isha"),
    ("after_isha", "After Isha (until Bedtime)"),
]
CATEGORIES: tuple[str, ...] = (
    "prayer",
    "uni",
    "work",
    "routine",
    "rest",
    "family",
    "game",
    "reading",
    "custom",
)
DAY_NAMES: tuple[str, ...] = ("Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun")
DAY_TYPES: tuple[str, ...] = ("work_day", "friday", "day_off")
DAY_TYPE_LABELS: dict[str, str] = {
    "work_day": "Work Day",
    "friday": "Friday (Jumu'ah)",
    "day_off": "Day Off",
}
WORK_WEEK_PRESETS: dict[str, list[int]] = {
    "sun_thu": [6, 0, 1, 2, 3],
    "mon_fri": [0, 1, 2, 3, 4],
}
PRESET_FORMAT = "miqat-schedule-preset"
PRESET_SCHEMA_VERSION = 1
DEFAULT_SCHEDULE_CONFIG: dict[str, Any] = {
    "work_days": [6, 0, 1, 2, 3],
    "work_week_preset": "sun_thu",
    "active_preset_id": "balanced",
    "today_override": {"date": None, "day_type": None},
}

_WINDOW_LABELS: dict[str, str] = dict(PRAYER_WINDOWS)
_ALL_DAYS: list[int] = [0, 1, 2, 3, 4, 5, 6]
_REC_PRIORITY: dict[str, int] = {
    "prayer_split": 0,
    "late_drift": 1,
    "dead_gap": 2,
}
_MIN_SHRUNK_MIN = 25
_MIN_BLOCK_MIN = 5

# ---------------------------------------------------------------------------
# Time & Bedtime Helpers
# ---------------------------------------------------------------------------


def fmt_min(m: int) -> str:
    """Format minutes since midnight as 12-hour ``h:mm AM/PM``."""
    m = int(m) % 1440
    h, mm = divmod(m, 60)
    ampm = "AM" if h < 12 else "PM"
    h12 = h % 12 or 12
    return f"{h12}:{mm:02d} {ampm}"


def parse_hhmm(s: str) -> int:
    """Parse ``"HH:MM"`` or ``"HH:MM (AST)"`` into minutes ``0..1439``."""
    clean = str(s).strip().split()[0]
    parts = clean.split(":")
    if len(parts) < 2:
        raise ValueError(f"Invalid time string: {s!r}")
    h, mm = int(parts[0]), int(parts[1])
    if not (0 <= h <= 23 and 0 <= mm <= 59):
        raise ValueError(f"Time out of range: {s!r}")
    return h * 60 + mm


def format_hhmm(m: int) -> str:
    """Format minutes since midnight as 24-hour ``HH:MM``."""
    m = int(m) % 1440
    h, mm = divmod(m, 60)
    return f"{h:02d}:{mm:02d}"


def compute_bedtime(prayers: dict[str, int]) -> int:
    """Compute target bedtime in minutes since midnight from prayer times."""
    isha = int(prayers["Isha"])
    fajr = int(prayers["Fajr"])
    if isha >= 20 * 60 + 30:
        return min(23 * 60 + 30, isha + 35)
    raw = (fajr - 8 * 60) % 1440
    return max(isha + 120, min(23 * 60 + 15, raw if raw >= 19 * 60 else 22 * 60))


# ---------------------------------------------------------------------------
# Task Configuration Defaults & Normalization
# ---------------------------------------------------------------------------


def _make_task(
    *,
    id: str,
    title: str,
    desc: str,
    category: str,
    duration_min: int,
    days_of_week: list[int] | None = None,
    focusable: bool = False,
    habit_key: str | None = None,
    mode: str = "prayer_relative",
    anchor_prayer: str | None = None,
    offset_min: int = 0,
    window: str | None = None,
    priority: int = 1,
    fixed_start: str | None = None,
    fixed_end: str | None = None,
    flexible: bool = False,
    enabled: bool = True,
    title_key: str | None = None,
    desc_key: str | None = None,
) -> dict[str, Any]:
    task: dict[str, Any] = {
        "id": id,
        "title": title,
        "desc": desc,
        "category": category,
        "duration_min": int(duration_min),
        "days_of_week": list(_ALL_DAYS if days_of_week is None else days_of_week),
        "focusable": bool(focusable),
        "habit_key": habit_key,
        "mode": mode,
        "anchor_prayer": anchor_prayer,
        "offset_min": int(offset_min),
        "window": window,
        "priority": int(priority),
        "fixed_start": fixed_start,
        "fixed_end": fixed_end,
        "flexible": bool(flexible),
        "enabled": bool(enabled),
    }
    if title_key:
        task["title_key"] = title_key
    if desc_key:
        task["desc_key"] = desc_key
    return task


def _build_starter_presets() -> dict[str, dict[str, Any]]:
    """Build the 5 global, city-agnostic starter presets."""
    def _fajr(dur: int = 30, title: str = "Fajr Prayer & Adhkar", desc: str = "Dawn prayer and morning remembrance.") -> dict[str, Any]:
        return _make_task(
            id="fajr",
            title=title,
            desc=desc,
            category="prayer",
            duration_min=dur,
            habit_key="fajr",
            mode="prayer_relative",
            anchor_prayer="Fajr",
            offset_min=0,
        )

    def _isha() -> dict[str, Any]:
        return _make_task(
            id="isha",
            title="Isha Prayer",
            desc="Night prayer and wind-down transition.",
            category="prayer",
            duration_min=20,
            mode="prayer_relative",
            anchor_prayer="Isha",
            offset_min=0,
        )

    def _reading() -> dict[str, Any]:
        return _make_task(
            id="reading",
            title="Reading & Reflection",
            desc="Screens off before sleep.",
            category="reading",
            duration_min=30,
            focusable=True,
            habit_key="reading",
            mode="prayer_relative",
            anchor_prayer="Bedtime",
            offset_min=-30,
        )

    def _sleep() -> dict[str, Any]:
        return _make_task(
            id="sleep",
            title="Sleep",
            desc="Protect rest for Fajr and tomorrow's energy.",
            category="rest",
            duration_min=420,
            habit_key="sleep",
            mode="prayer_relative",
            anchor_prayer="Bedtime",
            offset_min=0,
        )

    def _maghrib_family(title: str = "Maghrib & Family Time", desc: str = "Prayer, evening adhkar, and dinner with family.") -> dict[str, Any]:
        return _make_task(
            id="maghrib_family",
            title=title,
            desc=desc,
            category="family",
            duration_min=60,
            mode="prayer_window",
            window="maghrib_to_isha",
            priority=1,
            flexible=False,
        )

    def _jumuah_prep() -> dict[str, Any]:
        return _make_task(
            id="jumuah_prep",
            title="Ghusl & Jumu'ah Prep",
            desc="Prepare early and head calmly to the mosque.",
            category="routine",
            duration_min=45,
            mode="prayer_relative",
            anchor_prayer="Dhuhr",
            offset_min=-55,
        )

    def _jumuah() -> dict[str, Any]:
        return _make_task(
            id="jumuah",
            title="Jumu'ah Prayer & Sermon",
            desc="Friday congregational prayer and khutbah.",
            category="prayer",
            duration_min=65,
            habit_key="jumuah",
            mode="prayer_relative",
            anchor_prayer="Dhuhr",
            offset_min=-10,
        )

    return {
        "balanced": {
            "id": "balanced",
            "name": "Balanced Routine",
            "description": "Steady deep work, family time, and rest anchored around all five daily prayers.",
            "builtin": True,
            "day_profiles": {
                "work_day": [
                    _fajr(),
                    _make_task(id="morning_prep", title="Morning Prep & Breakfast", desc="Reset, hydrate, and plan your top priorities.", category="routine", duration_min=40, mode="prayer_relative", anchor_prayer="Fajr", offset_min=30, flexible=True),
                    _make_task(id="deep_work_am", title="Deep Focus Block", desc="High-priority work during peak morning energy.", category="work", duration_min=150, focusable=True, habit_key="deep_work", mode="prayer_window", window="sunrise_to_dhuhr", priority=1, flexible=True),
                    _make_task(id="dhuhr_lunch", title="Dhuhr, Lunch & Rest", desc="Midday prayer, meal, and brief recharge.", category="rest", duration_min=75, mode="prayer_window", window="dhuhr_to_asr", priority=1),
                    _make_task(id="work_pm", title="Afternoon Execution", desc="Steady progress on tasks and follow-ups.", category="work", duration_min=90, focusable=True, habit_key="deep_work", mode="prayer_window", window="dhuhr_to_asr", priority=2, flexible=True),
                    _make_task(id="asr_sprint", title="Asr Wrap-Up Sprint", desc="Close out open loops before evening.", category="work", duration_min=75, focusable=True, mode="prayer_window", window="asr_to_maghrib", priority=1, flexible=True),
                    _maghrib_family(),
                    _isha(),
                    _make_task(id="evening_personal", title="Personal Growth & Hobbies", desc="Unwind with intentional learning or creative work.", category="custom", duration_min=60, focusable=True, mode="prayer_window", window="after_isha", priority=1, flexible=True),
                    _reading(),
                    _sleep(),
                ],
                "friday": [
                    _fajr(dur=45, title="Fajr & Surah Al-Kahf", desc="Dawn prayer, morning adhkar, and Surah Al-Kahf."),
                    _make_task(id="morning_prep", title="Breakfast & Morning Calm", desc="Unhurried morning routine.", category="routine", duration_min=45, mode="prayer_relative", anchor_prayer="Fajr", offset_min=45),
                    _make_task(id="friday_light", title="Light Planning & Catch-Up", desc="Tie up loose ends gently before Jumu'ah prep.", category="work", duration_min=90, focusable=True, mode="prayer_window", window="sunrise_to_dhuhr", priority=1, flexible=True),
                    _jumuah_prep(),
                    _jumuah(),
                    _make_task(id="friday_family", title="Friday Family Lunch", desc="Shared meal and quality time after Jumu'ah.", category="family", duration_min=90, mode="prayer_window", window="dhuhr_to_asr", priority=1),
                    _make_task(id="asr_dua", title="Asr Du'a & Outdoor Walk", desc="Protect the blessed hour before Maghrib.", category="rest", duration_min=60, mode="prayer_window", window="asr_to_maghrib", priority=1, flexible=True),
                    _maghrib_family(),
                    _isha(),
                    _make_task(id="evening_relax", title="Evening Relaxation", desc="Rest, friends, or quiet hobbies.", category="rest", duration_min=90, mode="prayer_window", window="after_isha", priority=1, flexible=True),
                    _reading(),
                    _sleep(),
                ],
                "day_off": [
                    _fajr(),
                    _make_task(id="morning_rest", title="Slow Morning & Breakfast", desc="Calm start with no rush.", category="routine", duration_min=60, mode="prayer_relative", anchor_prayer="Fajr", offset_min=30, flexible=True),
                    _make_task(id="personal_project", title="Personal Project / Errands", desc="House upkeep, hobbies, or passion project.", category="custom", duration_min=90, focusable=True, mode="prayer_window", window="sunrise_to_dhuhr", priority=1, flexible=True),
                    _make_task(id="dhuhr_family", title="Dhuhr & Family Lunch", desc="Midday prayer, lunch, and rest.", category="family", duration_min=90, mode="prayer_window", window="dhuhr_to_asr", priority=1),
                    _make_task(id="outdoor_walk", title="Exercise & Outdoor Walk", desc="Move your body and recharge outdoors.", category="rest", duration_min=75, habit_key="exercise", mode="prayer_window", window="asr_to_maghrib", priority=1, flexible=True),
                    _maghrib_family(),
                    _isha(),
                    _make_task(id="weekly_review", title="Weekly Review & Prep", desc="Reflect and set intentions for the week ahead.", category="custom", duration_min=45, focusable=True, mode="prayer_window", window="after_isha", priority=1, flexible=True),
                    _reading(),
                    _sleep(),
                ],
            },
        },
        "student": {
            "id": "student",
            "name": "University Student",
            "description": "Fixed lecture hours with prayer-anchored study sessions and Friday balance.",
            "builtin": True,
            "day_profiles": {
                "work_day": [
                    _fajr(),
                    _make_task(id="morning_prep", title="Breakfast & Commute Prep", desc="Get ready for classes on time.", category="routine", duration_min=45, mode="prayer_relative", anchor_prayer="Fajr", offset_min=30, flexible=True),
                    _make_task(id="lectures", title="Lectures & Labs", desc="Fixed class schedule on campus or online.", category="uni", duration_min=240, focusable=True, mode="fixed", fixed_start="08:30", fixed_end="12:30", flexible=False),
                    _make_task(id="dhuhr_break", title="Dhuhr, Lunch & Break", desc="Prayer, meal, and mental reset.", category="rest", duration_min=75, mode="prayer_window", window="dhuhr_to_asr", priority=1),
                    _make_task(id="study_pm", title="Focused Study Block", desc="Review notes and work through problem sets.", category="uni", duration_min=90, focusable=True, habit_key="study", mode="prayer_window", window="asr_to_maghrib", priority=1, flexible=True),
                    _maghrib_family(),
                    _isha(),
                    _make_task(id="assignments", title="Assignments & Exam Prep", desc="Evening coursework before wind-down.", category="uni", duration_min=75, focusable=True, habit_key="study", mode="prayer_window", window="after_isha", priority=1, flexible=True),
                    _reading(),
                    _sleep(),
                ],
                "friday": [
                    _fajr(dur=45, title="Fajr & Surah Al-Kahf", desc="Dawn prayer and Surah Al-Kahf."),
                    _make_task(id="friday_review", title="Light Course Review", desc="Skim summaries and organize next week.", category="uni", duration_min=75, focusable=True, mode="prayer_window", window="sunrise_to_dhuhr", priority=1, flexible=True),
                    _jumuah_prep(),
                    _jumuah(),
                    _make_task(id="friday_family", title="Family Lunch", desc="Relaxed meal after Jumu'ah.", category="family", duration_min=90, mode="prayer_window", window="dhuhr_to_asr", priority=1),
                    _make_task(id="asr_dua", title="Asr Du'a & Rest", desc="Recharge and catch up with family.", category="rest", duration_min=60, mode="prayer_window", window="asr_to_maghrib", priority=1, flexible=True),
                    _maghrib_family(),
                    _isha(),
                    _make_task(id="evening_relax", title="Evening Relaxation", desc="Friends, games, or hobbies within cap.", category="rest", duration_min=90, mode="prayer_window", window="after_isha", priority=1, flexible=True),
                    _reading(),
                    _sleep(),
                ],
                "day_off": [
                    _fajr(),
                    _make_task(id="slow_morning", title="Slow Morning & Breakfast", desc="Rested start to your day off.", category="routine", duration_min=60, mode="prayer_relative", anchor_prayer="Fajr", offset_min=30, flexible=True),
                    _make_task(id="catchup_study", title="Catch-Up Study / Weekly Prep", desc="Flexible review without class pressure.", category="uni", duration_min=90, focusable=True, habit_key="study", mode="prayer_window", window="sunrise_to_dhuhr", priority=1, flexible=True),
                    _make_task(id="dhuhr_family", title="Dhuhr & Family Lunch", desc="Prayer, meal, and midday rest.", category="family", duration_min=90, mode="prayer_window", window="dhuhr_to_asr", priority=1),
                    _make_task(id="asr_exercise", title="Asr & Exercise", desc="Outdoor walk, gym, or sport.", category="rest", duration_min=75, habit_key="exercise", mode="prayer_window", window="asr_to_maghrib", priority=1, flexible=True),
                    _maghrib_family(),
                    _isha(),
                    _make_task(id="study_plan", title="Weekly Study Plan", desc="Map deadlines and priorities for next week.", category="uni", duration_min=45, focusable=True, mode="prayer_window", window="after_isha", priority=1, flexible=True),
                    _reading(),
                    _sleep(),
                ],
            },
        },
        "developer": {
            "id": "developer",
            "name": "Developer / Remote Worker",
            "description": "Long deep-coding blocks, PR reviews, async wrap-ups, and an unplugged Friday.",
            "builtin": True,
            "day_profiles": {
                "work_day": [
                    _fajr(),
                    _make_task(id="morning_standup_prep", title="Breakfast & Plan Sprint", desc="Review board, coffee, and pick one core deliverable.", category="routine", duration_min=40, mode="prayer_relative", anchor_prayer="Fajr", offset_min=30, flexible=True),
                    _make_task(id="code_am", title="Deep Coding Block", desc="Uninterrupted engineering and architecture work.", category="work", duration_min=180, focusable=True, habit_key="deep_work", mode="prayer_window", window="sunrise_to_dhuhr", priority=1, flexible=True),
                    _make_task(id="dhuhr_qailulah", title="Dhuhr, Lunch & Qailulah", desc="Step away from screens and recharge.", category="rest", duration_min=75, mode="prayer_window", window="dhuhr_to_asr", priority=1),
                    _make_task(id="code_pm", title="PR Reviews & Implementation", desc="Code reviews, bug fixes, and collaboration.", category="work", duration_min=90, focusable=True, habit_key="deep_work", mode="prayer_window", window="dhuhr_to_asr", priority=2, flexible=True),
                    _make_task(id="asr_shipping", title="Asr & Async Wrap-Up", desc="Commit changes, write notes, and close tasks.", category="work", duration_min=75, focusable=True, mode="prayer_window", window="asr_to_maghrib", priority=1, flexible=True),
                    _maghrib_family(),
                    _isha(),
                    _make_task(id="side_project", title="Learning / Side Project", desc="Explore new tools or build personal projects.", category="work", duration_min=60, focusable=True, mode="prayer_window", window="after_isha", priority=1, flexible=True),
                    _reading(),
                    _sleep(),
                ],
                "friday": [
                    _fajr(dur=45, title="Fajr & Surah Al-Kahf", desc="Dawn prayer and Surah Al-Kahf."),
                    _make_task(id="weekly_notes", title="Weekly Notes / Inbox Zero", desc="Clear notifications and write weekly changelog.", category="work", duration_min=75, focusable=True, mode="prayer_window", window="sunrise_to_dhuhr", priority=1, flexible=True),
                    _jumuah_prep(),
                    _jumuah(),
                    _make_task(id="friday_family", title="Family Lunch", desc="Relaxed meal away from the desk.", category="family", duration_min=90, mode="prayer_window", window="dhuhr_to_asr", priority=1),
                    _make_task(id="asr_walk_dua", title="Asr Walk & Du'a", desc="Quiet afternoon walk before sunset.", category="rest", duration_min=60, mode="prayer_window", window="asr_to_maghrib", priority=1, flexible=True),
                    _maghrib_family(),
                    _isha(),
                    _make_task(id="unplugged_evening", title="Unplugged Evening", desc="Rest away from work laptops and IDEs.", category="rest", duration_min=90, mode="prayer_window", window="after_isha", priority=1, flexible=True),
                    _reading(),
                    _sleep(),
                ],
                "day_off": [
                    _fajr(),
                    _make_task(id="slow_morning", title="Slow Morning", desc="Coffee, breakfast, and unhurried start.", category="routine", duration_min=60, mode="prayer_relative", anchor_prayer="Fajr", offset_min=30, flexible=True),
                    _make_task(id="creative_tinkering", title="Creative Tinkering", desc="Fun experiments or offline hobbies.", category="custom", duration_min=90, focusable=True, mode="prayer_window", window="sunrise_to_dhuhr", priority=1, flexible=True),
                    _make_task(id="dhuhr_lunch", title="Dhuhr & Lunch", desc="Prayer, meal, and rest.", category="family", duration_min=90, mode="prayer_window", window="dhuhr_to_asr", priority=1),
                    _make_task(id="asr_exercise", title="Asr & Exercise", desc="Get moving outdoors or at the gym.", category="rest", duration_min=75, habit_key="exercise", mode="prayer_window", window="asr_to_maghrib", priority=1, flexible=True),
                    _maghrib_family(),
                    _isha(),
                    _make_task(id="backlog_reset", title="Weekly Backlog Reset", desc="Set clean goals for Monday/Sunday.", category="work", duration_min=45, focusable=True, mode="prayer_window", window="after_isha", priority=1, flexible=True),
                    _reading(),
                    _sleep(),
                ],
            },
        },
        "nine_to_five": {
            "id": "nine_to_five",
            "name": "9-to-5 Worker",
            "description": "Pinned 09:00–17:00 workday with Friday Jumu'ah break and calm evenings.",
            "builtin": True,
            "day_profiles": {
                "work_day": [
                    _fajr(),
                    _make_task(id="commute_prep", title="Breakfast & Commute Prep", desc="Calm morning routine before work.", category="routine", duration_min=45, mode="prayer_relative", anchor_prayer="Fajr", offset_min=30, flexible=True),
                    _make_task(id="core_work", title="Core Work Hours", desc="Office or scheduled remote shift.", category="work", duration_min=480, focusable=True, mode="fixed", fixed_start="09:00", fixed_end="17:00", flexible=False),
                    _maghrib_family(title="Maghrib & Dinner", desc="Prayer, evening adhkar, and dinner."),
                    _isha(),
                    _make_task(id="evening_goal", title="Evening Personal Goal", desc="Exercise, study, or personal project.", category="custom", duration_min=60, focusable=True, mode="prayer_window", window="after_isha", priority=1, flexible=True),
                    _reading(),
                    _sleep(),
                ],
                "friday": [
                    _fajr(dur=45, title="Fajr & Surah Al-Kahf", desc="Dawn prayer and Surah Al-Kahf."),
                    _make_task(id="work_fri_am", title="Morning Work", desc="Focused morning shift before Jumu'ah break.", category="work", duration_min=165, focusable=True, mode="fixed", fixed_start="09:00", fixed_end="11:45", flexible=False),
                    _jumuah(),
                    _make_task(id="work_fri_pm", title="Afternoon Wrap-Up", desc="Complete week-end tasks and handoffs.", category="work", duration_min=180, focusable=True, mode="fixed", fixed_start="14:00", fixed_end="17:00", flexible=False),
                    _maghrib_family(),
                    _isha(),
                    _make_task(id="evening_relax", title="Evening Relaxation", desc="Rest and unwind for the weekend.", category="rest", duration_min=90, mode="prayer_window", window="after_isha", priority=1, flexible=True),
                    _reading(),
                    _sleep(),
                ],
                "day_off": [
                    _fajr(),
                    _make_task(id="morning_errands", title="Slow Morning & Errands", desc="Groceries, home tasks, or family breakfast.", category="routine", duration_min=90, mode="prayer_window", window="sunrise_to_dhuhr", priority=1, flexible=True),
                    _make_task(id="dhuhr_family", title="Dhuhr & Family Lunch", desc="Midday prayer and shared meal.", category="family", duration_min=90, mode="prayer_window", window="dhuhr_to_asr", priority=1),
                    _make_task(id="asr_fitness", title="Asr & Fitness", desc="Walk, sport, or workout.", category="rest", duration_min=75, habit_key="exercise", mode="prayer_window", window="asr_to_maghrib", priority=1, flexible=True),
                    _maghrib_family(),
                    _isha(),
                    _make_task(id="recharge_prep", title="Recharge & Meal Prep", desc="Prepare calmly for the week ahead.", category="custom", duration_min=60, mode="prayer_window", window="after_isha", priority=1, flexible=True),
                    _reading(),
                    _sleep(),
                ],
            },
        },
        "blank": {
            "id": "blank",
            "name": "Blank (Prayer Anchors Only)",
            "description": "Minimal prayer-time skeleton ready for you to build your own routine from scratch.",
            "builtin": True,
            "day_profiles": {
                "work_day": [
                    _fajr(dur=25),
                    _make_task(id="dhuhr", title="Dhuhr Prayer", desc="Midday prayer.", category="prayer", duration_min=25, mode="prayer_relative", anchor_prayer="Dhuhr", offset_min=0),
                    _make_task(id="asr", title="Asr Prayer", desc="Afternoon prayer.", category="prayer", duration_min=25, mode="prayer_relative", anchor_prayer="Asr", offset_min=0),
                    _make_task(id="maghrib", title="Maghrib Prayer", desc="Sunset prayer.", category="prayer", duration_min=25, mode="prayer_relative", anchor_prayer="Maghrib", offset_min=0),
                    _make_task(id="isha", title="Isha Prayer", desc="Night prayer.", category="prayer", duration_min=25, mode="prayer_relative", anchor_prayer="Isha", offset_min=0),
                    _sleep(),
                ],
                "friday": [
                    _fajr(dur=25),
                    _jumuah(),
                    _make_task(id="asr", title="Asr Prayer", desc="Afternoon prayer.", category="prayer", duration_min=25, mode="prayer_relative", anchor_prayer="Asr", offset_min=0),
                    _make_task(id="maghrib", title="Maghrib Prayer", desc="Sunset prayer.", category="prayer", duration_min=25, mode="prayer_relative", anchor_prayer="Maghrib", offset_min=0),
                    _make_task(id="isha", title="Isha Prayer", desc="Night prayer.", category="prayer", duration_min=25, mode="prayer_relative", anchor_prayer="Isha", offset_min=0),
                    _sleep(),
                ],
                "day_off": [
                    _fajr(dur=25),
                    _make_task(id="dhuhr", title="Dhuhr Prayer", desc="Midday prayer.", category="prayer", duration_min=25, mode="prayer_relative", anchor_prayer="Dhuhr", offset_min=0),
                    _make_task(id="asr", title="Asr Prayer", desc="Afternoon prayer.", category="prayer", duration_min=25, mode="prayer_relative", anchor_prayer="Asr", offset_min=0),
                    _make_task(id="maghrib", title="Maghrib Prayer", desc="Sunset prayer.", category="prayer", duration_min=25, mode="prayer_relative", anchor_prayer="Maghrib", offset_min=0),
                    _make_task(id="isha", title="Isha Prayer", desc="Night prayer.", category="prayer", duration_min=25, mode="prayer_relative", anchor_prayer="Isha", offset_min=0),
                    _sleep(),
                ],
            },
        },
    }


_STARTER_PRESETS: dict[str, dict[str, Any]] = _build_starter_presets()
_STARTER_PRESET_ORDER: tuple[str, ...] = ("balanced", "student", "developer", "nine_to_five", "blank")

_TITLE_KEY_BY_ID: dict[str, str] = {
    "fajr": "fajr",
    "dhuhr": "dhuhr",
    "asr": "asr",
    "maghrib": "maghrib",
    "isha": "isha",
    "jumuah_prep": "jumuah_prep",
    "jumuah": "jumuah",
    "reading": "reading",
    "sleep": "sleep",
    "maghrib_family": "maghrib_family",
    "morning_prep": "morning_prep",
    "deep_work_am": "deep_work_am",
    "dhuhr_lunch": "dhuhr_lunch",
    "work_pm": "work_pm",
    "asr_sprint": "asr_sprint",
    "evening_personal": "evening_personal",
    "friday_light": "friday_light",
    "friday_family": "friday_family",
    "asr_dua": "asr_dua",
    "evening_relax": "evening_relax",
    "morning_rest": "morning_rest",
    "personal_project": "personal_project",
    "dhuhr_family": "dhuhr_family",
    "outdoor_walk": "outdoor_walk",
    "weekly_review": "weekly_review",
    "lectures": "lectures",
    "dhuhr_break": "dhuhr_break",
    "study_pm": "study_pm",
    "assignments": "assignments",
    "friday_review": "friday_review",
    "catchup_study": "catchup_study",
    "asr_exercise": "asr_exercise",
    "study_plan": "study_plan",
    "code_am": "code_am",
    "dhuhr_qailulah": "dhuhr_qailulah",
    "code_pm": "code_pm",
    "asr_shipping": "asr_shipping",
    "side_project": "side_project",
    "weekly_notes": "weekly_notes",
    "asr_walk_dua": "asr_walk_dua",
    "unplugged_evening": "unplugged_evening",
    "creative_tinkering": "creative_tinkering",
    "backlog_reset": "backlog_reset",
    "commute_prep": "commute_prep",
    "core_work": "core_work",
    "evening_goal": "evening_goal",
    "work_fri_am": "work_fri_am",
    "work_fri_pm": "work_fri_pm",
    "morning_errands": "morning_errands",
    "asr_fitness": "asr_fitness",
    "recharge_prep": "recharge_prep",
    "morning_standup_prep": "dev_prep",
    "slow_morning": "morning_rest",
}


def _annotate_starter_i18n_keys() -> None:
    """Attach stable ``name_key`` / ``desc_key`` / ``title_key`` to built-in presets."""
    for pid, preset in _STARTER_PRESETS.items():
        preset["name_key"] = f"preset_{pid}_name"
        preset["desc_key"] = f"preset_{pid}_desc"
        for dt, tasks in preset.get("day_profiles", {}).items():
            for task in tasks:
                tid = str(task.get("id") or "")
                title = str(task.get("title") or "")
                if tid == "fajr" and "Kahf" in title:
                    key = "fajr_kahf"
                elif tid == "morning_prep" and dt == "friday":
                    key = "friday_morning"
                elif tid == "morning_prep" and pid == "student":
                    key = "student_prep"
                elif tid == "maghrib_family" and title == "Maghrib & Dinner":
                    key = "maghrib_dinner"
                else:
                    key = _TITLE_KEY_BY_ID.get(tid, "")
                if key:
                    task["title_key"] = f"ptask_{key}_title"
                    task["desc_key"] = f"ptask_{key}_desc"


_annotate_starter_i18n_keys()


def _tr_safe(key: str | None, fallback: str) -> str:
    """Translate ``key`` via ``i18n.tr`` if available, otherwise return ``fallback``."""
    if not key:
        return fallback
    try:
        from i18n import tr  # noqa: PLC0415

        val = tr(key)
        return fallback if val == key else val
    except Exception:
        return fallback


def localize_task(task: dict[str, Any]) -> dict[str, Any]:
    """Return a shallow copy of ``task`` with starter title/desc translated.

    Custom user-typed tasks (without ``title_key`` / ``desc_key``) are untouched.
    """
    out = dict(task)
    if out.get("title_key"):
        out["title"] = _tr_safe(out.get("title_key"), str(out.get("title") or ""))
    if out.get("desc_key"):
        out["desc"] = _tr_safe(out.get("desc_key"), str(out.get("desc") or ""))
    return out


def localize_preset(preset: dict[str, Any]) -> dict[str, Any]:
    """Return a deep copy of ``preset`` with localized name, description, and starter tasks."""
    out = copy.deepcopy(preset)
    if out.get("name_key"):
        out["name"] = _tr_safe(out.get("name_key"), str(out.get("name") or ""))
    if out.get("desc_key"):
        out["description"] = _tr_safe(out.get("desc_key"), str(out.get("description") or ""))
    profiles = out.get("day_profiles")
    if isinstance(profiles, dict):
        for dt, tasks in profiles.items():
            if isinstance(tasks, list):
                profiles[dt] = [localize_task(t) if isinstance(t, dict) else t for t in tasks]
    return out


def _apply_secular_preset_labels(preset: dict[str, Any]) -> dict[str, Any]:
    """Rewrite starter task/description keys to secular wording while keeping slot IDs."""
    out = copy.deepcopy(preset)
    desc_map = {
        "balanced": "st_sec_balanced_desc",
        "student": "st_sec_student_desc",
        "developer": "st_sec_developer_desc",
        "nine_to_five": "st_sec_nine_to_five_desc",
        "blank": "st_sec_blank_desc",
    }
    pid = str(out.get("id") or "")
    if pid in desc_map:
        out["desc_key"] = desc_map[pid]
    if pid == "blank":
        out["name_key"] = "preset_blank_name_secular"

    task_overrides: dict[str, tuple[str | None, str | None]] = {
        "fajr": ("st_sec_morning_t", "st_sec_morning_d"),
        "dhuhr_lunch": ("st_sec_midday_t", "st_sec_midday_d"),
        "dhuhr_break": ("st_sec_midday_t", "st_sec_midday_d"),
        "dhuhr_family": ("st_sec_midday_t", "st_sec_midday_d"),
        "maghrib_family": ("st_sec_evening_t", "st_sec_evening_d"),
        "isha": ("st_sec_winddown_t", "st_sec_winddown_d"),
        "sleep": (None, "st_sec_sleep_d"),
    }
    profiles = out.get("day_profiles")
    if isinstance(profiles, dict):
        for tasks in profiles.values():
            if not isinstance(tasks, list):
                continue
            for task in tasks:
                if not isinstance(task, dict):
                    continue
                tid = str(task.get("id") or "")
                if tid in task_overrides:
                    tk, dk = task_overrides[tid]
                    if tk:
                        task["title_key"] = tk
                    if dk:
                        task["desc_key"] = dk
    return out


def visible_day_types(anchor_mode: str = "prayer") -> tuple[str, ...]:
    """Return visible day-type tabs for the active rhythm mode."""
    return DAY_TYPES if str(anchor_mode or "prayer") == "prayer" else ("work_day", "day_off")


def get_starter_presets(
    localized: bool = True,
    anchor_mode: str = "prayer",
) -> list[dict[str, Any]]:
    """Return deep copies of all built-in starter presets in display order."""
    secular = str(anchor_mode or "prayer") != "prayer"
    out: list[dict[str, Any]] = []
    for pid in _STARTER_PRESET_ORDER:
        raw = _apply_secular_preset_labels(_STARTER_PRESETS[pid]) if secular else copy.deepcopy(_STARTER_PRESETS[pid])
        out.append(localize_preset(raw) if localized else raw)
    return out


def get_starter_preset(
    preset_id: str,
    localized: bool = True,
    anchor_mode: str = "prayer",
) -> dict[str, Any] | None:
    """Return a deep copy of a built-in starter preset by ID, or ``None``."""
    preset = _STARTER_PRESETS.get(str(preset_id))
    if preset is None:
        return None
    raw = _apply_secular_preset_labels(preset) if str(anchor_mode or "prayer") != "prayer" else copy.deepcopy(preset)
    return localize_preset(raw) if localized else raw


def default_tasks() -> list[dict[str, Any]]:
    """Return a deep copy of the balanced starter preset's Work Day tasks."""
    balanced = get_starter_preset("balanced")
    assert balanced is not None
    return balanced["day_profiles"]["work_day"]


_TASK_SCHEMA_DEFAULTS: dict[str, Any] = {
    "id": "",
    "title": "Untitled Task",
    "desc": "",
    "category": "custom",
    "duration_min": 60,
    "days_of_week": list(_ALL_DAYS),
    "focusable": False,
    "habit_key": None,
    "mode": "prayer_window",
    "anchor_prayer": None,
    "offset_min": 0,
    "window": None,
    "priority": 1,
    "fixed_start": None,
    "fixed_end": None,
    "flexible": False,
    "enabled": True,
}


def _normalize_task(task: dict[str, Any]) -> bool:
    """Fill missing schema defaults on a single task dict in place."""
    modified = False
    for key, default_val in _TASK_SCHEMA_DEFAULTS.items():
        if key not in task:
            task[key] = list(default_val) if isinstance(default_val, list) else default_val
            modified = True
    return modified


def detect_work_week_preset(work_days: list[int]) -> str:
    """Return ``'sun_thu'``, ``'mon_fri'``, or ``'custom'`` for ``work_days``."""
    cleaned = {int(d) for d in (work_days or []) if isinstance(d, int) or (isinstance(d, str) and d.isdigit())}
    cleaned = {d for d in cleaned if 0 <= d <= 6}
    if cleaned == set(WORK_WEEK_PRESETS["sun_thu"]):
        return "sun_thu"
    if cleaned == set(WORK_WEEK_PRESETS["mon_fri"]):
        return "mon_fri"
    return "custom"


def resolve_day_type(
    target_date: date,
    schedule_config: dict[str, Any] | None = None,
    anchor_mode: str = "prayer",
) -> tuple[str, bool]:
    """Resolve ``(day_type, is_overridden)`` for ``target_date``.

    In ``"prayer"`` mode, Friday (weekday == 4) always maps to ``"friday"``
    unless overridden via ``today_override``. In secular modes (``"circadian"``
    or ``"fixed"``), Friday follows the user's normal ``work_days`` rule.
    """
    is_prayer = str(anchor_mode or "prayer") == "prayer"
    allowed_types = DAY_TYPES if is_prayer else ("work_day", "day_off")
    cfg = schedule_config if isinstance(schedule_config, dict) else {}
    ov = cfg.get("today_override")
    if isinstance(ov, dict):
        ov_date = ov.get("date")
        ov_type = ov.get("day_type")
        if ov_date == target_date.isoformat() and ov_type in allowed_types:
            return str(ov_type), True

    if is_prayer and target_date.weekday() == 4:
        return "friday", False

    work_days_raw = cfg.get("work_days")
    if isinstance(work_days_raw, list):
        work_days = {int(d) for d in work_days_raw if isinstance(d, int) and 0 <= d <= 6}
    else:
        work_days = set(WORK_WEEK_PRESETS["sun_thu" if is_prayer else "mon_fri"])
    return ("work_day" if target_date.weekday() in work_days else "day_off"), False


def set_today_override(
    data: dict[str, Any],
    day_type: str | None,
    target_date: date | None = None,
) -> None:
    """Set or clear the single-day ``today_override`` inside ``schedule_config``."""
    ensure_tasks_config(data)
    sc = data["schedule_config"]
    if day_type in DAY_TYPES:
        sc["today_override"] = {
            "date": (target_date or date.today()).isoformat(),
            "day_type": str(day_type),
        }
    else:
        sc["today_override"] = {"date": None, "day_type": None}


def clear_stale_today_override(
    data: dict[str, Any],
    today: date | None = None,
) -> bool:
    """Clear ``today_override`` if its date is not ``today``. Returns True if cleared."""
    sc = data.get("schedule_config")
    if not isinstance(sc, dict):
        return False
    ov = sc.get("today_override")
    if not isinstance(ov, dict):
        return False
    ov_date = ov.get("date")
    if ov_date and ov_date != (today or date.today()).isoformat():
        sc["today_override"] = {"date": None, "day_type": None}
        return True
    return False


def get_profile_tasks(data: dict[str, Any], day_type: str) -> list[dict[str, Any]]:
    """Return the task list for ``day_type`` (falling back cleanly if missing)."""
    profiles = data.get("day_profiles")
    if isinstance(profiles, dict) and isinstance(profiles.get(day_type), list):
        return profiles[day_type]
    if day_type == "work_day" and isinstance(data.get("tasks"), list):
        return data["tasks"]
    return []


def get_all_profile_tasks(data: dict[str, Any]) -> list[dict[str, Any]]:
    """Return unique tasks across all 3 day-type profiles (work_day, friday, day_off)."""
    seen: set[str] = set()
    out: list[dict[str, Any]] = []
    for dt in DAY_TYPES:
        for task in get_profile_tasks(data, dt):
            if not isinstance(task, dict):
                continue
            tid = str(task.get("id") or "")
            if not tid or tid in seen:
                continue
            seen.add(tid)
            out.append(task)
    if not out and isinstance(data.get("tasks"), list):
        for task in data["tasks"]:
            if not isinstance(task, dict):
                continue
            tid = str(task.get("id") or "")
            if tid and tid not in seen:
                seen.add(tid)
                out.append(task)
    return out


def sync_legacy_tasks(data: dict[str, Any]) -> None:
    """Mirror ``day_profiles['work_day']`` to legacy ``data['tasks']``."""
    profiles = data.get("day_profiles")
    if isinstance(profiles, dict) and isinstance(profiles.get("work_day"), list):
        data["tasks"] = copy.deepcopy(profiles["work_day"])


def apply_preset(data: dict[str, Any], preset: dict[str, Any]) -> None:
    """Apply a built-in or custom preset's 3-day profiles without touching history."""
    ensure_tasks_config(data)
    raw_profiles = preset.get("day_profiles")
    if not isinstance(raw_profiles, dict):
        raise ValueError("Preset is missing day_profiles.")

    new_profiles: dict[str, list[dict[str, Any]]] = {}
    for dt in DAY_TYPES:
        items = raw_profiles.get(dt, [])
        if not isinstance(items, list):
            items = []
        norm_list: list[dict[str, Any]] = []
        for t in items:
            if not isinstance(t, dict):
                continue
            copied = copy.deepcopy(t)
            if not copied.get("id"):
                copied["id"] = f"task_{uuid.uuid4().hex[:6]}"
            _normalize_task(copied)
            norm_list.append(copied)
        new_profiles[dt] = norm_list

    data["day_profiles"] = new_profiles
    data["schedule_config"]["active_preset_id"] = str(preset.get("id") or "custom")
    if isinstance(preset.get("work_days"), list):
        valid_days = [int(d) for d in preset["work_days"] if isinstance(d, int) and 0 <= d <= 6]
        if valid_days:
            data["schedule_config"]["work_days"] = valid_days
            data["schedule_config"]["work_week_preset"] = detect_work_week_preset(valid_days)
    sync_legacy_tasks(data)


def _slugify_preset_id(name: str) -> str:
    slug = re.sub(r"[^a-z0-9]+", "_", name.strip().lower()).strip("_")
    return slug[:32] if slug else f"custom_{uuid.uuid4().hex[:6]}"


def save_custom_preset(
    data: dict[str, Any],
    name: str,
    description: str = "",
    preset_id: str | None = None,
) -> dict[str, Any]:
    """Save the user's current 3-day schedule as a custom preset."""
    ensure_tasks_config(data)
    clean_name = name.strip()
    if not clean_name:
        raise ValueError("Preset name cannot be empty.")

    pid = preset_id or f"custom_{_slugify_preset_id(clean_name)}_{uuid.uuid4().hex[:4]}"
    preset = {
        "id": pid,
        "name": clean_name,
        "description": description.strip() or "Custom 3-day prayer-anchored schedule.",
        "builtin": False,
        "day_profiles": copy.deepcopy(data["day_profiles"]),
    }
    data.setdefault("custom_presets", {})[pid] = preset
    data["schedule_config"]["active_preset_id"] = pid
    return copy.deepcopy(preset)


def delete_custom_preset(data: dict[str, Any], preset_id: str) -> bool:
    """Delete a custom preset by ID. Returns True if removed."""
    presets = data.get("custom_presets")
    if not isinstance(presets, dict) or preset_id not in presets:
        return False
    del presets[preset_id]
    sc = data.get("schedule_config")
    if isinstance(sc, dict) and sc.get("active_preset_id") == preset_id:
        sc["active_preset_id"] = "custom"
    return True


def export_preset_json(preset: dict[str, Any], work_days: list[int] | None = None) -> str:
    """Serialize a 3-day preset to portable, Android-ready JSON."""
    payload: dict[str, Any] = {
        "format": PRESET_FORMAT,
        "schema_version": PRESET_SCHEMA_VERSION,
        "id": str(preset.get("id") or f"custom_{uuid.uuid4().hex[:6]}"),
        "name": str(preset.get("name") or "Imported Preset"),
        "description": str(preset.get("description") or ""),
        "day_profiles": {
            dt: copy.deepcopy(preset.get("day_profiles", {}).get(dt, []))
            for dt in DAY_TYPES
        },
    }
    if isinstance(work_days, list):
        payload["work_days"] = [int(d) for d in work_days if isinstance(d, int) and 0 <= d <= 6]
    return json.dumps(payload, indent=2, ensure_ascii=False)


def import_preset_json(raw_json: str) -> dict[str, Any]:
    """Parse and validate a portable Miqat preset JSON string."""
    try:
        parsed = json.loads(raw_json)
    except Exception as exc:
        raise ValueError(f"Invalid preset JSON: {exc}") from exc

    if not isinstance(parsed, dict):
        raise ValueError("Preset JSON must be an object.")

    raw_profiles = parsed.get("day_profiles")
    if not isinstance(raw_profiles, dict):
        raise ValueError("Preset JSON is missing a 'day_profiles' object.")

    if not any(isinstance(raw_profiles.get(dt), list) for dt in DAY_TYPES):
        raise ValueError("Preset JSON must include at least one day profile list.")

    clean_profiles: dict[str, list[dict[str, Any]]] = {}
    for dt in DAY_TYPES:
        raw_list = raw_profiles.get(dt, [])
        if not isinstance(raw_list, list):
            raise ValueError(f"Profile '{dt}' must be a list of tasks.")
        clean_list: list[dict[str, Any]] = []
        for idx, item in enumerate(raw_list):
            if not isinstance(item, dict):
                raise ValueError(f"Task #{idx + 1} in '{dt}' must be an object.")
            task = copy.deepcopy(item)
            if not task.get("id"):
                task["id"] = f"task_{uuid.uuid4().hex[:6]}"
            _normalize_task(task)
            clean_list.append(task)
        clean_profiles[dt] = clean_list

    name = str(parsed.get("name") or "").strip() or "Imported Preset"
    raw_id = str(parsed.get("id") or "").strip()
    pid = raw_id if raw_id and raw_id not in _STARTER_PRESETS else f"import_{_slugify_preset_id(name)}_{uuid.uuid4().hex[:4]}"

    result: dict[str, Any] = {
        "id": pid,
        "name": name,
        "description": str(parsed.get("description") or "").strip(),
        "builtin": False,
        "day_profiles": clean_profiles,
    }
    if isinstance(parsed.get("work_days"), list):
        valid_days = [int(d) for d in parsed["work_days"] if isinstance(d, int) and 0 <= d <= 6]
        if valid_days:
            result["work_days"] = valid_days
    return result


def ensure_tasks_config(data: dict[str, Any]) -> bool:
    """Ensure 3-day ``day_profiles``, ``schedule_config``, presets, and legacy ``tasks``.

    Performs zero-data-loss migration from older ``tasks``-only configs while
    remaining strictly idempotent (calling a second time returns ``False``).
    """
    is_existing_user = bool(
        data.get("first_run_complete") is True
        or (
            isinstance(data.get("day_profiles"), dict)
            and any(isinstance(data["day_profiles"].get(dt), list) for dt in DAY_TYPES)
        )
        or (isinstance(data.get("tasks"), list) and len(data["tasks"]) > 0)
        or (isinstance(data.get("days"), dict) and len(data["days"]) > 0)
    )
    modified = False

    # 1. Ensure schedule_config
    sc = data.get("schedule_config")
    if not isinstance(sc, dict):
        data["schedule_config"] = copy.deepcopy(DEFAULT_SCHEDULE_CONFIG)
        sc = data["schedule_config"]
        modified = True
    else:
        if not isinstance(sc.get("work_days"), list):
            sc["work_days"] = list(DEFAULT_SCHEDULE_CONFIG["work_days"])
            modified = True
        if "work_week_preset" not in sc:
            sc["work_week_preset"] = detect_work_week_preset(sc["work_days"])
            modified = True
        if "active_preset_id" not in sc:
            sc["active_preset_id"] = "balanced"
            modified = True
        ov = sc.get("today_override")
        if not isinstance(ov, dict) or "date" not in ov or "day_type" not in ov:
            sc["today_override"] = {"date": None, "day_type": None}
            modified = True

    # 2. Ensure day_profiles (with zero-data-loss migration from legacy tasks)
    balanced_profiles = get_starter_preset("balanced")["day_profiles"]  # type: ignore[index]
    profiles = data.get("day_profiles")
    if not isinstance(profiles, dict):
        profiles = {}
        data["day_profiles"] = profiles
        modified = True

    legacy_tasks = data.get("tasks")
    has_legacy_tasks = isinstance(legacy_tasks, list) and len(legacy_tasks) > 0

    for dt in DAY_TYPES:
        if not isinstance(profiles.get(dt), list):
            if dt == "work_day" and has_legacy_tasks:
                migrated_list: list[dict[str, Any]] = []
                for t in legacy_tasks:
                    if not isinstance(t, dict):
                        continue
                    copied = copy.deepcopy(t)
                    _normalize_task(copied)
                    migrated_list.append(copied)
                profiles["work_day"] = migrated_list
                sc["active_preset_id"] = "custom"
            else:
                profiles[dt] = copy.deepcopy(balanced_profiles[dt])
            modified = True
        else:
            for t in profiles[dt]:
                if isinstance(t, dict) and _normalize_task(t):
                    modified = True

    # 3. Ensure custom_presets & day_overrides
    if not isinstance(data.get("custom_presets"), dict):
        data["custom_presets"] = {}
        modified = True

    if not isinstance(data.get("day_overrides"), dict):
        data["day_overrides"] = {}
        modified = True

    # 4. Ensure first_run_complete (existing users skip onboarding automatically)
    if "first_run_complete" not in data:
        data["first_run_complete"] = is_existing_user
        modified = True

    # 5. Keep backward-compatible data["tasks"] populated & normalized
    if not isinstance(data.get("tasks"), list) or len(data["tasks"]) == 0:
        data["tasks"] = copy.deepcopy(profiles["work_day"])
        modified = True
    else:
        for task in data["tasks"]:
            if isinstance(task, dict) and _normalize_task(task):
                modified = True

    return modified


# ---------------------------------------------------------------------------
# Dataclasses
# ---------------------------------------------------------------------------


@dataclass
class CollisionWarning:
    """Describes an overlap between two scheduled blocks."""

    task_id: str
    task_title: str
    other_id: str
    other_title: str
    overlap_min: int
    message: str


@dataclass
class SolvedDay:
    """Complete solved schedule for a single date."""

    date: date
    prayers: dict[str, int]
    bedtime: int
    blocks: list[dict[str, Any]]
    collisions: list[CollisionWarning]
    badges: list[str]
    unplaced: list[dict[str, Any]]
    day_type: str = "work_day"


@dataclass
class Recommendation:
    """Actionable suggestion to improve a solved day's schedule."""

    id: str
    kind: str
    task_id: str
    task_title: str
    reason: str
    current_slot: tuple[int, int]
    suggested_slot: tuple[int, int]
    suggested_window: str | None = None
    suggested_anchor: str | None = None
    suggested_offset: int | None = None

    def apply(
        self,
        data: dict[str, Any],
        scope: str = "today",
        target_date: date | None = None,
        day_type: str | None = None,
    ) -> dict[str, Any]:
        """Apply this recommendation either for a single day or permanently."""
        ensure_tasks_config(data)
        s, e = self.suggested_slot

        if scope == "today":
            iso = (target_date or date.today()).isoformat()
            overrides = data.setdefault("day_overrides", {})
            day_map = overrides.setdefault(iso, {})
            day_map[self.task_id] = {
                "fixed_start": format_hhmm(s),
                "fixed_end": format_hhmm(e),
                "mode": "fixed",
                "reason": self.reason,
            }
            return data

        if scope == "permanent":
            def _mutate_task(task: dict[str, Any]) -> None:
                if self.suggested_window:
                    task["mode"] = "prayer_window"
                    task["window"] = self.suggested_window
                    task["anchor_prayer"] = None
                    task["offset_min"] = 0
                    task["fixed_start"] = None
                    task["fixed_end"] = None
                elif self.suggested_anchor is not None and self.suggested_offset is not None:
                    task["mode"] = "prayer_relative"
                    task["anchor_prayer"] = self.suggested_anchor
                    task["offset_min"] = int(self.suggested_offset)
                    task["window"] = None
                    task["fixed_start"] = None
                    task["fixed_end"] = None
                else:
                    task["mode"] = "fixed"
                    task["fixed_start"] = format_hhmm(s)
                    task["fixed_end"] = format_hhmm(e)
                    task["duration_min"] = max(_MIN_BLOCK_MIN, int(e) - int(s))
                    task["window"] = None
                    task["anchor_prayer"] = None
                    task["offset_min"] = 0

            target_types = (day_type,) if day_type in DAY_TYPES else DAY_TYPES
            profiles = data.get("day_profiles", {})
            for dt in target_types:
                for task in profiles.get(dt, []):
                    if isinstance(task, dict) and task.get("id") == self.task_id:
                        _mutate_task(task)
                        break

            for task in data.get("tasks", []):
                if isinstance(task, dict) and task.get("id") == self.task_id:
                    _mutate_task(task)
                    break
            return data

        raise ValueError(f"Unknown scope: {scope!r} (expected 'today' or 'permanent')")


# ---------------------------------------------------------------------------
# Internal Interval & Placement Helpers
# ---------------------------------------------------------------------------


def _window_bounds(window: str | None, prayers: dict[str, int], bedtime: int) -> tuple[int, int]:
    bounds = {
        "fajr_to_dhuhr": (int(prayers["Fajr"]), int(prayers["Dhuhr"])),
        "sunrise_to_dhuhr": (int(prayers["Sunrise"]), int(prayers["Dhuhr"])),
        "dhuhr_to_asr": (int(prayers["Dhuhr"]), int(prayers["Asr"])),
        "asr_to_maghrib": (int(prayers["Asr"]), int(prayers["Maghrib"])),
        "maghrib_to_isha": (int(prayers["Maghrib"]), int(prayers["Isha"])),
        "after_isha": (int(prayers["Isha"]), int(bedtime)),
    }
    raw_start, raw_end = bounds.get(window or "", (int(prayers["Fajr"]), int(bedtime)))
    return max(0, min(1440, raw_start)), max(0, min(1440, raw_end))


def _merge_intervals(intervals: list[tuple[int, int]]) -> list[tuple[int, int]]:
    if not intervals:
        return []
    ordered = sorted((s, e) for s, e in intervals if e > s)
    if not ordered:
        return []
    merged: list[tuple[int, int]] = [ordered[0]]
    for s, e in ordered[1:]:
        ps, pe = merged[-1]
        if s <= pe:
            merged[-1] = (ps, max(pe, e))
        else:
            merged.append((s, e))
    return merged


def _subtract_intervals(
    start: int,
    end: int,
    occupied: list[tuple[int, int]],
) -> list[tuple[int, int]]:
    """Return sorted free sub-intervals inside ``[start, end]``."""
    if end <= start:
        return []
    free: list[tuple[int, int]] = []
    cursor = start
    for os_, oe in _merge_intervals(occupied):
        if oe <= cursor:
            continue
        if os_ >= end:
            break
        if os_ > cursor:
            free.append((cursor, min(os_, end)))
        cursor = max(cursor, oe)
    if cursor < end:
        free.append((cursor, end))
    return free


def _free_spans(
    blocks: list[dict[str, Any]],
    start: int,
    end: int,
    exclude_id: str | None = None,
) -> list[tuple[int, int]]:
    occ = [
        (int(b["start"]), int(b["end"]))
        for b in blocks
        if exclude_id is None or b.get("id") != exclude_id
    ]
    return _subtract_intervals(start, end, occ)


def _clamp_slot(start: int, end: int, preserve_end_1440: bool = False) -> tuple[int, int]:
    if preserve_end_1440:
        s = max(0, min(1440 - _MIN_BLOCK_MIN, int(start)))
        return s, 1440
    s = max(0, min(1440 - _MIN_BLOCK_MIN, int(start)))
    e = max(s + _MIN_BLOCK_MIN, min(1440, int(end)))
    return s, e


def _build_block(
    task: dict[str, Any],
    start: int,
    end: int,
    overridden: bool = False,
) -> dict[str, Any]:
    s, e = _clamp_slot(start, end, preserve_end_1440=(task.get("id") == "sleep"))
    title = _tr_safe(task.get("title_key"), str(task.get("title", task["id"])))
    desc = _tr_safe(task.get("desc_key"), str(task.get("desc", "")))
    return {
        "id": task["id"],
        "start": s,
        "end": e,
        "title": title,
        "desc": desc,
        "cat": task.get("category", "custom"),
        "focusable": bool(task.get("focusable", False)),
        "habit": task.get("habit_key"),
        "mode": task.get("mode", "prayer_window"),
        "flexible": bool(task.get("flexible", False)),
        "anchor_prayer": task.get("anchor_prayer"),
        "offset_min": int(task.get("offset_min") or 0),
        "window": task.get("window"),
        "priority": int(task.get("priority") if task.get("priority") is not None else 1),
        "collision": False,
        "collision_with": [],
        "overridden": bool(overridden),
        "duration_min": e - s,
    }


def _apply_override(task: dict[str, Any], override: dict[str, Any]) -> dict[str, Any]:
    merged = dict(task)
    if "days_of_week" in merged and isinstance(merged["days_of_week"], list):
        merged["days_of_week"] = list(merged["days_of_week"])
    for key, val in override.items():
        if key == "reason":
            continue
        merged[key] = val
    if "mode" not in override and ("fixed_start" in override or "fixed_end" in override):
        merged["mode"] = "fixed"
    return merged


# ---------------------------------------------------------------------------
# Core Solver
# ---------------------------------------------------------------------------


def solve_day(
    target_date: date,
    prayers: dict[str, int],
    tasks: list[dict[str, Any]],
    day_overrides: dict[str, Any] | None = None,
    weekday_override: int | None = None,
    day_type: str | None = None,
    day_type_overridden: bool = False,
    ignore_weekdays: bool = False,
) -> SolvedDay:
    """Solve a single day's schedule from dynamic tasks and prayer times."""
    active_weekday = target_date.weekday() if weekday_override is None else int(weekday_override)
    eff_day_type = day_type if day_type in DAY_TYPES else ("friday" if active_weekday == 4 else "work_day")
    bedtime = compute_bedtime(prayers)
    iso = target_date.isoformat()
    today_overrides: dict[str, Any] = {}
    if isinstance(day_overrides, dict) and isinstance(day_overrides.get(iso), dict):
        today_overrides = day_overrides[iso]

    fixed_tasks: list[tuple[dict[str, Any], bool]] = []
    relative_tasks: list[tuple[dict[str, Any], bool]] = []
    window_tasks: list[tuple[int, dict[str, Any], bool]] = []

    for idx, raw_task in enumerate(tasks):
        if not isinstance(raw_task, dict):
            continue
        tid = raw_task.get("id")
        if not tid:
            continue
        if not raw_task.get("enabled", True):
            continue
        if not ignore_weekdays:
            days = raw_task.get("days_of_week", _ALL_DAYS)
            if active_weekday not in days:
                continue

        override = today_overrides.get(tid)
        overridden = isinstance(override, dict)
        eff = _apply_override(raw_task, override) if overridden else dict(raw_task)
        if not eff.get("enabled", True):
            continue

        mode = eff.get("mode", "prayer_window")
        if mode == "fixed":
            fixed_tasks.append((eff, overridden))
        elif mode == "prayer_relative":
            relative_tasks.append((eff, overridden))
        elif mode == "prayer_window":
            window_tasks.append((idx, eff, overridden))
        else:
            window_tasks.append((idx, eff, overridden))

    blocks: list[dict[str, Any]] = []
    unplaced: list[dict[str, Any]] = []

    # 1. Place fixed (and fixed-overridden) tasks first.
    for task, overridden in fixed_tasks:
        fs = task.get("fixed_start")
        fe = task.get("fixed_end")
        if fs is None:
            unplaced.append({
                "id": task["id"],
                "title": task.get("title", task["id"]),
                "mode": "fixed",
                "duration_min": int(task.get("duration_min") or 60),
                "reason": "Missing fixed_start time.",
            })
            continue
        start = parse_hhmm(fs)
        if fe is not None:
            end = parse_hhmm(fe)
            if end <= start:
                end = 1440 if end == 0 else start + max(_MIN_BLOCK_MIN, int(task.get("duration_min") or 60))
        else:
            end = start + max(_MIN_BLOCK_MIN, int(task.get("duration_min") or 60))
        blocks.append(_build_block(task, start, end, overridden=overridden))

    # 2. Place prayer-relative tasks.
    for task, overridden in relative_tasks:
        anchor_name = task.get("anchor_prayer") or "Fajr"
        anchor_min = bedtime if anchor_name == "Bedtime" else int(prayers.get(anchor_name, prayers["Fajr"]))
        start = anchor_min + int(task.get("offset_min") or 0)
        if task["id"] == "sleep":
            end = 1440
        else:
            dur = max(_MIN_BLOCK_MIN, int(task.get("duration_min") or 30))
            end = start + dur
        blocks.append(_build_block(task, start, end, overridden=overridden))

    # 3. Pack prayer-window tasks by (priority, original_index).
    window_tasks.sort(key=lambda item: (int(item[1].get("priority", 1)), item[0]))
    for _, task, overridden in window_tasks:
        win_key = task.get("window") or "fajr_to_dhuhr"
        win_label = _WINDOW_LABELS.get(win_key, win_key)
        win_start, win_end = _window_bounds(win_key, prayers, bedtime)
        desired = max(_MIN_BLOCK_MIN, int(task.get("duration_min") or 60))

        if win_end - win_start < _MIN_BLOCK_MIN:
            unplaced.append({
                "id": task["id"],
                "title": task.get("title", task["id"]),
                "window": win_key,
                "duration_min": desired,
                "reason": f"No available time in {win_label}.",
            })
            continue

        free = _free_spans(blocks, win_start, win_end)
        fit = next(((fs, fe) for fs, fe in free if (fe - fs) >= desired), None)
        if fit is not None:
            blocks.append(_build_block(task, fit[0], fit[0] + desired, overridden=overridden))
            continue

        longest = max(free, key=lambda iv: iv[1] - iv[0], default=None)
        min_fit = min(_MIN_SHRUNK_MIN, desired)
        if longest is not None and (longest[1] - longest[0]) >= min_fit:
            blocks.append(_build_block(task, longest[0], longest[1], overridden=overridden))
        else:
            max_open = (longest[1] - longest[0]) if longest is not None else 0
            unplaced.append({
                "id": task["id"],
                "title": task.get("title", task["id"]),
                "window": win_key,
                "duration_min": desired,
                "reason": (
                    f"Not enough free time in {win_label} "
                    f"(need {desired}m, max open {max_open}m)."
                ),
            })

    # 4. Sort and detect all pairwise collisions.
    blocks.sort(key=lambda b: (int(b["start"]), int(b["end"])))
    collisions: list[CollisionWarning] = []
    for i in range(len(blocks)):
        b1 = blocks[i]
        for j in range(i + 1, len(blocks)):
            b2 = blocks[j]
            if b2["start"] >= b1["end"]:
                break
            ov_start = max(b1["start"], b2["start"])
            ov_end = min(b1["end"], b2["end"])
            overlap = ov_end - ov_start
            if overlap <= 0:
                continue
            b1["collision"] = True
            b2["collision"] = True
            if b2["title"] not in b1["collision_with"]:
                b1["collision_with"].append(b2["title"])
            if b1["title"] not in b2["collision_with"]:
                b2["collision_with"].append(b1["title"])
            collisions.append(
                CollisionWarning(
                    task_id=b2["id"],
                    task_title=b2["title"],
                    other_id=b1["id"],
                    other_title=b1["title"],
                    overlap_min=overlap,
                    message=(
                        f"{b1['title']} overlaps {b2['title']} by {overlap}m "
                        f"({fmt_min(ov_start)}–{fmt_min(ov_end)})."
                    ),
                )
            )

    # 5. Build badges.
    badges: list[str] = []
    day_type_fallback = DAY_TYPE_LABELS.get(eff_day_type, "Work Day")
    try:
        from i18n import tr, tr_day_type  # noqa: PLC0415

        badges.append(tr_day_type(eff_day_type, single=True))
        if day_type_overridden:
            badges.append(tr("badge_today_override"))
        if int(prayers["Isha"]) >= 20 * 60 + 30:
            badges.append(tr("badge_late_isha"))
        morning_ids = {"tahajjud", "fajr", "shower", "morning_prep", "morning_rest", "commute_prep"}
        morning_cutoff = min(int(prayers.get("Sunrise", 7 * 60)) + 30, 8 * 60)
        has_fajr_collision = any(
            c.task_id in morning_ids
            or c.other_id in morning_ids
            or any(
                b["id"] in (c.task_id, c.other_id) and b["start"] < morning_cutoff
                for b in blocks
                if b.get("mode") == "fixed"
            )
            for c in collisions
        )
        if has_fajr_collision:
            badges.append(tr("badge_morning_collision"))
        if any(b["overridden"] for b in blocks):
            badges.append(tr("badge_custom_overrides"))
        if unplaced:
            badges.append(tr("badge_unplaced", count=len(unplaced)))
    except Exception:
        badges.append(day_type_fallback)
        if day_type_overridden:
            badges.append("Today Override")
        if int(prayers["Isha"]) >= 20 * 60 + 30:
            badges.append("Late Isha")
        morning_ids = {"tahajjud", "fajr", "shower", "morning_prep", "morning_rest", "commute_prep"}
        morning_cutoff = min(int(prayers.get("Sunrise", 7 * 60)) + 30, 8 * 60)
        has_fajr_collision = any(
            c.task_id in morning_ids
            or c.other_id in morning_ids
            or any(
                b["id"] in (c.task_id, c.other_id) and b["start"] < morning_cutoff
                for b in blocks
                if b.get("mode") == "fixed"
            )
            for c in collisions
        )
        if has_fajr_collision:
            badges.append("Morning Prayer Collision")
        if any(b["overridden"] for b in blocks):
            badges.append("Custom Overrides")
        if unplaced:
            badges.append(f"{len(unplaced)} Unplaced")

    return SolvedDay(
        date=target_date,
        prayers=dict(prayers),
        bedtime=bedtime,
        blocks=blocks,
        collisions=collisions,
        badges=badges,
        unplaced=unplaced,
        day_type=eff_day_type,
    )


# ---------------------------------------------------------------------------
# Recommendation Engine
# ---------------------------------------------------------------------------


def _straddles_adhan(start: int, end: int, prayers: dict[str, int]) -> str | None:
    for p_name in ADHAN_PRAYERS:
        p_time = prayers.get(p_name)
        if p_time is None:
            continue
        if start < int(p_time) < end:
            return p_name
    return None


def _window_for_slot(
    start: int,
    end: int,
    prayers: dict[str, int],
    bedtime: int,
) -> str | None:
    for win_key, _ in PRAYER_WINDOWS:
        ws, we = _window_bounds(win_key, prayers, bedtime)
        if ws <= start and end <= we:
            return win_key
    return None


def _rec_id(kind: str, task_id: str, suggested_start: int) -> str:
    return f"{kind}:{task_id}:{int(suggested_start)}"


def _is_flexible_block(blk: dict[str, Any], task_map: dict[str, dict[str, Any]]) -> bool:
    if "flexible" in blk:
        return bool(blk["flexible"])
    src = task_map.get(blk.get("id", ""))
    return bool(src.get("flexible", False)) if src else False


def _is_protected_for_split(blk: dict[str, Any]) -> bool:
    return blk.get("cat") in ("prayer", "rest") or blk.get("id") in ("sleep", "reading")


def _is_protected_for_late(blk: dict[str, Any]) -> bool:
    return blk.get("cat") == "prayer" or blk.get("id") in ("sleep", "reading")


def _is_protected_for_gap(blk: dict[str, Any]) -> bool:
    return blk.get("cat") in ("prayer", "rest") or blk.get("id") in ("sleep", "reading")


def _find_clean_slot(
    blocks: list[dict[str, Any]],
    prayers: dict[str, int],
    exclude_id: str,
    search_start: int,
    search_end: int,
    duration: int,
    prefer_latest: bool = False,
) -> tuple[int, int] | None:
    """Find a free slot of ``duration`` minutes that does not straddle an adhan."""
    if search_end - search_start < duration:
        return None
    blocked_adhans = [
        (int(prayers[p]), int(prayers[p]) + 15)
        for p in ADHAN_PRAYERS
        if p in prayers
    ]
    occ = [
        (int(b["start"]), int(b["end"]))
        for b in blocks
        if b.get("id") != exclude_id
    ]
    occ.extend(blocked_adhans)
    free = _subtract_intervals(max(0, search_start), min(1440, search_end), occ)
    fitting = [(fs, fe) for fs, fe in free if (fe - fs) >= duration]
    if not fitting:
        return None
    if prefer_latest:
        fs, fe = fitting[-1]
        return fe - duration, fe
    fs, _ = fitting[0]
    return fs, fs + duration


def generate_recommendations(
    blocks: list[dict[str, Any]],
    prayers: dict[str, int],
    tasks: list[dict[str, Any]] | None = None,
    target_date: date | None = None,  # noqa: ARG001 - kept for API contract compatibility
    bedtime: int | None = None,
    dismissed_ids: set[str] | list[str] | None = None,
) -> list[Recommendation]:
    """Scan solved blocks and produce deduplicated schedule recommendations."""
    bt = compute_bedtime(prayers) if bedtime is None else int(bedtime)
    dismissed = set(dismissed_ids or ())
    task_map = {
        t["id"]: t
        for t in (tasks or [])
        if isinstance(t, dict) and t.get("id")
    }
    ordered = sorted(blocks, key=lambda b: (int(b["start"]), int(b["end"])))
    candidates: list[Recommendation] = []

    # 1. Prayer splits
    for blk in ordered:
        if _is_protected_for_split(blk) or not _is_flexible_block(blk, task_map):
            continue
        bs, be = int(blk["start"]), int(blk["end"])
        dur = be - bs
        if dur < _MIN_BLOCK_MIN:
            continue

        crossed_prayer: str | None = None
        for p_name in ADHAN_PRAYERS:
            p_time = prayers.get(p_name)
            if p_time is None:
                continue
            pt = int(p_time)
            if bs < pt < be:
                crossed_prayer = p_name
                break
        if crossed_prayer is None:
            continue

        pt = int(prayers[crossed_prayer])
        after_slot = _find_clean_slot(ordered, prayers, blk["id"], pt + 20, bt, dur, prefer_latest=False)
        before_slot = _find_clean_slot(
            ordered,
            prayers,
            blk["id"],
            int(prayers.get("Fajr", 0)),
            pt - 5,
            dur,
            prefer_latest=True,
        )
        options = [s for s in (after_slot, before_slot) if s is not None]
        if not options:
            # Allow shifting after prayer even slightly past bedtime if no earlier slot exists
            fallback = _find_clean_slot(ordered, prayers, blk["id"], pt + 20, 1440, dur, prefer_latest=False)
            if fallback is not None:
                options.append(fallback)
        if not options:
            continue

        best_s, best_e = min(options, key=lambda slot: abs(slot[0] - bs))
        s_anchor: str | None = None
        s_offset: int | None = None
        if after_slot is not None and (best_s, best_e) == after_slot and best_s == pt + 20:
            s_anchor = crossed_prayer
            s_offset = 20

        rec_id = _rec_id("prayer_split", blk["id"], best_s)
        if rec_id in dismissed:
            continue
        candidates.append(
            Recommendation(
                id=rec_id,
                kind="prayer_split",
                task_id=blk["id"],
                task_title=blk["title"],
                reason=(
                    f"Crosses {crossed_prayer} ({fmt_min(pt)}); shift to "
                    f"{fmt_min(best_s)}–{fmt_min(best_e)} to protect prayer."
                ),
                current_slot=(bs, be),
                suggested_slot=(best_s, best_e),
                suggested_window=_window_for_slot(best_s, best_e, prayers, bt),
                suggested_anchor=s_anchor,
                suggested_offset=s_offset,
            )
        )

    # 2. Late-night drift past bedtime
    for blk in ordered:
        if _is_protected_for_late(blk) or not _is_flexible_block(blk, task_map):
            continue
        bs, be = int(blk["start"]), int(blk["end"])
        if be <= bt:
            continue
        dur = be - bs
        if dur < _MIN_BLOCK_MIN:
            continue

        preferred_ranges = [
            (int(prayers.get("Isha", 0)) + 20, bt),
            (int(prayers.get("Asr", 0)), int(prayers.get("Maghrib", bt))),
            (int(prayers.get("Fajr", 0)), bt),
        ]
        chosen: tuple[int, int] | None = None
        for rs, re in preferred_ranges:
            chosen = _find_clean_slot(ordered, prayers, blk["id"], rs, re, dur, prefer_latest=False)
            if chosen is not None:
                break
        if chosen is None:
            # Try fitting a trimmed duration (>= 25m) before bedtime
            free_before_bt = _subtract_intervals(
                int(prayers.get("Fajr", 0)),
                bt,
                [(int(b["start"]), int(b["end"])) for b in ordered if b["id"] != blk["id"]]
                + [(int(prayers[p]), int(prayers[p]) + 15) for p in ADHAN_PRAYERS if p in prayers],
            )
            longest = max(free_before_bt, key=lambda iv: iv[1] - iv[0], default=None)
            if longest is not None and (longest[1] - longest[0]) >= _MIN_SHRUNK_MIN:
                chosen = (longest[0], longest[1])
        if chosen is None:
            continue

        cs, ce = chosen
        rec_id = _rec_id("late_drift", blk["id"], cs)
        if rec_id in dismissed:
            continue
        candidates.append(
            Recommendation(
                id=rec_id,
                kind="late_drift",
                task_id=blk["id"],
                task_title=blk["title"],
                reason=(
                    f"Extends {be - bt}m past bedtime ({fmt_min(bt)}); pull into "
                    f"{fmt_min(cs)}–{fmt_min(ce)}."
                ),
                current_slot=(bs, be),
                suggested_slot=(cs, ce),
                suggested_window=_window_for_slot(cs, ce, prayers, bt),
            )
        )

    # 3. Dead gaps (> 30m unused gap between blocks, split around adhans + 15m buffer)
    if len(ordered) >= 2:
        raw_gaps: list[tuple[int, int]] = []
        cursor = int(ordered[0]["end"])
        for blk in ordered[1:]:
            bs, be = int(blk["start"]), int(blk["end"])
            if bs > cursor:
                raw_gaps.append((cursor, bs))
            cursor = max(cursor, be)

        adhan_buffers = [
            (int(prayers[p]), int(prayers[p]) + 15)
            for p in ADHAN_PRAYERS
            if p in prayers
        ]
        usable_gaps: list[tuple[int, int]] = []
        for gs, ge in raw_gaps:
            for sgs, sge in _subtract_intervals(gs, ge, adhan_buffers):
                if (sge - sgs) > 30:
                    usable_gaps.append((sgs, sge))

        for gs, ge in usable_gaps:
            gap_len = ge - gs
            # Find a later flexible non-protected task that fits cleanly in this gap
            later_fits = [
                blk
                for blk in ordered
                if not _is_protected_for_gap(blk)
                and _is_flexible_block(blk, task_map)
                and int(blk["start"]) >= ge
                and (int(blk["end"]) - int(blk["start"])) <= gap_len
                and _straddles_adhan(gs, gs + (int(blk["end"]) - int(blk["start"])), prayers) is None
            ]
            if not later_fits:
                continue
            target = later_fits[0]
            ts, te = int(target["start"]), int(target["end"])
            dur = te - ts
            cs, ce = gs, gs + dur
            rec_id = _rec_id("dead_gap", target["id"], cs)
            if rec_id in dismissed:
                continue
            candidates.append(
                Recommendation(
                    id=rec_id,
                    kind="dead_gap",
                    task_id=target["id"],
                    task_title=target["title"],
                    reason=(
                        f"{gap_len}m unused gap ({fmt_min(gs)}–{fmt_min(ge)}); move "
                        f"'{target['title']}' earlier to consolidate free time."
                    ),
                    current_slot=(ts, te),
                    suggested_slot=(cs, ce),
                    suggested_window=_window_for_slot(cs, ce, prayers, bt),
                )
            )

    # Deduplicate by task_id keeping highest priority (prayer_split > late_drift > dead_gap)
    best_by_task: dict[str, Recommendation] = {}
    for rec in candidates:
        existing = best_by_task.get(rec.task_id)
        if existing is None:
            best_by_task[rec.task_id] = rec
            continue
        rec_rank = (_REC_PRIORITY.get(rec.kind, 99), rec.suggested_slot[0])
        old_rank = (_REC_PRIORITY.get(existing.kind, 99), existing.suggested_slot[0])
        if rec_rank < old_rank:
            best_by_task[rec.task_id] = rec

    result = list(best_by_task.values())
    result.sort(key=lambda r: (_REC_PRIORITY.get(r.kind, 99), r.current_slot[0]))
    return result
