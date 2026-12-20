"""Diagnostic sensors for each abstract room thermostat device."""

from __future__ import annotations

from collections.abc import Callable
from datetime import timedelta
from typing import Any

from homeassistant.components.climate import ATTR_HVAC_MODE
from homeassistant.components.sensor import (
    SensorDeviceClass,
    SensorEntity,
    SensorStateClass,
)
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import EntityCategory, UnitOfTemperature
from homeassistant.core import Event, HomeAssistant, callback
from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.event import (
    async_track_state_change_event,
    async_track_time_interval,
)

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
    ATTR_ENTITY_IDS,
    ATTR_HVAC_ACTIONS_BY_ENTITY,
    ATTR_HVAC_MODES_BY_ENTITY,
    ATTR_RADIATOR_VALVE_ENTITY_IDS,
    ATTR_READINGS,
    ATTR_ROOM_ICON,
    ATTR_ROOM_TEMPERATURE_SOURCE,
    ATTR_SETPOINTS,
    ATTR_TEMPERATURE_SENSOR_ENTITY_IDS,
    DOMAIN,
    HEAT_ROUTE_HELP,
    ROOM_ICON_MDI,
    SOURCE_LABELS,
    UPDATE_INTERVAL_SECONDS,
)
from .helpers import read_room_target, room_targets_entity_id, tracked_member_entity_ids
from .members import build_room_detail
from .models import ClimateUnitReading, RoomDetail
from .route_device import heat_route_device_info, stored_heat_route


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Create diagnostic sensors for every configured room device."""
    config = hass.data[DOMAIN][entry.entry_id]["config"]
    entities: list[SensorEntity] = []
    for room in config.rooms:
        monitor = RoomSensorMonitor(hass, entry, config, room)
        entities.extend(monitor.build_entities())
    device = heat_route_device_info(entry.entry_id)
    entities.extend(
        (
            RouteSensor(entry, device),
            GasHeatPriceSensor(entry, device),
            ElectricHeatPriceSensor(entry, device),
            CoefficientSensor(entry, device),
            BreakEvenSensor(entry, device),
        )
    )
    async_add_entities(entities)


class RoomSensorMonitor:
    """Shared membership tracking for one room's diagnostic sensors."""

    def __init__(
        self,
        hass: HomeAssistant,
        entry: ConfigEntry,
        config: ThermostatBlueprintConfig,
        room: RoomConfig,
    ) -> None:
        self.hass = hass
        self.entry = entry
        self.config = config
        self.room = room
        self.device_unique = f"{entry.entry_id}_{room.area_id}"
        self.detail = build_room_detail(hass, room, config)
        self._sensors: list[AbstractRoomSensor] = []
        self._tracked: list[str] = []
        self._member_unsub: Callable[[], None] | None = None
        self._interval_unsub: Callable[[], None] | None = None
        self._attachments = 0

    def build_entities(self) -> list[AbstractRoomSensor]:
        """Instantiate the diagnostic sensors for this room."""
        area_name = async_room_display_name(self.hass, self.room)
        device_info = DeviceInfo(
            identifiers={(DOMAIN, self.device_unique)},
            name=area_name,
            manufacturer="howels",
            model="Abstract room thermostat",
            suggested_area=area_name,
        )
        self._sensors = [
            RoomTemperatureSensor(self, device_info),
            TemperatureSensorsSensor(self, device_info),
            RadiatorValveTemperatureSensor(self, device_info),
            RadiatorValveSetpointSensor(self, device_info),
            AirConditioningTemperatureSensor(self, device_info),
            AirConditioningSetpointSensor(self, device_info),
            CentralHeatingSetpointSensor(self, device_info),
            RequestedTargetSensor(self, device_info),
            HeatMaxOffsetSensor(self, device_info),
            CoolMaxOffsetSensor(self, device_info),
            RoomIconSensor(self, device_info),
            TemperatureSourceSensor(self, device_info),
            RoomHvacActionSensor(self, device_info),
            RoomHeatSourceSensor(self, device_info),
        ]
        return list(self._sensors)

    def targets_entity_id(self) -> str | None:
        return room_targets_entity_id(
            self.hass,
            self.entry.entry_id,
            thermostat_device_id=self.config.thermostat_device_id,
        )

    def requested_target(self) -> float | None:
        return read_room_target(
            self.hass,
            self.entry.entry_id,
            self.room.area_id,
            thermostat_device_id=self.config.thermostat_device_id,
        )

    def attach(self, sensor: AbstractRoomSensor) -> None:
        """Start shared listeners when the first sensor is added; stop on last remove."""
        self._attachments += 1
        if self._attachments == 1:
            self.refresh(include_blueprint=False)
            self._retarget_listeners()
            self._interval_unsub = async_track_time_interval(
                self.hass,
                self._async_interval,
                timedelta(seconds=UPDATE_INTERVAL_SECONDS),
            )
        sensor.async_on_remove(self.detach)

    @callback
    def detach(self) -> None:
        self._attachments = max(0, self._attachments - 1)
        if self._attachments:
            return
        if self._interval_unsub is not None:
            self._interval_unsub()
            self._interval_unsub = None
        self._async_unsubscribe_members()

    @callback
    def _async_unsubscribe_members(self) -> None:
        if self._member_unsub:
            self._member_unsub()
            self._member_unsub = None

    def _retarget_listeners(self) -> None:
        new_tracked = tracked_member_entity_ids(
            self.room,
            self.config,
            self.detail.members,
            targets_entity_id=self.targets_entity_id(),
        )
        if new_tracked == self._tracked:
            return
        self._async_unsubscribe_members()
        self._tracked = new_tracked
        if new_tracked:
            self._member_unsub = async_track_state_change_event(
                self.hass, new_tracked, self._async_member_changed
            )

    def refresh(self, *, include_blueprint: bool) -> None:
        """Refresh member readings; optionally re-read blueprint room config."""
        automation_entity_id = self.config.automation_entity_id
        if include_blueprint and automation_entity_id:
            refreshed = async_read_blueprint_config(self.hass, automation_entity_id)
            if refreshed is not None:
                for room in refreshed.rooms:
                    if room.area_id == self.room.area_id:
                        self.room = room
                        break
                self.config = refreshed
                self.hass.data[DOMAIN][self.entry.entry_id]["config"] = refreshed
        self.detail = build_room_detail(self.hass, self.room, self.config)

    def publish(self) -> None:
        """Push the latest detail to every sensor that is attached to hass."""
        for sensor in self._sensors:
            if sensor.hass is not None:
                sensor.async_write_ha_state()

    @callback
    def _async_member_changed(self, _event: Event) -> None:
        self.refresh(include_blueprint=False)
        self._retarget_listeners()
        self.publish()

    async def _async_interval(self, _now: Any) -> None:
        self.refresh(include_blueprint=True)
        self._retarget_listeners()
        self.publish()


class AbstractRoomSensor(SensorEntity):
    """Base diagnostic sensor attached to one room device."""

    _attr_has_entity_name = True
    _attr_should_poll = False
    _attr_entity_category = EntityCategory.DIAGNOSTIC

    def __init__(
        self,
        monitor: RoomSensorMonitor,
        device_info: DeviceInfo,
        *,
        key: str,
    ) -> None:
        self._monitor = monitor
        self._attr_translation_key = key
        self._attr_unique_id = f"{monitor.device_unique}_{key}"
        self._attr_device_info = device_info

    @property
    def detail(self) -> RoomDetail:
        return self._monitor.detail

    async def async_added_to_hass(self) -> None:
        await super().async_added_to_hass()
        self._monitor.attach(self)


class _CelsiusMeasurementSensor(AbstractRoomSensor):
    """Absolute temperature reading (safe for °C↔°F conversion)."""

    _attr_device_class = SensorDeviceClass.TEMPERATURE
    _attr_state_class = SensorStateClass.MEASUREMENT
    _attr_native_unit_of_measurement = UnitOfTemperature.CELSIUS
    _attr_suggested_display_precision = 1


class _CelsiusDeltaSensor(AbstractRoomSensor):
    """Temperature difference; must not use TEMPERATURE device class."""

    _attr_native_unit_of_measurement = UnitOfTemperature.CELSIUS
    _attr_suggested_display_precision = 1


class RoomTemperatureSensor(_CelsiusMeasurementSensor):
    """Resolved room temperature used for control."""

    def __init__(self, monitor: RoomSensorMonitor, device_info: DeviceInfo) -> None:
        super().__init__(monitor, device_info, key="room_temperature")

    @property
    def native_value(self) -> float | None:
        return self.detail.members.room_temp

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        source = self.detail.members.temperature_source
        return {
            ATTR_AREA_ID: self._monitor.room.area_id,
            ATTR_ROOM_TEMPERATURE_SOURCE: SOURCE_LABELS.get(source, source),
        }


class TemperatureSensorsSensor(_CelsiusMeasurementSensor):
    """Median of configured or area temperature sensors."""

    def __init__(self, monitor: RoomSensorMonitor, device_info: DeviceInfo) -> None:
        super().__init__(monitor, device_info, key="temperature_sensors")

    @property
    def native_value(self) -> float | None:
        return self.detail.sensor_temperature

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        return {
            ATTR_ENTITY_IDS: list(self.detail.members.sensors),
            ATTR_READINGS: dict(self.detail.sensor_readings),
        }


class RadiatorValveTemperatureSensor(_CelsiusMeasurementSensor):
    """Median current temperature reported by radiator valves."""

    def __init__(self, monitor: RoomSensorMonitor, device_info: DeviceInfo) -> None:
        super().__init__(monitor, device_info, key="radiator_valve_temperature")

    @property
    def native_value(self) -> float | None:
        return self.detail.trv_temperature

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        return _climate_group_attrs(self.detail.trv_units, self.detail.members.trvs)


class RadiatorValveSetpointSensor(_CelsiusMeasurementSensor):
    """Median setpoint of radiator valves that are not off."""

    def __init__(self, monitor: RoomSensorMonitor, device_info: DeviceInfo) -> None:
        super().__init__(monitor, device_info, key="radiator_valve_setpoint")

    @property
    def native_value(self) -> float | None:
        return self.detail.trv_setpoint

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        return _climate_group_attrs(self.detail.trv_units, self.detail.members.trvs)


class AirConditioningTemperatureSensor(_CelsiusMeasurementSensor):
    """Median current temperature reported by air conditioning units."""

    def __init__(self, monitor: RoomSensorMonitor, device_info: DeviceInfo) -> None:
        super().__init__(monitor, device_info, key="air_conditioning_temperature")

    @property
    def native_value(self) -> float | None:
        return self.detail.ac_temperature

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        return _climate_group_attrs(self.detail.ac_units, self.detail.members.acs)


class AirConditioningSetpointSensor(_CelsiusMeasurementSensor):
    """Median setpoint of air conditioning units that are not off."""

    def __init__(self, monitor: RoomSensorMonitor, device_info: DeviceInfo) -> None:
        super().__init__(monitor, device_info, key="air_conditioning_setpoint")

    @property
    def native_value(self) -> float | None:
        return self.detail.ac_setpoint

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        return _climate_group_attrs(self.detail.ac_units, self.detail.members.acs)


class CentralHeatingSetpointSensor(_CelsiusMeasurementSensor):
    """Central heating climate setpoint that caps radiator valves."""

    def __init__(self, monitor: RoomSensorMonitor, device_info: DeviceInfo) -> None:
        super().__init__(monitor, device_info, key="central_heating_setpoint")

    @property
    def native_value(self) -> float | None:
        return self.detail.central_setpoint

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        return {
            ATTR_CENTRAL_HEATING_ENTITY_ID: self._monitor.config.central_climate
            or None,
            ATTR_HVAC_MODE: self.detail.central_mode,
        }


class RequestedTargetSensor(_CelsiusMeasurementSensor):
    """Requested room target stored on the ESPHome thermostat."""

    def __init__(self, monitor: RoomSensorMonitor, device_info: DeviceInfo) -> None:
        super().__init__(monitor, device_info, key="requested_target")

    @property
    def native_value(self) -> float | None:
        return self._monitor.requested_target()


class HeatMaxOffsetSensor(_CelsiusDeltaSensor):
    """Configured heating max offset for external-sensor compensation."""

    def __init__(self, monitor: RoomSensorMonitor, device_info: DeviceInfo) -> None:
        super().__init__(monitor, device_info, key="heat_max_offset")

    @property
    def native_value(self) -> float:
        return self.detail.heat_max_offset


class CoolMaxOffsetSensor(_CelsiusDeltaSensor):
    """Configured cooling max offset for external-sensor compensation."""

    def __init__(self, monitor: RoomSensorMonitor, device_info: DeviceInfo) -> None:
        super().__init__(monitor, device_info, key="cool_max_offset")

    @property
    def native_value(self) -> float:
        return self.detail.cool_max_offset


class RoomIconSensor(AbstractRoomSensor):
    """Blueprint room icon key for the ESPHome thermostat UI."""

    def __init__(self, monitor: RoomSensorMonitor, device_info: DeviceInfo) -> None:
        super().__init__(monitor, device_info, key="room_icon")

    @property
    def native_value(self) -> str:
        # Empty string matches the blueprint default (initial-letter fallback).
        return self.detail.room_icon

    @property
    def icon(self) -> str:
        return ROOM_ICON_MDI.get(self.detail.room_icon, ROOM_ICON_MDI[""])


class TemperatureSourceSensor(AbstractRoomSensor):
    """Which class of sensor produced the room temperature."""

    def __init__(self, monitor: RoomSensorMonitor, device_info: DeviceInfo) -> None:
        super().__init__(monitor, device_info, key="temperature_source")

    @property
    def native_value(self) -> str:
        source = self.detail.members.temperature_source
        return SOURCE_LABELS.get(source, source)

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        return {
            ATTR_ROOM_TEMPERATURE_SOURCE: self.detail.members.temperature_source,
            ATTR_TEMPERATURE_SENSOR_ENTITY_IDS: list(self.detail.members.sensors),
            ATTR_RADIATOR_VALVE_ENTITY_IDS: list(self.detail.members.trvs),
            ATTR_AIR_CONDITIONING_ENTITY_IDS: list(self.detail.members.acs),
            ATTR_AUTOMATION_ENTITY_ID: self._monitor.config.automation_entity_id,
        }


class RoomHvacActionSensor(AbstractRoomSensor):
    """Aggregated heating/cooling/idle/off action across room units."""

    def __init__(self, monitor: RoomSensorMonitor, device_info: DeviceInfo) -> None:
        super().__init__(monitor, device_info, key="hvac_action")

    @property
    def native_value(self) -> str:
        return self.detail.hvac_action

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        units = self.detail.trv_units + self.detail.ac_units
        return {
            ATTR_RADIATOR_VALVE_ENTITY_IDS: list(self.detail.members.trvs),
            ATTR_AIR_CONDITIONING_ENTITY_IDS: list(self.detail.members.acs),
            ATTR_HVAC_ACTIONS_BY_ENTITY: {
                unit.entity_id: unit.hvac_action
                for unit in units
                if unit.hvac_action
            },
            ATTR_HVAC_MODES_BY_ENTITY: {
                unit.entity_id: unit.hvac_mode for unit in units if unit.hvac_mode
            },
        }


def _climate_group_attrs(
    units: list[ClimateUnitReading], entity_ids: list[str]
) -> dict[str, Any]:
    return {
        ATTR_ENTITY_IDS: list(entity_ids),
        ATTR_READINGS: {
            unit.entity_id: unit.current_temperature
            for unit in units
            if unit.current_temperature is not None
        },
        ATTR_SETPOINTS: {
            unit.entity_id: unit.setpoint
            for unit in units
            if unit.setpoint is not None
        },
        ATTR_HVAC_MODES_BY_ENTITY: {
            unit.entity_id: unit.hvac_mode for unit in units if unit.hvac_mode
        },
        ATTR_HVAC_ACTIONS_BY_ENTITY: {
            unit.entity_id: unit.hvac_action for unit in units if unit.hvac_action
        },
    }


class RoomHeatSourceSensor(AbstractRoomSensor):
    """Gas, electric, or idle for this room. Recorded, so the chart can read it."""

    _attr_entity_category = None
    _attr_device_class = SensorDeviceClass.ENUM
    _attr_options = ["gas", "electric", "idle"]

    def __init__(self, monitor: RoomSensorMonitor, device_info: DeviceInfo) -> None:
        super().__init__(monitor, device_info, key="heat_source")

    @property
    def native_value(self) -> str | None:
        decision = stored_heat_route(self.hass, self._monitor.entry.entry_id)
        if decision is None:
            return None
        routes = getattr(decision, "room_routes", None)
        if not isinstance(routes, dict):
            return None
        value = routes.get(self._monitor.room.area_id)
        return value if isinstance(value, str) else None

    @property
    def extra_state_attributes(self) -> dict[str, str]:
        return {"help": HEAT_ROUTE_HELP["heat_source"]}


class _HeatRouteEntity(SensorEntity):
    """A sensor on the Heat route device, refreshed with the control loop."""

    _attr_has_entity_name = True
    _attr_should_poll = False

    def __init__(self, entry: ConfigEntry, device_info: DeviceInfo, key: str) -> None:
        self._entry = entry
        self._key = key
        self._attr_translation_key = key
        self._attr_unique_id = f"{entry.entry_id}_heat_route_{key}"
        self._attr_device_info = device_info

    async def async_added_to_hass(self) -> None:
        await super().async_added_to_hass()
        self.async_on_remove(
            async_track_time_interval(
                self.hass,
                self._async_tick,
                timedelta(seconds=UPDATE_INTERVAL_SECONDS),
            )
        )

    @callback
    def _async_tick(self, _now: Any) -> None:
        self.async_write_ha_state()

    def _decision(self) -> Any:
        return stored_heat_route(self.hass, self._entry.entry_id)

    @property
    def extra_state_attributes(self) -> dict[str, str]:
        return {"help": HEAT_ROUTE_HELP[self._key]}


class RouteSensor(_HeatRouteEntity):
    """House route: gas, electric, or idle."""

    _attr_device_class = SensorDeviceClass.ENUM
    _attr_options = ["gas", "electric", "idle"]

    def __init__(self, entry: ConfigEntry, device_info: DeviceInfo) -> None:
        super().__init__(entry, device_info, "route")

    @property
    def native_value(self) -> str | None:
        decision = self._decision()
        route = getattr(decision, "route", None)
        return route if isinstance(route, str) else None

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        decision = self._decision()
        attributes: dict[str, Any] = {"help": HEAT_ROUTE_HELP["route"]}
        if decision is None:
            return attributes
        attributes["reason"] = decision.reason
        attributes["held"] = decision.held
        attributes["cheaper"] = decision.cheaper
        attributes["forced_by"] = decision.forced_by
        attributes["missing"] = list(decision.missing)
        attributes["short_rooms"] = list(decision.short_rooms)
        return attributes


class _PriceSensor(_HeatRouteEntity):
    _attr_state_class = SensorStateClass.MEASUREMENT
    _attr_native_unit_of_measurement = "GBP/kWh"
    _attr_suggested_display_precision = 4

    def __init__(self, entry: ConfigEntry, device_info: DeviceInfo, key: str, field: str) -> None:
        super().__init__(entry, device_info, key)
        self._field = field

    @property
    def native_value(self) -> float | None:
        decision = self._decision()
        value = getattr(decision, self._field, None)
        return float(value) if isinstance(value, (int, float)) else None


class GasHeatPriceSensor(_PriceSensor):
    def __init__(self, entry: ConfigEntry, device_info: DeviceInfo) -> None:
        super().__init__(entry, device_info, "gas_heat_price", "gas_heat_price")


class ElectricHeatPriceSensor(_PriceSensor):
    def __init__(self, entry: ConfigEntry, device_info: DeviceInfo) -> None:
        super().__init__(entry, device_info, "electric_heat_price", "electric_heat_price")


class _CoefficientSensor(_HeatRouteEntity):
    _attr_state_class = SensorStateClass.MEASUREMENT
    _attr_suggested_display_precision = 2

    def __init__(self, entry: ConfigEntry, device_info: DeviceInfo, key: str, field: str) -> None:
        super().__init__(entry, device_info, key)
        self._field = field

    @property
    def native_value(self) -> float | None:
        decision = self._decision()
        value = getattr(decision, self._field, None)
        return float(value) if isinstance(value, (int, float)) else None


class CoefficientSensor(_CoefficientSensor):
    def __init__(self, entry: ConfigEntry, device_info: DeviceInfo) -> None:
        super().__init__(entry, device_info, "coefficient_of_performance", "coefficient")

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        decision = self._decision()
        attributes: dict[str, Any] = {"help": HEAT_ROUTE_HELP[self._key]}
        if decision is None:
            return attributes
        attributes["cop_by_room"] = {
            area: round(value, 2) for area, value in decision.cop_by_room.items()
        }
        attributes["frost_applied"] = round(decision.frost_applied, 3)
        attributes["capped"] = decision.capped
        return attributes


class BreakEvenSensor(_CoefficientSensor):
    def __init__(self, entry: ConfigEntry, device_info: DeviceInfo) -> None:
        super().__init__(entry, device_info, "break_even_coefficient", "break_even")
