"""Hub coordinator: dial room list push and thermostat_room_set handling."""

from __future__ import annotations

from collections.abc import Callable
from datetime import timedelta
import logging
from typing import Any

from homeassistant.components.climate import (
    ATTR_HVAC_MODE,
    ATTR_TEMPERATURE,
    DOMAIN as CLIMATE_DOMAIN,
    SERVICE_SET_HVAC_MODE,
    SERVICE_SET_TEMPERATURE,
)
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import (
    ATTR_ENTITY_ID,
    EVENT_HOMEASSISTANT_STARTED,
    STATE_UNAVAILABLE,
    STATE_UNKNOWN,
)
from homeassistant.core import CoreState, Event, HomeAssistant, callback
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.dispatcher import async_dispatcher_connect
from homeassistant.helpers.event import async_call_later, async_track_time_interval

from .blueprint import ThermostatBlueprintConfig, integration_owns_dial
from .config_model import dial_device_ids
from .const import (
    ATTR_AREA_ID,
    DOMAIN,
    EVENT_THERMOSTAT_ROOMS_REQUEST,
    EVENT_THERMOSTAT_ROOM_MODE,
    EVENT_THERMOSTAT_ROOM_SCHEDULE,
    EVENT_THERMOSTAT_ROOM_SET,
    MAX_TEMP,
    MIN_TEMP,
    SERVICE_SET_ACTIVE_SCHEDULE,
    UPDATE_INTERVAL_SECONDS,
)
from .helpers import async_persist_room_target
from .schedule_services import (
    ATTR_CONFIG_ENTRY_ID,
    ATTR_SCHEDULE_ID,
    SIGNAL_SCHEDULES_UPDATED,
)
from .set_rooms import (
    build_set_rooms_payload,
    esphome_service_suffix,
    room_climate_entity_id,
)
from .weather import async_weather_payload

_LOGGER = logging.getLogger(__name__)

_PUSH_DEBOUNCE = timedelta(seconds=1)
_ROOM_MODES = frozenset({"off", "heat", "cool", "heat_cool"})


def resolve_thermostat_node_name(
    hass: HomeAssistant, thermostat_device_id: str | None
) -> str:
    """Read the ESPHome Node name from the device _node_name sensor."""
    if not thermostat_device_id:
        return ""
    ent_reg = er.async_get(hass)
    node_entity: str | None = None
    for entry in er.async_entries_for_device(ent_reg, thermostat_device_id):
        if entry.entity_id.endswith("_node_name"):
            node_entity = entry.entity_id
            break
    if node_entity is None:
        return ""
    state = hass.states.get(node_entity)
    if state is None:
        return ""
    name = str(state.state).strip()
    if name.lower() in ("unknown", "unavailable", "none", ""):
        return ""
    return name


class ThermostatHubCoordinator:
    """One instance per config entry: dial sync and set_rooms push."""

    def __init__(
        self,
        hass: HomeAssistant,
        entry: ConfigEntry,
        config: ThermostatBlueprintConfig,
    ) -> None:
        self.hass = hass
        self._entry = entry
        self._config = config
        self._room_ids = {room.area_id for room in config.rooms}
        self._unsubs: list[Callable[[], None]] = []
        self._debounce_unsub: Callable[[], None] | None = None

    def _dial_node_names(self) -> list[str]:
        """Node names for the master dial and every extra screen."""
        names: list[str] = []
        for device_id in dial_device_ids(self._config):
            name = resolve_thermostat_node_name(self.hass, device_id)
            if name and name not in names:
                names.append(name)
        return names

    def _owns_dial(self) -> bool:
        return integration_owns_dial(self.hass, self._config)

    @callback
    def async_request_set_rooms_push(self, *, debounce: bool = True) -> None:
        """Queue a set_rooms push after climate or schedule apply."""
        if not self._owns_dial():
            return
        self._schedule_push(debounce=debounce)

    async def async_start(self) -> None:
        """Register bus listeners and periodic refresh."""
        self._unsubs.append(
            self.hass.bus.async_listen(EVENT_THERMOSTAT_ROOM_SET, self._async_dial_set)
        )
        self._unsubs.append(
            self.hass.bus.async_listen(EVENT_THERMOSTAT_ROOM_MODE, self._async_dial_mode)
        )
        self._unsubs.append(
            self.hass.bus.async_listen(
                EVENT_THERMOSTAT_ROOM_SCHEDULE, self._async_dial_schedule
            )
        )
        self._unsubs.append(
            self.hass.bus.async_listen(
                EVENT_THERMOSTAT_ROOMS_REQUEST, self._async_rooms_request
            )
        )
        self._unsubs.append(
            async_dispatcher_connect(
                self.hass, SIGNAL_SCHEDULES_UPDATED, self._async_schedules_updated
            )
        )
        self._unsubs.append(
            async_track_time_interval(
                self.hass,
                self._async_interval_push,
                timedelta(seconds=UPDATE_INTERVAL_SECONDS),
            )
        )
        if self.hass.state is CoreState.running:
            self._schedule_push(debounce=False)
        else:
            self._unsubs.append(
                self.hass.bus.async_listen_once(
                    EVENT_HOMEASSISTANT_STARTED, self._async_core_started
                )
            )

    async def async_stop(self) -> None:
        """Drop listeners and pending debounced push."""
        if self._debounce_unsub is not None:
            self._debounce_unsub()
            self._debounce_unsub = None
        for unsub in self._unsubs:
            unsub()
        self._unsubs.clear()

    def _event_matches_node(self, event: Event) -> bool:
        names = self._dial_node_names()
        if not names:
            return False
        data = event.data or {}
        node = data.get("node")
        if node is None:
            return False
        return str(node) in names

    @callback
    def _async_dial_set(self, event: Event) -> None:
        if not self._owns_dial():
            return
        if not self._event_matches_node(event):
            return
        data = event.data or {}
        area_id = data.get("room")
        if area_id not in self._room_ids:
            return
        try:
            temperature = float(data.get("temperature"))
        except (TypeError, ValueError):
            return
        temperature = max(MIN_TEMP, min(MAX_TEMP, temperature))
        self._entry.async_create_task(
            self.hass,
            self._async_handle_dial_set(str(area_id), temperature),
            f"{DOMAIN}_dial_set_{area_id}",
        )

    @callback
    def _async_dial_mode(self, event: Event) -> None:
        if not self._owns_dial() or not self._event_matches_node(event):
            return
        data = event.data or {}
        area_id = data.get("room")
        mode = str(data.get("hvac_mode") or "")
        if area_id not in self._room_ids or mode not in _ROOM_MODES:
            return
        self._entry.async_create_task(
            self.hass,
            self._async_handle_dial_mode(str(area_id), mode),
            f"{DOMAIN}_dial_mode_{area_id}",
        )

    @callback
    def _async_dial_schedule(self, event: Event) -> None:
        if not self._owns_dial() or not self._event_matches_node(event):
            return
        data = event.data or {}
        area_id = data.get("room")
        if area_id not in self._room_ids:
            return
        schedule_id = data.get("schedule_id")
        schedule_text = "" if schedule_id is None else str(schedule_id).strip()
        self._entry.async_create_task(
            self.hass,
            self._async_handle_dial_schedule(str(area_id), schedule_text),
            f"{DOMAIN}_dial_schedule_{area_id}",
        )

    @callback
    def _async_rooms_request(self, event: Event) -> None:
        if not self._owns_dial():
            return
        if not self._event_matches_node(event):
            return
        self._schedule_push(debounce=True)

    @callback
    def _async_schedules_updated(self, entry_id: str, _area_id: str) -> None:
        if entry_id != self._entry.entry_id or not self._owns_dial():
            return
        self._schedule_push(debounce=True)

    @callback
    def _async_interval_push(self, _now: Any) -> None:
        if self.hass.state is not CoreState.running or not self._owns_dial():
            return
        self._schedule_push(debounce=True)

    @callback
    def _async_core_started(self, _event: Event) -> None:
        self._schedule_push(debounce=False)

    @callback
    def _schedule_push(self, *, debounce: bool) -> None:
        if not self._owns_dial():
            return
        if not debounce:
            if self._debounce_unsub is not None:
                self._debounce_unsub()
                self._debounce_unsub = None
            self._entry.async_create_task(
                self.hass,
                self._async_push_set_rooms(),
                f"{DOMAIN}_set_rooms_{self._entry.entry_id}",
            )
            return
        if self._debounce_unsub is not None:
            return

        @callback
        def _fire(_now: Any) -> None:
            self._debounce_unsub = None
            self._entry.async_create_task(
                self.hass,
                self._async_push_set_rooms(),
                f"{DOMAIN}_set_rooms_{self._entry.entry_id}",
            )

        self._debounce_unsub = async_call_later(self.hass, _PUSH_DEBOUNCE, _fire)

    async def _async_handle_dial_set(self, area_id: str, temperature: float) -> None:
        await async_persist_room_target(
            self.hass,
            self._entry.entry_id,
            self._config,
            area_id,
            temperature,
        )
        climate_entity = room_climate_entity_id(
            self.hass, self._entry.entry_id, area_id
        )
        if climate_entity is not None:
            try:
                await self.hass.services.async_call(
                    CLIMATE_DOMAIN,
                    SERVICE_SET_TEMPERATURE,
                    {ATTR_ENTITY_ID: climate_entity, ATTR_TEMPERATURE: temperature},
                    blocking=True,
                )
            except HomeAssistantError:
                _LOGGER.debug(
                    "Dial set could not update climate %s for %s",
                    climate_entity,
                    area_id,
                    exc_info=True,
                )
        await self._async_push_set_rooms(
            dial_overrides={area_id: temperature},
        )

    async def _async_handle_dial_mode(self, area_id: str, mode: str) -> None:
        climate_entity = room_climate_entity_id(
            self.hass, self._entry.entry_id, area_id
        )
        if climate_entity is None:
            return
        try:
            await self.hass.services.async_call(
                CLIMATE_DOMAIN,
                SERVICE_SET_HVAC_MODE,
                {ATTR_ENTITY_ID: climate_entity, ATTR_HVAC_MODE: mode},
                blocking=True,
            )
        except HomeAssistantError:
            _LOGGER.debug(
                "Dial mode could not update climate %s for %s",
                climate_entity,
                area_id,
                exc_info=True,
            )
            await self._async_push_set_rooms()

    async def _async_handle_dial_schedule(self, area_id: str, schedule_id: str) -> None:
        try:
            await self.hass.services.async_call(
                DOMAIN,
                SERVICE_SET_ACTIVE_SCHEDULE,
                {
                    ATTR_AREA_ID: area_id,
                    ATTR_CONFIG_ENTRY_ID: self._entry.entry_id,
                    ATTR_SCHEDULE_ID: schedule_id,
                },
                blocking=True,
            )
        except HomeAssistantError:
            _LOGGER.debug(
                "Dial schedule could not update area %s",
                area_id,
                exc_info=True,
            )
            await self._async_push_set_rooms()

    async def _async_push_set_rooms(
        self,
        *,
        dial_overrides: dict[str, float] | None = None,
    ) -> None:
        if not self._owns_dial():
            return
        node_names = self._dial_node_names()
        if not node_names:
            return
        payload = build_set_rooms_payload(
            self.hass,
            self._entry.entry_id,
            self._config,
            dial_overrides=dial_overrides,
        )
        controller_name = (self._entry.title or "Abstract Thermostats").strip()
        weather_task = self.hass.async_create_task(
            async_weather_payload(self.hass, self._config)
        )
        for node_name in node_names:
            suffix = esphome_service_suffix(node_name)
            await self._async_esphome_call(f"{suffix}_set_rooms", {"data": payload})
            await self._async_esphome_call(
                f"{suffix}_set_controller", {"name": controller_name}
            )
        try:
            weather = await weather_task
        except HomeAssistantError:
            _LOGGER.debug("Weather payload failed", exc_info=True)
            weather = "w1;"
        for node_name in node_names:
            suffix = esphome_service_suffix(node_name)
            await self._async_esphome_call(f"{suffix}_set_weather", {"data": weather})

    async def _async_esphome_call(self, service: str, data: dict[str, Any]) -> None:
        """Call one ESPHome action. An offline dial must not stop the others."""
        try:
            await self.hass.services.async_call(
                "esphome",
                service,
                data,
                blocking=False,
            )
        except HomeAssistantError:
            _LOGGER.debug(
                "ESPHome service esphome.%s failed (device offline?)",
                service,
                exc_info=True,
            )