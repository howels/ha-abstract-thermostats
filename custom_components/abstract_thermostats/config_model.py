"""Thermostat configuration stored on the config entry (v2)."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from .const import (
    CONF_AC_ASSIST,
    CONF_AC_ASSIST_GAP,
    CONF_AC_POLICY,
    CONF_AUTOMATION_ENTITY_ID,
    CONF_CENTRAL_CLIMATE,
    CONF_EXCLUDE_LABEL,
    CONF_EXTRA_DIAL_DEVICE_IDS,
    CONF_FEELS_LIKE,
    CONF_LIMIT_TRVS_TO_CENTRAL,
    CONF_OUTDOOR_HUMIDITY,
    CONF_OUTDOOR_TEMPERATURE,
    CONF_RAISE_CENTRAL,
    CONF_RAISE_CENTRAL_MAX,
    CONF_ROOMS,
    CONF_RUNAWAY_GUARD,
    CONF_RUNAWAY_GUARD_TOLERANCE,
    CONF_THERMOSTAT_DEVICE_ID,
    CONF_WEATHER_ENTITY,
    DEFAULT_AC_ASSIST_GAP,
    DEFAULT_AC_POLICY,
    DEFAULT_CENTRAL_CLIMATE,
    DEFAULT_COOL_MAX_OFFSET,
    DEFAULT_HEAT_MAX_OFFSET,
    DEFAULT_RAISE_CENTRAL_MAX,
    DEFAULT_RUNAWAY_TOLERANCE,
)


def _as_float(value: Any, default: float) -> float:
    try:
        return float(value)
    except (TypeError, ValueError):
        return default


def _as_bool(value: Any, default: bool = False) -> bool:
    if isinstance(value, bool):
        return value
    if value in (None, ""):
        return default
    if isinstance(value, str):
        return value.strip().lower() in ("1", "true", "yes", "on")
    return bool(value)


def as_str(value: Any, default: str = "") -> str:
    """Normalise a scalar to a stripped string."""
    if value is None:
        return default
    text = str(value).strip()
    return text if text else default


def as_entity_ids(value: Any) -> tuple[str, ...]:
    """Normalise an entity or entity-list input to entity ids."""
    if value is None or value == "":
        return ()
    if isinstance(value, str):
        text = value.strip()
        return (text,) if text else ()
    if isinstance(value, (list, tuple, set)):
        return tuple(
            text
            for item in value
            if (text := as_str(item))
        )
    return ()


@dataclass(slots=True, frozen=True)
class RoomConfig:
    """One configured room slot."""

    area_id: str
    icon: str
    temp_sensor: str | None
    heat_max_offset: float
    cool_max_offset: float
    trvs: tuple[str, ...] = ()
    acs: tuple[str, ...] = ()

    @property
    def name(self) -> str:
        """Fallback name when the area registry has no entry yet."""
        return self.area_id.replace("_", " ").title()


@dataclass(slots=True, frozen=True)
class ThermostatConfig:
    """Policy, rooms, and optional legacy automation binding."""

    rooms: tuple[RoomConfig, ...]
    central_climate: str
    exclude_label: str
    limit_trvs_to_central: bool
    raise_central: bool
    raise_central_max: float
    ac_policy: str
    ac_assist: bool
    ac_assist_gap: float
    runaway_guard: bool
    runaway_guard_tolerance: float
    thermostat_device_id: str | None
    weather_entity: str
    outdoor_temperature: str
    outdoor_humidity: str
    feels_like: str
    automation_entity_id: str | None = None
    blueprint_path: str | None = None
    extra_dial_device_ids: tuple[str, ...] = ()


def default_policy_fields() -> dict[str, Any]:
    """Return v2 entry.data policy defaults for a new thermostat."""
    return {
        CONF_CENTRAL_CLIMATE: DEFAULT_CENTRAL_CLIMATE,
        CONF_EXCLUDE_LABEL: "",
        CONF_LIMIT_TRVS_TO_CENTRAL: True,
        CONF_RAISE_CENTRAL: False,
        CONF_RAISE_CENTRAL_MAX: DEFAULT_RAISE_CENTRAL_MAX,
        CONF_AC_POLICY: DEFAULT_AC_POLICY,
        CONF_AC_ASSIST: False,
        CONF_AC_ASSIST_GAP: DEFAULT_AC_ASSIST_GAP,
        CONF_RUNAWAY_GUARD: False,
        CONF_RUNAWAY_GUARD_TOLERANCE: DEFAULT_RUNAWAY_TOLERANCE,
        CONF_WEATHER_ENTITY: "",
        CONF_OUTDOOR_TEMPERATURE: "",
        CONF_OUTDOOR_HUMIDITY: "",
        CONF_FEELS_LIKE: "",
    }


def room_to_dict(room: RoomConfig) -> dict[str, Any]:
    """Serialise one room for config entry storage."""
    return {
        "area_id": room.area_id,
        "icon": room.icon,
        "temp_sensor": room.temp_sensor,
        "heat_max_offset": room.heat_max_offset,
        "cool_max_offset": room.cool_max_offset,
        "trvs": list(room.trvs),
        "acs": list(room.acs),
    }


def room_from_dict(data: dict[str, Any]) -> RoomConfig | None:
    """Parse one stored room; return None when area_id is missing."""
    area_id = as_str(data.get("area_id"))
    if not area_id:
        return None
    temp_sensor = as_str(data.get("temp_sensor")) or None
    return RoomConfig(
        area_id=area_id,
        icon=as_str(data.get("icon")),
        temp_sensor=temp_sensor,
        heat_max_offset=_as_float(
            data.get("heat_max_offset"), DEFAULT_HEAT_MAX_OFFSET
        ),
        cool_max_offset=_as_float(
            data.get("cool_max_offset"), DEFAULT_COOL_MAX_OFFSET
        ),
        trvs=as_entity_ids(data.get("trvs")),
        acs=as_entity_ids(data.get("acs")),
    )


def rooms_from_entry(data: list[Any]) -> tuple[RoomConfig, ...]:
    """Parse the rooms list from config entry data."""
    rooms: list[RoomConfig] = []
    for item in data:
        if not isinstance(item, dict):
            continue
        if room := room_from_dict(item):
            rooms.append(room)
    return tuple(rooms)


def config_to_entry_data(config: ThermostatConfig) -> dict[str, Any]:
    """Flatten ThermostatConfig into config entry data (v2)."""
    data: dict[str, Any] = {
        CONF_ROOMS: [room_to_dict(room) for room in config.rooms],
        **default_policy_fields(),
    }
    data[CONF_CENTRAL_CLIMATE] = config.central_climate
    data[CONF_EXCLUDE_LABEL] = config.exclude_label
    data[CONF_LIMIT_TRVS_TO_CENTRAL] = config.limit_trvs_to_central
    data[CONF_RAISE_CENTRAL] = config.raise_central
    data[CONF_RAISE_CENTRAL_MAX] = config.raise_central_max
    data[CONF_AC_POLICY] = config.ac_policy
    data[CONF_AC_ASSIST] = config.ac_assist
    data[CONF_AC_ASSIST_GAP] = config.ac_assist_gap
    data[CONF_RUNAWAY_GUARD] = config.runaway_guard
    data[CONF_RUNAWAY_GUARD_TOLERANCE] = config.runaway_guard_tolerance
    data[CONF_WEATHER_ENTITY] = config.weather_entity
    data[CONF_OUTDOOR_TEMPERATURE] = config.outdoor_temperature
    data[CONF_OUTDOOR_HUMIDITY] = config.outdoor_humidity
    data[CONF_FEELS_LIKE] = config.feels_like
    if config.thermostat_device_id:
        data[CONF_THERMOSTAT_DEVICE_ID] = config.thermostat_device_id
    data[CONF_EXTRA_DIAL_DEVICE_IDS] = list(config.extra_dial_device_ids)
    if config.automation_entity_id:
        data[CONF_AUTOMATION_ENTITY_ID] = config.automation_entity_id
    return data


def config_from_entry_data(data: dict[str, Any]) -> ThermostatConfig:
    """Build ThermostatConfig from v2 config entry data."""
    raw_rooms = data.get(CONF_ROOMS)
    rooms: tuple[RoomConfig, ...] = ()
    if isinstance(raw_rooms, list):
        rooms = rooms_from_entry(raw_rooms)

    policy = default_policy_fields()
    central = as_str(data.get(CONF_CENTRAL_CLIMATE), policy[CONF_CENTRAL_CLIMATE])
    return ThermostatConfig(
        rooms=rooms,
        central_climate=central or DEFAULT_CENTRAL_CLIMATE,
        exclude_label=as_str(data.get(CONF_EXCLUDE_LABEL)),
        limit_trvs_to_central=_as_bool(
            data.get(CONF_LIMIT_TRVS_TO_CENTRAL),
            policy[CONF_LIMIT_TRVS_TO_CENTRAL],
        ),
        raise_central=_as_bool(data.get(CONF_RAISE_CENTRAL), policy[CONF_RAISE_CENTRAL]),
        raise_central_max=_as_float(
            data.get(CONF_RAISE_CENTRAL_MAX), policy[CONF_RAISE_CENTRAL_MAX]
        ),
        ac_policy=as_str(data.get(CONF_AC_POLICY), policy[CONF_AC_POLICY])
        or DEFAULT_AC_POLICY,
        ac_assist=_as_bool(data.get(CONF_AC_ASSIST), policy[CONF_AC_ASSIST]),
        ac_assist_gap=_as_float(
            data.get(CONF_AC_ASSIST_GAP), policy[CONF_AC_ASSIST_GAP]
        ),
        runaway_guard=_as_bool(
            data.get(CONF_RUNAWAY_GUARD), policy[CONF_RUNAWAY_GUARD]
        ),
        runaway_guard_tolerance=_as_float(
            data.get(CONF_RUNAWAY_GUARD_TOLERANCE),
            policy[CONF_RUNAWAY_GUARD_TOLERANCE],
        ),
        thermostat_device_id=as_str(data.get(CONF_THERMOSTAT_DEVICE_ID)) or None,
        extra_dial_device_ids=as_entity_ids(data.get(CONF_EXTRA_DIAL_DEVICE_IDS)),
        weather_entity=as_str(data.get(CONF_WEATHER_ENTITY)),
        outdoor_temperature=as_str(data.get(CONF_OUTDOOR_TEMPERATURE)),
        outdoor_humidity=as_str(data.get(CONF_OUTDOOR_HUMIDITY)),
        feels_like=as_str(data.get(CONF_FEELS_LIKE)),
        automation_entity_id=as_str(data.get(CONF_AUTOMATION_ENTITY_ID)) or None,
    )


def entry_has_stored_rooms(data: dict[str, Any]) -> bool:
    """Return True when entry.data already carries a rooms list (v2)."""
    raw = data.get(CONF_ROOMS)
    return isinstance(raw, list)


def dial_device_ids(config: ThermostatConfig) -> tuple[str, ...]:
    """Master dial first, then extra screens, with duplicates removed."""
    ids: list[str] = []
    if config.thermostat_device_id:
        ids.append(config.thermostat_device_id)
    for device_id in config.extra_dial_device_ids:
        if device_id and device_id not in ids:
            ids.append(device_id)
    return tuple(ids)


def split_dial_selection(
    selected: tuple[str, ...] | list[str],
    *,
    current_primary: str | None,
) -> tuple[str | None, tuple[str, ...]]:
    """Keep the current master when it stays selected; otherwise use the first id."""
    ordered: list[str] = []
    for device_id in selected:
        text = as_str(device_id)
        if text and text not in ordered:
            ordered.append(text)
    if not ordered:
        return current_primary, ()
    if current_primary and current_primary in ordered:
        primary = current_primary
    else:
        primary = ordered[0]
    extras = tuple(device_id for device_id in ordered if device_id != primary)
    return primary, extras