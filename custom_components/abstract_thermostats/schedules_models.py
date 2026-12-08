"""Dataclasses for room temperature schedules."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any


@dataclass(slots=True, frozen=True)
class ScheduleEntry:
    """One timed mode/setpoint within a 24-hour schedule."""

    time: str
    mode: str
    setpoint: float | None = None

    def as_dict(self) -> dict[str, Any]:
        data: dict[str, Any] = {"time": self.time, "mode": self.mode}
        if self.setpoint is not None:
            data["setpoint"] = self.setpoint
        return data


@dataclass(slots=True, frozen=True)
class RoomSchedule:
    """Named schedule for one room. At most one may be active per room."""

    id: str
    name: str
    active: bool
    entries: tuple[ScheduleEntry, ...]

    def as_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "name": self.name,
            "active": self.active,
            "entries": [entry.as_dict() for entry in self.entries],
        }
