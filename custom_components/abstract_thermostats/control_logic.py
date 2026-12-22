"""Pure heating decisions: valve offset, satisfied close, boiler demand.

No Home Assistant imports. The controller applies the results.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from typing import Any

# Room-sensor window. This is the only definition.
SENSOR_VALID_MIN = 0.0
SENSOR_VALID_MAX = 45.0
# Room is hot enough to stop a heat call, or cold enough to stop a cool call.
SATISFIED_MARGIN = 0.5
# Half-degree commands. A reported setpoint within this is already applied.
SETPOINT_TOLERANCE = 0.25
# ZHA occupied_heating_setpoint is centi-degrees (1900 = 19.0°C).
_CENTI_DEGREE = 100.0

MODE_OFF = "off"
MODE_HEAT = "heat"
MODE_COOL = "cool"
MODE_HEAT_COOL = "heat_cool"

KEY_APPLIED = "applied"
KEY_EXPECTED = "expected"
KEY_HOLD_UNTIL = "hold_until"
KEY_HOLD_DIRTY = "hold_dirty"
KEY_INFLIGHT = "inflight_from"
KEY_WRITTEN_AT = "written_at"
KEY_GENERATION = "generation"
KEY_LAST_EVENT = "last_event"
# hass.data bucket shared by the room climates on one config entry.
CENTRAL_CONTROL = "central_control"


def half_degree(value: float) -> float:
    """Round to the nearest 0.5°C."""
    return round(value * 2) / 2


def clamp(value: float, low: float, high: float) -> float:
    """Return value limited to the inclusive range."""
    return max(low, min(high, value))


def _temps_valid(room_temp: float, unit_temp: float) -> bool:
    return (
        SENSOR_VALID_MIN <= room_temp <= SENSOR_VALID_MAX
        and SENSOR_VALID_MIN <= unit_temp <= SENSOR_VALID_MAX
    )


def reported_heating_setpoint(
    temperature: float | None, occupied_heating_setpoint: float | None
) -> float | None:
    """Return the setpoint the valve is actually using, in degrees.

    Heat/cool leaves the climate temperature empty and keeps the heating
    setpoint on occupied_heating_setpoint. Values above 100 are centi-degrees.
    """
    if temperature is not None:
        return float(temperature)
    if occupied_heating_setpoint is None:
        return None
    value = float(occupied_heating_setpoint)
    if abs(value) > _CENTI_DEGREE:
        value = value / _CENTI_DEGREE
    return value


def setpoint_already_applied(reported: float | None, commanded: float) -> bool:
    """Return True when a write would not change the device setpoint."""
    if reported is None:
        return False
    return abs(reported - commanded) < SETPOINT_TOLERANCE


def classify_external_sensor(domain: str, name: str) -> str | None:
    """Return ``enable`` or ``value`` for a TRV external-temperature entity.

    ``name`` is the registry original name or the entity id. The value number
    is the one whose name contains "value". The enable switch does not.
    """
    text = name.lower().replace("_", " ").replace("-", " ")
    if "external" not in text or "temperature" not in text:
        return None
    if domain == "number" and "value" in text:
        return "value"
    if domain == "switch" and "value" not in text:
        return "enable"
    return None


def heating_setpoint(
    requested: float,
    unit_temp: float | None,
    room_temp: float | None,
    heat_max: float,
    has_room_sensor: bool,
    *,
    external_controls: bool = False,
    margin: float = SATISFIED_MARGIN,
) -> tuple[float, str]:
    """Return the valve or AC heat command and the reason.

    The offset is always clamped to ±heat_max. A gap larger than that maximum
    no longer discards the correction. When the valve follows its own sensor
    and the room is at least ``margin`` above the target, the command drops to
    half a degree below the valve temperature so the valve stops calling for
    heat. ``external_controls`` means the valve is already comparing the room
    sensor to the target, so the command is the target itself.
    """
    if external_controls:
        return (
            half_degree(requested),
            f"target {requested:.1f}°C on the valve external sensor",
        )

    setpoint, reason = _offset_setpoint(
        requested,
        unit_temp,
        room_temp,
        heat_max,
        has_room_sensor,
        heating=True,
    )
    if (
        room_temp is not None
        and unit_temp is not None
        and _temps_valid(room_temp, unit_temp)
        and room_temp >= requested + margin
    ):
        closed = half_degree(unit_temp - 0.5)
        if closed < setpoint:
            setpoint = closed
        reason = (
            f"{reason}; room {room_temp:.1f}°C is ≥{margin:.1f}°C above "
            f"target, valve command {setpoint:.1f}°C"
        )
    return half_degree(setpoint), reason


def cooling_setpoint(
    requested: float,
    unit_temp: float | None,
    room_temp: float | None,
    cool_max: float,
    has_room_sensor: bool,
    *,
    margin: float = SATISFIED_MARGIN,
) -> tuple[float, str]:
    """Return the cooling command. Mirror of :func:`heating_setpoint`."""
    setpoint, reason = _offset_setpoint(
        requested,
        unit_temp,
        room_temp,
        cool_max,
        has_room_sensor,
        heating=False,
    )
    if (
        room_temp is not None
        and unit_temp is not None
        and _temps_valid(room_temp, unit_temp)
        and room_temp <= requested - margin
    ):
        opened = half_degree(unit_temp + 0.5)
        if opened > setpoint:
            setpoint = opened
        reason = (
            f"{reason}; room {room_temp:.1f}°C is ≥{margin:.1f}°C below "
            f"target, cool command {setpoint:.1f}°C"
        )
    return half_degree(setpoint), reason


def _offset_setpoint(
    requested: float,
    unit_temp: float | None,
    room_temp: float | None,
    limit: float,
    has_room_sensor: bool,
    *,
    heating: bool,
) -> tuple[float, str]:
    if not (
        has_room_sensor
        and limit > 0
        and unit_temp is not None
        and room_temp is not None
        and _temps_valid(room_temp, unit_temp)
    ):
        return requested, f"target {requested:.1f}°C"

    if heating:
        gap = unit_temp - room_temp
        label = "heat"
    else:
        gap = room_temp - unit_temp
        label = "cool"

    setpoint = requested
    if heating and room_temp < requested and gap > 0:
        setpoint = requested + gap
        reason = (
            f"room {room_temp:.1f}°C < target {requested:.1f}°C; "
            f"unit {unit_temp:.1f}°C is {gap:.1f}°C warmer → "
            f"setpoint {setpoint:.1f}°C"
        )
    elif heating and room_temp >= requested and unit_temp < requested and gap < 0:
        setpoint = requested + gap
        reason = (
            f"room {room_temp:.1f}°C ≥ target; unit {unit_temp:.1f}°C still cool "
            f"→ setpoint {setpoint:.1f}°C"
        )
    elif not heating and room_temp > requested and gap > 0:
        setpoint = requested - gap
        reason = (
            f"room {room_temp:.1f}°C > target {requested:.1f}°C; "
            f"unit {unit_temp:.1f}°C is {gap:.1f}°C cooler → "
            f"setpoint {setpoint:.1f}°C"
        )
    elif not heating and room_temp <= requested and unit_temp > requested and gap < 0:
        setpoint = requested - gap
        reason = (
            f"room {room_temp:.1f}°C ≤ target; unit {unit_temp:.1f}°C still warm "
            f"→ setpoint {setpoint:.1f}°C"
        )
    else:
        reason = (
            f"target {requested:.1f}°C; room {room_temp:.1f}°C, "
            f"unit {unit_temp:.1f}°C (no {label} offset)"
        )

    low = requested - limit
    high = requested + limit
    clamped = clamp(setpoint, low, high)
    if abs(gap) > limit and clamped != setpoint:
        reason = (
            f"target {requested:.1f}°C; unit-room gap {gap:.1f}°C "
            f"clamped to {label} max {limit:.1f}°C → {clamped:.1f}°C"
        )
    elif abs(gap) > limit:
        reason = (
            f"target {requested:.1f}°C; unit-room gap {gap:.1f}°C exceeds "
            f"{label} max {limit:.1f}°C"
        )
    return clamped, reason


def ac_heat_should_stop(
    room_temp: float | None,
    requested: float,
    margin: float = SATISFIED_MARGIN,
) -> bool:
    """Return True when a heat-mode air conditioner should be switched off."""
    return room_temp is not None and room_temp >= requested + margin


@dataclass(frozen=True, slots=True)
class RoomCall:
    """One room's mode, target and sensor, for the shared boiler decision."""

    mode: str
    requested: float
    room_temp: float | None


def room_needs_heat(call: RoomCall, margin: float = SATISFIED_MARGIN) -> bool:
    """Return True when this room should keep the boiler on."""
    if call.mode in (MODE_OFF, MODE_COOL):
        return False
    if call.mode == MODE_HEAT_COOL and (
        call.room_temp is not None and call.room_temp > call.requested
    ):
        return False
    if call.mode not in (MODE_HEAT, MODE_HEAT_COOL):
        return False
    if call.room_temp is None:
        return call.mode == MODE_HEAT
    return call.room_temp < call.requested - margin


def resolve_central_demand(
    rooms: list[RoomCall],
    ceiling: float,
    margin: float = SATISFIED_MARGIN,
) -> tuple[str, float | None]:
    """Return ``(mode, setpoint)`` for the shared central climate.

    Setpoint is the highest target among rooms that are short of heat, and
    not above ``ceiling``. No short room means the boiler turns off.
    """
    targets = [call.requested for call in rooms if room_needs_heat(call, margin)]
    if not targets:
        return MODE_OFF, None
    return MODE_HEAT, half_degree(min(max(targets), ceiling))


def commands_match(
    left: tuple[str, float | None] | None,
    right: tuple[str, float | None] | None,
) -> bool:
    """Return True when two central mode/setpoint commands are the same."""
    if left is None or right is None:
        return False
    if left[0] != right[0]:
        return False
    if left[0] == MODE_OFF:
        return True
    if left[1] is None or right[1] is None:
        return left[1] is None and right[1] is None
    return abs(left[1] - right[1]) < SETPOINT_TOLERANCE


def hold_blocks_demand(
    live: tuple[str, float | None] | None,
    demand: tuple[str, float | None],
) -> bool:
    """Return True when a manual hold should stop demand from writing.

    The hold stands only while the boiler is already in heat at a setpoint
    above the rooms' current demand. Demand still turns the boiler off when
    no room is short, and still raises it when the live setpoint is lower
    than the room that is short.
    """
    if demand[0] != MODE_HEAT or demand[1] is None:
        return False
    if live is None or live[0] != MODE_HEAT or live[1] is None:
        return False
    return live[1] >= demand[1] + SETPOINT_TOLERANCE


def _setpoint_close(left: float | None, right: float | None) -> bool:
    if left is None or right is None:
        return left is None and right is None
    return abs(left - right) < SETPOINT_TOLERANCE


ROUTE_GAS = "gas"
ROUTE_ELECTRIC = "electric"
ROUTE_IDLE = "idle"
REASON_PRICE = "price"
REASON_HELD = "held"
REASON_MISSING = "missing_input"
REASON_NO_SPLIT = "no_split"
REASON_IDLE = "idle"
_KELVIN = 273.15


@dataclass(frozen=True, slots=True)
class HeatPumpRating:
    """One outdoor unit's anchor, frost band, and the boiler it is priced against."""

    rated_cop: float = 4.0
    rated_indoor_c: float = 20.0
    rated_outdoor_c: float = 7.0
    cop_cap: float = 5.5
    frost_factor: float = 0.85
    frost_lower_c: float = -7.0
    frost_upper_c: float = 7.0
    boiler_efficiency: float = 0.90
    switch_margin_percent: float = 10.0


@dataclass(frozen=True, slots=True)
class HeatRoom:
    """One room as seen by the fuel comparison."""

    area_id: str
    call: RoomCall
    has_heat_pump: bool


@dataclass(frozen=True, slots=True)
class HeatRouteDecision:
    """The house route for one pass, and the figures the device shows."""

    route: str
    reason: str
    held: bool
    cheaper: str
    forced_by: str
    gas_heat_price: float | None
    electric_heat_price: float | None
    coefficient: float | None
    break_even: float | None
    room_routes: dict[str, str]
    cop_by_room: dict[str, float]
    missing: tuple[str, ...]
    short_rooms: tuple[str, ...]
    frost_applied: float
    capped: bool


def normalise_rating(rating: HeatPumpRating) -> HeatPumpRating:
    """Pull a rating inside the ranges the device offers.

    The rated outdoor temperature stays below the rated indoor temperature.
    The frost band stays inside itself, and its warm edge stays at or below
    the rated outdoor temperature, so the anchor coefficient is not reduced.
    """
    rated_cop = min(max(rating.rated_cop, 1.5), 6.0)
    cap = min(max(rating.cop_cap, 2.0), 8.0)
    if rated_cop > cap:
        cap = rated_cop
    indoor = min(max(rating.rated_indoor_c, 15.0), 30.0)
    outdoor = min(max(rating.rated_outdoor_c, -15.0), 15.0)
    if outdoor >= indoor:
        outdoor = indoor - 0.5
    lower = min(max(rating.frost_lower_c, -20.0), 0.0)
    upper = min(max(rating.frost_upper_c, 0.0), 15.0)
    if upper <= lower:
        upper = min(lower + 0.5, 15.0)
    if upper > outdoor:
        upper = outdoor
    if upper <= lower:
        lower = upper - 0.5
    return HeatPumpRating(
        rated_cop=rated_cop,
        rated_indoor_c=indoor,
        rated_outdoor_c=outdoor,
        cop_cap=cap,
        frost_factor=min(max(rating.frost_factor, 0.70), 1.0),
        frost_lower_c=lower,
        frost_upper_c=upper,
        boiler_efficiency=min(max(rating.boiler_efficiency, 0.70), 0.98),
        switch_margin_percent=min(max(rating.switch_margin_percent, 0.0), 25.0),
    )


def frost_multiplier(outdoor_c: float, rating: HeatPumpRating) -> float:
    """Return 1 outside the frost band, and the frost factor at its midpoint."""
    lower = rating.frost_lower_c
    upper = rating.frost_upper_c
    if upper <= lower or outdoor_c <= lower or outdoor_c >= upper:
        return 1.0
    mid = (lower + upper) / 2.0
    if outdoor_c <= mid:
        weight = (outdoor_c - lower) / (mid - lower)
    else:
        weight = (upper - outdoor_c) / (upper - mid)
    return 1.0 - (1.0 - rating.frost_factor) * weight


def heat_pump_cop(
    outdoor_c: float,
    target_c: float,
    rating: HeatPumpRating,
) -> tuple[float | None, bool]:
    """Scale the rated coefficient to this outdoor temperature and target.

    The result is ``(coefficient, capped)``. The coefficient is None when the
    outdoor temperature is at or above the target, because the lift is not
    positive and the ratio is undefined.
    """
    rating = normalise_rating(rating)
    if outdoor_c >= target_c:
        return None, False
    indoor_k = rating.rated_indoor_c + _KELVIN
    outdoor_k = rating.rated_outdoor_c + _KELVIN
    target_k = target_c + _KELVIN
    live_k = outdoor_c + _KELVIN
    raw = (
        rating.rated_cop
        * (target_k / indoor_k)
        * ((indoor_k - outdoor_k) / (target_k - live_k))
        * frost_multiplier(outdoor_c, rating)
    )
    if raw > rating.cop_cap:
        return rating.cop_cap, True
    return raw, False


def _price(rate: float | None, divisor: float | None) -> float | None:
    if rate is None or divisor is None or divisor <= 0:
        return None
    return rate / divisor


def calls_for_boiler(
    rooms: list[HeatRoom],
    decision: HeatRouteDecision,
    *,
    heat_pumps_on: set[str] | None = None,
) -> list[RoomCall]:
    """Keep an electric room on the boiler until its heat pump is in heat.

    The boiler stays available to the rooms whose splits have not started,
    and drops a room only once that room's split is already heating.
    """
    running = heat_pumps_on or set()
    kept: list[RoomCall] = []
    for room in rooms:
        if (
            decision.room_routes.get(room.area_id) == ROUTE_ELECTRIC
            and room.area_id in running
        ):
            continue
        kept.append(room.call)
    return kept


_AC_MISSING = frozenset({None, "unavailable", "unknown"})
_AC_HOLD_RELEASE = frozenset({"heat", "cool", "heat_cool", "auto"})
_AC_HEATING = frozenset({"heat", "heat_cool", "auto"})


def split_is_heating(mode: str | None) -> bool:
    """Return True when the split is in a mode that can heat the room."""
    return mode in _AC_HEATING


def ac_mode_releases_hold(mode: str | None) -> bool:
    """Return True when the occupant chose a heat or cool mode."""
    return mode in _AC_HOLD_RELEASE


def previous_ac_mode(old_mode: str | None, last_active: str | None) -> str | None:
    """Return the mode the unit left, including across a missing report."""
    if old_mode not in _AC_MISSING and old_mode != "off":
        return old_mode
    if last_active not in _AC_MISSING and last_active != "off":
        return last_active
    return old_mode


def occupant_switched_ac_off(
    *,
    old_mode: str | None,
    new_mode: str | None,
    last_active: str | None,
    commanded_at: float | None,
    now: float,
) -> bool:
    """Return True when this off is the occupant, not this integration.

    A report that passes through unavailable still counts. A restore from no
    previous state does not.
    """
    if new_mode != "off":
        return False
    previous = previous_ac_mode(old_mode, last_active)
    if previous in _AC_MISSING or previous == "off":
        return False
    return not ac_off_was_ours(commanded_at, now)


def split_may_run(
    *,
    ac_assist: bool,
    ac_policy: str,
    held_off: bool,
    already_heating: bool,
) -> bool:
    """Return True when this decision may use the split for heat.

    A split the occupant switched off stays off. A split already heating may
    keep heating. A stopped split starts only when AC assist is on and the
    air-conditioning policy is not ignore.
    """
    if held_off or ac_policy == "ignore":
        return False
    if already_heating:
        return True
    return ac_assist


def ac_off_was_ours(commanded_at: float | None, now: float, window: float = 120.0) -> bool:
    """Return True when this integration has just switched the unit off.

    A later off, or an off with no recent command, is the occupant switching
    the unit off. That unit stays off until the occupant switches it on.
    """
    if commanded_at is None:
        return False
    return 0.0 <= now - commanded_at <= window


def previous_route(decision: HeatRouteDecision | None) -> str | None:
    """Return the route the switch margin may hold, or None.

    A pass with no prices records gas and does not change the actuators, so
    that record must not count as time spent on gas.
    """
    if not isinstance(decision, HeatRouteDecision):
        return None
    if decision.reason == REASON_MISSING:
        return None
    if decision.route in (ROUTE_GAS, ROUTE_ELECTRIC):
        return decision.route
    return None


def choose_heat_route(
    rooms: list[HeatRoom],
    *,
    electricity_rate: float | None,
    gas_rate: float | None,
    outdoor_c: float | None,
    rating: HeatPumpRating,
    previous: str | None,
) -> HeatRouteDecision:
    """Choose gas, electric, or idle for the whole circuit.

    A room within half a degree of its target takes neither source. A short
    room with no heat pump forces the boiler, because one boiler heats every
    short room. A short room whose outdoor temperature is at or above its
    target cannot be priced and forces the boiler too. Prices or the outdoor
    temperature missing also leave the boiler in charge. Otherwise each short
    room is priced at its target, and the dearest of those rooms decides.
    The house changes source only when the other source is cheaper by the
    switch margin.
    """
    rating = normalise_rating(rating)
    missing: list[str] = []
    if electricity_rate is None:
        missing.append("electricity_rate")
    if gas_rate is None:
        missing.append("gas_rate")
    if outdoor_c is None:
        missing.append("outdoor_temperature")

    gas_price = _price(gas_rate, rating.boiler_efficiency)
    break_even = None
    if (
        electricity_rate is not None
        and gas_rate is not None
        and gas_rate > 0
    ):
        break_even = electricity_rate * rating.boiler_efficiency / gas_rate

    frost = 1.0 if outdoor_c is None else frost_multiplier(outdoor_c, rating)
    cop_by_room: dict[str, float] = {}
    capped_by_room: dict[str, bool] = {}
    if outdoor_c is not None:
        for room in rooms:
            if not room.has_heat_pump:
                continue
            cop, was_capped = heat_pump_cop(outdoor_c, room.call.requested, rating)
            if cop is None:
                continue
            cop_by_room[room.area_id] = cop
            capped_by_room[room.area_id] = was_capped

    short = [room for room in rooms if room_needs_heat(room.call)]
    short_ids = tuple(room.area_id for room in short)
    idle_routes = {room.area_id: ROUTE_IDLE for room in rooms}

    def _binding(candidates: list[HeatRoom]) -> tuple[float | None, float | None, bool]:
        """Return the dearest coefficient and its electric price."""
        worst_cop: float | None = None
        worst_price: float | None = None
        worst_area = ""
        for room in candidates:
            cop = cop_by_room.get(room.area_id)
            if cop is None:
                continue
            price = _price(electricity_rate, cop)
            if price is None:
                continue
            if worst_price is None or price > worst_price:
                worst_price = price
                worst_cop = cop
                worst_area = room.area_id
        return worst_cop, worst_price, bool(capped_by_room.get(worst_area))

    pool = short if short else [room for room in rooms if room.has_heat_pump]
    coefficient, electric_price, capped = _binding(pool)

    def _finish(
        route: str,
        reason: str,
        *,
        held: bool,
        cheaper: str,
        forced_by: str,
    ) -> HeatRouteDecision:
        routes = dict(idle_routes)
        for room in short:
            if route == ROUTE_ELECTRIC and room.has_heat_pump:
                routes[room.area_id] = ROUTE_ELECTRIC
            else:
                routes[room.area_id] = ROUTE_GAS
        return HeatRouteDecision(
            route=route,
            reason=reason,
            held=held,
            cheaper=cheaper,
            forced_by=forced_by,
            gas_heat_price=gas_price,
            electric_heat_price=electric_price,
            coefficient=coefficient,
            break_even=break_even,
            room_routes=routes,
            cop_by_room=dict(cop_by_room),
            missing=tuple(missing),
            short_rooms=short_ids,
            frost_applied=frost,
            capped=capped,
        )

    if not short:
        return _finish(ROUTE_IDLE, REASON_IDLE, held=False, cheaper="", forced_by="")

    unpriced = bool(missing) or gas_price is None
    without_pump = [room for room in short if not room.has_heat_pump]
    if unpriced:
        return _finish(ROUTE_GAS, REASON_MISSING, held=False, cheaper="", forced_by="")
    if without_pump:
        return _finish(
            ROUTE_GAS,
            REASON_NO_SPLIT,
            held=False,
            cheaper=ROUTE_GAS,
            forced_by=without_pump[0].area_id,
        )

    # A short room whose lift cannot be priced must not ride along on electricity.
    unpriced_lift = [
        room
        for room in short
        if room.has_heat_pump and room.area_id not in cop_by_room
    ]
    if unpriced_lift or electric_price is None:
        forced = unpriced_lift[0].area_id if unpriced_lift else ""
        return _finish(
            ROUTE_GAS,
            REASON_PRICE,
            held=False,
            cheaper=ROUTE_GAS,
            forced_by=forced,
        )

    chosen = ROUTE_ELECTRIC if electric_price < gas_price else ROUTE_GAS
    margin = rating.switch_margin_percent / 100.0
    held = False
    reason = REASON_PRICE
    route = chosen
    if previous in (ROUTE_GAS, ROUTE_ELECTRIC) and previous != chosen:
        if previous == ROUTE_GAS:
            clears = electric_price < gas_price * (1.0 - margin)
        else:
            clears = gas_price < electric_price * (1.0 - margin)
        if not clears:
            route = previous
            held = True
            reason = REASON_HELD
    return _finish(
        route,
        reason,
        held=held,
        cheaper=chosen,
        forced_by="",
    )


def observe_central_command(
    store: dict[str, Any],
    *,
    mode: str,
    setpoint: float | None,
    old_mode: str | None,
    old_setpoint: float | None,
    next_boundary: datetime | None,
    updated_at: datetime | None = None,
) -> str:
    """Record a central climate update. Return seed, ignore, confirm, inflight, or manual.

    Every room climate observes the same state change. The first call
    classifies it. Later calls for that same update (``updated_at``) return
    that classification and do not change the store, so each room sees a
    manual dial change. A later update is classified again. A manual setpoint
    or mode change holds boiler control until ``next_boundary`` and bumps the
    write generation so an in-flight demand write stops. Current-temperature
    updates that keep the same mode and setpoint are ignored. While a write
    is in flight, the previous reading and a mode change that still carries
    the previous setpoint are not manual. The first observation seeds the
    applied command and does not start a hold. A hold that was loaded from
    storage stays in force.
    """
    signature = (updated_at, mode, setpoint, old_mode, old_setpoint)
    cached = store.get(KEY_LAST_EVENT)
    if (
        updated_at is not None
        and isinstance(cached, tuple)
        and len(cached) == 2
        and cached[0] == signature
    ):
        return str(cached[1])

    kind = _classify_central_command(
        store,
        mode=mode,
        setpoint=setpoint,
        next_boundary=next_boundary,
    )
    if updated_at is not None:
        store[KEY_LAST_EVENT] = (signature, kind)
    return kind


def _classify_central_command(
    store: dict[str, Any],
    *,
    mode: str,
    setpoint: float | None,
    next_boundary: datetime | None,
) -> str:
    current = (mode, setpoint)
    applied = store.get(KEY_APPLIED)
    expected = store.get(KEY_EXPECTED)
    inflight = store.get(KEY_INFLIGHT)

    if applied is None and expected is None:
        store[KEY_APPLIED] = current
        return "seed"

    if expected is not None and commands_match(expected, current):
        store[KEY_APPLIED] = expected
        store[KEY_EXPECTED] = None
        store[KEY_INFLIGHT] = None
        return "confirm"

    if commands_match(applied, current) or (
        inflight is not None and commands_match(inflight, current)
    ):
        return "ignore" if expected is None else "inflight"

    if (
        expected is not None
        and inflight is not None
        and current[0] == expected[0]
        and _setpoint_close(current[1], inflight[1])
    ):
        return "inflight"

    store[KEY_EXPECTED] = None
    store[KEY_INFLIGHT] = None
    store[KEY_APPLIED] = current
    _hold(store, next_boundary)
    _bump_generation(store)
    return "manual"


def _bump_generation(store: dict[str, Any]) -> None:
    current = store.get(KEY_GENERATION, 0)
    store[KEY_GENERATION] = current + 1 if isinstance(current, int) else 1


def _hold(store: dict[str, Any], next_boundary: datetime | None) -> None:
    if next_boundary is not None:
        store[KEY_HOLD_UNTIL] = next_boundary


def hold_active(store: dict[str, Any], now: datetime) -> bool:
    """Return True while a manual central hold has not expired.

    An expired hold is cleared and ``hold_dirty`` is set so the caller can
    persist the clearance.
    """
    expiry = store.get(KEY_HOLD_UNTIL)
    if expiry is None:
        return False
    if now >= expiry:
        store[KEY_HOLD_UNTIL] = None
        store[KEY_HOLD_DIRTY] = True
        return False
    return True


def demand_interrupted(store: dict[str, Any], generation: int, now: datetime) -> bool:
    """Return True when a dial change landed while a boiler write was in flight."""
    current = store.get(KEY_GENERATION, 0)
    if not isinstance(current, int) or current != generation:
        return True
    return hold_active(store, now)
