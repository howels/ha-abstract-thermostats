"""Shared helpers for room membership tracking and room_targets text."""

from __future__ import annotations

from homeassistant.components.text import DOMAIN as TEXT_DOMAIN
from homeassistant.const import STATE_UNAVAILABLE, STATE_UNKNOWN
from homeassistant.core import HomeAssistant
from homeassistant.helpers import device_registry as dr, entity_registry as er

from .blueprint import RoomConfig, ThermostatBlueprintConfig
from .const import DOMAIN
from .controller import format_room_targets, parse_room_targets
from .members import unique_preserve_order
from .models import RoomMembers
from .schedules import async_get_schedule_store


def _hub_room_targets_entity_id(hass: HomeAssistant, entry_id: str) -> str | None:
    """Return the integration hub Room targets text entity when registered."""
    dev_reg = dr.async_get(hass)
    device = dev_reg.async_get_device(identifiers={(DOMAIN, entry_id)})
    if device is None:
        return None
    ent_reg = er.async_get(hass)
    for entry in er.async_entries_for_device(ent_reg, device.id):
        if entry.domain != TEXT_DOMAIN:
            continue
        if entry.unique_id and str(entry.unique_id).endswith("room_targets"):
            return entry.entity_id
        if entry.entity_id.endswith("_room_targets"):
            return entry.entity_id
    return None


def _esphome_room_targets_entity_id(
    hass: HomeAssistant, thermostat_device_id: str | None
) -> str | None:
    """Return the ESPHome Room targets text entity for a thermostat device."""
    if not thermostat_device_id:
        return None
    ent_reg = er.async_get(hass)
    text_entries = [
        entry
        for entry in er.async_entries_for_device(ent_reg, thermostat_device_id)
        if entry.domain == TEXT_DOMAIN
    ]
    for entry in text_entries:
        if entry.entity_id.endswith("_room_targets"):
            return entry.entity_id
        if entry.unique_id and str(entry.unique_id).endswith("room_targets"):
            return entry.entity_id
    for entry in text_entries:
        if "room_targets" in entry.entity_id:
            return entry.entity_id
    return None


async def async_seed_room_targets_from_esphome(
    hass: HomeAssistant,
    entry_id: str,
    *,
    thermostat_device_id: str | None,
) -> None:
    """Copy ESPHome room_targets text into the store when the store map is empty."""
    store = async_get_schedule_store(hass)
    if store is None:
        return
    if store.room_targets(entry_id):
        return
    entity_id = _esphome_room_targets_entity_id(hass, thermostat_device_id)
    if entity_id is None:
        return
    state = hass.states.get(entity_id)
    if state is None or state.state in (STATE_UNKNOWN, STATE_UNAVAILABLE):
        return
    parsed = parse_room_targets(state.state)
    if not parsed:
        return
    await store.async_set_room_targets(entry_id, parsed)


def room_targets_entity_id(
    hass: HomeAssistant,
    entry_id: str,
    *,
    thermostat_device_id: str | None = None,
) -> str | None:
    """Prefer the hub Room targets text; fall back to ESPHome when absent."""
    hub = _hub_room_targets_entity_id(hass, entry_id)
    if hub is not None:
        return hub
    return _esphome_room_targets_entity_id(hass, thermostat_device_id)


def read_room_target(
    hass: HomeAssistant,
    entry_id: str,
    area_id: str,
    *,
    thermostat_device_id: str | None,
) -> float | None:
    """Read one room setpoint from the Room targets text map."""
    entity_id = room_targets_entity_id(
        hass, entry_id, thermostat_device_id=thermostat_device_id
    )
    if entity_id is None:
        store = async_get_schedule_store(hass)
        if store is None:
            return None
        return store.room_targets(entry_id).get(area_id)
    state = hass.states.get(entity_id)
    if state is None or state.state in (STATE_UNKNOWN, STATE_UNAVAILABLE):
        store = async_get_schedule_store(hass)
        if store is not None:
            return store.room_targets(entry_id).get(area_id)
        return None
    return parse_room_targets(state.state).get(area_id)


async def async_persist_room_target(
    hass: HomeAssistant,
    entry_id: str,
    config: ThermostatBlueprintConfig,
    area_id: str,
    temperature: float,
) -> None:
    """Merge one room setpoint into the Room targets map and persist it."""
    store = async_get_schedule_store(hass)
    area_order = [room.area_id for room in config.rooms]
    targets: dict[str, float] = {}
    if store is not None:
        targets = dict(store.room_targets(entry_id))
    entity_id = room_targets_entity_id(
        hass, entry_id, thermostat_device_id=config.thermostat_device_id
    )
    if not targets and entity_id is not None:
        state = hass.states.get(entity_id)
        targets = parse_room_targets(state.state if state else None)
    targets[area_id] = float(temperature)
    if store is not None:
        await store.async_set_room_targets(entry_id, targets)
    if entity_id is None:
        return
    value = format_room_targets(targets, area_order)
    await hass.services.async_call(
        TEXT_DOMAIN,
        "set_value",
        {"entity_id": entity_id, "value": value},
        blocking=True,
    )


def tracked_member_entity_ids(
    room: RoomConfig,
    config: ThermostatBlueprintConfig,
    members: RoomMembers,
    *,
    targets_entity_id: str | None,
) -> list[str]:
    """Entity ids whose state changes should refresh a room climate or sensors."""
    entities = list(members.trvs) + list(members.acs) + list(members.sensors)
    if room.temp_sensor:
        entities.append(room.temp_sensor)
    if config.central_climate:
        entities.append(config.central_climate)
    if targets_entity_id:
        entities.append(targets_entity_id)
    return unique_preserve_order(entities)