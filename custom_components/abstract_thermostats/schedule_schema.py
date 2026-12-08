"""Validate room schedule documents and accumulate human-readable issues.

See ``contract/room-schedules-v1.schema.json`` and ``contract/set-rooms-v1.md``.
"""

from __future__ import annotations

from dataclasses import dataclass
import math
import re
import uuid
from typing import Any

from .const import (
    MAX_TEMP,
    MIN_TEMP,
    SCHEDULE_ISSUE_MAX_ATTR,
    SCHEDULE_MODE_HEAT_COOL,
    SCHEDULE_MODE_OFF,
    SCHEDULE_MODES,
)
from .schedules_models import RoomSchedule, ScheduleEntry

_TIME_RE = re.compile(r"^([01]?\d|2[0-3]):([0-5]\d)$")


@dataclass(slots=True, frozen=True)
class ValidationIssue:
    """One validation problem with a dotted path for diagnostics."""

    path: str
    message: str

    def as_text(self) -> str:
        return f"{self.path}: {self.message}" if self.path else self.message


def as_bool(value: Any, default: bool = False) -> bool:
    """Parse a boolean without treating the string ``false`` as true."""
    if isinstance(value, bool):
        return value
    if value in (None, ""):
        return default
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        return value != 0
    if isinstance(value, str):
        text = value.strip().lower()
        if text in ("1", "true", "yes", "on"):
            return True
        if text in ("0", "false", "no", "off"):
            return False
        return default
    return bool(value)


def normalise_time(value: Any) -> str | None:
    """Return HH:MM or None when the value is not a valid clock time."""
    if value is None:
        return None
    text = str(value).strip()
    match = _TIME_RE.match(text)
    if not match:
        return None
    return f"{int(match.group(1)):02d}:{int(match.group(2)):02d}"


def summarise_issues(
    issues: list[ValidationIssue], *, max_items: int = SCHEDULE_ISSUE_MAX_ATTR
) -> list[str]:
    """Cap issue messages for climate attributes and the Lovelace card."""
    texts = [issue.as_text() for issue in issues]
    if len(texts) <= max_items:
        return texts
    omitted = len(texts) - max_items
    return texts[:max_items] + [f"…and {omitted} more"]


def validate_schedule_entry(
    raw: Any, *, path: str = "entry"
) -> tuple[ScheduleEntry | None, list[ValidationIssue]]:
    """Validate one timed mode/setpoint entry."""
    issues: list[ValidationIssue] = []
    if not isinstance(raw, dict):
        return None, [ValidationIssue(path, "must be an object")]
    clock = normalise_time(raw.get("time"))
    if clock is None:
        issues.append(ValidationIssue(f"{path}.time", "must be HH:MM (00:00–23:59)"))
    mode = str(raw.get("mode", "")).strip().lower().replace("-", "_")
    if mode == "heatcool":
        mode = SCHEDULE_MODE_HEAT_COOL
    if mode not in SCHEDULE_MODES:
        issues.append(
            ValidationIssue(
                f"{path}.mode",
                f"must be one of {', '.join(sorted(SCHEDULE_MODES))}",
            )
        )
        mode = ""
    setpoint: float | None = None
    if mode and mode != SCHEDULE_MODE_OFF:
        try:
            setpoint = float(raw.get("setpoint"))
        except (TypeError, ValueError):
            issues.append(ValidationIssue(f"{path}.setpoint", "must be a number"))
        else:
            if not math.isfinite(setpoint):
                issues.append(ValidationIssue(f"{path}.setpoint", "must be finite"))
                setpoint = None
            elif setpoint < MIN_TEMP or setpoint > MAX_TEMP:
                issues.append(
                    ValidationIssue(
                        f"{path}.setpoint",
                        f"must be between {MIN_TEMP} and {MAX_TEMP}",
                    )
                )
    if issues or clock is None or not mode:
        return None, issues
    return ScheduleEntry(time=clock, mode=mode, setpoint=setpoint), []


def validate_room_schedule(
    raw: Any,
    *,
    path: str = "schedule",
    force_id: str | None = None,
    strict_entries: bool = False,
) -> tuple[RoomSchedule | None, list[ValidationIssue]]:
    """Validate one named schedule.

    When ``strict_entries`` is True, any invalid entry fails the whole schedule
    (service writes). When False, invalid entries are skipped (storage load).
    """
    issues: list[ValidationIssue] = []
    if not isinstance(raw, dict):
        return None, [ValidationIssue(path, "must be an object")]

    schedule_id = force_id or str(raw.get("id") or "").strip() or uuid.uuid4().hex[:8]
    name = str(raw.get("name") or "").strip() or "Schedule"
    active = as_bool(raw.get("active", False))
    entries_raw = raw.get("entries")
    if entries_raw is None:
        entries_raw = []
    if not isinstance(entries_raw, list):
        return None, [ValidationIssue(f"{path}.entries", "must be a list")]

    entries: list[ScheduleEntry] = []
    seen_times: set[str] = set()
    for index, item in enumerate(entries_raw):
        entry_path = f"{path}.entries[{index}]"
        entry, entry_issues = validate_schedule_entry(item, path=entry_path)
        if entry_issues:
            issues.extend(entry_issues)
            if strict_entries:
                return None, issues
            continue
        assert entry is not None
        if entry.time in seen_times:
            dup = ValidationIssue(f"{entry_path}.time", f"duplicate time {entry.time}")
            issues.append(dup)
            if strict_entries:
                return None, issues
            continue
        seen_times.add(entry.time)
        entries.append(entry)

    entries.sort(key=lambda item: item.time)
    return (
        RoomSchedule(
            id=schedule_id,
            name=name,
            active=active,
            entries=tuple(entries),
        ),
        issues,
    )


def validate_room_schedules(
    raw: Any,
    *,
    path: str = "schedules",
    strict: bool = False,
) -> tuple[list[RoomSchedule], list[ValidationIssue]]:
    """Validate a room's schedule list. At most one may be active."""
    issues: list[ValidationIssue] = []
    if raw is None:
        return [], []
    if not isinstance(raw, list):
        return [], [ValidationIssue(path, "must be a list")]

    schedules: list[RoomSchedule] = []
    seen_ids: set[str] = set()
    seen_active = False
    for index, item in enumerate(raw):
        item_path = f"{path}[{index}]"
        schedule, schedule_issues = validate_room_schedule(
            item,
            path=item_path,
            strict_entries=strict,
        )
        if schedule is None:
            issues.extend(schedule_issues)
            if strict:
                return [], issues
            continue
        # Non-fatal skips (lenient) still surface as issues.
        issues.extend(schedule_issues)
        if schedule.id in seen_ids:
            issues.append(
                ValidationIssue(f"{item_path}.id", f"duplicate id {schedule.id}")
            )
            if strict:
                return [], issues
            continue
        seen_ids.add(schedule.id)
        if schedule.active:
            if seen_active:
                issues.append(
                    ValidationIssue(
                        f"{item_path}.active",
                        "only one schedule may be active; deactivated",
                    )
                )
                schedule = RoomSchedule(
                    id=schedule.id,
                    name=schedule.name,
                    active=False,
                    entries=schedule.entries,
                )
            else:
                seen_active = True
        schedules.append(schedule)

    if strict:
        fatal = [issue for issue in issues if "deactivated" not in issue.message]
        if fatal:
            return [], fatal
    return schedules, issues
