"""Boiler demand sampled from climate history for the Lovelace card.

The demand rule stays in control_logic. The card plots the samples this
module returns and does not keep a second copy of the rule.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta
import logging
from typing import Any

from .control_logic import RoomCall, resolve_central_demand

_LOGGER = logging.getLogger(__name__)

SAMPLE_STEP = timedelta(minutes=30)
DEFAULT_HOURS = 24 * 7
MAX_HOURS = 24 * 31
WS_TYPE = "abstract_thermostats/boiler_history"


@dataclass(frozen=True, slots=True)
class HistoryPoint:
    """One climate state at a moment in the recorder."""

    at: datetime
    mode: str
    setpoint: float | None
    current: float | None


def boiler_samples(
    rooms: list[list[HistoryPoint]],
    central: list[HistoryPoint],
    *,
    start: datetime,
    end: datetime,
    step: timedelta,
    ceiling: float,
) -> list[dict[str, Any]]:
    """Return demand and the recorded boiler at each step.

    A sample is incomplete when any room has no state yet. Demand off leaves
    the setpoint empty so the card breaks the line. Recorded off does the same.
    """
    room_indexes = [_by_time(points) for points in rooms]
    central_index = _by_time(central)
    samples: list[dict[str, Any]] = []
    moment = start
    while moment <= end:
        calls: list[RoomCall] = []
        incomplete = False
        for index in room_indexes:
            point = _at(index, moment)
            if point is None or point.mode in ("unavailable", "unknown", ""):
                incomplete = True
                break
            if point.setpoint is None:
                incomplete = True
                break
            calls.append(RoomCall(point.mode, point.setpoint, point.current))
        recorded = _at(central_index, moment)
        if incomplete or recorded is None or recorded.mode in (
            "unavailable",
            "unknown",
            "",
        ):
            samples.append(
                {
                    "t": moment.isoformat(),
                    "recorded_mode": None,
                    "recorded_setpoint": None,
                    "demand_mode": None,
                    "demand_setpoint": None,
                }
            )
        else:
            demand_mode, demand_setpoint = resolve_central_demand(calls, ceiling)
            recorded_heat = recorded.mode == "heat"
            samples.append(
                {
                    "t": moment.isoformat(),
                    "recorded_mode": recorded.mode,
                    "recorded_setpoint": recorded.setpoint if recorded_heat else None,
                    "demand_mode": demand_mode,
                    "demand_setpoint": demand_setpoint if demand_mode == "heat" else None,
                }
            )
        moment += step
    return samples


def hours_on_without_demand(samples: list[dict[str, Any]], step: timedelta) -> float:
    """Hours the boiler stayed in heat while demand was off.

    Each sample covers the step that follows it, except the last sample.
    """
    if len(samples) < 2:
        return 0.0
    hours = step.total_seconds() / 3600
    total = 0.0
    for sample in samples[:-1]:
        if sample["recorded_mode"] == "heat" and sample["demand_mode"] == "off":
            total += hours
    return total


def _by_time(points: list[HistoryPoint]) -> list[HistoryPoint]:
    return sorted(points, key=lambda point: point.at)


def _at(points: list[HistoryPoint], moment: datetime) -> HistoryPoint | None:
    lo = 0
    hi = len(points) - 1
    best: HistoryPoint | None = None
    while lo <= hi:
        mid = (lo + hi) // 2
        if points[mid].at <= moment:
            best = points[mid]
            lo = mid + 1
        else:
            hi = mid - 1
    return best


def _as_float(value: Any) -> float | None:
    if value is None:
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def _point_from_state(state: Any) -> HistoryPoint | None:
    changed = getattr(state, "last_changed", None) or getattr(
        state, "last_updated", None
    )
    if not isinstance(changed, datetime):
        return None
    attributes = getattr(state, "attributes", {}) or {}
    return HistoryPoint(
        at=changed,
        mode=str(getattr(state, "state", "")),
        setpoint=_as_float(attributes.get("temperature")),
        current=_as_float(attributes.get("current_temperature")),
    )


async def async_boiler_history(
    hass: Any,
    entry_id: str | None,
    hours: int,
) -> dict[str, Any]:
    """Read recorder history and return the card payload."""
    from homeassistant.components.climate import DOMAIN as CLIMATE_DOMAIN
    from homeassistant.helpers import entity_registry as er
    from homeassistant.util import dt as dt_util

    from .const import DOMAIN

    domain = hass.data.get(DOMAIN, {})
    if entry_id is None:
        entry_ids = [
            key
            for key, value in domain.items()
            if isinstance(value, dict) and "config" in value
        ]
        if len(entry_ids) != 1:
            raise LookupError("entry_id is required when more than one hub is loaded")
        entry_id = entry_ids[0]
    bucket = domain.get(entry_id)
    if not isinstance(bucket, dict) or "config" not in bucket:
        raise LookupError("thermostat entry is not loaded")
    config = bucket["config"]
    registry = er.async_get(hass)
    room_entity_ids: list[str] = []
    for room in config.rooms:
        entity_id = registry.async_get_entity_id(
            CLIMATE_DOMAIN, DOMAIN, f"{entry_id}_{room.area_id}"
        )
        if entity_id is not None:
            room_entity_ids.append(entity_id)
    central = config.central_climate
    entity_ids = [*room_entity_ids, central] if central else list(room_entity_ids)
    end = dt_util.utcnow()
    start = end - timedelta(hours=hours)
    histories = await _async_history(hass, entity_ids, start, end)
    rooms = [
        [point for state in histories.get(entity_id, []) if (point := _point_from_state(state))]
        for entity_id in room_entity_ids
    ]
    central_points = [
        point
        for state in histories.get(central, [])
        if (point := _point_from_state(state))
    ]
    samples = boiler_samples(
        rooms,
        central_points,
        start=start,
        end=end,
        step=SAMPLE_STEP,
        ceiling=float(config.raise_central_max),
    )
    return {
        "entry_id": entry_id,
        "start": start.isoformat(),
        "end": end.isoformat(),
        "step_minutes": int(SAMPLE_STEP.total_seconds() // 60),
        "ceiling": float(config.raise_central_max),
        "central_entity_id": central,
        "hours_on_without_demand": hours_on_without_demand(samples, SAMPLE_STEP),
        "samples": samples,
    }


async def _async_history(
    hass: Any,
    entity_ids: list[str],
    start: datetime,
    end: datetime,
) -> dict[str, list[Any]]:
    from homeassistant.components.recorder import get_instance
    from homeassistant.components.recorder.history import get_significant_states

    instance = get_instance(hass)

    def _read() -> dict[str, list[Any]]:
        # Attributes are required: mode is the state, target and current
        # temperature are attributes.
        return get_significant_states(
            hass,
            start,
            end,
            entity_ids,
            None,
            True,
            True,
            False,
            False,
        )

    result = await instance.async_add_executor_job(_read)
    return result if isinstance(result, dict) else {}


async def async_setup_boiler_history(hass: Any) -> None:
    """Register the websocket the boiler card calls."""
    from homeassistant.components import websocket_api
    import voluptuous as vol

    from .const import DOMAIN

    if hass.data.get(DOMAIN, {}).get("boiler_history_ws"):
        return

    @websocket_api.websocket_command(
        {
            vol.Required("type"): WS_TYPE,
            vol.Optional("entry_id"): str,
            vol.Optional("hours", default=DEFAULT_HOURS): vol.All(
                int, vol.Range(min=1, max=MAX_HOURS)
            ),
        }
    )
    @websocket_api.async_response
    async def ws_boiler_history(hass, connection, msg):
        try:
            payload = await async_boiler_history(
                hass, msg.get("entry_id"), int(msg["hours"])
            )
        except LookupError as err:
            connection.send_error(msg["id"], websocket_api.ERR_NOT_FOUND, str(err))
            return
        except Exception:  # noqa: BLE001 — recorder or history can fail closed
            _LOGGER.exception("Boiler history failed")
            connection.send_error(
                msg["id"],
                websocket_api.ERR_UNKNOWN_ERROR,
                "boiler history is not available",
            )
            return
        connection.send_result(msg["id"], payload)

    websocket_api.async_register_command(hass, ws_boiler_history)
    hass.data.setdefault(DOMAIN, {})["boiler_history_ws"] = True
