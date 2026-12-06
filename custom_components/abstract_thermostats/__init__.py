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

from .blueprint import async_read_blueprint_config
from .const import CONF_AUTOMATION_ENTITY_ID, DOMAIN, PLATFORMS

_LOGGER = logging.getLogger(__name__)

CONFIG_SCHEMA = cv.config_entry_only_config_schema(DOMAIN)


async def async_setup(hass: HomeAssistant, config: dict) -> bool:
    """Register the domain. Config entries are set up separately."""
    hass.data.setdefault(DOMAIN, {})
    return True


async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Resolve blueprint rooms, then register climate platforms.

    Platforms are not forwarded until the automation config is available, so registry
    rows from a previous run remain while the entry is not ready.
    """
    automation_entity_id = entry.data[CONF_AUTOMATION_ENTITY_ID]
    config = async_read_blueprint_config(hass, automation_entity_id)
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
    entry.async_on_unload(entry.add_update_listener(_async_reload_entry))
    return True


async def async_unload_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Unload a config entry."""
    unload_ok = await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
    if unload_ok:
        hass.data.get(DOMAIN, {}).pop(entry.entry_id, None)
    return unload_ok


async def _async_reload_entry(hass: HomeAssistant, entry: ConfigEntry) -> None:
    """Reload when the config entry or its options change."""
    await hass.config_entries.async_reload(entry.entry_id)
