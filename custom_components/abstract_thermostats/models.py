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
    has_room_sensor: bool
    temperature_source: str


@dataclass(slots=True)
class ClimateUnitReading:
    """Current temperature and setpoint for one climate member."""

    entity_id: str
    current_temperature: float | None = None
    setpoint: float | None = None
    hvac_mode: str | None = None
    hvac_action: str | None = None

    def as_dict(self) -> dict[str, Any]:
        """Serialize for sensor attributes."""
        return {key: value for key, value in asdict(self).items() if value is not None}


@dataclass(slots=True)
class RoomDetail:
    """Aggregated room readings for climate companions and diagnostics."""

    members: RoomMembers
    sensor_temperature: float | None
    sensor_readings: dict[str, float]
    trv_temperature: float | None
    trv_setpoint: float | None
    trv_units: list[ClimateUnitReading]
    ac_temperature: float | None
    ac_setpoint: float | None
    ac_units: list[ClimateUnitReading]
    central_setpoint: float | None
    central_mode: str | None
    room_icon: str
    heat_max_offset: float
    cool_max_offset: float
    hvac_action: str


@dataclass(slots=True)
class ControlResult:
    """Outcome of one control pass, including causal trace."""

    members: RoomMembers
    path: str
    actions: list[SetpointAction] = field(default_factory=list)
