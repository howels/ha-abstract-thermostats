"""Serve and auto-load the Lovelace schedule card with the integration."""

from __future__ import annotations

import hashlib
import logging
from pathlib import Path

from homeassistant.components.frontend import DATA_EXTRA_MODULE_URL, add_extra_js_url
from homeassistant.components.http import StaticPathConfig
from homeassistant.const import EVENT_HOMEASSISTANT_STARTED
from homeassistant.core import Event, HomeAssistant

from .const import DOMAIN

_LOGGER = logging.getLogger(__name__)

CARD_URL = f"/{DOMAIN}/schedule-card.js"
_CARD_PATH = Path(__file__).parent / "www" / "schedule-card.js"
_DATA_REGISTERED = "frontend_registered"


async def async_setup_frontend(hass: HomeAssistant) -> None:
    """Register the card URL and inject it into the frontend when ready."""
    if not await _async_register_card(hass):
        hass.bus.async_listen_once(EVENT_HOMEASSISTANT_STARTED, _async_register_on_start)


async def _async_register_on_start(event: Event) -> None:
    """HTTP and frontend are up after Core start."""
    await _async_register_card(event.hass)


async def _async_register_card(hass: HomeAssistant) -> bool:
    """Serve schedule-card.js and ask Lovelace to load it.

    Returns False when HTTP or the frontend module list is not ready yet.
    """
    domain = hass.data.setdefault(DOMAIN, {})
    if domain.get(_DATA_REGISTERED):
        return True
    if hass.http is None or DATA_EXTRA_MODULE_URL not in hass.data:
        return False
    if not _CARD_PATH.is_file():
        _LOGGER.error("Schedule card missing at %s", _CARD_PATH)
        return True

    content = await hass.async_add_executor_job(_CARD_PATH.read_bytes)
    digest = hashlib.sha256(content).hexdigest()[:16]
    await hass.http.async_register_static_paths(
        [StaticPathConfig(CARD_URL, str(_CARD_PATH), False)]
    )
    add_extra_js_url(hass, f"{CARD_URL}?v={digest}")
    domain[_DATA_REGISTERED] = True
    _LOGGER.debug("Loaded schedule card at %s?v=%s", CARD_URL, digest)
    return True
