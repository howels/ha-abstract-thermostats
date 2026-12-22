"""Units the occupant has switched off, kept across a reload.

The heat route may start a split that this integration turned off when the
room was satisfied. It must not start a split the occupant switched off.
"""

from __future__ import annotations

import logging
from typing import Any

from homeassistant.core import HomeAssistant
from homeassistant.helpers.storage import Store

from .const import DOMAIN

_LOGGER = logging.getLogger(__name__)

STORAGE_VERSION = 1
STORAGE_KEY = f"{DOMAIN}.ac_off"
DATA_KEY = "ac_holds"


class AcHoldStore:
    """Storage document ``abstract_thermostats.ac_off``."""

    def __init__(self, hass: HomeAssistant) -> None:
        self.hass = hass
        self._store: Store[dict[str, Any]] = Store(hass, STORAGE_VERSION, STORAGE_KEY)
        self._holds: dict[str, set[str]] = {}
        self._loaded = False

    async def async_load(self) -> None:
        """Load held units once."""
        if self._loaded:
            return
        raw = await self._store.async_load()
        holds: dict[str, set[str]] = {}
        if isinstance(raw, dict):
            stored = raw.get("holds", raw)
            if isinstance(stored, dict):
                for entry_id, entity_ids in stored.items():
                    if isinstance(entity_ids, list):
                        holds[str(entry_id)] = {str(item) for item in entity_ids}
        self._holds = holds
        self._loaded = True

    def held(self, entry_id: str) -> set[str]:
        """Return the units held off for this entry."""
        return set(self._holds.get(entry_id, set()))

    def set_held(self, entry_id: str, entity_ids: set[str]) -> None:
        """Replace the held units and write them."""
        if entity_ids:
            self._holds[entry_id] = set(entity_ids)
        else:
            self._holds.pop(entry_id, None)
        self.hass.async_create_task(self._async_save())

    async def _async_save(self) -> None:
        await self._store.async_save(
            {"holds": {entry_id: sorted(ids) for entry_id, ids in self._holds.items()}}
        )


async def async_setup_ac_holds(hass: HomeAssistant) -> AcHoldStore:
    """Load the hold store into ``hass.data``."""
    domain_data = hass.data.setdefault(DOMAIN, {})
    store = domain_data.get(DATA_KEY)
    if isinstance(store, AcHoldStore):
        await store.async_load()
        return store
    store = AcHoldStore(hass)
    await store.async_load()
    domain_data[DATA_KEY] = store
    return store


def async_get_ac_holds(hass: HomeAssistant) -> AcHoldStore | None:
    """Return the loaded store, or None before setup."""
    store = hass.data.get(DOMAIN, {}).get(DATA_KEY)
    return store if isinstance(store, AcHoldStore) else None
