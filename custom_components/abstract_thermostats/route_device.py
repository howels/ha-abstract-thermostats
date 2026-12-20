"""Identity and rating of the Heat route device."""

from __future__ import annotations

from homeassistant.helpers.device_registry import DeviceInfo

from .blueprint import ThermostatBlueprintConfig
from .const import DOMAIN
from .control_logic import HeatPumpRating


def heat_route_device_info(entry_id: str) -> DeviceInfo:
    """Device registry identity shared by the route sensors and numbers."""
    return DeviceInfo(
        identifiers={(DOMAIN, f"{entry_id}_heat_route")},
        name="Heat route",
        manufacturer="howels",
        model="Abstract heat route",
    )


HEAT_ROUTE_STATE = "heat_route"


def stored_heat_route(hass: object, entry_id: str) -> object:
    """Return the latest decision, or None before the first control pass."""
    data = getattr(hass, "data", None)
    if not isinstance(data, dict):
        return None
    bucket = data.get(DOMAIN, {}).get(entry_id)
    if not isinstance(bucket, dict):
        return None
    return bucket.get(HEAT_ROUTE_STATE)


def rating_from_config(config: ThermostatBlueprintConfig) -> HeatPumpRating:
    """Read the machine settings. Missing keys stay on the generic defaults."""
    return HeatPumpRating(
        rated_cop=config.rated_cop,
        rated_indoor_c=config.rated_indoor_c,
        rated_outdoor_c=config.rated_outdoor_c,
        cop_cap=config.cop_cap,
        frost_factor=config.frost_factor,
        frost_lower_c=config.frost_lower_c,
        frost_upper_c=config.frost_upper_c,
        boiler_efficiency=config.boiler_efficiency,
        switch_margin_percent=config.switch_margin_percent,
    )
