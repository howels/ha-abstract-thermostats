"""Abstract Climate entities — one per thermostat_rooms blueprint area."""

from __future__ import annotations

from collections.abc import Callable
from datetime import datetime, timedelta
import logging
from typing import Any

from homeassistant.components.climate import (
    ATTR_HVAC_MODE,
    ClimateEntity,
    ClimateEntityFeature,
    HVACAction,
    HVACMode,
)
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import (
    ATTR_ENTITY_ID,
    ATTR_TEMPERATURE,
    EVENT_HOMEASSISTANT_STARTED,
    PRECISION_HALVES,
    UnitOfTemperature,
)
from homeassistant.core import CoreState, Event, HomeAssistant, State, callback
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.dispatcher import async_dispatcher_connect
from homeassistant.helpers.event import (
    async_track_state_change_event,
    async_track_time_interval,
)
from homeassistant.helpers.restore_state import RestoreEntity
from homeassistant.util import dt as dt_util

_LOGGER = logging.getLogger(__name__)

from .blueprint import (
    RoomConfig,
    ThermostatBlueprintConfig,
    async_read_blueprint_config,
    async_room_display_name,
    integration_owns_dial,
)
from .config_model import config_from_entry_data, entry_has_stored_rooms
from .const import (
    ATTR_ACTIVE_SCHEDULE_ID,
    ATTR_ACTIVE_SCHEDULE_NAME,
    ATTR_AIR_CONDITIONING_ENTITY_IDS,
    ATTR_AREA_ID,
    ATTR_AUTOMATION_ENTITY_ID,
    ATTR_CENTRAL_HEATING_ENTITY_ID,
    ATTR_CONTROL_PATH,
    ATTR_COOL_MAX_OFFSET,
    ATTR_HEAT_MAX_OFFSET,
    ATTR_RADIATOR_VALVE_ENTITY_IDS,
    ATTR_ROOM_ICON,
    ATTR_ROOM_TEMPERATURE_SOURCE,
    ATTR_SCHEDULE_HOLD_UNTIL,
    ATTR_SCHEDULE_ISSUES,
    ATTR_SCHEDULE_STATUS,
    ATTR_SCHEDULES,
    ATTR_SETPOINT_ACTIONS,
    ATTR_TEMPERATURE_SENSOR_ENTITY_IDS,
    SCHEDULE_STATUS_EMPTY,
    DEFAULT_TARGET_TEMP,
    DOMAIN,
    EVENT_THERMOSTAT_ROOM_SET,
    MAX_TEMP,
    MIN_TEMP,
    PATH_IDLE,
    PATH_LABELS,
    PATH_OFF,
    ROLE_ROOM,
    SCHEDULE_MODE_OFF,
    SOURCE_LABELS,
    SOURCE_NONE,
    TEMP_STEP,
    UPDATE_INTERVAL_SECONDS,
)
from .central_hold import async_get_central_holds
from .control_logic import (
    CENTRAL_CONTROL,
    KEY_HOLD_UNTIL,
    observe_central_command,
)
from .controller import (
    async_apply_room_control,
    live_entry_config,
    live_room,
    observe_ac_mode,
    remember_ac_modes,
)
from .helpers import (
    async_persist_room_target,
    read_room_target,
    room_targets_entity_id,
    tracked_member_entity_ids,
)
from .members import aggregate_hvac_action, discover_room_members
from .models import ControlResult, RoomMembers, SetpointAction
from .schedule_services import SIGNAL_SCHEDULES_UPDATED
from .schedules import active_schedule, async_get_schedule_store, next_entry_boundary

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
            has_room_sensor=False,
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
        self._pending_central_manual = False
        # True while copying a manual central mode onto this room climate.
        self._syncing_from_central = False

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        """Linked inputs/actuators, schedules, and the last control decisions."""
        members = self._members
        source = members.temperature_source
        schedules: list[dict[str, Any]] = []
        active_id: str | None = None
        active_name = ""
        hold_until: str | None = None
        schedule_status = SCHEDULE_STATUS_EMPTY
        schedule_issues: list[str] = []
        store = async_get_schedule_store(self.hass)
        if store is not None:
            room_schedules = store.room_schedules(
                self._entry.entry_id, self._room.area_id
            )
            schedules = [schedule.as_dict() for schedule in room_schedules]
            active = active_schedule(room_schedules)
            if active is not None:
                active_id = active.id
                active_name = active.name
            expiry = store.hold_until(self._entry.entry_id, self._room.area_id)
            if expiry is not None:
                hold_until = expiry.isoformat()
            schedule_status = store.room_status(
                self._entry.entry_id, self._room.area_id
            )
            schedule_issues = store.room_issues(
                self._entry.entry_id, self._room.area_id
            )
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
            ATTR_ROOM_ICON: self._room.icon or "",
            ATTR_SCHEDULES: schedules,
            ATTR_ACTIVE_SCHEDULE_ID: active_id,
            ATTR_ACTIVE_SCHEDULE_NAME: active_name,
            ATTR_SCHEDULE_HOLD_UNTIL: hold_until,
            ATTR_SCHEDULE_STATUS: schedule_status,
            ATTR_SCHEDULE_ISSUES: schedule_issues,
        }

    def _schedule_owns_mode(self) -> bool:
        """Return True when an active schedule with entries drives this room.

        A room follows its active schedule until a manual change holds that
        schedule. A room with no active schedule keeps the mode last set on
        the room. Boiler demand does not change either path.
        """
        store = async_get_schedule_store(self.hass)
        if store is None:
            return False
        return (
            active_schedule(
                store.room_schedules(self._entry.entry_id, self._room.area_id)
            )
            is not None
        )

    def _mark_schedule_hold(self) -> None:
        """Hold schedule apply until the next entry after a manual change."""
        store = async_get_schedule_store(self.hass)
        if store is None or not self._schedule_owns_mode():
            return
        store.set_hold_until_next(self._entry.entry_id, self._room.area_id)

    async def _async_apply_schedule(self) -> bool:
        """Apply the active schedule entry when not on hold. Returns True if applied."""
        store = async_get_schedule_store(self.hass)
        if store is None:
            return False
        schedule, entry = store.resolve_for_room(
            self._entry.entry_id, self._room.area_id, dt_util.now()
        )
        if schedule is None or entry is None:
            return False
        mode = self._parse_supported_mode(entry.mode)
        if mode is None:
            _LOGGER.warning(
                "Schedule entry for %s has unsupported mode %s",
                self._room.area_id,
                entry.mode,
            )
            return False
        self._attr_hvac_mode = mode
        if entry.mode != SCHEDULE_MODE_OFF:
            if entry.setpoint is None:
                _LOGGER.warning(
                    "Schedule entry for %s mode %s is missing a setpoint",
                    self._room.area_id,
                    entry.mode,
                )
                return False
            self._attr_native_target_temperature = float(entry.setpoint)
        # Schedule-owned mode must not fight the central dial mirror.
        self._syncing_from_central = True
        try:
            await self._async_apply()
        finally:
            self._syncing_from_central = False
        return True

    async def async_added_to_hass(self) -> None:
        """Restore state, place the entity in its area, and track members."""
        await super().async_added_to_hass()
        self._restore_last_state(await self.async_get_last_state())

        try:
            self._place_device_in_area()
            self._link_via_hub_device()

            stored = self._read_stored_target()
            if stored is not None:
                self._attr_native_target_temperature = stored

            # Restored mode is the room's manual path. Boiler demand mode is
            # not copied on startup. A later manual central change is.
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
        entry_data = self.hass.data.get(DOMAIN, {}).get(self._entry.entry_id, {})
        if (
            entry_data.get("hub_coordinator") is None
            and integration_owns_dial(self.hass, self._config)
        ):
            self.async_on_remove(
                self.hass.bus.async_listen(
                    EVENT_THERMOSTAT_ROOM_SET, self._async_dial_set
                )
            )
        self.async_on_remove(
            async_dispatcher_connect(
                self.hass, SIGNAL_SCHEDULES_UPDATED, self._async_schedules_updated
            )
        )
        self.async_on_remove(self._async_unsubscribe_members)
        if self.hass.state is CoreState.running:
            self._entry.async_create_task(
                self.hass,
                self._async_startup_control(),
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

    def _link_via_hub_device(self) -> None:
        """Attach this room device under the integration hub."""
        entry_data = self.hass.data.get(DOMAIN, {}).get(self._entry.entry_id, {})
        parent_id = entry_data.get("hub_device_id")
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

    def _hub_coordinator(self):
        entry_data = self.hass.data.get(DOMAIN, {}).get(self._entry.entry_id, {})
        return entry_data.get("hub_coordinator")

    def _notify_hub_set_rooms(self) -> None:
        coordinator = self._hub_coordinator()
        if coordinator is not None:
            coordinator.async_request_set_rooms_push()

    def _targets_entity_id(self) -> str | None:
        return room_targets_entity_id(
            self.hass,
            self._entry.entry_id,
            thermostat_device_id=self._config.thermostat_device_id,
        )

    def _read_stored_target(self) -> float | None:
        return read_room_target(
            self.hass,
            self._entry.entry_id,
            self._room.area_id,
            thermostat_device_id=self._config.thermostat_device_id,
        )

    async def _async_persist_target(self) -> None:
        if self._attr_native_target_temperature is None:
            return
        await async_persist_room_target(
            self.hass,
            self._entry.entry_id,
            self._config,
            self._room.area_id,
            float(self._attr_native_target_temperature),
        )

    def _member_entity_ids(self) -> list[str]:
        return tracked_member_entity_ids(
            self._room,
            self._config,
            self._members,
            targets_entity_id=self._targets_entity_id(),
        )

    def _refresh_from_members(self) -> None:
        self._members = discover_room_members(self.hass, self._room, self._config)
        remember_ac_modes(self.hass, self._entry.entry_id, self._members.acs)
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

    def _refresh_live_config(self) -> None:
        """Take the options stored for this entry before the next decision."""
        if entry_has_stored_rooms(self._entry.data):
            refreshed = config_from_entry_data(dict(self._entry.data))
            bucket = self.hass.data.get(DOMAIN, {}).get(self._entry.entry_id)
            if isinstance(bucket, dict):
                bucket["config"] = refreshed
        else:
            refreshed = live_entry_config(
                self.hass, self._entry.entry_id, self._config
            )
        self._config = refreshed
        self._room = live_room(refreshed, self._room)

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
        """Copy a manual central mode onto a room that has no active schedule."""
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

    async def _async_central_mode_changed(self) -> None:
        """Apply room control after absorbing a central/ESPHome mode change."""
        if self._schedule_owns_mode():
            # Dial mode while a schedule is active: hold until the next entry.
            central = self._config.central_climate
            state = self.hass.states.get(central) if central else None
            mode = self._parse_supported_mode(state.state if state else None)
            if mode is not None and mode != self._attr_hvac_mode:
                self._mark_schedule_hold()
                self._attr_hvac_mode = mode
                await self._async_apply()
                return
            self._refresh_from_members()
            self._retarget_listeners()
            self.async_write_ha_state()
            return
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

    def _central_setpoint(self, state: State | None) -> float | None:
        if state is None:
            return None
        try:
            raw = state.attributes.get(ATTR_TEMPERATURE)
            return float(raw) if raw is not None else None
        except (TypeError, ValueError):
            return None

    def _next_central_hold_boundary(self) -> datetime | None:
        """Earliest next schedule entry across the rooms on this entry."""
        store = async_get_schedule_store(self.hass)
        if store is None:
            return None
        now = dt_util.now()
        boundaries = []
        for room in self._config.rooms:
            schedule = active_schedule(
                store.room_schedules(self._entry.entry_id, room.area_id)
            )
            if schedule is None:
                continue
            boundary = next_entry_boundary(schedule.entries, now)
            if boundary is not None:
                boundaries.append(boundary)
        if not boundaries:
            return None
        return min(boundaries)

    def _observe_central(self, new_state: State, old_state: State | None) -> str:
        bucket = self.hass.data.get(DOMAIN, {}).get(self._entry.entry_id)
        if not isinstance(bucket, dict):
            return "ignore"
        control = bucket.setdefault(CENTRAL_CONTROL, {})
        kind = observe_central_command(
            control,
            mode=str(new_state.state),
            setpoint=self._central_setpoint(new_state),
            old_mode=str(old_state.state) if old_state is not None else None,
            old_setpoint=self._central_setpoint(old_state),
            next_boundary=self._next_central_hold_boundary(),
            updated_at=new_state.last_updated,
        )
        if kind == "manual":
            self._persist_central_hold(control)
        return kind

    def _persist_central_hold(self, control: dict) -> None:
        """Store the boiler hold. Every room observes the same dial change."""
        holds = async_get_central_holds(self.hass)
        if holds is None:
            return
        expiry = control.get(KEY_HOLD_UNTIL)
        holds.set_hold(
            self._entry.entry_id,
            expiry if isinstance(expiry, datetime) else None,
        )

    @callback
    def _async_member_changed(self, event: Event) -> None:
        entity_id = event.data.get(ATTR_ENTITY_ID)
        if entity_id in self._members.acs:
            old_state = event.data.get("old_state")
            new_state = event.data.get("new_state")
            observe_ac_mode(
                self.hass,
                self._entry.entry_id,
                entity_id,
                None if old_state is None else str(old_state.state),
                None if new_state is None else str(new_state.state),
            )
        central_kind = "ignore"
        if entity_id == self._config.central_climate:
            new_state = event.data.get("new_state")
            if new_state is not None:
                central_kind = self._observe_central(
                    new_state, event.data.get("old_state")
                )
        if self._applying or self._syncing_from_central:
            if central_kind == "manual":
                self._pending_central_manual = True
            return
        if entity_id == self._config.central_climate:
            # Demand control writes the boiler itself. Only a dial or other
            # outside change is copied onto the room.
            if central_kind != "manual":
                return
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
        await self._async_startup_control()

    async def _async_startup_control(self) -> None:
        if await self._async_apply_schedule():
            return
        await self._async_apply_if_active()

    async def _async_apply_if_active(self) -> None:
        if self._attr_hvac_mode == HVACMode.OFF:
            await self._async_apply()
            return
        if self._attr_native_target_temperature is not None:
            await self._async_apply()

    @callback
    def _async_schedules_updated(self, entry_id: str, area_id: str) -> None:
        if entry_id != self._entry.entry_id or area_id != self._room.area_id:
            return
        self._entry.async_create_task(
            self.hass,
            self._async_on_schedule_document_changed(),
            f"{DOMAIN}_schedule_{self._room.area_id}",
        )

    async def _async_on_schedule_document_changed(self) -> None:
        # Hold is cleared only when the active schedule id changes (store).
        if await self._async_apply_schedule():
            return
        self.async_write_ha_state()

    async def _async_interval(self, _now: Any) -> None:
        if not self._core_ready_for_control():
            return

        if not entry_has_stored_rooms(self._entry.data):
            automation_entity_id = self._config.automation_entity_id
            if automation_entity_id:
                refreshed = async_read_blueprint_config(
                    self.hass, automation_entity_id
                )
                if refreshed is not None:
                    self._update_shared_config(refreshed)
        else:
            self._refresh_live_config()

        if await self._async_apply_schedule():
            return

        # Schedule apply owns scheduled rooms. An unscheduled room keeps its
        # own mode; a manual dial change is applied from the central listener.
        self._refresh_from_members()
        if (
            self._attr_hvac_mode == HVACMode.OFF
            or self._attr_native_target_temperature is not None
        ):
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
        self._mark_schedule_hold()
        self._attr_native_target_temperature = temperature
        if self._attr_hvac_mode == HVACMode.OFF:
            self._attr_hvac_mode = HVACMode.HEAT_COOL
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
            self._refresh_live_config()
            await self._async_persist_target()
            result = await async_apply_room_control(
                self.hass,
                self._room,
                self._config,
                mode=self._attr_hvac_mode or HVACMode.OFF,
                requested=float(self._attr_native_target_temperature),
                entry_id=self._entry.entry_id,
            )
            self._apply_result(result)
            self.async_write_ha_state()
            self._notify_hub_set_rooms()
        except Exception:  # noqa: BLE001 — never fail the entity or Core on actuator errors
            _LOGGER.exception(
                "Failed to apply control for area %s", self._room.area_id
            )
        finally:
            self._applying = False
            if self._pending_central_manual:
                self._pending_central_manual = False
                self._entry.async_create_task(
                    self.hass,
                    self._async_central_mode_changed(),
                    f"{DOMAIN}_mode_sync_{self._room.area_id}",
                )

    async def async_set_hvac_mode(self, hvac_mode: HVACMode) -> None:
        """Set Off, Heat, Cool, or Heat/Cool for this room."""
        if hvac_mode not in SUPPORTED_HVAC_MODES:
            return
        self._mark_schedule_hold()
        self._attr_hvac_mode = hvac_mode
        await self._async_apply()

    async def async_set_temperature(self, **kwargs: Any) -> None:
        """Set the room target temperature."""
        if (temperature := kwargs.get(ATTR_TEMPERATURE)) is None:
            return
        self._mark_schedule_hold()
        self._attr_native_target_temperature = float(temperature)
        if (mode := kwargs.get(ATTR_HVAC_MODE)) is not None:
            parsed = self._parse_supported_mode(mode)
            if parsed is not None and parsed != self._attr_hvac_mode:
                self._attr_hvac_mode = parsed
        if self._attr_hvac_mode == HVACMode.OFF:
            self._attr_hvac_mode = HVACMode.HEAT_COOL
        await self._async_apply()

    async def async_turn_on(self) -> None:
        """Turn on in Heat/Cool."""
        await self.async_set_hvac_mode(HVACMode.HEAT_COOL)

    async def async_turn_off(self) -> None:
        """Turn the room climate off."""
        await self.async_set_hvac_mode(HVACMode.OFF)
