"""Area climate control: TRVs, AC, central heating, external-sensor offsets."""

from __future__ import annotations

import logging

from homeassistant.components.climate import (
    ATTR_CURRENT_TEMPERATURE,
    ATTR_HVAC_ACTION,
    ATTR_MAX_TEMP,
    ATTR_MIN_TEMP,
    ATTR_TEMPERATURE,
    DOMAIN as CLIMATE_DOMAIN,
    HVACMode,
    SERVICE_SET_HVAC_MODE,
    SERVICE_SET_TEMPERATURE,
)
from homeassistant.const import ATTR_ENTITY_ID
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError

from .blueprint import RoomConfig, ThermostatBlueprintConfig
from .const import (
    AC_DEFAULT_MAX,
    AC_DEFAULT_MIN,
    AC_POLICY_ADJUST_RUNNING,
    AC_POLICY_IGNORE,
    ACTION_IDLE,
    ACTION_SET_HVAC_MODE,
    ACTION_SET_TEMPERATURE,
    MAX_TEMP,
    MIN_TEMP,
    PATH_COOL,
    PATH_HEAT,
    PATH_IDLE,
    PATH_OFF,
    ROLE_AIR_CONDITIONING,
    ROLE_CENTRAL_HEATING,
    ROLE_RADIATOR_VALVE,
    ROLE_ROOM,
    SENSOR_VALID_MAX,
    SENSOR_VALID_MIN,
    TRV_DEFAULT_MAX,
    TRV_DEFAULT_MIN,
)
from .members import (
    aggregate_hvac_action,
    attr_float,
    discover_room_members,
    is_inactive,
    is_missing,
    is_off,
    supports_mode,
    unique_preserve_order,
)
from .models import ControlResult, RoomMembers, SetpointAction

_LOGGER = logging.getLogger(__name__)

# Re-export for climate.py and diagnostics callers.
__all__ = [
    "aggregate_hvac_action",
    "async_apply_room_control",
    "discover_room_members",
    "format_room_targets",
    "parse_room_targets",
    "resolve_control_path",
    "unique_preserve_order",
]


def _clamp(value: float, low: float, high: float) -> float:
    return max(low, min(high, value))


def _half_degree(value: float) -> float:
    return round(value * 2) / 2


def _temps_in_sensor_range(room_temp: float, unit_temp: float) -> bool:
    return (
        SENSOR_VALID_MIN <= room_temp <= SENSOR_VALID_MAX
        and SENSOR_VALID_MIN <= unit_temp <= SENSOR_VALID_MAX
    )


def _heating_setpoint(
    requested: float,
    unit_temp: float | None,
    room_temp: float | None,
    heat_max: float,
    has_external: bool,
) -> tuple[float, str]:
    """Return (setpoint, reason) for heating offset compensation."""
    if not (
        has_external
        and heat_max > 0
        and unit_temp is not None
        and room_temp is not None
        and _temps_in_sensor_range(room_temp, unit_temp)
    ):
        return _half_degree(requested), f"target {requested:.1f}°C"

    gap = unit_temp - room_temp
    setpoint = requested
    if abs(gap) > heat_max:
        reason = (
            f"target {requested:.1f}°C; unit-room gap {gap:.1f}°C exceeds "
            f"heat max {heat_max:.1f}°C"
        )
    elif room_temp < requested and gap > 0:
        setpoint = requested + gap
        reason = (
            f"room {room_temp:.1f}°C < target {requested:.1f}°C; "
            f"unit {unit_temp:.1f}°C is {gap:.1f}°C warmer → setpoint {setpoint:.1f}°C"
        )
    elif room_temp >= requested and unit_temp < requested and gap < 0:
        setpoint = requested + gap
        reason = (
            f"room {room_temp:.1f}°C ≥ target; unit {unit_temp:.1f}°C still cool "
            f"→ setpoint {setpoint:.1f}°C"
        )
    else:
        reason = (
            f"target {requested:.1f}°C; room {room_temp:.1f}°C, "
            f"unit {unit_temp:.1f}°C (no heat offset)"
        )
    setpoint = _clamp(setpoint, requested - heat_max, requested + heat_max)
    return _half_degree(setpoint), reason


def _cooling_setpoint(
    requested: float,
    unit_temp: float | None,
    room_temp: float | None,
    cool_max: float,
    has_external: bool,
) -> tuple[float, str]:
    """Return (setpoint, reason) for cooling offset compensation."""
    if not (
        has_external
        and cool_max > 0
        and unit_temp is not None
        and room_temp is not None
        and _temps_in_sensor_range(room_temp, unit_temp)
    ):
        return _half_degree(requested), f"target {requested:.1f}°C"

    gap = room_temp - unit_temp
    setpoint = requested
    if abs(gap) > cool_max:
        reason = (
            f"target {requested:.1f}°C; room-unit gap {gap:.1f}°C exceeds "
            f"cool max {cool_max:.1f}°C"
        )
    elif room_temp > requested and gap > 0:
        setpoint = requested - gap
        reason = (
            f"room {room_temp:.1f}°C > target {requested:.1f}°C; "
            f"unit {unit_temp:.1f}°C is {gap:.1f}°C cooler → setpoint {setpoint:.1f}°C"
        )
    elif room_temp <= requested and unit_temp > requested and gap < 0:
        setpoint = requested - gap
        reason = (
            f"room {room_temp:.1f}°C ≤ target; unit {unit_temp:.1f}°C still warm "
            f"→ setpoint {setpoint:.1f}°C"
        )
    else:
        reason = (
            f"target {requested:.1f}°C; room {room_temp:.1f}°C, "
            f"unit {unit_temp:.1f}°C (no cool offset)"
        )
    setpoint = _clamp(setpoint, requested - cool_max, requested + cool_max)
    return _half_degree(setpoint), reason


def _unit_limits(
    hass: HomeAssistant, entity_id: str, default_min: float, default_max: float
) -> tuple[float, float]:
    min_temp = attr_float(hass, entity_id, ATTR_MIN_TEMP)
    max_temp = attr_float(hass, entity_id, ATTR_MAX_TEMP)
    return (
        min_temp if min_temp is not None else default_min,
        max_temp if max_temp is not None else default_max,
    )


async def _async_set_hvac_mode(
    hass: HomeAssistant, entity_id: str, mode: HVACMode
) -> bool:
    """Queue an HVAC mode change without waiting for the target device.

    Non-blocking calls keep Core free when a TRV or AC is offline or slow, the
    same rule MoonLight applied to bounded connect waits.
    """
    if not supports_mode(hass, entity_id, mode):
        return False
    try:
        await hass.services.async_call(
            CLIMATE_DOMAIN,
            SERVICE_SET_HVAC_MODE,
            {ATTR_ENTITY_ID: entity_id, "hvac_mode": mode},
            blocking=False,
        )
    except HomeAssistantError:
        _LOGGER.exception("Failed to set %s to %s", entity_id, mode)
        return False
    return True


async def _async_set_temperature(
    hass: HomeAssistant, entity_id: str, temperature: float
) -> bool:
    """Queue a temperature change without waiting for the target device."""
    try:
        await hass.services.async_call(
            CLIMATE_DOMAIN,
            SERVICE_SET_TEMPERATURE,
            {ATTR_ENTITY_ID: entity_id, ATTR_TEMPERATURE: temperature},
            blocking=False,
        )
    except HomeAssistantError:
        _LOGGER.exception("Failed to set temperature on %s", entity_id)
        return False
    return True


async def async_turn_room_off(
    hass: HomeAssistant, members: RoomMembers
) -> list[SetpointAction]:
    """Switch every TRV and AC in the room off."""
    actions: list[SetpointAction] = []
    ac_set = set(members.acs)
    for entity_id in members.trvs + members.acs:
        state = hass.states.get(entity_id)
        if is_missing(state) or is_off(state):
            continue
        role = ROLE_AIR_CONDITIONING if entity_id in ac_set else ROLE_RADIATOR_VALVE
        if await _async_set_hvac_mode(hass, entity_id, HVACMode.OFF):
            actions.append(
                SetpointAction(
                    entity_id=entity_id,
                    role=role,
                    action=ACTION_SET_HVAC_MODE,
                    mode=HVACMode.OFF,
                    reason="room climate Off",
                )
            )
    return actions


def resolve_control_path(
    mode: HVACMode, room_temp: float | None, requested: float
) -> tuple[str, bool, bool]:
    """Return control path and whether heat/cool actuators may run."""
    if mode == HVACMode.OFF:
        return PATH_OFF, False, False
    if mode == HVACMode.HEAT:
        return PATH_HEAT, True, False
    if mode == HVACMode.COOL:
        return PATH_COOL, False, True

    if room_temp is None:
        return PATH_HEAT, True, False
    if room_temp > requested:
        return PATH_COOL, False, True
    if room_temp < requested:
        return PATH_HEAT, True, False
    return PATH_IDLE, False, False


def _trv_cap(
    config: ThermostatBlueprintConfig,
    *,
    requested: float,
    central_target: float,
    central_on: bool,
) -> float:
    if not config.limit_trvs_to_central:
        return TRV_DEFAULT_MAX
    if config.raise_central and central_on and requested > central_target:
        return min(requested, config.raise_central_max)
    return central_target or TRV_DEFAULT_MAX


async def _async_raise_central(
    hass: HomeAssistant,
    config: ThermostatBlueprintConfig,
    *,
    requested: float,
    central_target: float,
    central_on: bool,
) -> SetpointAction | None:
    if not (config.raise_central and central_on and requested > central_target):
        return None
    new_central = min(requested, config.raise_central_max)
    if not await _async_set_temperature(hass, config.central_climate, new_central):
        return None
    return SetpointAction(
        entity_id=config.central_climate,
        role=ROLE_CENTRAL_HEATING,
        action=ACTION_SET_TEMPERATURE,
        setpoint=new_central,
        reason=(
            f"room target {requested:.1f}°C above central {central_target:.1f}°C"
        ),
    )


async def _async_apply_heat(
    hass: HomeAssistant,
    room: RoomConfig,
    config: ThermostatBlueprintConfig,
    members: RoomMembers,
    *,
    mode: HVACMode,
    requested: float,
    room_temp: float | None,
    trv_cap: float,
) -> list[SetpointAction]:
    actions: list[SetpointAction] = []

    for entity_id in members.trvs:
        state = hass.states.get(entity_id)
        if is_missing(state):
            continue
        if is_off(state):
            if await _async_set_hvac_mode(hass, entity_id, HVACMode.HEAT):
                actions.append(
                    SetpointAction(
                        entity_id=entity_id,
                        role=ROLE_RADIATOR_VALVE,
                        action=ACTION_SET_HVAC_MODE,
                        mode=HVACMode.HEAT,
                        reason="Heat path: turn valve on",
                    )
                )
        unit_temp = attr_float(hass, entity_id, ATTR_CURRENT_TEMPERATURE)
        setpoint, reason = _heating_setpoint(
            requested,
            unit_temp,
            room_temp,
            room.heat_max_offset,
            members.has_external,
        )
        min_t, max_t = _unit_limits(hass, entity_id, TRV_DEFAULT_MIN, TRV_DEFAULT_MAX)
        capped = min(setpoint, trv_cap)
        if capped < setpoint:
            reason = f"{reason}; capped to central {trv_cap:.1f}°C"
        setpoint = _clamp(capped, min_t, max_t)
        if await _async_set_temperature(hass, entity_id, setpoint):
            actions.append(
                SetpointAction(
                    entity_id=entity_id,
                    role=ROLE_RADIATOR_VALVE,
                    action=ACTION_SET_TEMPERATURE,
                    mode=HVACMode.HEAT,
                    setpoint=setpoint,
                    reason=reason,
                )
            )

    if config.ac_policy == AC_POLICY_ADJUST_RUNNING:
        for entity_id in members.acs:
            state = hass.states.get(entity_id)
            if state is None or state.state != HVACMode.HEAT:
                continue
            unit_temp = attr_float(hass, entity_id, ATTR_CURRENT_TEMPERATURE)
            setpoint, reason = _heating_setpoint(
                requested,
                unit_temp,
                room_temp,
                room.heat_max_offset,
                members.has_external,
            )
            min_t, max_t = _unit_limits(hass, entity_id, AC_DEFAULT_MIN, AC_DEFAULT_MAX)
            setpoint = _clamp(setpoint, min_t, max_t)
            if await _async_set_temperature(hass, entity_id, setpoint):
                actions.append(
                    SetpointAction(
                        entity_id=entity_id,
                        role=ROLE_AIR_CONDITIONING,
                        action=ACTION_SET_TEMPERATURE,
                        mode=HVACMode.HEAT,
                        setpoint=setpoint,
                        reason=f"running AC heat; {reason}",
                    )
                )

    if (
        config.ac_assist
        and config.ac_policy != AC_POLICY_IGNORE
        and requested > trv_cap
        and room_temp is not None
        and room_temp < requested - config.ac_assist_gap
    ):
        for entity_id in members.acs:
            state = hass.states.get(entity_id)
            if not is_off(state) or not supports_mode(hass, entity_id, HVACMode.HEAT):
                continue
            if not await _async_set_hvac_mode(hass, entity_id, HVACMode.HEAT):
                continue
            min_t, max_t = _unit_limits(hass, entity_id, AC_DEFAULT_MIN, AC_DEFAULT_MAX)
            setpoint = _clamp(requested, min_t, max_t)
            if await _async_set_temperature(hass, entity_id, setpoint):
                actions.append(
                    SetpointAction(
                        entity_id=entity_id,
                        role=ROLE_AIR_CONDITIONING,
                        action=ACTION_SET_HVAC_MODE,
                        mode=HVACMode.HEAT,
                        setpoint=setpoint,
                        reason=(
                            f"AC assist: room {room_temp:.1f}°C, valves capped at "
                            f"{trv_cap:.1f}°C, target {requested:.1f}°C"
                        ),
                    )
                )

    if mode == HVACMode.HEAT:
        for entity_id in members.acs:
            state = hass.states.get(entity_id)
            if state is None or state.state != HVACMode.COOL:
                continue
            if await _async_set_hvac_mode(hass, entity_id, HVACMode.OFF):
                actions.append(
                    SetpointAction(
                        entity_id=entity_id,
                        role=ROLE_AIR_CONDITIONING,
                        action=ACTION_SET_HVAC_MODE,
                        mode=HVACMode.OFF,
                        reason="Heat only: stop AC cool",
                    )
                )

    return actions


async def _async_apply_cool(
    hass: HomeAssistant,
    room: RoomConfig,
    members: RoomMembers,
    *,
    requested: float,
    room_temp: float | None,
) -> list[SetpointAction]:
    actions: list[SetpointAction] = []

    for entity_id in members.trvs:
        state = hass.states.get(entity_id)
        if is_inactive(state):
            continue
        if await _async_set_hvac_mode(hass, entity_id, HVACMode.OFF):
            actions.append(
                SetpointAction(
                    entity_id=entity_id,
                    role=ROLE_RADIATOR_VALVE,
                    action=ACTION_SET_HVAC_MODE,
                    mode=HVACMode.OFF,
                    reason="Cool path: stop heating",
                )
            )

    for entity_id in members.acs:
        state = hass.states.get(entity_id)
        if is_missing(state) or not supports_mode(hass, entity_id, HVACMode.COOL):
            continue
        if state is not None and state.state != HVACMode.COOL:
            if await _async_set_hvac_mode(hass, entity_id, HVACMode.COOL):
                actions.append(
                    SetpointAction(
                        entity_id=entity_id,
                        role=ROLE_AIR_CONDITIONING,
                        action=ACTION_SET_HVAC_MODE,
                        mode=HVACMode.COOL,
                        reason="Cool path: turn AC on",
                    )
                )
        unit_temp = attr_float(hass, entity_id, ATTR_CURRENT_TEMPERATURE)
        setpoint, reason = _cooling_setpoint(
            requested,
            unit_temp,
            room_temp,
            room.cool_max_offset,
            members.has_external,
        )
        min_t, max_t = _unit_limits(hass, entity_id, AC_DEFAULT_MIN, AC_DEFAULT_MAX)
        setpoint = _clamp(setpoint, min_t, max_t)
        if await _async_set_temperature(hass, entity_id, setpoint):
            actions.append(
                SetpointAction(
                    entity_id=entity_id,
                    role=ROLE_AIR_CONDITIONING,
                    action=ACTION_SET_TEMPERATURE,
                    mode=HVACMode.COOL,
                    setpoint=setpoint,
                    reason=reason,
                )
            )

    return actions


async def async_apply_room_control(
    hass: HomeAssistant,
    room: RoomConfig,
    config: ThermostatBlueprintConfig,
    *,
    mode: HVACMode,
    requested: float,
) -> ControlResult:
    """Apply Off / Heat / Cool / Heat/Cool control for one room."""
    requested = _clamp(requested, MIN_TEMP, MAX_TEMP)
    members = discover_room_members(hass, room, config)
    actions: list[SetpointAction] = []

    path, allow_heat, allow_cool = resolve_control_path(
        mode, members.room_temp, requested
    )

    if path == PATH_OFF:
        return ControlResult(
            members=members,
            path=path,
            actions=await async_turn_room_off(hass, members),
        )

    room_temp = members.room_temp
    central_state = hass.states.get(config.central_climate)
    central_target = attr_float(hass, config.central_climate, ATTR_TEMPERATURE) or 0.0
    central_on = not is_inactive(central_state)

    trv_cap = _trv_cap(
        config,
        requested=requested,
        central_target=central_target,
        central_on=central_on,
    )

    if allow_heat:
        raised = await _async_raise_central(
            hass,
            config,
            requested=requested,
            central_target=central_target,
            central_on=central_on,
        )
        if raised is not None:
            actions.append(raised)
        actions.extend(
            await _async_apply_heat(
                hass,
                room,
                config,
                members,
                mode=mode,
                requested=requested,
                room_temp=room_temp,
                trv_cap=trv_cap,
            )
        )

    if allow_cool:
        actions.extend(
            await _async_apply_cool(
                hass,
                room,
                members,
                requested=requested,
                room_temp=room_temp,
            )
        )

    if path == PATH_IDLE:
        actions.append(
            SetpointAction(
                role=ROLE_ROOM,
                action=ACTION_IDLE,
                reason=(
                    f"room {room_temp:.1f}°C at target {requested:.1f}°C"
                    if room_temp is not None
                    else f"at target {requested:.1f}°C"
                ),
            )
        )

    if config.runaway_guard:
        actions.extend(await async_runaway_guard(hass, members, requested, config))

    return ControlResult(
        members=discover_room_members(hass, room, config),
        path=path,
        actions=actions,
    )


def _past_setpoint(
    *,
    heating: bool,
    cooling: bool,
    temp: float,
    setpoint: float,
    tol: float,
) -> bool:
    if heating and round(temp - setpoint, 2) >= tol:
        return True
    return bool(cooling and round(setpoint - temp, 2) >= tol)


async def async_runaway_guard(
    hass: HomeAssistant,
    members: RoomMembers,
    requested: float,
    config: ThermostatBlueprintConfig,
) -> list[SetpointAction]:
    """Switch off a unit that has driven past the room setpoint."""
    tol = max(config.runaway_guard_tolerance, 0.0)
    room_temp = members.room_temp
    actions: list[SetpointAction] = []

    for entity_id in members.acs:
        state = hass.states.get(entity_id)
        if state is None:
            continue
        mode = state.state
        hvac_action = str(state.attributes.get(ATTR_HVAC_ACTION) or "")
        unit_temp = attr_float(hass, entity_id, ATTR_CURRENT_TEMPERATURE)
        temp = room_temp if room_temp is not None else unit_temp
        if temp is None:
            continue
        heating = mode == HVACMode.HEAT or (
            mode in (HVACMode.HEAT_COOL, HVACMode.AUTO)
            and hvac_action in ("heating", "preheating")
        )
        cooling = mode == HVACMode.COOL or (
            mode in (HVACMode.HEAT_COOL, HVACMode.AUTO) and hvac_action == "cooling"
        )
        if not _past_setpoint(
            heating=heating, cooling=cooling, temp=temp, setpoint=requested, tol=tol
        ):
            continue
        if await _async_set_hvac_mode(hass, entity_id, HVACMode.OFF):
            actions.append(
                SetpointAction(
                    entity_id=entity_id,
                    role=ROLE_AIR_CONDITIONING,
                    action=ACTION_SET_HVAC_MODE,
                    mode=HVACMode.OFF,
                    reason=(
                        f"runaway guard: room {temp:.1f}°C past setpoint "
                        f"{requested:.1f}°C by ≥{tol:.1f}°C"
                    ),
                )
            )

    for entity_id in members.trvs:
        state = hass.states.get(entity_id)
        if state is None or state.state != HVACMode.HEAT:
            continue
        hvac_action = str(state.attributes.get(ATTR_HVAC_ACTION) or "")
        if hvac_action not in ("heating", "preheating"):
            continue
        unit_temp = attr_float(hass, entity_id, ATTR_CURRENT_TEMPERATURE)
        temp = room_temp if room_temp is not None else unit_temp
        if temp is None:
            continue
        if not _past_setpoint(
            heating=True, cooling=False, temp=temp, setpoint=requested, tol=tol
        ):
            continue
        if await _async_set_hvac_mode(hass, entity_id, HVACMode.OFF):
            actions.append(
                SetpointAction(
                    entity_id=entity_id,
                    role=ROLE_RADIATOR_VALVE,
                    action=ACTION_SET_HVAC_MODE,
                    mode=HVACMode.OFF,
                    reason=(
                        f"runaway guard: room {temp:.1f}°C past setpoint "
                        f"{requested:.1f}°C while valve still heating"
                    ),
                )
            )
    return actions


def parse_room_targets(raw: str | None) -> dict[str, float]:
    """Parse the thermostat Room targets text (`area=19.0;area2=21.5`)."""
    result: dict[str, float] = {}
    if not raw or raw in ("unknown", "unavailable", "none"):
        return result
    for pair in raw.split(";"):
        if "=" not in pair:
            continue
        key, value = pair.split("=", 1)
        key = key.strip()
        if not key or "=" in key or ";" in key:
            continue
        try:
            result[key] = float(value)
        except ValueError:
            continue
    return result


def format_room_targets(targets: dict[str, float], area_order: list[str]) -> str:
    """Serialise room targets in blueprint area order."""
    from .wire_format import room_targets_key_ok

    parts: list[str] = []
    for area in area_order:
        if area not in targets:
            continue
        if not room_targets_key_ok(area):
            continue
        parts.append(f"{area}={targets[area]:.1f}")
    return ";".join(parts)
