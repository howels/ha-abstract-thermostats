"""Build ESPHome set_rooms v1 payloads from hub and room state."""

from __future__ import annotations

from homeassistant.components.climate import (
    ATTR_TEMPERATURE,
    DOMAIN as CLIMATE_DOMAIN,
    HVACAction,
)
from homeassistant.const import STATE_UNAVAILABLE, STATE_UNKNOWN
from homeassistant.core import HomeAssistant
from homeassistant.helpers import entity_registry as er

from .blueprint import (
    RoomConfig,
    ThermostatBlueprintConfig,
    async_room_display_name,
)
from .const import (
    ATTR_ACTIVE_SCHEDULE_NAME,
    ATTR_AUTOMATION_ENTITY_ID,
    ATTR_SCHEDULE_HOLD_UNTIL,
    DOMAIN,
    MAX_TEMP,
    MIN_TEMP,
)
from .helpers import read_room_target
from .members import aggregate_hvac_action, attr_float, discover_room_members, is_off
from .schedules import async_get_schedule_store
from .wire_format import SetRoomsRecord, format_schedule_list, format_set_rooms

_WIRE_MODES = frozenset({"off", "heat", "cool", "heat_cool"})


def room_climate_entity_id(
    hass: HomeAssistant, entry_id: str, area_id: str
) -> str | None:
    """Return the abstract room climate entity id for an area, if registered."""
    ent_reg = er.async_get(hass)
    unique_id = f"{entry_id}_{area_id}"
    return ent_reg.async_get_entity_id(CLIMATE_DOMAIN, DOMAIN, unique_id)


def _mean_setpoints(hass: HomeAssistant, entity_ids: list[str]) -> float | None:
    """Average active unit setpoints the way the thermostat_rooms blueprint does."""
    values: list[float] = []
    for entity_id in entity_ids:
        state = hass.states.get(entity_id)
        if state is None or is_off(state) or state.state in (
            STATE_UNKNOWN,
            STATE_UNAVAILABLE,
        ):
            continue
        setpoint = attr_float(hass, entity_id, ATTR_TEMPERATURE)
        if setpoint is not None:
            values.append(setpoint)
    if not values:
        return None
    return round(sum(values) / len(values), 1)


def _wire_action(hass: HomeAssistant, members) -> str:
    action = aggregate_hvac_action(hass, members)
    if action == HVACAction.HEATING:
        return "heating"
    if action == HVACAction.COOLING:
        return "cooling"
    if action == HVACAction.OFF:
        return "off"
    return "idle"


def _climate_schedule_fields(
    hass: HomeAssistant,
    config: ThermostatBlueprintConfig,
    area_id: str,
    entry_id: str,
) -> tuple[str, str | None, float | None, str]:
    """Return schedule name, hold-until, climate target, and HVAC mode."""
    entity_id = room_climate_entity_id(hass, entry_id, area_id)
    if entity_id is None:
        return "", None, None, ""
    state = hass.states.get(entity_id)
    if state is None:
        return "", None, None, ""
    if state.attributes.get(ATTR_AUTOMATION_ENTITY_ID) != config.automation_entity_id:
        return "", None, None, ""
    schedule_name = str(state.attributes.get(ATTR_ACTIVE_SCHEDULE_NAME) or "").strip()
    hold_until = state.attributes.get(ATTR_SCHEDULE_HOLD_UNTIL)
    hold_text = str(hold_until).strip() if hold_until else None
    climate_target = attr_float(hass, entity_id, ATTR_TEMPERATURE)
    mode = state.state if state.state in _WIRE_MODES else ""
    return schedule_name, hold_text or None, climate_target, mode


def _schedule_list_field(hass: HomeAssistant, entry_id: str, area_id: str) -> str:
    """Encode this room's schedules for the dial menu."""
    store = async_get_schedule_store(hass)
    if store is None:
        return ""
    items = store.room_schedules(entry_id, area_id)
    selectable = [item for item in items if item.entries]
    return format_schedule_list(
        [(item.id, item.name, item.active) for item in selectable]
    )


def build_set_rooms_records(
    hass: HomeAssistant,
    entry_id: str,
    config: ThermostatBlueprintConfig,
    *,
    dial_overrides: dict[str, float] | None = None,
) -> list[SetRoomsRecord]:
    """Assemble one record per blueprint room slot."""
    overrides = dial_overrides or {}
    records: list[SetRoomsRecord] = []
    for room in config.rooms:
        records.append(
            _record_for_room(hass, entry_id, config, room, overrides.get(room.area_id))
        )
    return records


def build_set_rooms_payload(
    hass: HomeAssistant,
    entry_id: str,
    config: ThermostatBlueprintConfig,
    *,
    dial_overrides: dict[str, float] | None = None,
) -> str:
    """Build the full v1 set_rooms string for one hub config entry."""
    records = build_set_rooms_records(
        hass, entry_id, config, dial_overrides=dial_overrides
    )
    return format_set_rooms(records)


def _record_for_room(
    hass: HomeAssistant,
    entry_id: str,
    config: ThermostatBlueprintConfig,
    room: RoomConfig,
    dial_target: float | None,
) -> SetRoomsRecord:
    members = discover_room_members(hass, room, config)
    room_temp = members.room_temp

    stored = read_room_target(
        hass,
        entry_id,
        room.area_id,
        thermostat_device_id=config.thermostat_device_id,
    )
    effective = float(stored) if stored is not None else None
    if dial_target is not None:
        effective = max(MIN_TEMP, min(MAX_TEMP, float(dial_target)))

    trv_setpoints = _mean_setpoints(hass, members.trvs)
    ac_setpoints = _mean_setpoints(hass, members.acs)
    fallback_target = trv_setpoints if trv_setpoints is not None else ac_setpoints

    target: float | None
    if effective is not None:
        target = round(effective, 1)
    elif fallback_target is not None:
        target = fallback_target
    else:
        target = None

    schedule_name, hold_until, climate_target, mode = _climate_schedule_fields(
        hass, config, room.area_id, entry_id
    )
    schedule_field = ""
    if schedule_name and not hold_until:
        schedule_field = schedule_name
        if climate_target is not None:
            target = round(climate_target, 1)

    display = async_room_display_name(hass, room)
    return SetRoomsRecord(
        area_id=room.area_id,
        name=display,
        temperature=room_temp,
        target=target,
        action=_wire_action(hass, members),
        icon=room.icon or "",
        schedule=schedule_field,
        mode=mode,
        hold="1" if hold_until else "",
        schedules=_schedule_list_field(hass, entry_id, room.area_id),
    )


def esphome_service_suffix(node_name: str) -> str:
    """Return the node token used in esphome.<token>_set_rooms service names."""
    return node_name.replace("-", "_")