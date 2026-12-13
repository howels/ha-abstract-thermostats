"""Discover room climate members and aggregate their HVAC action."""

from __future__ import annotations

from collections.abc import Iterable
import re

from homeassistant.components.climate import (
    ATTR_CURRENT_TEMPERATURE,
    ATTR_HVAC_ACTION,
    ATTR_HVAC_MODES,
    ATTR_TEMPERATURE,
    DOMAIN as CLIMATE_DOMAIN,
    HVACAction,
    HVACMode,
)
from homeassistant.components.sensor import DOMAIN as SENSOR_DOMAIN
from homeassistant.const import ATTR_DEVICE_CLASS, STATE_UNAVAILABLE, STATE_UNKNOWN
from homeassistant.core import HomeAssistant, State
from homeassistant.helpers import (
    device_registry as dr,
    entity_registry as er,
    label_registry as lr,
)

from .blueprint import RoomConfig, ThermostatBlueprintConfig
from .const import (
    DOMAIN,
    SENSOR_EXCLUDE_RE,
    SOURCE_AIR_CONDITIONING,
    SOURCE_NONE,
    SOURCE_RADIATOR_VALVES,
    SOURCE_ROOM_SENSORS,
)
from .models import ClimateUnitReading, RoomDetail, RoomMembers

_SENSOR_EXCLUDE = re.compile(SENSOR_EXCLUDE_RE, re.IGNORECASE)
_MISSING_STATES = frozenset(
    {STATE_UNAVAILABLE, STATE_UNKNOWN, "unavailable", "unknown"}
)


def unique_preserve_order(values: Iterable[str]) -> list[str]:
    """Drop duplicates while keeping first-seen order."""
    seen: set[str] = set()
    out: list[str] = []
    for value in values:
        if value in seen:
            continue
        seen.add(value)
        out.append(value)
    return out


def median(values: list[float]) -> float | None:
    """Return the median of values, rounded to one decimal place."""
    if not values:
        return None
    ordered = sorted(values)
    mid = len(ordered) // 2
    if len(ordered) % 2:
        return round(ordered[mid], 1)
    return round((ordered[mid - 1] + ordered[mid]) / 2, 1)


def numeric_state(hass: HomeAssistant, entity_id: str) -> float | None:
    """Parse an entity state as float."""
    state = hass.states.get(entity_id)
    if state is None:
        return None
    try:
        return float(state.state)
    except (TypeError, ValueError):
        return None


def attr_float(hass: HomeAssistant, entity_id: str, attr: str) -> float | None:
    """Parse a state attribute as float."""
    state = hass.states.get(entity_id)
    if state is None:
        return None
    try:
        return float(state.attributes.get(attr))
    except (TypeError, ValueError):
        return None


def is_missing(state: State | None) -> bool:
    """Return True when the entity is absent or unavailable."""
    return state is None or state.state in _MISSING_STATES


def is_off(state: State | None) -> bool:
    """Return True when the climate entity is off."""
    return state is not None and state.state in (HVACMode.OFF, "off")


def is_inactive(state: State | None) -> bool:
    """Return True when the climate entity cannot accept a setpoint."""
    return is_missing(state) or is_off(state)


def hvac_modes(hass: HomeAssistant, entity_id: str) -> set[str]:
    """Return supported HVAC modes for an entity."""
    state = hass.states.get(entity_id)
    if state is None:
        return set()
    return {str(mode) for mode in (state.attributes.get(ATTR_HVAC_MODES) or [])}


def supports_mode(hass: HomeAssistant, entity_id: str, mode: HVACMode) -> bool:
    """Return True when the entity advertises the HVAC mode."""
    modes = hvac_modes(hass, entity_id)
    return mode in modes or mode.value in modes


def is_ac(hass: HomeAssistant, entity_id: str) -> bool:
    """Treat climate entities with cool mode as air conditioning."""
    return supports_mode(hass, entity_id, HVACMode.COOL)


def area_entity_ids(hass: HomeAssistant, area_id: str) -> list[str]:
    """Match template area_entities(): direct area entities plus device-inherited."""
    ent_reg = er.async_get(hass)
    dev_reg = dr.async_get(hass)
    entity_ids = [
        entry.entity_id for entry in er.async_entries_for_area(ent_reg, area_id)
    ]
    entity_ids.extend(
        entity.entity_id
        for device in dr.async_entries_for_area(dev_reg, area_id)
        for entity in er.async_entries_for_device(ent_reg, device.id)
        if entity.area_id is None
    )
    return unique_preserve_order(entity_ids)


def excluded_entity_ids(hass: HomeAssistant, label: str) -> set[str]:
    """Return entity ids carrying the exclusion label."""
    if not label:
        return set()
    lab_reg = lr.async_get(hass)
    label_entry = lab_reg.async_get_label(label) or lab_reg.async_get_label_by_name(
        label
    )
    if label_entry is None:
        return set()
    ent_reg = er.async_get(hass)
    return {
        entry.entity_id
        for entry in er.async_entries_for_label(ent_reg, label_entry.label_id)
    }


def discover_room_members(
    hass: HomeAssistant,
    room: RoomConfig,
    config: ThermostatBlueprintConfig,
) -> RoomMembers:
    """Find TRVs, ACs and temperature sources for a room area."""
    excluded = excluded_entity_ids(hass, config.exclude_label)
    in_room = [
        entity_id
        for entity_id in area_entity_ids(hass, room.area_id)
        if entity_id not in excluded
    ]

    ent_reg = er.async_get(hass)

    def _usable_climate(entity_id: str) -> bool:
        if not entity_id.startswith(f"{CLIMATE_DOMAIN}."):
            return False
        if entity_id == config.central_climate:
            return False
        # Abstract room climates advertise cool mode; never treat them as AC/TRV.
        registry_entry = ent_reg.async_get(entity_id)
        if registry_entry is not None and registry_entry.platform == DOMAIN:
            return False
        return hass.states.get(entity_id) is not None

    pinned_trvs = [entity_id for entity_id in room.trvs if _usable_climate(entity_id)]
    pinned_acs = [entity_id for entity_id in room.acs if _usable_climate(entity_id)]
    pinned = set(pinned_trvs) | set(pinned_acs)

    trvs: list[str] = list(pinned_trvs)
    acs: list[str] = list(pinned_acs)
    for entity_id in in_room:
        if entity_id in pinned or not _usable_climate(entity_id):
            continue
        if is_ac(hass, entity_id):
            if not pinned_acs:
                acs.append(entity_id)
        elif not pinned_trvs:
            trvs.append(entity_id)

    sensor_values: list[float] = []
    sensor_ids: list[str] = []
    if room.temp_sensor:
        value = numeric_state(hass, room.temp_sensor)
        if value is not None:
            sensor_values.append(value)
            sensor_ids.append(room.temp_sensor)
        elif hass.states.get(room.temp_sensor) is not None:
            sensor_ids.append(room.temp_sensor)
    else:
        for entity_id in in_room:
            if not entity_id.startswith(f"{SENSOR_DOMAIN}."):
                continue
            if _SENSOR_EXCLUDE.search(entity_id):
                continue
            state = hass.states.get(entity_id)
            if state is None or state.attributes.get(ATTR_DEVICE_CLASS) != "temperature":
                continue
            value = numeric_state(hass, entity_id)
            if value is None:
                continue
            sensor_values.append(value)
            sensor_ids.append(entity_id)

    ac_temps = [
        temp
        for entity_id in acs
        if (temp := attr_float(hass, entity_id, ATTR_CURRENT_TEMPERATURE)) is not None
    ]
    trv_temps = [
        temp
        for entity_id in trvs
        if (temp := attr_float(hass, entity_id, ATTR_CURRENT_TEMPERATURE)) is not None
    ]

    if sensor_values:
        room_temp = median(sensor_values)
        source = SOURCE_ROOM_SENSORS
    elif ac_temps:
        room_temp = median(ac_temps)
        source = SOURCE_AIR_CONDITIONING
    elif trv_temps:
        room_temp = median(trv_temps)
        source = SOURCE_RADIATOR_VALVES
    else:
        room_temp = None
        source = SOURCE_NONE

    return RoomMembers(
        trvs=trvs,
        acs=acs,
        sensors=sensor_ids,
        room_temp=room_temp,
        has_room_sensor=bool(sensor_values),
        temperature_source=source,
    )


def aggregate_hvac_action(hass: HomeAssistant, members: RoomMembers) -> HVACAction:
    """Derive the room action the same way the blueprint payload does."""
    units = members.trvs + members.acs
    if not units:
        return HVACAction.OFF

    actions: list[str] = []
    off_count = 0
    present = 0
    for entity_id in units:
        state = hass.states.get(entity_id)
        if state is None:
            continue
        present += 1
        if is_off(state) or state.state in _MISSING_STATES:
            off_count += 1
        action = state.attributes.get(ATTR_HVAC_ACTION)
        if action:
            actions.append(str(action))

    if HVACAction.HEATING in actions or "heating" in actions:
        return HVACAction.HEATING
    if HVACAction.COOLING in actions or "cooling" in actions:
        return HVACAction.COOLING
    if present and off_count == present:
        return HVACAction.OFF
    return HVACAction.IDLE


def _climate_unit_reading(hass: HomeAssistant, entity_id: str) -> ClimateUnitReading:
    state = hass.states.get(entity_id)
    if state is None:
        return ClimateUnitReading(entity_id=entity_id)
    action = state.attributes.get(ATTR_HVAC_ACTION)
    return ClimateUnitReading(
        entity_id=entity_id,
        current_temperature=attr_float(hass, entity_id, ATTR_CURRENT_TEMPERATURE),
        setpoint=attr_float(hass, entity_id, ATTR_TEMPERATURE),
        hvac_mode=None if is_missing(state) else str(state.state),
        hvac_action=str(action) if action else None,
    )


def build_room_detail(
    hass: HomeAssistant,
    room: RoomConfig,
    config: ThermostatBlueprintConfig,
) -> RoomDetail:
    """Build aggregated temperatures, setpoints and membership for room sensors."""
    members = discover_room_members(hass, room, config)

    sensor_readings: dict[str, float] = {}
    for entity_id in members.sensors:
        value = numeric_state(hass, entity_id)
        if value is not None:
            sensor_readings[entity_id] = value

    trv_units = [_climate_unit_reading(hass, entity_id) for entity_id in members.trvs]
    ac_units = [_climate_unit_reading(hass, entity_id) for entity_id in members.acs]

    trv_temps = [
        unit.current_temperature
        for unit in trv_units
        if unit.current_temperature is not None
    ]
    trv_setpoints = [
        unit.setpoint
        for unit in trv_units
        if unit.setpoint is not None and unit.hvac_mode not in (None, "off")
    ]
    ac_temps = [
        unit.current_temperature
        for unit in ac_units
        if unit.current_temperature is not None
    ]
    ac_setpoints = [
        unit.setpoint
        for unit in ac_units
        if unit.setpoint is not None and unit.hvac_mode not in (None, "off")
    ]

    central_state = hass.states.get(config.central_climate)
    central_mode = None if is_missing(central_state) else str(central_state.state)

    return RoomDetail(
        members=members,
        sensor_temperature=median(list(sensor_readings.values())),
        sensor_readings=sensor_readings,
        trv_temperature=median(trv_temps),
        trv_setpoint=median(trv_setpoints),
        trv_units=trv_units,
        ac_temperature=median(ac_temps),
        ac_setpoint=median(ac_setpoints),
        ac_units=ac_units,
        central_setpoint=attr_float(hass, config.central_climate, ATTR_TEMPERATURE),
        central_mode=central_mode,
        room_icon=room.icon or "",
        heat_max_offset=room.heat_max_offset,
        cool_max_offset=room.cool_max_offset,
        hvac_action=str(aggregate_hvac_action(hass, members)),
    )
