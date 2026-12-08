"""Register the Lovelace schedule card static path."""

from __future__ import annotations

import logging
from pathlib import Path

from homeassistant.components.http import StaticPathConfig
from homeassistant.core import HomeAssistant

from .const import DOMAIN

_LOGGER = logging.getLogger(__name__)

URL_BASE = f"/{DOMAIN}"
_DATA_REGISTERED = "frontend_registered"


async def async_setup_frontend(hass: HomeAssistant) -> None:
    """Expose www/ under /abstract_thermostats/ once."""
    domain = hass.data.setdefault(DOMAIN, {})
    if domain.get(_DATA_REGISTERED):
        return

    www = Path(__file__).parent / "www"
    www.mkdir(parents=True, exist_ok=True)

    await hass.http.async_register_static_paths(
        [
            StaticPathConfig(URL_BASE, str(www), False),
        ]
    )
    domain[_DATA_REGISTERED] = True
    _LOGGER.debug("Registered schedule card at %s/schedule-card.js", URL_BASE)
