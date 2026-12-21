"""Configuration numbers for the Heat route device.

The defaults are a generic anchor. A particular outdoor unit is entered here
and is not compiled into those defaults.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, replace

from homeassistant.components.number import NumberEntity, NumberMode
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import PERCENTAGE, EntityCategory, UnitOfTemperature
from homeassistant.core import HomeAssistant
from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .config_model import config_from_entry_data
from .const import (
    CONF_BOILER_EFFICIENCY,
    CONF_COP_CAP,
    CONF_FROST_FACTOR,
    CONF_FROST_LOWER,
    CONF_FROST_UPPER,
    CONF_RATED_COP,
    CONF_RATED_INDOOR_TEMPERATURE,
    CONF_RATED_OUTDOOR_TEMPERATURE,
    CONF_SWITCH_MARGIN,
    DOMAIN,
    HEAT_ROUTE_HELP,
)
from .control_logic import HeatPumpRating, normalise_rating
from .route_device import heat_route_device_info, rating_from_config


@dataclass(frozen=True, slots=True)
class _Spec:
    key: str
    minimum: float
    maximum: float
    step: float
    unit: str | None
    mode: NumberMode
    read: Callable[[HeatPumpRating], float]
    write: Callable[[HeatPumpRating, float], HeatPumpRating]


def _replace(rating: HeatPumpRating, **kwargs: float) -> HeatPumpRating:
    return normalise_rating(replace(rating, **kwargs))


_SPECS: tuple[_Spec, ...] = (
    _Spec(
        CONF_RATED_COP,
        1.5,
        6.0,
        0.1,
        None,
        NumberMode.BOX,
        lambda rating: rating.rated_cop,
        lambda rating, value: _replace(rating, rated_cop=value),
    ),
    _Spec(
        CONF_RATED_INDOOR_TEMPERATURE,
        15.0,
        30.0,
        0.5,
        UnitOfTemperature.CELSIUS,
        NumberMode.BOX,
        lambda rating: rating.rated_indoor_c,
        lambda rating, value: _replace(rating, rated_indoor_c=value),
    ),
    _Spec(
        CONF_RATED_OUTDOOR_TEMPERATURE,
        -15.0,
        15.0,
        0.5,
        UnitOfTemperature.CELSIUS,
        NumberMode.BOX,
        lambda rating: rating.rated_outdoor_c,
        lambda rating, value: _replace(rating, rated_outdoor_c=value),
    ),
    _Spec(
        CONF_COP_CAP,
        2.0,
        8.0,
        0.1,
        None,
        NumberMode.BOX,
        lambda rating: rating.cop_cap,
        lambda rating, value: _replace(rating, cop_cap=value),
    ),
    _Spec(
        CONF_FROST_FACTOR,
        0.70,
        1.0,
        0.01,
        None,
        NumberMode.BOX,
        lambda rating: rating.frost_factor,
        lambda rating, value: _replace(rating, frost_factor=value),
    ),
    _Spec(
        CONF_FROST_LOWER,
        -20.0,
        0.0,
        0.5,
        UnitOfTemperature.CELSIUS,
        NumberMode.BOX,
        lambda rating: rating.frost_lower_c,
        lambda rating, value: _replace(rating, frost_lower_c=value),
    ),
    _Spec(
        CONF_FROST_UPPER,
        0.0,
        15.0,
        0.5,
        UnitOfTemperature.CELSIUS,
        NumberMode.BOX,
        lambda rating: rating.frost_upper_c,
        lambda rating, value: _replace(rating, frost_upper_c=value),
    ),
    _Spec(
        CONF_BOILER_EFFICIENCY,
        0.70,
        0.98,
        0.01,
        None,
        NumberMode.BOX,
        lambda rating: rating.boiler_efficiency,
        lambda rating, value: _replace(rating, boiler_efficiency=value),
    ),
    _Spec(
        CONF_SWITCH_MARGIN,
        0.0,
        25.0,
        1.0,
        PERCENTAGE,
        NumberMode.BOX,
        lambda rating: rating.switch_margin_percent,
        lambda rating, value: _replace(rating, switch_margin_percent=value),
    ),
)


_LIVE: dict[str, list["HeatRouteNumber"]] = {}


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Create the Heat route configuration numbers."""
    device = heat_route_device_info(entry.entry_id)
    async_add_entities(HeatRouteNumber(hass, entry, device, spec) for spec in _SPECS)


class HeatRouteNumber(NumberEntity):
    """One machine setting, stored on the config entry."""

    _attr_has_entity_name = True
    _attr_should_poll = False
    _attr_entity_category = EntityCategory.CONFIG

    def __init__(
        self,
        hass: HomeAssistant,
        entry: ConfigEntry,
        device_info: DeviceInfo,
        spec: _Spec,
    ) -> None:
        self.hass = hass
        self._entry = entry
        self._spec = spec
        self._attr_translation_key = spec.key
        self._attr_unique_id = f"{entry.entry_id}_heat_route_{spec.key}"
        self._attr_device_info = device_info
        self._attr_native_min_value = spec.minimum
        self._attr_native_max_value = spec.maximum
        self._attr_native_step = spec.step
        self._attr_native_unit_of_measurement = spec.unit
        self._attr_mode = spec.mode

    @property
    def native_value(self) -> float:
        config = self.hass.data[DOMAIN][self._entry.entry_id]["config"]
        return self._spec.read(rating_from_config(config))

    @property
    def extra_state_attributes(self) -> dict[str, str]:
        return {"help": HEAT_ROUTE_HELP[self._spec.key]}

    async def async_added_to_hass(self) -> None:
        await super().async_added_to_hass()
        _LIVE.setdefault(self._entry.entry_id, []).append(self)
        self.async_on_remove(self._detach)

    def _detach(self) -> None:
        group = _LIVE.get(self._entry.entry_id, [])
        if self in group:
            group.remove(self)

    async def async_set_native_value(self, value: float) -> None:
        """Store the number, then pull the related settings back into range."""
        bucket = self.hass.data[DOMAIN][self._entry.entry_id]
        updated = self._spec.write(rating_from_config(bucket["config"]), float(value))
        data = dict(self._entry.data)
        data[CONF_RATED_COP] = updated.rated_cop
        data[CONF_RATED_INDOOR_TEMPERATURE] = updated.rated_indoor_c
        data[CONF_RATED_OUTDOOR_TEMPERATURE] = updated.rated_outdoor_c
        data[CONF_COP_CAP] = updated.cop_cap
        data[CONF_FROST_FACTOR] = updated.frost_factor
        data[CONF_FROST_LOWER] = updated.frost_lower_c
        data[CONF_FROST_UPPER] = updated.frost_upper_c
        data[CONF_BOILER_EFFICIENCY] = updated.boiler_efficiency
        data[CONF_SWITCH_MARGIN] = updated.switch_margin_percent
        self.hass.config_entries.async_update_entry(self._entry, data=data)
        bucket["config"] = config_from_entry_data(data)
        for entity in list(_LIVE.get(self._entry.entry_id, ())):
            entity.async_write_ha_state()
