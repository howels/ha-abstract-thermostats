"""Shared data models for Abstract Thermostats."""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import Any


@dataclass(slots=True)
class SetpointAction:
    """One commanded change and why it was issued."""

    role: str
    action: str
    reason: str
    entity_id: str | None = None
    mode: str | None = None
    setpoint: float | None = None

    def as_dict(self) -> dict[str, Any]:
        """Serialize for climate attributes, omitting empty fields."""
        return {key: value for key, value in asdict(self).items() if value is not None}


@dataclass(slots=True)
class RoomMembers:
    """Climate and temperature members of one area."""

    trvs: list[str]
    acs: list[str]
    sensors: list[str]
    room_temp: float | None
    has_external: bool
    temperature_source: str


@dataclass(slots=True)
class ControlResult:
    """Outcome of one control pass, including causal trace."""

    members: RoomMembers
    path: str
    actions: list[SetpointAction] = field(default_factory=list)
