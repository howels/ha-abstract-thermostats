"""Diagnostics for Abstract Thermostats."""

from __future__ import annotations

from dataclasses import asdict
from typing import Any

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant

from .blueprint import async_read_blueprint_config
from .const import CONF_AUTOMATION_ENTITY_ID, DOMAIN
from .members import discover_room_members


async def async_get_config_entry_diagnostics(
    hass: HomeAssistant, entry: ConfigEntry
) -> dict[str, Any]:
    """Return diagnostics for a config entry."""
    automation_entity_id = entry.data.get(CONF_AUTOMATION_ENTITY_ID)
    config = (
        async_read_blueprint_config(hass, automation_entity_id)
        if automation_entity_id
        else None
    )

    rooms: list[dict[str, Any]] = []
    blueprint: dict[str, Any] | None = None
    if config is not None:
        for room in config.rooms:
            members = discover_room_members(hass, room, config)
            rooms.append(
                {
                    "area_id": room.area_id,
                    "temp_sensor": room.temp_sensor,
                    "heat_max_offset": room.heat_max_offset,
                    "cool_max_offset": room.cool_max_offset,
                    "temperature_source": members.temperature_source,
                    "room_temp": members.room_temp,
                    "sensors": list(members.sensors),
                    "radiator_valves": list(members.trvs),
                    "air_conditioning": list(members.acs),
                }
            )
        blueprint = {
            "automation_entity_id": config.automation_entity_id,
            "blueprint_path": config.blueprint_path,
            "central_climate": config.central_climate,
            "exclude_label": config.exclude_label,
            "limit_trvs_to_central": config.limit_trvs_to_central,
            "raise_central": config.raise_central,
            "raise_central_max": config.raise_central_max,
            "ac_policy": config.ac_policy,
            "ac_assist": config.ac_assist,
            "ac_assist_gap": config.ac_assist_gap,
            "runaway_guard": config.runaway_guard,
            "runaway_guard_tolerance": config.runaway_guard_tolerance,
            "thermostat_device_id": config.thermostat_device_id,
            "rooms": rooms,
        }

    runtime = hass.data.get(DOMAIN, {}).get(entry.entry_id)
    runtime_safe: dict[str, Any] | None = None
    if isinstance(runtime, dict):
        runtime_safe = {
            key: (
                asdict(value)
                if hasattr(value, "__dataclass_fields__")
                else value
            )
            for key, value in runtime.items()
            if key != "config"
        }
        if config is not None:
            runtime_safe["room_count"] = len(config.rooms)

    return {
        "entry": {
            "title": entry.title,
            "data": dict(entry.data),
        },
        "runtime": runtime_safe,
        "blueprint": blueprint,
    }
