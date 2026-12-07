"""Abstract Climate entities — one per thermostat_rooms blueprint area."""

from __future__ import annotations

from collections.abc import Callable
from datetime import timedelta
import logging
from typing import Any

from homeassistant.components.climate import (
    ATTR_HVAC_MODE,
    DOMAIN as CLIMATE_DOMAIN,
    ClimateEntity,
    ClimateEntityFeature,
    HVACAction,
    HVACMode,
    SERVICE_SET_HVAC_MODE,
)
from homeassistant.components.text import DOMAIN as TEXT_DOMAIN
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import (
    ATTR_ENTITY_ID,
    ATTR_TEMPERATURE,
    EVENT_HOMEASSISTANT_STARTED,
    PRECISION_HALVES,
    UnitOfTemperature,
)
from homeassistant.core import CoreState, Event, HomeAssistant, State, callback
from homeassistant.helpers import device_registry as dr, entity_registry as er
from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.event import (
    async_track_state_change_event,
    async_track_time_interval,
)
from homeassistant.helpers.restore_state import RestoreEntity

_LOGGER = logging.getLogger(__name__)

from .blueprint import (
    RoomConfig,
    ThermostatBlueprintConfig,
    async_read_blueprint_config,
    async_room_display_name,
)
from .const import (
    ATTR_AIR_CONDITIONING_ENTITY_IDS,
    ATTR_AREA_ID,
    ATTR_AUTOMATION_ENTITY_ID,
    ATTR_CENTRAL_HEATING_ENTITY_ID,
    ATTR_CONTROL_PATH,
    ATTR_COOL_MAX_OFFSET,
    ATTR_HEAT_MAX_OFFSET,
    ATTR_RADIATOR_VALVE_ENTITY_IDS,
    ATTR_ROOM_TEMPERATURE_SOURCE,
    ATTR_SETPOINT_ACTIONS,
    ATTR_TEMPERATURE_SENSOR_ENTITY_IDS,
    DEFAULT_TARGET_TEMP,
    DOMAIN,
    EVENT_THERMOSTAT_ROOM_SET,
    MAX_TEMP,
    MIN_TEMP,
    PATH_IDLE,
    PATH_LABELS,
    PATH_OFF,
    ROLE_ROOM,
    SOURCE_LABELS,
    SOURCE_NONE,
    TEMP_STEP,
    UPDATE_INTERVAL_SECONDS,
)
from .controller import (
    async_apply_room_control,
    format_room_targets,
    parse_room_targets,
)
from .members import (
    aggregate_hvac_action,
    discover_room_members,
    supports_mode,
    unique_preserve_order,
)
from .models import ControlResult, RoomMembers, SetpointAction

SUPPORTED_HVAC_MODES = [
    HVACMode.OFF,
    HVACMode.HEAT,
    HVACMode.COOL,
    HVACMode.HEAT_COOL,
]


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Create one Climate entity per room from config resolved in integration setup.

    Readiness was decided in ``async_setup_entry`` for the domain: platforms stay
    unloaded while the automation is missing, matching MoonLight / WLED.
    """
    config = hass.data[DOMAIN][entry.entry_id]["config"]
    async_add_entities(
        [
            AbstractRoomClimate(hass, entry, config, room)
            for room in config.rooms
        ]
    )


class AbstractRoomClimate(ClimateEntity, RestoreEntity):
    """Virtual room thermostat driven by thermostat_rooms blueprint policy."""

    _attr_has_entity_name = True
    _attr_name = None
    _attr_translation_key = "room"
    _attr_precision = PRECISION_HALVES
    _attr_target_temperature_step = TEMP_STEP
    _attr_native_temperature_unit = UnitOfTemperature.CELSIUS
    _attr_min_temp = MIN_TEMP
    _attr_max_temp = MAX_TEMP
    _attr_hvac_modes = SUPPORTED_HVAC_MODES
    _attr_supported_features = (
        ClimateEntityFeature.TARGET_TEMPERATURE
        | ClimateEntityFeature.TURN_ON
        | ClimateEntityFeature.TURN_OFF
    )
    _attr_should_poll = False

    def __init__(
        self,
        hass: HomeAssistant,
        entry: ConfigEntry,
        config: ThermostatBlueprintConfig,
        room: RoomConfig,
    ) -> None:
        """Store room config. Registry discovery runs after the entity is added."""
        self._entry = entry
        self._config = config
        self._room = room
        self._device_unique = f"{entry.entry_id}_{room.area_id}"
        self._attr_unique_id = self._device_unique
        # Room climates start active. Off is an explicit user choice (and is restored).
        self._attr_hvac_mode = HVACMode.HEAT_COOL
        self._attr_native_target_temperature = DEFAULT_TARGET_TEMP
        self._attr_native_current_temperature = None
        self._attr_hvac_action = HVACAction.IDLE
        self._control_path = PATH_IDLE
        self._last_actions: list[SetpointAction] = []
        # Empty until async_added_to_hass — avoids registry walks during platform add.
        self._members = RoomMembers(
            trvs=[],
            acs=[],
            sensors=[],
            room_temp=None,
            has_external=False,
            temperature_source=SOURCE_NONE,
        )

        area_name = async_room_display_name(hass, room)
        # Device carries the area and display name; entity name is inherited
        # (has_entity_name with no own name), which HA 2026.12 requires.
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, self._device_unique)},
            name=area_name,
            manufacturer="howels",
            model="Abstract room thermostat",
            suggested_area=area_name,
        )

        self._member_unsub: Callable[[], None] | None = None
        self._tracked: list[str] = []
        self._applying = False
        # True while mirroring central/ESPHome HVAC mode onto this room climate.
        self._syncing_from_central = False

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        """Linked inputs/actuators and the last control decisions."""
        members = self._members
        source = members.temperature_source
        return {
            ATTR_AREA_ID: self._room.area_id,
            ATTR_TEMPERATURE_SENSOR_ENTITY_IDS: list(members.sensors),
            ATTR_RADIATOR_VALVE_ENTITY_IDS: list(members.trvs),
            ATTR_AIR_CONDITIONING_ENTITY_IDS: list(members.acs),
            ATTR_CENTRAL_HEATING_ENTITY_ID: self._config.central_climate or None,
            ATTR_ROOM_TEMPERATURE_SOURCE: SOURCE_LABELS.get(source, source),
            ATTR_CONTROL_PATH: PATH_LABELS.get(self._control_path, self._control_path),
            ATTR_SETPOINT_ACTIONS: [action.as_dict() for action in self._last_actions],
            ATTR_HEAT_MAX_OFFSET: self._room.heat_max_offset,
            ATTR_COOL_MAX_OFFSET: self._room.cool_max_offset,
            ATTR_AUTOMATION_ENTITY_ID: self._config.automation_entity_id,
        }

    async def async_added_to_hass(self) -> None:
        """Restore state, place the entity in its area, and track members."""
        await super().async_added_to_hass()
        self._restore_last_state(await self.async_get_last_state())

        try:
            self._place_device_in_area()
            self._link_via_thermostat_device()

            stored = self._read_stored_target()
            if stored is not None:
                self._attr_native_target_temperature = stored

            # Prefer the ESPHome-linked central climate mode when available.
            self._absorb_central_hvac_mode()
            self._refresh_from_members()
            self._retarget_listeners()
        except Exception:  # noqa: BLE001 — entity must remain available
            _LOGGER.exception(
                "Failed to initialise room climate for area %s", self._room.area_id
            )

        self.async_on_remove(
            async_track_time_interval(
                self.hass,
                self._async_interval,
                timedelta(seconds=UPDATE_INTERVAL_SECONDS),
            )
        )
        self.async_on_remove(
            self.hass.bus.async_listen(EVENT_THERMOSTAT_ROOM_SET, self._async_dial_set)
        )
        self.async_on_remove(self._async_unsubscribe_members)
        if self.hass.state is CoreState.running:
            self._entry.async_create_task(
                self.hass,
                self._async_apply_if_active(),
                f"{DOMAIN}_apply_{self._room.area_id}",
            )
        else:
            self.async_on_remove(
                self.hass.bus.async_listen_once(
                    EVENT_HOMEASSISTANT_STARTED, self._async_core_started
                )
            )
        self.async_write_ha_state()

    def _restore_last_state(self, last: State | None) -> None:
        if last is None:
            return
        try:
            self._attr_hvac_mode = HVACMode(last.state)
        except ValueError:
            self._attr_hvac_mode = HVACMode.HEAT_COOL
        raw_target = last.attributes.get(ATTR_TEMPERATURE)
        if raw_target is None:
            return
        try:
            self._attr_native_target_temperature = float(raw_target)
        except (TypeError, ValueError):
            return

    def _own_device(self):
        """Return this room's device registry entry, if present."""
        dev_reg = dr.async_get(self.hass)
        getter = getattr(dev_reg, "async_get_device_by_identifier", None)
        identifier = (DOMAIN, self._device_unique)
        if callable(getter):
            return getter(identifier, self._entry.entry_id)
        return dev_reg.async_get_device(identifiers={identifier})

    def _place_device_in_area(self) -> None:
        """Put the room device in its area. Entities with no name cannot own an area."""
        device = self._own_device()
        if device is None or device.area_id == self._room.area_id:
            return
        dr.async_get(self.hass).async_update_device(
            device.id, area_id=self._room.area_id
        )

    def _link_via_thermostat_device(self) -> None:
        """Attach this room device under the ESPHome thermostat when known."""
        parent_id = self._config.thermostat_device_id
        if not parent_id:
            return
        dev_reg = dr.async_get(self.hass)
        if dev_reg.async_get(parent_id) is None:
            return
        device = self._own_device()
        if device is None or device.via_device_id == parent_id:
            return
        dev_reg.async_update_device(device.id, via_device_id=parent_id)

    @callback
    def _async_unsubscribe_members(self) -> None:
        if self._member_unsub:
            self._member_unsub()
            self._member_unsub = None

    def _retarget_listeners(self) -> None:
        """Refresh state-change listeners when member entity sets change."""
        new_tracked = self._member_entity_ids()
        if new_tracked == self._tracked:
            return
        self._async_unsubscribe_members()
        self._tracked = new_tracked
        if new_tracked:
            self._member_unsub = async_track_state_change_event(
                self.hass, new_tracked, self._async_member_changed
            )

    def _targets_entity_id(self) -> str | None:
        device_id = self._config.thermostat_device_id
        if not device_id:
            return None
        ent_reg = er.async_get(self.hass)
        text_entries = [
            entry
            for entry in er.async_entries_for_device(ent_reg, device_id)
            if entry.domain == TEXT_DOMAIN
        ]
        for entry in text_entries:
            if entry.entity_id.endswith("_room_targets"):
                return entry.entity_id
            if entry.unique_id and str(entry.unique_id).endswith("room_targets"):
                return entry.entity_id
        for entry in text_entries:
            if "room_targets" in entry.entity_id:
                return entry.entity_id
        return None

    def _read_stored_target(self) -> float | None:
        entity_id = self._targets_entity_id()
        if not entity_id:
            return None
        state = self.hass.states.get(entity_id)
        if state is None:
            return None
        return parse_room_targets(state.state).get(self._room.area_id)

    async def _async_persist_target(self) -> None:
        entity_id = self._targets_entity_id()
        if not entity_id or self._attr_native_target_temperature is None:
            return
        state = self.hass.states.get(entity_id)
        current = parse_room_targets(state.state if state else None)
        current[self._room.area_id] = float(self._attr_native_target_temperature)
        value = format_room_targets(
            current, [room.area_id for room in self._config.rooms]
        )
        await self.hass.services.async_call(
            TEXT_DOMAIN,
            "set_value",
            {ATTR_ENTITY_ID: entity_id, "value": value},
            blocking=False,
        )

    def _member_entity_ids(self) -> list[str]:
        members = self._members
        entities = list(members.trvs) + list(members.acs) + list(members.sensors)
        if self._room.temp_sensor:
            entities.append(self._room.temp_sensor)
        if self._config.central_climate:
            entities.append(self._config.central_climate)
        if targets := self._targets_entity_id():
            entities.append(targets)
        return unique_preserve_order(entities)

    def _refresh_from_members(self) -> None:
        self._members = discover_room_members(self.hass, self._room, self._config)
        self._attr_native_current_temperature = self._members.room_temp
        if self._attr_hvac_mode == HVACMode.OFF:
            self._attr_hvac_action = HVACAction.OFF
            self._control_path = PATH_OFF
        else:
            self._attr_hvac_action = aggregate_hvac_action(self.hass, self._members)

    def _apply_result(self, result: ControlResult) -> None:
        self._members = result.members
        self._control_path = result.path
        self._last_actions = [
            action
            for action in result.actions
            if action.entity_id is not None or action.role == ROLE_ROOM
        ]
        self._attr_native_current_temperature = result.members.room_temp
        if self._attr_hvac_mode == HVACMode.OFF:
            self._attr_hvac_action = HVACAction.OFF
        else:
            self._attr_hvac_action = aggregate_hvac_action(self.hass, result.members)
        self._retarget_listeners()

    def _update_shared_config(self, refreshed: ThermostatBlueprintConfig) -> None:
        for room in refreshed.rooms:
            if room.area_id == self._room.area_id:
                self._room = room
                break
        self._config = refreshed
        self.hass.data[DOMAIN][self._entry.entry_id]["config"] = refreshed

    def _parse_supported_mode(self, value: Any) -> HVACMode | None:
        """Return a supported HVAC mode, or None when the value is not usable."""
        try:
            mode = HVACMode(value)
        except (TypeError, ValueError):
            return None
        if mode not in SUPPORTED_HVAC_MODES:
            return None
        return mode

    def _absorb_central_hvac_mode(self) -> bool:
        """Copy off/heat/cool/heat_cool from the central climate when it differs.

        The ESPHome thermostat dial writes that entity; abstract room climates
        mirror the same mode so HA shows what the dial shows.
        """
        central = self._config.central_climate
        if not central:
            return False
        state = self.hass.states.get(central)
        if state is None:
            return False
        mode = self._parse_supported_mode(state.state)
        if mode is None or mode == self._attr_hvac_mode:
            return False
        self._attr_hvac_mode = mode
        return True

    async def _async_push_mode_to_central(self, mode: HVACMode) -> None:
        """Write the room mode back to the central climate so the dial stays aligned."""
        central = self._config.central_climate
        if not central or self._syncing_from_central:
            return
        state = self.hass.states.get(central)
        if state is None or state.state == mode:
            return
        if not supports_mode(self.hass, central, mode):
            return
        await self.hass.services.async_call(
            CLIMATE_DOMAIN,
            SERVICE_SET_HVAC_MODE,
            {ATTR_ENTITY_ID: central, "hvac_mode": mode},
            blocking=False,
        )

    async def _async_central_mode_changed(self) -> None:
        """Apply room control after absorbing a central/ESPHome mode change."""
        if not self._absorb_central_hvac_mode():
            self._refresh_from_members()
            self._retarget_listeners()
            self.async_write_ha_state()
            return
        self._syncing_from_central = True
        try:
            await self._async_apply()
        finally:
            self._syncing_from_central = False

    @callback
    def _async_member_changed(self, event: Event) -> None:
        if self._applying or self._syncing_from_central:
            return
        entity_id = event.data.get(ATTR_ENTITY_ID)
        if entity_id == self._config.central_climate:
            self._entry.async_create_task(
                self.hass,
                self._async_central_mode_changed(),
                f"{DOMAIN}_mode_sync_{self._room.area_id}",
            )
            return
        if (stored := self._read_stored_target()) is not None:
            self._attr_native_target_temperature = stored
        self._refresh_from_members()
        self._retarget_listeners()
        self.async_write_ha_state()

    def _core_ready_for_control(self) -> bool:
        """Refuse actuator work while Home Assistant is still starting or stopping."""
        return self.hass.state is CoreState.running

    async def _async_core_started(self, _event: Event) -> None:
        """Drive actuators once after startup finishes, without waiting for the interval."""
        await self._async_apply_if_active()

    async def _async_apply_if_active(self) -> None:
        if self._attr_hvac_mode == HVACMode.OFF:
            await self._async_apply()
            return
        if self._attr_native_target_temperature is not None:
            await self._async_apply()

    async def _async_interval(self, _now: Any) -> None:
        if not self._core_ready_for_control():
            return

        refreshed = async_read_blueprint_config(
            self.hass, self._config.automation_entity_id
        )
        if refreshed is not None:
            self._update_shared_config(refreshed)

        mode_changed = self._absorb_central_hvac_mode()
        self._refresh_from_members()
        if (
            self._attr_hvac_mode != HVACMode.OFF
            and self._attr_native_target_temperature is not None
        ) or mode_changed:
            await self._async_apply()
            return
        self._retarget_listeners()
        self.async_write_ha_state()

    async def _async_dial_set(self, event: Event) -> None:
        data = event.data or {}
        if data.get("room") != self._room.area_id:
            return
        try:
            temperature = float(data.get("temperature"))
        except (TypeError, ValueError):
            return
        self._attr_native_target_temperature = temperature
        if self._attr_hvac_mode == HVACMode.OFF:
            self._attr_hvac_mode = HVACMode.HEAT_COOL
            await self._async_push_mode_to_central(HVACMode.HEAT_COOL)
        await self._async_apply()

    async def _async_apply(self) -> None:
        if self._attr_native_target_temperature is None:
            return
        if not self._core_ready_for_control():
            # Keep mode and target; drive actuators once Core is running.
            self.async_write_ha_state()
            return
        self._applying = True
        try:
            await self._async_persist_target()
            result = await async_apply_room_control(
                self.hass,
                self._room,
                self._config,
                mode=self._attr_hvac_mode or HVACMode.OFF,
                requested=float(self._attr_native_target_temperature),
            )
            self._apply_result(result)
            self.async_write_ha_state()
        except Exception:  # noqa: BLE001 — never fail the entity or Core on actuator errors
            _LOGGER.exception(
                "Failed to apply control for area %s", self._room.area_id
            )
        finally:
            self._applying = False

    async def async_set_hvac_mode(self, hvac_mode: HVACMode) -> None:
        """Set Off, Heat, Cool, or Heat/Cool and mirror onto the central climate."""
        if hvac_mode not in SUPPORTED_HVAC_MODES:
            return
        self._attr_hvac_mode = hvac_mode
        await self._async_push_mode_to_central(hvac_mode)
        await self._async_apply()

    async def async_set_temperature(self, **kwargs: Any) -> None:
        """Set the room target temperature."""
        if (temperature := kwargs.get(ATTR_TEMPERATURE)) is None:
            return
        self._attr_native_target_temperature = float(temperature)
        mode_changed = False
        if (mode := kwargs.get(ATTR_HVAC_MODE)) is not None:
            parsed = self._parse_supported_mode(mode)
            if parsed is not None and parsed != self._attr_hvac_mode:
                self._attr_hvac_mode = parsed
                mode_changed = True
        if self._attr_hvac_mode == HVACMode.OFF:
            self._attr_hvac_mode = HVACMode.HEAT_COOL
            mode_changed = True
        if mode_changed:
            await self._async_push_mode_to_central(self._attr_hvac_mode)
        await self._async_apply()

    async def async_turn_on(self) -> None:
        """Turn on in Heat/Cool."""
        await self.async_set_hvac_mode(HVACMode.HEAT_COOL)

    async def async_turn_off(self) -> None:
        """Turn the room climate off."""
        await self.async_set_hvac_mode(HVACMode.OFF)
