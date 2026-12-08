"""Hub Room targets text entity — persisted setpoint map for one config entry."""

from __future__ import annotations

from homeassistant.components.text import TextEntity
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import STATE_UNAVAILABLE, STATE_UNKNOWN, EntityCategory
from homeassistant.core import HomeAssistant
from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.restore_state import RestoreEntity

from .blueprint import ThermostatBlueprintConfig
from .const import DOMAIN
from .controller import format_room_targets, parse_room_targets
from .schedules import async_get_schedule_store

ROOM_TARGETS_MAX_LENGTH = 255


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Create the hub Room targets text entity for one config entry."""
    config = hass.data[DOMAIN][entry.entry_id]["config"]
    async_add_entities([RoomTargetsText(entry, config)])


class RoomTargetsText(TextEntity, RestoreEntity):
    """Serialised per-room setpoints (`area=19.0;…`) for blueprint areas."""

    _attr_has_entity_name = True
    _attr_translation_key = "room_targets"
    _attr_entity_category = EntityCategory.CONFIG
    _attr_native_max = ROOM_TARGETS_MAX_LENGTH
    _attr_native_min = 0
    _attr_native_value: str | None = ""

    def __init__(
        self,
        entry: ConfigEntry,
        config: ThermostatBlueprintConfig,
    ) -> None:
        self._entry = entry
        self._config = config
        self._area_order = [room.area_id for room in config.rooms]
        self._attr_unique_id = f"{entry.entry_id}_room_targets"
        self._attr_device_info = DeviceInfo(identifiers={(DOMAIN, entry.entry_id)})

    @property
    def native_value(self) -> str | None:
        return self._attr_native_value

    async def async_added_to_hass(self) -> None:
        """Restore from the unified store, then recorder state when empty."""
        await super().async_added_to_hass()
        store = async_get_schedule_store(self.hass)
        if store is not None:
            stored = store.room_targets(self._entry.entry_id)
            if stored:
                self._attr_native_value = format_room_targets(
                    stored, self._area_order
                )
                self.async_write_ha_state()
                return
        last = await self.async_get_last_state()
        if last is None or last.state in (STATE_UNKNOWN, STATE_UNAVAILABLE, None):
            self._attr_native_value = ""
            return
        self._attr_native_value = last.state
        if store is not None:
            parsed = parse_room_targets(last.state)
            if parsed:
                await store.async_set_room_targets(self._entry.entry_id, parsed)

    async def async_set_value(self, value: str) -> None:
        """Accept a new map and write it to the unified store."""
        self._attr_native_value = value
        store = async_get_schedule_store(self.hass)
        if store is None:
            self.async_write_ha_state()
            return
        parsed = parse_room_targets(value)
        normalised = format_room_targets(parsed, self._area_order)
        if normalised != value:
            self._attr_native_value = normalised
        await store.async_set_room_targets(self._entry.entry_id, parsed)
        self.async_write_ha_state()