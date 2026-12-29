"""Dynamic Task & Recommendation Engine for Amman Schedule.

Stdlib-only scheduler that solves daily blocks around prayer times, detects
collisions and unplaced window tasks, and generates actionable schedule
recommendations (prayer splits, late-night drift, dead gaps).
"""

from __future__ import annotations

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
) -> dict[str, Any]:
    return {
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


def default_tasks() -> list[dict[str, Any]]:
    """Seed the default Amman schedule tasks preserving historical block IDs."""
    return [
        _make_task(
            id="tahajjud",
            title="Wake Up & Tahajjud",
            desc="Wudu, quiet prayer, and du'a.",
            category="prayer",
            duration_min=40,
            days_of_week=_ALL_DAYS,
            habit_key="tahajjud",
            mode="prayer_relative",
            anchor_prayer="Fajr",
            offset_min=-40,
            priority=1,
            flexible=False,
        ),
        _make_task(
            id="fajr",
            title="Fajr in Mosque",
            desc="Congregation + morning adhkar.",
            category="prayer",
            duration_min=30,
            days_of_week=_ALL_DAYS,
            habit_key="fajr",
            mode="prayer_relative",
            anchor_prayer="Fajr",
            offset_min=0,
            priority=1,
            flexible=False,
        ),
        _make_task(
            id="shower",
            title="Shower & Breakfast",
            desc="Clean transition before your morning block.",
            category="routine",
            duration_min=30,
            days_of_week=_ALL_DAYS,
            mode="prayer_relative",
            anchor_prayer="Fajr",
            offset_min=30,
            priority=1,
            flexible=True,
        ),
        _make_task(
            id="uni",
            title="University (Fixed)",
            desc="Lectures & labs + Dhuhr on campus.",
            category="uni",
            duration_min=390,
            days_of_week=[0, 2],
            mode="fixed",
            fixed_start="06:30",
            fixed_end="13:00",
            priority=1,
            flexible=False,
        ),
        _make_task(
            id="sprech_am",
            title="SprechCard (Dev / Video)",
            desc="Peak deep-work block. Alternate coding & video days.",
            category="work",
            duration_min=150,
            days_of_week=[1, 3, 4, 5, 6],
            focusable=True,
            habit_key="sprechcard",
            mode="prayer_window",
            window="fajr_to_dhuhr",
            priority=1,
            flexible=True,
        ),
        _make_task(
            id="uni_study",
            title="Uni Studying",
            desc="Focused coursework and lecture review.",
            category="uni",
            duration_min=120,
            days_of_week=[1, 3, 4, 5, 6],
            focusable=True,
            habit_key="uni_study",
            mode="prayer_window",
            window="fajr_to_dhuhr",
            priority=2,
            flexible=True,
        ),
        _make_task(
            id="dhuhr_rest",
            title="Dhuhr, Lunch & Qailulah",
            desc="Prayer, lunch, and midday rest / nap.",
            category="rest",
            duration_min=90,
            days_of_week=_ALL_DAYS,
            mode="prayer_window",
            window="dhuhr_to_asr",
            priority=1,
            flexible=False,
        ),
        _make_task(
            id="afternoon",
            title="Asr + Uni / SprechCard",
            desc="Wrap up study goals or lighter SprechCard tasks.",
            category="work",
            duration_min=90,
            days_of_week=_ALL_DAYS,
            focusable=True,
            habit_key="uni_study",
            mode="prayer_window",
            window="asr_to_maghrib",
            priority=1,
            flexible=True,
        ),
        _make_task(
            id="family",
            title="Maghrib & Family Time",
            desc="Prayer, evening adhkar, dinner/tea with family.",
            category="family",
            duration_min=60,
            days_of_week=_ALL_DAYS,
            mode="prayer_window",
            window="maghrib_to_isha",
            priority=1,
            flexible=False,
        ),
        _make_task(
            id="isha",
            title="Isha Prayer",
            desc="Pray Isha and reset for the evening block.",
            category="prayer",
            duration_min=20,
            days_of_week=_ALL_DAYS,
            mode="prayer_relative",
            anchor_prayer="Isha",
            offset_min=0,
            priority=1,
            flexible=False,
        ),
        _make_task(
            id="sprech_pm",
            title="SprechCard Dev / Video",
            desc="Evening coding, planning, or video edits.",
            category="work",
            duration_min=60,
            days_of_week=_ALL_DAYS,
            focusable=True,
            habit_key="sprechcard",
            mode="prayer_window",
            window="after_isha",
            priority=1,
            flexible=True,
        ),
        _make_task(
            id="rl",
            title="Rocket League (1h Cap)",
            desc="Training + ranked — hard cap protects bedtime.",
            category="game",
            duration_min=60,
            days_of_week=_ALL_DAYS,
            mode="prayer_window",
            window="after_isha",
            priority=2,
            flexible=True,
        ),
        _make_task(
            id="reading",
            title="Reading a Book",
            desc="Screens off before sleep.",
            category="reading",
            duration_min=30,
            days_of_week=_ALL_DAYS,
            focusable=True,
            habit_key="reading",
            mode="prayer_relative",
            anchor_prayer="Bedtime",
            offset_min=-30,
            priority=1,
            flexible=False,
        ),
        _make_task(
            id="sleep",
            title="Sleep",
            desc="Protect sleep for Tahajjud & Fajr.",
            category="rest",
            duration_min=420,
            days_of_week=_ALL_DAYS,
            habit_key="sleep_rl",
            mode="prayer_relative",
            anchor_prayer="Bedtime",
            offset_min=0,
            priority=1,
            flexible=False,
        ),
    ]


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


def ensure_tasks_config(data: dict[str, Any]) -> bool:
    """Seed missing ``tasks`` / ``day_overrides`` and normalize task keys.

    Returns ``True`` if ``data`` was modified, ``False`` otherwise.
    """
    modified = False

    if not isinstance(data.get("tasks"), list) or len(data["tasks"]) == 0:
        data["tasks"] = default_tasks()
        modified = True
    else:
        for task in data["tasks"]:
            if not isinstance(task, dict):
                continue
            for key, default_val in _TASK_SCHEMA_DEFAULTS.items():
                if key not in task:
                    task[key] = list(default_val) if isinstance(default_val, list) else default_val
                    modified = True

    if not isinstance(data.get("day_overrides"), dict):
        data["day_overrides"] = {}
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
            for task in data.get("tasks", []):
                if task.get("id") != self.task_id:
                    continue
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
    return {
        "id": task["id"],
        "start": s,
        "end": e,
        "title": task.get("title", task["id"]),
        "desc": task.get("desc", ""),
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
) -> SolvedDay:
    """Solve a single day's schedule from dynamic tasks and prayer times."""
    active_weekday = target_date.weekday() if weekday_override is None else int(weekday_override)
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
    has_uni = any(b["id"] == "uni" for b in blocks)
    badges.append("Uni Day" if has_uni else "Open Day")

    if int(prayers["Isha"]) >= 20 * 60 + 30:
        badges.append("Summer Mode: Late Isha")

    morning_ids = {"tahajjud", "fajr", "shower"}
    morning_cutoff = min(int(prayers.get("Sunrise", 7 * 60)) + 30, 8 * 60)
    has_fajr_collision = any(
        c.task_id in morning_ids
        or c.other_id in morning_ids
        or any(
            b["id"] in (c.task_id, c.other_id) and b["start"] < morning_cutoff
            for b in blocks
            if b["id"] == "uni"
        )
        for c in collisions
    )
    if has_fajr_collision:
        badges.append("Winter Fajr Collision")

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
