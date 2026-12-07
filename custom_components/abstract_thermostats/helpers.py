"""Shared helpers for room membership tracking and ESPHome targets text."""

from __future__ import annotations

from homeassistant.components.text import DOMAIN as TEXT_DOMAIN
from homeassistant.core import HomeAssistant
from homeassistant.helpers import entity_registry as er

from .blueprint import RoomConfig, ThermostatBlueprintConfig
from .members import unique_preserve_order
from .models import RoomMembers


def room_targets_entity_id(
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
