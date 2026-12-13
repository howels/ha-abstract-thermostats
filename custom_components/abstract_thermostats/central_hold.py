"""Persisted boiler demand hold, one expiry per config entry.

The in-memory control dict is what the one-minute loop reads. This store
reloads that expiry after a restart so a dial change still blocks demand.
"""

from __future__ import annotations

from datetime import datetime
import logging
from typing import Any

from homeassistant.core import HomeAssistant
from homeassistant.helpers.storage import Store
from homeassistant.util import dt as dt_util

from .const import DOMAIN

_LOGGER = logging.getLogger(__name__)

STORAGE_VERSION = 1
STORAGE_KEY = f"{DOMAIN}.central"
DATA_KEY = "central_holds"


class CentralHoldStore:
    """Storage document ``abstract_thermostats.central``."""

    def __init__(self, hass: HomeAssistant) -> None:
        self.hass = hass
        self._store: Store[dict[str, Any]] = Store(hass, STORAGE_VERSION, STORAGE_KEY)
        self._holds: dict[str, datetime] = {}
        self._loaded = False

    async def async_load(self) -> None:
        """Load holds once."""
        if self._loaded:
            return
        raw = await self._store.async_load()
        holds: dict[str, datetime] = {}
        saved = raw.get("holds") if isinstance(raw, dict) else None
        if isinstance(saved, dict):
            for entry_id, value in saved.items():
                parsed = _parse_expiry(value)
                if parsed is not None:
                    holds[str(entry_id)] = parsed
        self._holds = holds
        self._loaded = True

    def hold_until(self, entry_id: str) -> datetime | None:
        """Return the stored expiry for one config entry."""
        return self._holds.get(entry_id)

    def set_hold(self, entry_id: str, expiry: datetime | None) -> None:
        """Remember a new expiry, or clear it. Identical values are not saved again."""
        if expiry is None:
            if entry_id not in self._holds:
                return
            self._holds.pop(entry_id, None)
        elif self._holds.get(entry_id) == expiry:
            return
        else:
            self._holds[entry_id] = expiry
        self.hass.async_create_task(self.async_save())

    async def async_remove_entry(self, entry_id: str) -> None:
        """Drop the hold for a removed config entry."""
        if entry_id not in self._holds:
            return
        self._holds.pop(entry_id, None)
        await self.async_save()

    async def async_save(self) -> None:
        """Write the current holds."""
        await self._store.async_save(
            {"holds": {key: value.isoformat() for key, value in self._holds.items()}}
        )


def _parse_expiry(value: Any) -> datetime | None:
    if not value:
        return None
    parsed = dt_util.parse_datetime(str(value))
    if parsed is None:
        return None
    if parsed.tzinfo is None:
        return parsed.replace(tzinfo=dt_util.DEFAULT_TIME_ZONE)
    return parsed


async def async_setup_central_holds(hass: HomeAssistant) -> CentralHoldStore:
    """Load the central-hold document and keep it on hass.data."""
    domain = hass.data.setdefault(DOMAIN, {})
    existing = domain.get(DATA_KEY)
    if isinstance(existing, CentralHoldStore):
        await existing.async_load()
        return existing
    store = CentralHoldStore(hass)
    await store.async_load()
    domain[DATA_KEY] = store
    _LOGGER.debug("Loaded %s central hold(s)", len(store._holds))
    return store


def async_get_central_holds(hass: HomeAssistant) -> CentralHoldStore | None:
    """Return the loaded hold store, if setup has run."""
    store = hass.data.get(DOMAIN, {}).get(DATA_KEY)
    return store if isinstance(store, CentralHoldStore) else None
