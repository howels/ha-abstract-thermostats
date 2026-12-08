"""Services that create, update, and activate room schedules."""

from __future__ import annotations

import logging

import voluptuous as vol

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant, ServiceCall, callback
from homeassistant.exceptions import HomeAssistantError, ServiceValidationError
from homeassistant.helpers import config_validation as cv
from homeassistant.helpers.dispatcher import async_dispatcher_send

from .const import (
    ATTR_AREA_ID,
    CONF_AUTOMATION_ENTITY_ID,
    DOMAIN,
    SERVICE_REMOVE_SCHEDULE,
    SERVICE_SET_ACTIVE_SCHEDULE,
    SERVICE_SET_ROOM_SCHEDULES,
    SERVICE_UPSERT_SCHEDULE,
)
from .schedules import async_get_schedule_store, async_setup_schedule_store

_LOGGER = logging.getLogger(__name__)

SIGNAL_SCHEDULES_UPDATED = f"{DOMAIN}_schedules_updated"

ATTR_SCHEDULE = "schedule"
ATTR_SCHEDULES = "schedules"
ATTR_SCHEDULE_ID = "schedule_id"
ATTR_CONFIG_ENTRY_ID = "config_entry_id"


def _find_entry(
    hass: HomeAssistant,
    *,
    config_entry_id: str | None = None,
    automation_entity_id: str | None = None,
    area_id: str | None = None,
) -> ConfigEntry | None:
    """Resolve the config entry that owns the requested room."""
    entries = hass.config_entries.async_entries(DOMAIN)
    if config_entry_id:
        for entry in entries:
            if entry.entry_id == config_entry_id:
                return entry
        return None

    domain_data = hass.data.get(DOMAIN, {})
    if automation_entity_id:
        for entry in entries:
            data = domain_data.get(entry.entry_id)
            if not isinstance(data, dict):
                continue
            config = data.get("config")
            if config is not None and config.automation_entity_id == automation_entity_id:
                return entry

    if area_id:
        matches = [
            entry
            for entry in entries
            if isinstance(domain_data.get(entry.entry_id), dict)
            and (config := domain_data[entry.entry_id].get("config")) is not None
            and any(room.area_id == area_id for room in config.rooms)
        ]
        if len(matches) == 1:
            return matches[0]

    if len(entries) == 1:
        return entries[0]
    return None


def _notify(hass: HomeAssistant, entry_id: str, area_id: str) -> None:
    async_dispatcher_send(hass, SIGNAL_SCHEDULES_UPDATED, entry_id, area_id)


def _issues_message(issues: list) -> str:
    return "; ".join(issue.as_text() for issue in issues)


async def async_register_schedule_services(hass: HomeAssistant) -> None:
    """Register schedule CRUD services once."""
    await async_setup_schedule_store(hass)
    if hass.services.has_service(DOMAIN, SERVICE_SET_ROOM_SCHEDULES):
        return

    async def _resolve(call: ServiceCall) -> tuple[str, str]:
        area_id = call.data[ATTR_AREA_ID]
        entry = _find_entry(
            hass,
            config_entry_id=call.data.get(ATTR_CONFIG_ENTRY_ID),
            automation_entity_id=call.data.get(CONF_AUTOMATION_ENTITY_ID),
            area_id=area_id,
        )
        if entry is None:
            raise ServiceValidationError(
                f"No Abstract Thermostats entry found for area {area_id}"
            )
        domain_data = hass.data.get(DOMAIN, {}).get(entry.entry_id)
        config = domain_data.get("config") if isinstance(domain_data, dict) else None
        if config is None or not any(room.area_id == area_id for room in config.rooms):
            raise ServiceValidationError(
                f"Area {area_id} is not configured on Abstract Thermostats entry "
                f"{entry.entry_id}"
            )
        return entry.entry_id, area_id

    async def _set_room_schedules(call: ServiceCall) -> None:
        entry_id, area_id = await _resolve(call)
        store = async_get_schedule_store(hass)
        if store is None:
            raise HomeAssistantError("Schedule store is not loaded")
        _schedules, issues = await store.async_set_room_schedules(
            entry_id, area_id, list(call.data.get(ATTR_SCHEDULES) or []), strict=True
        )
        fatal = [i for i in issues if "deactivated" not in i.message]
        if fatal:
            raise ServiceValidationError(_issues_message(fatal))
        _notify(hass, entry_id, area_id)

    async def _upsert_schedule(call: ServiceCall) -> None:
        entry_id, area_id = await _resolve(call)
        store = async_get_schedule_store(hass)
        if store is None:
            raise HomeAssistantError("Schedule store is not loaded")
        schedule = call.data.get(ATTR_SCHEDULE)
        if not isinstance(schedule, dict):
            raise ServiceValidationError("schedule must be an object")
        result, issues = await store.async_upsert_schedule(entry_id, area_id, schedule)
        if result is None:
            raise ServiceValidationError(
                _issues_message(issues) or "Invalid schedule document"
            )
        _notify(hass, entry_id, area_id)

    async def _remove_schedule(call: ServiceCall) -> None:
        entry_id, area_id = await _resolve(call)
        store = async_get_schedule_store(hass)
        if store is None:
            raise HomeAssistantError("Schedule store is not loaded")
        if not await store.async_remove_schedule(
            entry_id, area_id, call.data[ATTR_SCHEDULE_ID]
        ):
            raise ServiceValidationError(
                f"No schedule with id {call.data[ATTR_SCHEDULE_ID]} in area {area_id}"
            )
        _notify(hass, entry_id, area_id)

    async def _set_active_schedule(call: ServiceCall) -> None:
        entry_id, area_id = await _resolve(call)
        store = async_get_schedule_store(hass)
        if store is None:
            raise HomeAssistantError("Schedule store is not loaded")
        schedule_id = call.data.get(ATTR_SCHEDULE_ID) or None
        if schedule_id == "":
            schedule_id = None
        result, issues = await store.async_set_active_schedule(
            entry_id, area_id, schedule_id
        )
        if result is None:
            raise ServiceValidationError(
                _issues_message(issues) or "Could not activate schedule"
            )
        _notify(hass, entry_id, area_id)

    area_schema = {
        vol.Required(ATTR_AREA_ID): cv.string,
        vol.Optional(ATTR_CONFIG_ENTRY_ID): cv.string,
        vol.Optional(CONF_AUTOMATION_ENTITY_ID): cv.entity_id,
    }

    hass.services.async_register(
        DOMAIN,
        SERVICE_SET_ROOM_SCHEDULES,
        _set_room_schedules,
        schema=vol.Schema(
            {
                **area_schema,
                vol.Required(ATTR_SCHEDULES): vol.All(cv.ensure_list, [dict]),
            }
        ),
    )
    hass.services.async_register(
        DOMAIN,
        SERVICE_UPSERT_SCHEDULE,
        _upsert_schedule,
        schema=vol.Schema(
            {
                **area_schema,
                vol.Required(ATTR_SCHEDULE): dict,
            }
        ),
    )
    hass.services.async_register(
        DOMAIN,
        SERVICE_REMOVE_SCHEDULE,
        _remove_schedule,
        schema=vol.Schema(
            {
                **area_schema,
                vol.Required(ATTR_SCHEDULE_ID): cv.string,
            }
        ),
    )
    hass.services.async_register(
        DOMAIN,
        SERVICE_SET_ACTIVE_SCHEDULE,
        _set_active_schedule,
        schema=vol.Schema(
            {
                **area_schema,
                vol.Optional(ATTR_SCHEDULE_ID): vol.Any(cv.string, None),
            }
        ),
    )


@callback
def async_signal_schedules_updated() -> str:
    """Dispatcher signal name for schedule document changes."""
    return SIGNAL_SCHEDULES_UPDATED
