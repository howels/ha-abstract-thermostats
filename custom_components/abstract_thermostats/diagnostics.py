"""Diagnostics for Abstract Thermostats."""

from __future__ import annotations

from dataclasses import asdict
from typing import Any

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant

from .blueprint import async_read_blueprint_config
from .const import CONF_AUTOMATION_ENTITY_ID, DOMAIN
from .members import build_room_detail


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
            detail = build_room_detail(hass, room, config)
            members = detail.members
            rooms.append(
                {
                    "area_id": room.area_id,
                    "icon": room.icon,
                    "temp_sensor": room.temp_sensor,
                    "heat_max_offset": room.heat_max_offset,
                    "cool_max_offset": room.cool_max_offset,
                    "temperature_source": members.temperature_source,
                    "room_temp": members.room_temp,
                    "sensor_temperature": detail.sensor_temperature,
                    "sensor_readings": detail.sensor_readings,
                    "sensors": list(members.sensors),
                    "radiator_valves": list(members.trvs),
                    "radiator_valve_temperature": detail.trv_temperature,
                    "radiator_valve_setpoint": detail.trv_setpoint,
                    "radiator_valve_units": [
                        unit.as_dict() for unit in detail.trv_units
                    ],
                    "air_conditioning": list(members.acs),
                    "air_conditioning_temperature": detail.ac_temperature,
                    "air_conditioning_setpoint": detail.ac_setpoint,
                    "air_conditioning_units": [
                        unit.as_dict() for unit in detail.ac_units
                    ],
                    "central_setpoint": detail.central_setpoint,
                    "central_mode": detail.central_mode,
                    "hvac_action": detail.hvac_action,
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
