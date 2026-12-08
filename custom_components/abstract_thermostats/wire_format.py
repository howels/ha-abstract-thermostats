"""Shared wire-format helpers for ESPHome set_rooms and room_targets text.

Contract: ``contract/set-rooms-v1.md`` and ``contract/room-targets-v1.md``.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

SET_ROOMS_VERSION = "v1"
SET_ROOMS_FIELD_COUNT = 7
MAX_SET_ROOMS_TEXT_FIELD = 40


def sanitize_pipe_semicolon(value: Any, *, max_len: int = MAX_SET_ROOMS_TEXT_FIELD) -> str:
    """Strip characters that would break the set_rooms pipe/semicolon record."""
    text = "" if value is None else str(value)
    text = text.replace("|", " ").replace(";", " ").strip()
    if max_len > 0 and len(text) > max_len:
        return text[: max(0, max_len - 3)].rstrip() + "..."
    return text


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


def format_set_rooms(records: list[SetRoomsRecord]) -> str:
    """Serialise room records to the v1 set_rooms wire string."""
    parts: list[str] = []
    for record in records:
        temp = "" if record.temperature is None else f"{record.temperature:.1f}"
        target = "" if record.target is None else f"{record.target:.1f}"
        name = sanitize_pipe_semicolon(record.name)
        action = sanitize_pipe_semicolon(record.action, max_len=16)
        icon = sanitize_pipe_semicolon(record.icon, max_len=32)
        schedule = sanitize_pipe_semicolon(record.schedule)
        parts.append(
            f"{record.area_id}|{name}|{temp}|{target}|{action}|{icon}|{schedule}"
        )
    return f"{SET_ROOMS_VERSION};" + ";".join(parts)
