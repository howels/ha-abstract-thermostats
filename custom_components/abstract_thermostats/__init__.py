"""Abstract Thermostats — Climate entities for thermostat_rooms blueprint areas.

Setup reads the bound automation once and yields. If that automation is not loaded
yet, raise ConfigEntryNotReady so platforms stay unloaded and Home Assistant retries
after startup (same pattern as MoonLight / WLED). No network I/O runs here.
"""

from __future__ import annotations

import logging

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ConfigEntryError, ConfigEntryNotReady
from homeassistant.helpers import config_validation as cv
from homeassistant.helpers.typing import ConfigType

from .blueprint import async_read_blueprint_config
from .const import CONF_AUTOMATION_ENTITY_ID, DOMAIN, PLATFORMS
from .populate import async_populate_room_selectors, async_register_services

_LOGGER = logging.getLogger(__name__)

CONFIG_SCHEMA = cv.config_entry_only_config_schema(DOMAIN)


async def async_setup(hass: HomeAssistant, _config: ConfigType) -> bool:
    """Register services used by the thermostat_rooms blueprint."""
    await async_register_services(hass)
    return True


async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Resolve blueprint rooms, then register climate platforms.

    Platforms are not forwarded until the automation config is available, so registry
    rows from a previous run remain while the entry is not ready.
    """
    await async_register_services(hass)

    automation_entity_id = entry.data[CONF_AUTOMATION_ENTITY_ID]
    try:
        # Persist empty TRV/AC selectors before climates are created so room
        # devices start with the pinned membership the UI will show.
        await async_populate_room_selectors(hass, automation_entity_id)
        config = async_read_blueprint_config(hass, automation_entity_id)
    except Exception as err:
        _LOGGER.exception(
            "Failed reading thermostat rooms config from %s", automation_entity_id
        )
        raise ConfigEntryNotReady(
            f"Thermostat rooms automation {automation_entity_id} could not be read"
        ) from err

    if config is None:
        raise ConfigEntryNotReady(
            f"Thermostat rooms automation {automation_entity_id} is not loaded"
        )
    if not config.rooms:
        raise ConfigEntryError(
            f"Automation {automation_entity_id} has no rooms configured"
        )

    hass.data.setdefault(DOMAIN, {})
    hass.data[DOMAIN][entry.entry_id] = {"config": config}
    _LOGGER.debug(
        "Loaded %s room(s) from %s",
        len(config.rooms),
        automation_entity_id,
    )

    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    return True


async def async_unload_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Unload a config entry."""
    unload_ok = await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
    if unload_ok:
        hass.data.get(DOMAIN, {}).pop(entry.entry_id, None)
    return unload_ok
