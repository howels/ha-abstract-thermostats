"""Diagnostics for Abstract Thermostats."""

from __future__ import annotations

from dataclasses import asdict
from typing import Any

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant

from .config_model import config_from_entry_data, entry_has_stored_rooms
from .const import CONF_AUTOMATION_ENTITY_ID, DOMAIN
from .members import build_room_detail
from .schedules import async_get_schedule_store


async def async_get_config_entry_diagnostics(
    hass: HomeAssistant, entry: ConfigEntry
) -> dict[str, Any]:
    """Return diagnostics for a config entry."""
    runtime = hass.data.get(DOMAIN, {}).get(entry.entry_id)
    config = runtime.get("config") if isinstance(runtime, dict) else None
    if config is None:
        if entry_has_stored_rooms(entry.data):
            config = config_from_entry_data(entry.data)
        else:
            automation_entity_id = entry.data.get(CONF_AUTOMATION_ENTITY_ID)
            if automation_entity_id:
                from .blueprint import async_read_blueprint_config

                config = async_read_blueprint_config(hass, automation_entity_id)

    rooms: list[dict[str, Any]] = []
    snapshot: dict[str, Any] | None = None
    if config is not None:
        for room in config.rooms:
            detail = build_room_detail(hass, room, config)
            members = detail.members
            room_row: dict[str, Any] = {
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
            store = async_get_schedule_store(hass)
            if store is not None:
                room_row["schedules"] = store.room_payload(
                    entry.entry_id, room.area_id
                )
                room_row["schedule_status"] = store.room_status(
                    entry.entry_id, room.area_id
                )
                room_row["schedule_issues"] = store.room_issues(
                    entry.entry_id, room.area_id
                )
            rooms.append(room_row)
        snapshot = {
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
            "weather_entity": config.weather_entity,
            "outdoor_temperature": config.outdoor_temperature,
            "outdoor_humidity": config.outdoor_humidity,
            "feels_like": config.feels_like,
            "rooms": rooms,
        }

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
            "version": entry.version,
        },
        "runtime": runtime_safe,
        "config": snapshot,
    }