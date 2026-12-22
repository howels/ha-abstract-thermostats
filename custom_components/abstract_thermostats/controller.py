"""Area climate control: TRVs, AC, central heating, external-sensor offsets."""

from __future__ import annotations

from datetime import datetime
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
from homeassistant.components.number import (
    ATTR_VALUE,
    DOMAIN as NUMBER_DOMAIN,
    SERVICE_SET_VALUE,
)
from homeassistant.components.switch import (
    DOMAIN as SWITCH_DOMAIN,
    SERVICE_TURN_ON,
)
from homeassistant.const import ATTR_ENTITY_ID
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import entity_registry as er
from homeassistant.util import dt as dt_util

from .blueprint import RoomConfig, ThermostatBlueprintConfig
from .const import (
    AC_DEFAULT_MAX,
    AC_DEFAULT_MIN,
    AC_POLICY_ADJUST_RUNNING,
    AC_POLICY_IGNORE,
    ACTION_IDLE,
    ACTION_SET_HVAC_MODE,
    ACTION_SET_TEMPERATURE,
    DOMAIN,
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
    TRV_DEFAULT_MAX,
    TRV_DEFAULT_MIN,
)
from .ac_hold import async_get_ac_holds
from .central_hold import async_get_central_holds
from .control_logic import (
    CENTRAL_CONTROL,
    KEY_APPLIED,
    KEY_EXPECTED,
    KEY_GENERATION,
    KEY_HOLD_DIRTY,
    KEY_HOLD_UNTIL,
    KEY_INFLIGHT,
    KEY_WRITTEN_AT,
    MODE_HEAT,
    MODE_OFF,
    REASON_HELD,
    REASON_NO_SPLIT,
    REASON_PRICE,
    ROUTE_ELECTRIC,
    ROUTE_GAS,
    SETPOINT_TOLERANCE,
    HeatRoom,
    HeatRouteDecision,
    RoomCall,
    SATISFIED_MARGIN,
    ac_heat_should_stop,
    ac_mode_releases_hold,
    occupant_switched_ac_off,
    split_is_heating,
    split_may_run,
    calls_for_boiler,
    choose_heat_route,
    clamp,
    classify_external_sensor,
    commands_match,
    cooling_setpoint,
    demand_interrupted,
    heating_setpoint,
    hold_active,
    hold_blocks_demand,
    previous_route,
    reported_heating_setpoint,
    resolve_central_demand,
    room_needs_heat,
    setpoint_already_applied,
)
from .route_device import HEAT_ROUTE_STATE, rating_from_config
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


_OCCUPIED_HEATING_SETPOINT = "occupied_heating_setpoint"
_DEMAND_RETRY_SECONDS = 45


def _unit_limits(
    hass: HomeAssistant, entity_id: str, default_min: float, default_max: float
) -> tuple[float, float]:
    min_temp = attr_float(hass, entity_id, ATTR_MIN_TEMP)
    max_temp = attr_float(hass, entity_id, ATTR_MAX_TEMP)
    return (
        min_temp if min_temp is not None else default_min,
        max_temp if max_temp is not None else default_max,
    )


def _ac_hold_bucket(hass: HomeAssistant, entry_id: str) -> dict:
    """Return the per-entry hold maps, creating them when setup has not."""
    bucket = hass.data.setdefault(DOMAIN, {}).setdefault(entry_id, {})
    bucket.setdefault("ac_user_off", set())
    bucket.setdefault("ac_commanded_off", {})
    bucket.setdefault("ac_last_active", {})
    return bucket


def ac_is_held_off(hass: HomeAssistant, entry_id: str | None, entity_id: str) -> bool:
    """Return True when the occupant switched this unit off."""
    if not entry_id:
        return False
    held = _ac_hold_bucket(hass, entry_id)["ac_user_off"]
    return entity_id in held


def _save_ac_holds(hass: HomeAssistant, entry_id: str) -> None:
    store = async_get_ac_holds(hass)
    if store is None:
        return
    store.set_held(entry_id, set(_ac_hold_bucket(hass, entry_id)["ac_user_off"]))


def note_ac_commanded_off(hass: HomeAssistant, entry_id: str | None, entity_id: str) -> None:
    """Remember that this integration is switching the unit off."""
    if not entry_id:
        return
    _ac_hold_bucket(hass, entry_id)["ac_commanded_off"][entity_id] = dt_util.utcnow().timestamp()


def observe_ac_mode(
    hass: HomeAssistant,
    entry_id: str,
    entity_id: str,
    old_mode: str | None,
    new_mode: str | None,
) -> None:
    """Hold a unit off when the occupant switched it off, and release it when they switch it on."""
    if new_mode is None or new_mode == old_mode:
        return
    bucket = _ac_hold_bucket(hass, entry_id)
    held: set[str] = bucket["ac_user_off"]
    commanded: dict[str, float] = bucket["ac_commanded_off"]
    last_active: dict[str, str] = bucket["ac_last_active"]
    if new_mode in (None, "unavailable", "unknown"):
        if old_mode not in (None, HVACMode.OFF, "unavailable", "unknown"):
            last_active[entity_id] = old_mode
        return
    if new_mode == HVACMode.OFF:
        commanded_at = commanded.pop(entity_id, None)
        occupant = occupant_switched_ac_off(
            old_mode=old_mode,
            new_mode=new_mode,
            last_active=last_active.get(entity_id),
            commanded_at=commanded_at,
            now=dt_util.utcnow().timestamp(),
        )
        last_active.pop(entity_id, None)
        if not occupant:
            return
        if entity_id not in held:
            held.add(entity_id)
            _save_ac_holds(hass, entry_id)
        return
    last_active[entity_id] = new_mode
    if ac_mode_releases_hold(new_mode) and entity_id in held:
        held.discard(entity_id)
        _save_ac_holds(hass, entry_id)


def live_entry_config(
    hass: HomeAssistant,
    entry_id: str | None,
    fallback: ThermostatBlueprintConfig,
) -> ThermostatBlueprintConfig:
    """Return the config stored for this entry, or the caller's copy."""
    if not entry_id:
        return fallback
    bucket = hass.data.get(DOMAIN, {}).get(entry_id)
    if isinstance(bucket, dict) and bucket.get("config") is not None:
        return bucket["config"]
    return fallback


def live_room(
    config: ThermostatBlueprintConfig, room: RoomConfig
) -> RoomConfig:
    """Return the room as the current config stores it."""
    for candidate in config.rooms:
        if candidate.area_id == room.area_id:
            return candidate
    return room


def remember_ac_modes(
    hass: HomeAssistant, entry_id: str, entity_ids: list[str]
) -> None:
    """Record the current mode of each split that is not off or missing."""
    last_active = _ac_hold_bucket(hass, entry_id)["ac_last_active"]
    for entity_id in entity_ids:
        state = hass.states.get(entity_id)
        if state is None or state.state in (HVACMode.OFF, "unavailable", "unknown"):
            continue
        last_active[entity_id] = str(state.state)


def load_ac_holds(hass: HomeAssistant, entry_id: str) -> None:
    """Copy the stored holds into the entry bucket."""
    store = async_get_ac_holds(hass)
    bucket = _ac_hold_bucket(hass, entry_id)
    if store is not None:
        bucket["ac_user_off"] = store.held(entry_id)


async def _async_set_hvac_mode(
    hass: HomeAssistant,
    entity_id: str,
    mode: HVACMode,
    *,
    entry_id: str | None = None,
) -> bool:
    """Queue an HVAC mode change without waiting for the target device.

    Non-blocking calls keep Core free when a TRV or AC is offline or slow, the
    same rule MoonLight applied to bounded connect waits.
    """
    if not supports_mode(hass, entity_id, mode):
        return False
    if mode == HVACMode.OFF:
        state = hass.states.get(entity_id)
        if state is None or state.state != HVACMode.OFF:
            note_ac_commanded_off(hass, entry_id, entity_id)
    try:
        await hass.services.async_call(
            CLIMATE_DOMAIN,
            SERVICE_SET_HVAC_MODE,
            {ATTR_ENTITY_ID: entity_id, "hvac_mode": mode},
            blocking=False,
        )
    except HomeAssistantError:
        _LOGGER.exception("Failed to set %s to %s", entity_id, mode)
        if mode == HVACMode.OFF and entry_id:
            _ac_hold_bucket(hass, entry_id)["ac_commanded_off"].pop(entity_id, None)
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
    hass: HomeAssistant,
    members: RoomMembers,
    *,
    entry_id: str | None = None,
) -> list[SetpointAction]:
    """Switch every TRV and AC in the room off."""
    actions: list[SetpointAction] = []
    ac_set = set(members.acs)
    for entity_id in members.trvs + members.acs:
        state = hass.states.get(entity_id)
        if is_missing(state) or is_off(state):
            continue
        role = ROLE_AIR_CONDITIONING if entity_id in ac_set else ROLE_RADIATOR_VALVE
        if await _async_set_hvac_mode(
            hass, entity_id, HVACMode.OFF, entry_id=entry_id
        ):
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


def _persist_cleared_hold(
    hass: HomeAssistant, entry_id: str, store: dict
) -> None:
    """Write a cleared boiler hold back to storage."""
    if not store.pop(KEY_HOLD_DIRTY, False):
        return
    holds = async_get_central_holds(hass)
    if holds is not None:
        holds.set_hold(entry_id, None)


def _central_store(hass: HomeAssistant, entry_id: str) -> dict | None:
    bucket = hass.data.get(DOMAIN, {}).get(entry_id)
    if not isinstance(bucket, dict):
        return None
    store = bucket.get(CENTRAL_CONTROL)
    if not isinstance(store, dict):
        store = {}
        bucket[CENTRAL_CONTROL] = store
    return store


def _external_sensor_ids(
    hass: HomeAssistant, climate_entity_id: str
) -> tuple[str | None, str | None]:
    """Return (enable switch, value number) on the valve's device, if present."""
    registry = er.async_get(hass)
    climate_entry = registry.async_get(climate_entity_id)
    if climate_entry is None or not climate_entry.device_id:
        return None, None
    enable_id: str | None = None
    value_id: str | None = None
    for entity in er.async_entries_for_device(registry, climate_entry.device_id):
        name = entity.original_name or entity.entity_id
        domain = entity.entity_id.split(".", 1)[0]
        kind = classify_external_sensor(domain, name)
        if kind == "enable":
            enable_id = entity.entity_id
        elif kind == "value":
            value_id = entity.entity_id
    return enable_id, value_id


def _reported_setpoint(hass: HomeAssistant, entity_id: str) -> float | None:
    temperature = attr_float(hass, entity_id, ATTR_TEMPERATURE)
    occupied = attr_float(hass, entity_id, _OCCUPIED_HEATING_SETPOINT)
    return reported_heating_setpoint(temperature, occupied)


async def _async_publish_room_temperature(
    hass: HomeAssistant, entity_id: str, room_temp: float | None
) -> bool:
    """Write the room sensor onto the valve external input when the valve has one.

    Returns True only when that input is already enabled and already holds this
    room temperature, so this cycle's setpoint can be the room target. A valve
    with no external input returns False and keeps the offset path.
    """
    if room_temp is None:
        return False
    enable_id, value_id = _external_sensor_ids(hass, entity_id)
    if enable_id is None or value_id is None:
        return False
    value_state = hass.states.get(value_id)
    enable_state = hass.states.get(enable_id)
    current = None
    if value_state is not None:
        try:
            current = float(value_state.state)
        except (TypeError, ValueError):
            current = None
    fresh = current is not None and abs(current - room_temp) < SETPOINT_TOLERANCE
    if not fresh:
        try:
            await hass.services.async_call(
                NUMBER_DOMAIN,
                SERVICE_SET_VALUE,
                {ATTR_ENTITY_ID: value_id, ATTR_VALUE: room_temp},
                blocking=False,
            )
        except HomeAssistantError:
            _LOGGER.exception("Failed to write external temperature on %s", value_id)
            return False
    enabled = enable_state is not None and enable_state.state == "on"
    if not enabled:
        try:
            await hass.services.async_call(
                SWITCH_DOMAIN,
                SERVICE_TURN_ON,
                {ATTR_ENTITY_ID: enable_id},
                blocking=False,
            )
        except HomeAssistantError:
            _LOGGER.exception("Failed to enable external sensor on %s", enable_id)
        return False
    return fresh


async def _async_command_setpoint(
    hass: HomeAssistant,
    entity_id: str,
    setpoint: float,
    *,
    role: str,
    mode: HVACMode,
    reason: str,
) -> SetpointAction:
    """Queue a temperature write only when the device setpoint differs."""
    if setpoint_already_applied(_reported_setpoint(hass, entity_id), setpoint):
        reason = f"{reason}; already at {setpoint:.1f}°C"
    elif not await _async_set_temperature(hass, entity_id, setpoint):
        reason = f"{reason}; write failed"
    return SetpointAction(
        entity_id=entity_id,
        role=role,
        action=ACTION_SET_TEMPERATURE,
        mode=mode,
        setpoint=setpoint,
        reason=reason,
    )


_ROUTE_TAKES_OVER = frozenset({REASON_PRICE, REASON_HELD, REASON_NO_SPLIT})


def _ac_assist_due(
    config: ThermostatBlueprintConfig,
    *,
    requested: float,
    room_temp: float | None,
    trv_cap: float,
) -> bool:
    """Return True when a split may top up a target the valves cannot reach."""
    return (
        config.ac_assist
        and config.ac_policy != AC_POLICY_IGNORE
        and requested > trv_cap
        and room_temp is not None
        and room_temp < requested - config.ac_assist_gap
    )


def _sensor_number(hass: HomeAssistant, entity_id: str) -> float | None:
    """Return a non-negative sensor state, or None when it cannot be used."""
    if not entity_id:
        return None
    state = hass.states.get(entity_id)
    if state is None or state.state in ("unavailable", "unknown", None, ""):
        return None
    try:
        value = float(state.state)
    except (TypeError, ValueError):
        return None
    if value < 0:
        return None
    return value


def _heat_rooms(
    hass: HomeAssistant,
    config: ThermostatBlueprintConfig,
    *,
    entry_id: str,
    area_id: str,
    mode: str,
    requested: float,
    room_temp: float | None,
) -> tuple[list[HeatRoom], bool]:
    """Return every room the fuel comparison can see, and whether one is missing.

    Every room uses the indoor units stored on its configuration, including the
    room that is looping. Mixing in a live discovery for that one room would
    make the decision depend on which room ran.
    """
    registry = er.async_get(hass)
    rooms: list[HeatRoom] = []
    missing = False
    for other in config.rooms:
        held = _ac_hold_bucket(hass, entry_id)["ac_user_off"]
        has_heat_pump = False
        for entity_id in other.acs:
            state = hass.states.get(entity_id)
            if split_may_run(
                ac_assist=config.ac_assist,
                ac_policy=config.ac_policy,
                held_off=entity_id in held,
                already_heating=state is not None and split_is_heating(state.state),
            ):
                has_heat_pump = True
                break
        if other.area_id == area_id:
            rooms.append(
                HeatRoom(
                    area_id,
                    RoomCall(mode=mode, requested=requested, room_temp=room_temp),
                    has_heat_pump,
                )
            )
            continue
        entity_id = registry.async_get_entity_id(
            CLIMATE_DOMAIN, DOMAIN, f"{entry_id}_{other.area_id}"
        )
        if entity_id is None:
            missing = True
            continue
        call = _room_call_from_state(hass.states.get(entity_id))
        if call is None:
            missing = True
            continue
        rooms.append(HeatRoom(other.area_id, call, has_heat_pump))
    return rooms, missing


def _areas_with_heat_pump_on(
    hass: HomeAssistant,
    config: ThermostatBlueprintConfig,
) -> set[str]:
    """Areas whose split is already in heat, so the boiler can drop them."""
    running: set[str] = set()
    for other in config.rooms:
        for entity_id in other.acs:
            state = hass.states.get(entity_id)
            if state is not None and split_is_heating(state.state):
                running.add(other.area_id)
                break
    return running


def _store_heat_route(
    hass: HomeAssistant,
    config: ThermostatBlueprintConfig,
    entry_id: str,
    rooms: list[HeatRoom],
) -> HeatRouteDecision:
    """Price the circuit and keep the decision where the sensors read it."""
    bucket = hass.data[DOMAIN][entry_id]
    previous = previous_route(bucket.get(HEAT_ROUTE_STATE))
    decision = choose_heat_route(
        rooms,
        electricity_rate=_sensor_number(hass, config.electricity_rate),
        gas_rate=_sensor_number(hass, config.gas_rate),
        outdoor_c=_sensor_number(hass, config.outdoor_temperature),
        rating=rating_from_config(config),
        previous=previous,
    )
    bucket[HEAT_ROUTE_STATE] = decision
    return decision


async def _async_apply_heat_pump(
    hass: HomeAssistant,
    members: RoomMembers,
    config: ThermostatBlueprintConfig,
    *,
    requested: float,
    room_temp: float | None,
    entry_id: str | None = None,
) -> list[SetpointAction]:
    """Heat this room with its split and keep the radiator valve shut."""
    actions: list[SetpointAction] = []
    for entity_id in members.trvs:
        state = hass.states.get(entity_id)
        if is_missing(state) or is_inactive(state) or is_off(state):
            continue
        if await _async_set_hvac_mode(
            hass, entity_id, HVACMode.OFF, entry_id=entry_id
        ):
            actions.append(
                SetpointAction(
                    entity_id=entity_id,
                    role=ROLE_RADIATOR_VALVE,
                    action=ACTION_SET_HVAC_MODE,
                    mode=HVACMode.OFF,
                    reason="Heat pump route: radiator valve off",
                )
            )

    if room_temp is not None and ac_heat_should_stop(room_temp, requested):
        for entity_id in members.acs:
            state = hass.states.get(entity_id)
            if state is None or not split_is_heating(state.state):
                continue
            if await _async_set_hvac_mode(
                hass, entity_id, HVACMode.OFF, entry_id=entry_id
            ):
                actions.append(
                    SetpointAction(
                        entity_id=entity_id,
                        role=ROLE_AIR_CONDITIONING,
                        action=ACTION_SET_HVAC_MODE,
                        mode=HVACMode.OFF,
                        reason=(
                            f"room {room_temp:.1f}°C is ≥{SATISFIED_MARGIN:.1f}°C "
                            f"above target {requested:.1f}°C: stop AC heat"
                        ),
                    )
                )
        return actions

    for entity_id in members.acs:
        state = hass.states.get(entity_id)
        if is_missing(state) or not supports_mode(hass, entity_id, HVACMode.HEAT):
            continue
        already_heating = state is not None and split_is_heating(state.state)
        if not split_may_run(
            ac_assist=config.ac_assist,
            ac_policy=config.ac_policy,
            held_off=ac_is_held_off(hass, entry_id, entity_id),
            already_heating=already_heating,
        ):
            continue
        if not already_heating:
            if not await _async_set_hvac_mode(hass, entity_id, HVACMode.HEAT):
                continue
        min_t, max_t = _unit_limits(hass, entity_id, AC_DEFAULT_MIN, AC_DEFAULT_MAX)
        setpoint = clamp(requested, min_t, max_t)
        actions.append(
            await _async_command_setpoint(
                hass,
                entity_id,
                setpoint,
                role=ROLE_AIR_CONDITIONING,
                mode=HVACMode.HEAT,
                reason="Heat pump route: electricity is the cheaper warmth",
            )
        )
    return actions


async def _async_release_heat_pump(
    hass: HomeAssistant,
    members: RoomMembers,
    *,
    entry_id: str | None = None,
) -> list[SetpointAction]:
    """Turn a heat-mode split off when the boiler is the source for this room."""
    actions: list[SetpointAction] = []
    for entity_id in members.acs:
        state = hass.states.get(entity_id)
        if state is None or not split_is_heating(state.state):
            continue
        if await _async_set_hvac_mode(
            hass, entity_id, HVACMode.OFF, entry_id=entry_id
        ):
            actions.append(
                SetpointAction(
                    entity_id=entity_id,
                    role=ROLE_AIR_CONDITIONING,
                    action=ACTION_SET_HVAC_MODE,
                    mode=HVACMode.OFF,
                    reason="Boiler route: heat pump off",
                )
            )
    return actions


async def _async_apply_heat(
    hass: HomeAssistant,
    room: RoomConfig,
    config: ThermostatBlueprintConfig,
    members: RoomMembers,
    *,
    mode: HVACMode,
    requested: float,
    room_temp: float | None,
    entry_id: str | None = None,
    trv_cap: float,
) -> list[SetpointAction]:
    actions: list[SetpointAction] = []

    for entity_id in members.trvs:
        state = hass.states.get(entity_id)
        if is_missing(state):
            continue
        if state is not None and state.state != HVACMode.HEAT:
            if await _async_set_hvac_mode(hass, entity_id, HVACMode.HEAT):
                actions.append(
                    SetpointAction(
                        entity_id=entity_id,
                        role=ROLE_RADIATOR_VALVE,
                        action=ACTION_SET_HVAC_MODE,
                        mode=HVACMode.HEAT,
                        reason=(
                            "Heat path: turn valve on"
                            if is_off(state)
                            else f"Heat path: leave {state.state} for heat"
                        ),
                    )
                )
        external_controls = await _async_publish_room_temperature(
            hass, entity_id, room_temp
        )
        unit_temp = attr_float(hass, entity_id, ATTR_CURRENT_TEMPERATURE)
        setpoint, reason = heating_setpoint(
            requested,
            unit_temp,
            room_temp,
            room.heat_max_offset,
            members.has_room_sensor,
            external_controls=external_controls,
        )
        min_t, max_t = _unit_limits(hass, entity_id, TRV_DEFAULT_MIN, TRV_DEFAULT_MAX)
        capped = min(setpoint, trv_cap)
        if capped < setpoint:
            reason = f"{reason}; capped to central {trv_cap:.1f}°C"
        setpoint = clamp(capped, min_t, max_t)
        actions.append(
            await _async_command_setpoint(
                hass,
                entity_id,
                setpoint,
                role=ROLE_RADIATOR_VALVE,
                mode=HVACMode.HEAT,
                reason=reason,
            )
        )

    if room_temp is not None and ac_heat_should_stop(room_temp, requested):
        for entity_id in members.acs:
            state = hass.states.get(entity_id)
            if state is None or not split_is_heating(state.state):
                continue
            if await _async_set_hvac_mode(
                hass, entity_id, HVACMode.OFF, entry_id=entry_id
            ):
                actions.append(
                    SetpointAction(
                        entity_id=entity_id,
                        role=ROLE_AIR_CONDITIONING,
                        action=ACTION_SET_HVAC_MODE,
                        mode=HVACMode.OFF,
                        reason=(
                            f"room {room_temp:.1f}°C is ≥{SATISFIED_MARGIN:.1f}°C "
                            f"above target {requested:.1f}°C: stop AC heat"
                        ),
                    )
                )
    elif config.ac_policy == AC_POLICY_ADJUST_RUNNING:
        for entity_id in members.acs:
            if ac_is_held_off(hass, entry_id, entity_id):
                continue
            state = hass.states.get(entity_id)
            if state is None or not split_is_heating(state.state):
                continue
            unit_temp = attr_float(hass, entity_id, ATTR_CURRENT_TEMPERATURE)
            setpoint, reason = heating_setpoint(
                requested,
                unit_temp,
                room_temp,
                room.heat_max_offset,
                members.has_room_sensor,
            )
            min_t, max_t = _unit_limits(hass, entity_id, AC_DEFAULT_MIN, AC_DEFAULT_MAX)
            setpoint = clamp(setpoint, min_t, max_t)
            actions.append(
                await _async_command_setpoint(
                    hass,
                    entity_id,
                    setpoint,
                    role=ROLE_AIR_CONDITIONING,
                    mode=HVACMode.HEAT,
                    reason=f"running AC heat; {reason}",
                )
            )

    if _ac_assist_due(
        config, requested=requested, room_temp=room_temp, trv_cap=trv_cap
    ):
        for entity_id in members.acs:
            state = hass.states.get(entity_id)
            if ac_is_held_off(hass, entry_id, entity_id):
                continue
            if not is_off(state) or not supports_mode(hass, entity_id, HVACMode.HEAT):
                continue
            if not await _async_set_hvac_mode(hass, entity_id, HVACMode.HEAT):
                continue
            min_t, max_t = _unit_limits(hass, entity_id, AC_DEFAULT_MIN, AC_DEFAULT_MAX)
            setpoint = clamp(requested, min_t, max_t)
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
            if await _async_set_hvac_mode(
                hass, entity_id, HVACMode.OFF, entry_id=entry_id
            ):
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
    entry_id: str | None = None,
) -> list[SetpointAction]:
    actions: list[SetpointAction] = []

    for entity_id in members.trvs:
        state = hass.states.get(entity_id)
        if is_inactive(state):
            continue
        if await _async_set_hvac_mode(
            hass, entity_id, HVACMode.OFF, entry_id=entry_id
        ):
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
        if ac_is_held_off(hass, entry_id, entity_id):
            continue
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
        setpoint, reason = cooling_setpoint(
            requested,
            unit_temp,
            room_temp,
            room.cool_max_offset,
            members.has_room_sensor,
        )
        min_t, max_t = _unit_limits(hass, entity_id, AC_DEFAULT_MIN, AC_DEFAULT_MAX)
        setpoint = clamp(setpoint, min_t, max_t)
        actions.append(
            await _async_command_setpoint(
                hass,
                entity_id,
                setpoint,
                role=ROLE_AIR_CONDITIONING,
                mode=HVACMode.COOL,
                reason=reason,
            )
        )

    return actions


def _room_call_from_state(state: object) -> RoomCall | None:
    if state is None or not hasattr(state, "state"):
        return None
    if state.state in ("unavailable", "unknown", None):
        return None
    requested = None
    room_temp = None
    attributes = getattr(state, "attributes", {}) or {}
    try:
        if attributes.get(ATTR_TEMPERATURE) is not None:
            requested = float(attributes.get(ATTR_TEMPERATURE))
    except (TypeError, ValueError):
        requested = None
    try:
        if attributes.get(ATTR_CURRENT_TEMPERATURE) is not None:
            room_temp = float(attributes.get(ATTR_CURRENT_TEMPERATURE))
    except (TypeError, ValueError):
        room_temp = None
    if requested is None:
        return None
    return RoomCall(mode=str(state.state), requested=requested, room_temp=room_temp)


async def _async_apply_central_demand(
    hass: HomeAssistant,
    config: ThermostatBlueprintConfig,
    *,
    entry_id: str,
    calls: list[RoomCall],
    incomplete: bool,
) -> SetpointAction | None:
    """Set the boiler from the rooms that are still short of heat.

    A manual hold stands only while the boiler is already hotter than the
    rooms require. Demand still turns it off when every room is satisfied,
    and still raises it when a room is short of the live setpoint. An
    incomplete room list does not turn the boiler off, because a missing
    room may still need heat.
    """
    store = _central_store(hass, entry_id)
    if store is None or not config.central_climate:
        return None
    now = dt_util.now()
    mode, setpoint = resolve_central_demand(calls, config.raise_central_max)
    if mode == MODE_OFF and incomplete:
        return None
    desired = (mode, setpoint)
    live = hass.states.get(config.central_climate)
    live_command = None
    if live is not None and live.state not in ("unavailable", "unknown"):
        live_command = (
            str(live.state),
            attr_float(hass, config.central_climate, ATTR_TEMPERATURE),
        )
    if hold_active(store, now) and hold_blocks_demand(live_command, desired):
        return None
    if hold_active(store, now):
        store[KEY_HOLD_UNTIL] = None
        store[KEY_HOLD_DIRTY] = True
    _persist_cleared_hold(hass, entry_id, store)
    if commands_match(desired, live_command):
        store[KEY_APPLIED] = desired
        store[KEY_EXPECTED] = None
        store[KEY_INFLIGHT] = None
        return None
    # Several rooms run this in one cycle. A write that has not been confirmed
    # is left in flight, then retried on a later cycle if the boiler still
    # shows the previous command.
    written_at = store.get(KEY_WRITTEN_AT)
    if commands_match(desired, store.get(KEY_EXPECTED)) and isinstance(
        written_at, datetime
    ):
        if (now - written_at).total_seconds() < _DEMAND_RETRY_SECONDS:
            return None

    raw_generation = store.get(KEY_GENERATION, 0)
    generation = raw_generation if isinstance(raw_generation, int) else 0

    def _owns_write() -> bool:
        """Return False once a dial change has taken the boiler during this write."""
        if demand_interrupted(store, generation, dt_util.now()):
            _persist_cleared_hold(hass, entry_id, store)
            return False
        return True

    if not _owns_write():
        return None
    store[KEY_INFLIGHT] = live_command
    store[KEY_EXPECTED] = desired
    store[KEY_WRITTEN_AT] = now
    if mode == MODE_OFF:
        if not await _async_set_hvac_mode(hass, config.central_climate, HVACMode.OFF):
            if _owns_write():
                store[KEY_EXPECTED] = None
            return None
        if not _owns_write():
            return None
        return SetpointAction(
            entity_id=config.central_climate,
            role=ROLE_CENTRAL_HEATING,
            action=ACTION_SET_HVAC_MODE,
            mode=HVACMode.OFF,
            reason="every room is within 0.5°C of its target or above it",
        )

    mode_changed = False
    if live is None or live.state != HVACMode.HEAT:
        if not _owns_write():
            return None
        if not await _async_set_hvac_mode(hass, config.central_climate, HVACMode.HEAT):
            if _owns_write():
                store[KEY_EXPECTED] = None
            return None
        mode_changed = True
    if not _owns_write():
        return None
    if setpoint is None or not await _async_set_temperature(
        hass, config.central_climate, setpoint
    ):
        # Keep expected when the mode write was queued, so that echo stays
        # in flight. A dial change during the wait already owns the store.
        if _owns_write() and not mode_changed:
            store[KEY_EXPECTED] = None
        return None
    short = [call.requested for call in calls if room_needs_heat(call)]
    highest = max(short) if short else setpoint
    return SetpointAction(
        entity_id=config.central_climate,
        role=ROLE_CENTRAL_HEATING,
        action=ACTION_SET_TEMPERATURE,
        mode=HVACMode.HEAT,
        setpoint=setpoint,
        reason=(
            f"highest room still short of heat is {highest:.1f}°C; "
            f"central command {setpoint:.1f}°C"
        ),
    )


async def async_apply_room_control(
    hass: HomeAssistant,
    room: RoomConfig,
    config: ThermostatBlueprintConfig,
    *,
    mode: HVACMode,
    requested: float,
    entry_id: str | None = None,
) -> ControlResult:
    """Apply Off / Heat / Cool / Heat/Cool control for one room."""
    requested = clamp(requested, MIN_TEMP, MAX_TEMP)
    config = live_entry_config(hass, entry_id, config)
    room = live_room(config, room)
    members = discover_room_members(hass, room, config)
    actions: list[SetpointAction] = []

    path, allow_heat, allow_cool = resolve_control_path(
        mode, members.room_temp, requested
    )

    room_temp = members.room_temp
    central_state = hass.states.get(config.central_climate)
    central_target = attr_float(hass, config.central_climate, ATTR_TEMPERATURE) or 0.0
    central_on = not is_inactive(central_state)
    demand_cap: float | None = None
    heat_source = ROUTE_GAS
    route_active = False

    if entry_id is not None:
        heat_rooms, incomplete = _heat_rooms(
            hass,
            config,
            entry_id=entry_id,
            area_id=room.area_id,
            mode=str(mode),
            requested=requested,
            room_temp=room_temp,
        )
        # A missing room may be the one with no split. Do not start a heat
        # pump, and do not replace the stored route, until every room is known.
        if not incomplete:
            decision = _store_heat_route(hass, config, entry_id, heat_rooms)
            route_active = decision.reason in _ROUTE_TAKES_OVER
            splits_allowed = config.ac_policy != AC_POLICY_IGNORE
            if (
                route_active
                and decision.route == ROUTE_ELECTRIC
                and not splits_allowed
            ):
                heat_source = ROUTE_GAS
                calls = [item.call for item in heat_rooms]
            elif route_active:
                heat_source = decision.room_routes.get(room.area_id, ROUTE_GAS)
                calls = calls_for_boiler(
                    heat_rooms,
                    decision,
                    heat_pumps_on=_areas_with_heat_pump_on(hass, config),
                )
            else:
                calls = [item.call for item in heat_rooms]
        else:
            calls = [item.call for item in heat_rooms]
        raised = await _async_apply_central_demand(
            hass,
            config,
            entry_id=entry_id,
            calls=calls,
            incomplete=incomplete,
        )
        if raised is not None:
            actions.append(raised)
        demand_mode, demand_setpoint = resolve_central_demand(
            calls, config.raise_central_max
        )
        store = _central_store(hass, entry_id)
        manual_hold = store is not None and hold_active(store, dt_util.now())
        if store is not None:
            _persist_cleared_hold(hass, entry_id, store)
        if (
            config.limit_trvs_to_central
            and not manual_hold
            and demand_mode == MODE_HEAT
            and demand_setpoint is not None
        ):
            demand_cap = demand_setpoint
        elif (
            config.limit_trvs_to_central
            and not manual_hold
            and demand_mode == MODE_OFF
        ):
            demand_cap = TRV_DEFAULT_MAX

    if path == PATH_OFF:
        actions.extend(await async_turn_room_off(hass, members, entry_id=entry_id))
        return ControlResult(members=members, path=path, actions=actions)

    trv_cap = (
        demand_cap
        if demand_cap is not None
        else _trv_cap(
            config,
            requested=requested,
            central_target=central_target,
            central_on=central_on,
        )
    )

    if (
        allow_heat
        and route_active
        and heat_source == ROUTE_ELECTRIC
        and config.ac_policy != AC_POLICY_IGNORE
    ):
        actions.extend(
            await _async_apply_heat_pump(
                hass,
                members,
                config,
                requested=requested,
                room_temp=room_temp,
                entry_id=entry_id,
            )
        )
    elif allow_heat:
        if (
            route_active
            and heat_source == ROUTE_GAS
            and config.ac_policy != AC_POLICY_IGNORE
            and not _ac_assist_due(
                config, requested=requested, room_temp=room_temp, trv_cap=trv_cap
            )
        ):
            actions.extend(
                await _async_release_heat_pump(hass, members, entry_id=entry_id)
            )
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
                entry_id=entry_id,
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
                entry_id=entry_id,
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
        actions.extend(
            await async_runaway_guard(
                hass, members, requested, config, entry_id=entry_id
            )
        )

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
    *,
    entry_id: str | None = None,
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
        if await _async_set_hvac_mode(
            hass, entity_id, HVACMode.OFF, entry_id=entry_id
        ):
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
        if await _async_set_hvac_mode(
            hass, entity_id, HVACMode.OFF, entry_id=entry_id
        ):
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
