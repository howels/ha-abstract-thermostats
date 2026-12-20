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

_CARD_FILES = ("schedule-card.js", "boiler-card.js", "heat-route-card.js")
_DATA_REGISTERED = "frontend_registered"


async def async_setup_frontend(hass: HomeAssistant) -> None:
    """Register the card URL and inject it into the frontend when ready."""
    if not await _async_register_card(hass):
        hass.bus.async_listen_once(EVENT_HOMEASSISTANT_STARTED, _async_register_on_start)


async def _async_register_on_start(event: Event) -> None:
    """HTTP and frontend are up after Core start."""
    await _async_register_card(event.hass)


async def _async_register_card(hass: HomeAssistant) -> bool:
    """Serve the Lovelace cards and ask the frontend to load them.

    Returns False when HTTP or the frontend module list is not ready yet.
    """
    domain = hass.data.setdefault(DOMAIN, {})
    if domain.get(_DATA_REGISTERED):
        return True
    if hass.http is None or DATA_EXTRA_MODULE_URL not in hass.data:
        return False

    paths: list[StaticPathConfig] = []
    urls: list[str] = []
    www = Path(__file__).parent / "www"
    for name in _CARD_FILES:
        path = www / name
        if not path.is_file():
            _LOGGER.error("Card missing at %s", path)
            continue
        content = await hass.async_add_executor_job(path.read_bytes)
        digest = hashlib.sha256(content).hexdigest()[:16]
        url = f"/{DOMAIN}/{name}"
        paths.append(StaticPathConfig(url, str(path), False))
        urls.append(f"{url}?v={digest}")
    if not paths:
        return True
    await hass.http.async_register_static_paths(paths)
    for url in urls:
        add_extra_js_url(hass, url)
    domain[_DATA_REGISTERED] = True
    _LOGGER.debug("Loaded thermostat cards: %s", ", ".join(urls))
    return True
