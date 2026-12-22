"""Abstract Thermostats — Climate entities for thermostat_rooms blueprint areas.

Setup reads stored entry data when present; otherwise the bound automation blueprint
(v1 legacy). If that automation is not loaded yet, raise ConfigEntryNotReady so
platforms stay unloaded and Home Assistant retries after startup.
"""

from __future__ import annotations

import logging

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ConfigEntryError, ConfigEntryNotReady
from homeassistant.helpers import config_validation as cv, device_registry as dr
from homeassistant.helpers.typing import ConfigType

from .boiler_history import async_setup_boiler_history
from .blueprint import async_read_blueprint_config
from .ac_hold import async_get_ac_holds, async_setup_ac_holds
from .central_hold import async_get_central_holds, async_setup_central_holds
from .controller import load_ac_holds
from .control_logic import CENTRAL_CONTROL, KEY_HOLD_UNTIL
from .config_model import (
    config_from_entry_data,
    config_to_entry_data,
    entry_has_stored_rooms,
)
from .const import CONF_AUTOMATION_ENTITY_ID, CONF_ROOMS, DOMAIN, PLATFORMS
from .helpers import async_seed_room_targets_from_esphome
from .schedules import async_get_schedule_store
from .frontend import async_setup_frontend
from .coordinator import ThermostatHubCoordinator
from .populate import async_populate_room_selectors, async_register_services
from .schedule_services import async_register_schedule_services
from .schedules import async_setup_schedule_store

_LOGGER = logging.getLogger(__name__)

CONFIG_SCHEMA = cv.config_entry_only_config_schema(DOMAIN)


async def async_migrate_entry(hass: HomeAssistant, config_entry: ConfigEntry) -> bool:
    """Copy blueprint rooms into entry.data before advancing config entry version."""
    if config_entry.version > 2:
        return False
    if config_entry.version != 1:
        return True
    automation_entity_id = config_entry.data.get(CONF_AUTOMATION_ENTITY_ID)
    if not automation_entity_id:
        return False
    try:
        blueprint_config = async_read_blueprint_config(hass, automation_entity_id)
    except Exception:
        _LOGGER.exception(
            "Migration failed reading automation %s", automation_entity_id
        )
        return False
    if blueprint_config is None or not blueprint_config.rooms:
        return False
    new_data = config_to_entry_data(blueprint_config)
    new_data[CONF_AUTOMATION_ENTITY_ID] = automation_entity_id
    if not isinstance(new_data.get(CONF_ROOMS), list) or not new_data[CONF_ROOMS]:
        return False
    hass.config_entries.async_update_entry(
        config_entry, data=new_data, version=2
    )
    return True


def _resolve_entry_config(hass: HomeAssistant, entry: ConfigEntry):
    """Build ThermostatConfig from entry.data, falling back to blueprint read."""
    if entry_has_stored_rooms(entry.data):
        return config_from_entry_data(entry.data)

    automation_entity_id = entry.data.get(CONF_AUTOMATION_ENTITY_ID)
    if not automation_entity_id:
        raise ConfigEntryError(
            "Config entry has no rooms and no automation to import from"
        )
    config = async_read_blueprint_config(hass, automation_entity_id)
    if config is None:
        raise ConfigEntryNotReady(
            f"Thermostat rooms automation {automation_entity_id} is not loaded"
        )
    return config


async def async_setup(hass: HomeAssistant, _config: ConfigType) -> bool:
    """Register services and the Lovelace schedule card static path."""
    await async_setup_schedule_store(hass)
    await async_setup_central_holds(hass)
    await async_setup_ac_holds(hass)
    await async_setup_boiler_history(hass)
    await async_register_services(hass)
    await async_register_schedule_services(hass)
    await async_setup_frontend(hass)
    return True


async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Resolve thermostat config, then register climate platforms."""
    await async_setup_schedule_store(hass)
    await async_setup_central_holds(hass)
    await async_setup_ac_holds(hass)
    await async_setup_boiler_history(hass)
    await async_register_services(hass)
    await async_register_schedule_services(hass)
    await async_setup_frontend(hass)

    automation_entity_id = entry.data.get(CONF_AUTOMATION_ENTITY_ID)
    automation_state = (
        hass.states.get(automation_entity_id) if automation_entity_id else None
    )
    if (
        automation_entity_id
        and automation_state is not None
        and automation_state.state == "on"
    ):
        try:
            await async_populate_room_selectors(hass, automation_entity_id)
        except Exception as err:
            _LOGGER.exception(
                "Failed populating room selectors for %s", automation_entity_id
            )
            raise ConfigEntryNotReady(
                f"Thermostat rooms automation {automation_entity_id} could not be read"
            ) from err

    try:
        config = _resolve_entry_config(hass, entry)
    except ConfigEntryNotReady:
        raise
    except Exception as err:
        _LOGGER.exception("Failed resolving thermostat config for %s", entry.entry_id)
        automation_entity_id = entry.data.get(CONF_AUTOMATION_ENTITY_ID)
        if automation_entity_id:
            raise ConfigEntryNotReady(
                f"Thermostat rooms automation {automation_entity_id} could not be read"
            ) from err
        raise ConfigEntryError("Thermostat configuration could not be loaded") from err

    if not config.rooms:
        _LOGGER.warning(
            "No rooms configured for %s; add rooms in integration options",
            entry.title,
        )

    hass.data.setdefault(DOMAIN, {})
    hub_device = dr.async_get(hass).async_get_or_create(
        config_entry_id=entry.entry_id,
        identifiers={(DOMAIN, entry.entry_id)},
        manufacturer="howels",
        model="Abstract Thermostats",
        name=entry.title or "Abstract Thermostats",
    )
    await async_seed_room_targets_from_esphome(
        hass,
        entry.entry_id,
        thermostat_device_id=config.thermostat_device_id,
    )

    coordinator = ThermostatHubCoordinator(hass, entry, config)
    holds = async_get_central_holds(hass)
    expiry = holds.hold_until(entry.entry_id) if holds is not None else None
    hass.data[DOMAIN][entry.entry_id] = {
        "config": config,
        "hub_device_id": hub_device.id,
        "hub_coordinator": coordinator,
        CENTRAL_CONTROL: {KEY_HOLD_UNTIL: expiry} if expiry is not None else {},
    }
    load_ac_holds(hass, entry.entry_id)
    _LOGGER.debug(
        "Loaded %s room(s) for config entry %s",
        len(config.rooms),
        entry.entry_id,
    )

    try:
        await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    except Exception:
        await coordinator.async_stop()
        hass.data.get(DOMAIN, {}).pop(entry.entry_id, None)
        raise
    await coordinator.async_start()
    return True


async def async_unload_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Unload a config entry."""
    entry_data = hass.data.get(DOMAIN, {}).get(entry.entry_id, {})
    coordinator = entry_data.get("hub_coordinator")
    unload_ok = await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
    if coordinator is not None:
        await coordinator.async_stop()
    if unload_ok:
        hass.data.get(DOMAIN, {}).pop(entry.entry_id, None)
    return unload_ok


async def async_remove_entry(hass: HomeAssistant, entry: ConfigEntry) -> None:
    """Remove persisted schedules and room targets for this config entry."""
    store = async_get_schedule_store(hass)
    if store is not None:
        await store.async_remove_entry(entry.entry_id)
    holds = async_get_central_holds(hass)
    if holds is not None:
        await holds.async_remove_entry(entry.entry_id)
    ac_holds = async_get_ac_holds(hass)
    if ac_holds is not None:
        ac_holds.set_held(entry.entry_id, set())
