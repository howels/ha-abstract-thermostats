"""Build the w1 payload consumed by the dial set_weather action.

Format: ``w1;`` then ``condition|temp|feels|humidity|wind|wind_unit|high|low|rain|precip``.
``w1;`` alone clears the outdoor page. Outdoor sensor entities override the
weather entity's current temperature, feels-like, and humidity when they have
a numeric state. Today's high, low, rain chance, and precipitation come from
``weather.get_forecasts`` type ``daily``.
"""

from __future__ import annotations

import logging
from typing import Any

from homeassistant.const import STATE_UNAVAILABLE, STATE_UNKNOWN
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError

from .config_model import ThermostatConfig
from .wire_format import sanitize_pipe_semicolon

_LOGGER = logging.getLogger(__name__)

_MISSING = (STATE_UNKNOWN, STATE_UNAVAILABLE, "none", "")


def _round_number(value: Any, digits: int) -> str:
    """Format one numeric weather field, or '' when it is not a number."""
    if isinstance(value, bool) or value is None:
        return ""
    try:
        number = float(value)
    except (TypeError, ValueError):
        return ""
    if number != number:
        return ""
    rounded = round(number, digits)
    if digits == 0:
        return str(int(rounded))
    return f"{rounded:.{digits}f}"


def format_weather_payload(
    *,
    condition: str = "",
    temperature: Any = None,
    feels: Any = None,
    humidity: Any = None,
    wind: Any = None,
    wind_unit: str = "",
    high: Any = None,
    low: Any = None,
    rain: Any = None,
    precip: Any = None,
) -> str:
    """Return a w1 record. An empty record is ``w1;``."""
    parts = [
        sanitize_pipe_semicolon(condition, max_len=32),
        _round_number(temperature, 1),
        _round_number(feels, 1),
        _round_number(humidity, 0),
        _round_number(wind, 0),
        sanitize_pipe_semicolon(wind_unit, max_len=16),
        _round_number(high, 1),
        _round_number(low, 1),
        _round_number(rain, 0),
        _round_number(precip, 1),
    ]
    if not any(parts):
        return "w1;"
    return "w1;" + "|".join(parts)


def _sensor_number(hass: HomeAssistant, entity_id: str) -> float | None:
    if not entity_id:
        return None
    state = hass.states.get(entity_id)
    if state is None or state.state in _MISSING:
        return None
    try:
        return float(state.state)
    except (TypeError, ValueError):
        return None


def _prefer(override: float | None, fallback: Any) -> Any:
    return override if override is not None else fallback


def _forecast_day(response: Any, entity_id: str) -> dict[str, Any]:
    if not isinstance(response, dict):
        return {}
    block = response.get(entity_id)
    if not isinstance(block, dict):
        return {}
    forecast = block.get("forecast")
    if not isinstance(forecast, list) or not forecast:
        return {}
    day = forecast[0]
    return day if isinstance(day, dict) else {}


async def async_weather_payload(hass: HomeAssistant, config: ThermostatConfig) -> str:
    """Build the set_weather payload from the entry's weather fields."""
    entity_id = config.weather_entity
    if not entity_id:
        return "w1;"

    state = hass.states.get(entity_id)
    condition = ""
    temperature = feels = humidity = wind = None
    wind_unit = ""
    if state is not None and state.state not in _MISSING:
        condition = state.state
        temperature = state.attributes.get("temperature")
        feels = state.attributes.get("apparent_temperature")
        humidity = state.attributes.get("humidity")
        wind = state.attributes.get("wind_speed")
        wind_unit = str(state.attributes.get("wind_speed_unit") or "")

    temperature = _prefer(_sensor_number(hass, config.outdoor_temperature), temperature)
    feels = _prefer(_sensor_number(hass, config.feels_like), feels)
    humidity = _prefer(_sensor_number(hass, config.outdoor_humidity), humidity)

    high = low = rain = precip = None
    try:
        response = await hass.services.async_call(
            "weather",
            "get_forecasts",
            {"entity_id": entity_id, "type": "daily"},
            blocking=True,
            return_response=True,
        )
    except HomeAssistantError:
        _LOGGER.debug(
            "weather.get_forecasts failed for %s", entity_id, exc_info=True
        )
        response = None
    else:
        day = _forecast_day(response, entity_id)
        high = day.get("temperature")
        low = day.get("templow")
        rain = day.get("precipitation_probability")
        precip = day.get("precipitation")

    return format_weather_payload(
        condition=condition,
        temperature=temperature,
        feels=feels,
        humidity=humidity,
        wind=wind,
        wind_unit=wind_unit,
        high=high,
        low=low,
        rain=rain,
        precip=precip,
    )
