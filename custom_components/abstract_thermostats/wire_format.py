"""Shared wire-format helpers for ESPHome set_rooms and room_targets text.

Contract: ``contract/set-rooms-v1.md`` and ``contract/room-targets-v1.md``.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

SET_ROOMS_VERSION = "v1"
SET_ROOMS_FIELD_COUNT = 10
MAX_SET_ROOMS_TEXT_FIELD = 40
MAX_SCHEDULE_NAME = 24
MAX_SCHEDULES_PER_ROOM = 6


def sanitize_pipe_semicolon(value: Any, *, max_len: int = MAX_SET_ROOMS_TEXT_FIELD) -> str:
    """Strip characters that would break the set_rooms pipe/semicolon record."""
    text = "" if value is None else str(value)
    text = text.replace("|", " ").replace(";", " ").strip()
    if max_len > 0 and len(text) > max_len:
        return text[: max(0, max_len - 3)].rstrip() + "..."
    return text


def sanitize_schedule_token(value: Any, *, max_len: int = MAX_SCHEDULE_NAME) -> str:
    """Strip set_rooms and schedule-list separators from one id or name."""
    text = sanitize_pipe_semicolon(value, max_len=max_len)
    for ch in (",", "~", "*"):
        text = text.replace(ch, " ")
    return " ".join(text.split())


def format_schedule_list(
    items: list[tuple[str, str, bool]],
    *,
    limit: int = MAX_SCHEDULES_PER_ROOM,
) -> str:
    """Encode schedules as ``id~name`` pairs. A leading ``*`` marks the active one.

    Schedules past ``limit`` are omitted. A trailing ``+N`` counts those left off
    the dial ring.
    """
    parts: list[str] = []
    omitted = 0
    for schedule_id, name, active in items:
        sid = sanitize_schedule_token(schedule_id, max_len=32)
        label = sanitize_schedule_token(name)
        if not sid:
            continue
        if len(parts) >= limit:
            omitted += 1
            continue
        if not label:
            label = sid
        mark = "*" if active else ""
        parts.append(f"{mark}{sid}~{label}")
    body = ",".join(parts)
    if omitted:
        return f"{body},+{omitted}" if body else f"+{omitted}"
    return body


def room_targets_key_ok(area_id: str) -> bool:
    """Return False when an area id would break the room_targets map format."""
    return bool(area_id) and "=" not in area_id and ";" not in area_id


@dataclass(frozen=True, slots=True)
class SetRoomsRecord:
    """One room row in a v1 set_rooms payload."""

    area_id: str
    name: str
    temperature: float | None
    target: float | None
    action: str
    icon: str
    schedule: str
    mode: str = ""
    hold: str = ""
    schedules: str = ""


def format_set_rooms(records: list[SetRoomsRecord]) -> str:
    """Serialise room records to the v1 set_rooms wire string.

    Trailing ``mode``, ``hold`` and ``schedules`` are always written. Firmware
    that stops after ``schedule`` ignores them.
    """
    parts: list[str] = []
    for record in records:
        temp = "" if record.temperature is None else f"{record.temperature:.1f}"
        target = "" if record.target is None else f"{record.target:.1f}"
        name = sanitize_pipe_semicolon(record.name)
        action = sanitize_pipe_semicolon(record.action, max_len=16)
        icon = sanitize_pipe_semicolon(record.icon, max_len=32)
        schedule = sanitize_pipe_semicolon(record.schedule)
        mode = sanitize_pipe_semicolon(record.mode, max_len=16)
        hold = "1" if str(record.hold).strip() == "1" else ""
        schedules = record.schedules.replace("|", " ").replace(";", " ")
        parts.append(
            f"{record.area_id}|{name}|{temp}|{target}|{action}|{icon}|{schedule}|{mode}|{hold}|{schedules}"
        )
    return f"{SET_ROOMS_VERSION};" + ";".join(parts)
