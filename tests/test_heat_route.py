"""Fuel comparison: price per kilowatt-hour of heat, with a temperature-scaled coefficient."""

from __future__ import annotations

import importlib.util
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
MODULE_PATH = (
    ROOT / "custom_components" / "abstract_thermostats" / "control_logic.py"
)


def _load():
    name = "abstract_thermostats_control_logic_heat_route"
    spec = importlib.util.spec_from_file_location(name, MODULE_PATH)
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    assert spec.loader is not None
    spec.loader.exec_module(module)
    return module


logic = _load()
HeatPumpRating = logic.HeatPumpRating
HeatRoom = logic.HeatRoom
RoomCall = logic.RoomCall
calls_for_boiler = logic.calls_for_boiler
choose_heat_route = logic.choose_heat_route
heat_pump_cop = logic.heat_pump_cop
normalise_rating = logic.normalise_rating
previous_route = logic.previous_route
ac_off_was_ours = logic.ac_off_was_ours
split_may_run = logic.split_may_run
occupant_switched_ac_off = logic.occupant_switched_ac_off
ac_mode_releases_hold = logic.ac_mode_releases_hold
split_is_heating = logic.split_is_heating

ELECTRICITY = 0.280896
GAS = 0.08584


def _room(
    area: str,
    *,
    mode: str = "heat",
    requested: float = 20.0,
    room_temp: float = 18.0,
    has_heat_pump: bool = True,
) -> HeatRoom:
    return HeatRoom(
        area,
        RoomCall(mode=mode, requested=requested, room_temp=room_temp),
        has_heat_pump,
    )


class CoefficientTests(unittest.TestCase):
    def test_anchor_is_unchanged(self) -> None:
        cop, capped = heat_pump_cop(7.0, 20.0, HeatPumpRating())
        self.assertAlmostEqual(cop, 4.0, places=2)
        self.assertFalse(capped)

    def test_mild_weather_hits_the_cap(self) -> None:
        cop, capped = heat_pump_cop(12.0, 20.0, HeatPumpRating())
        self.assertAlmostEqual(cop, 5.5, places=2)
        self.assertTrue(capped)

    def test_target_below_the_anchor_raises_the_coefficient(self) -> None:
        cop, _capped = heat_pump_cop(7.0, 17.0, HeatPumpRating())
        self.assertAlmostEqual(cop, 5.15, places=2)

    def test_frost_is_deepest_at_the_middle_of_the_band(self) -> None:
        at_zero, _ = heat_pump_cop(0.0, 20.0, HeatPumpRating())
        self.assertAlmostEqual(at_zero, 2.21, places=2)
        at_edge, _ = heat_pump_cop(-7.0, 20.0, HeatPumpRating())
        # The band edge applies no frost reduction.
        self.assertGreater(at_edge, 0.0)
        bare, _ = heat_pump_cop(-7.0, 20.0, HeatPumpRating(frost_factor=1.0))
        self.assertAlmostEqual(at_edge, bare, places=2)

    def test_outdoor_at_the_target_is_not_priced(self) -> None:
        cop, capped = heat_pump_cop(20.0, 20.0, HeatPumpRating())
        self.assertIsNone(cop)
        self.assertFalse(capped)

    def test_warm_frost_edge_cannot_reduce_the_anchor(self) -> None:
        rating = normalise_rating(HeatPumpRating(frost_upper_c=12.0))
        self.assertLessEqual(rating.frost_upper_c, rating.rated_outdoor_c)
        cop, _ = heat_pump_cop(7.0, 20.0, rating)
        self.assertAlmostEqual(cop, 4.0, places=2)


class RouteTests(unittest.TestCase):
    def _choose(self, rooms, *, outdoor=7.0, previous=None, electricity=ELECTRICITY, gas=GAS):
        return choose_heat_route(
            rooms,
            electricity_rate=electricity,
            gas_rate=gas,
            outdoor_c=outdoor,
            rating=HeatPumpRating(),
            previous=previous,
        )

    def test_no_short_room_is_idle(self) -> None:
        decision = self._choose([_room("bedroom", room_temp=20.2)])
        self.assertEqual(decision.route, "idle")
        self.assertEqual(decision.room_routes["bedroom"], "idle")

    def test_anchor_conditions_prefer_the_heat_pump(self) -> None:
        decision = self._choose([_room("bedroom")])
        self.assertEqual(decision.route, "electric")
        self.assertAlmostEqual(decision.coefficient, 4.0, places=2)
        self.assertAlmostEqual(decision.gas_heat_price, GAS / 0.90, places=4)
        self.assertLess(decision.electric_heat_price, decision.gas_heat_price)

    def test_a_room_without_a_heat_pump_forces_gas(self) -> None:
        decision = self._choose(
            [
                _room("bedroom"),
                _room("guest", has_heat_pump=False),
            ]
        )
        self.assertEqual(decision.route, "gas")
        self.assertEqual(decision.reason, "no_split")
        self.assertEqual(decision.forced_by, "guest")
        self.assertEqual(decision.room_routes["bedroom"], "gas")
        self.assertEqual(decision.room_routes["guest"], "gas")

    def test_missing_price_stays_on_gas_and_does_not_hold(self) -> None:
        decision = choose_heat_route(
            [_room("bedroom")],
            electricity_rate=None,
            gas_rate=GAS,
            outdoor_c=7.0,
            rating=HeatPumpRating(),
            previous="electric",
        )
        self.assertEqual(decision.route, "gas")
        self.assertEqual(decision.reason, "missing_input")
        self.assertIn("electricity_rate", decision.missing)
        self.assertFalse(decision.held)

    def test_a_small_gap_keeps_the_current_source(self) -> None:
        # At 3.4°C and a 20°C target the two prices differ by about 2%.
        decision = self._choose(
            [_room("bedroom", requested=20.0)],
            outdoor=3.4,
            previous="electric",
        )
        self.assertEqual(decision.cheaper, "gas")
        self.assertEqual(decision.route, "electric")
        self.assertTrue(decision.held)
        self.assertEqual(decision.reason, "held")

    def test_a_cold_target_clears_the_margin(self) -> None:
        decision = self._choose(
            [_room("bedroom", requested=17.0, room_temp=16.0)],
            outdoor=3.4,
            previous="gas",
        )
        self.assertEqual(decision.route, "electric")
        self.assertFalse(decision.held)

    def test_off_mode_does_not_call_either_source(self) -> None:
        decision = self._choose([_room("bedroom", mode="off", room_temp=16.0)])
        self.assertEqual(decision.route, "idle")

    def test_a_room_with_no_lift_forces_gas(self) -> None:
        # 18°C outdoors is below the bedroom target and at the study target.
        decision = self._choose(
            [
                _room("bedroom", requested=20.0),
                _room("study", requested=18.0, room_temp=16.0),
            ],
            outdoor=18.0,
            previous="electric",
        )
        self.assertEqual(decision.route, "gas")
        self.assertEqual(decision.reason, "price")
        self.assertFalse(decision.held)
        self.assertEqual(decision.forced_by, "study")
        self.assertEqual(decision.room_routes["bedroom"], "gas")
        self.assertEqual(decision.room_routes["study"], "gas")

    def test_the_boiler_keeps_a_room_until_its_heat_pump_is_on(self) -> None:
        rooms = [_room("bedroom"), _room("kitchen")]
        decision = self._choose(rooms)
        self.assertEqual(decision.route, "electric")
        held = calls_for_boiler(rooms, decision, heat_pumps_on=set())
        self.assertEqual(len(held), 2)
        one_running = calls_for_boiler(rooms, decision, heat_pumps_on={"bedroom"})
        self.assertEqual(len(one_running), 1)
        self.assertEqual(one_running[0].requested, 20.0)
        released = calls_for_boiler(
            rooms, decision, heat_pumps_on={"bedroom", "kitchen"}
        )
        self.assertEqual(released, [])

    def test_an_off_we_commanded_is_not_a_manual_off(self) -> None:
        self.assertTrue(ac_off_was_ours(100.0, 150.0))
        self.assertTrue(ac_off_was_ours(100.0, 190.0))
        self.assertTrue(ac_off_was_ours(100.0, 220.0))
        self.assertFalse(ac_off_was_ours(100.0, 220.1))
        self.assertFalse(ac_off_was_ours(None, 150.0))
        self.assertFalse(ac_off_was_ours(100.0, 400.0))
        self.assertTrue(
            occupant_switched_ac_off(
                old_mode="unavailable",
                new_mode="off",
                last_active="heat",
                commanded_at=None,
                now=190.0,
            )
        )
        self.assertFalse(
            occupant_switched_ac_off(
                old_mode="unavailable",
                new_mode="off",
                last_active="heat",
                commanded_at=100.0,
                now=190.0,
            )
        )
        self.assertFalse(
            occupant_switched_ac_off(
                old_mode=None,
                new_mode="off",
                last_active=None,
                commanded_at=None,
                now=190.0,
            )
        )
        self.assertFalse(ac_mode_releases_hold("fan_only"))
        self.assertTrue(ac_mode_releases_hold("heat"))
        self.assertTrue(split_is_heating("heat_cool"))
        self.assertFalse(split_is_heating("fan_only"))

    def test_assist_off_does_not_start_a_stopped_split(self) -> None:
        self.assertFalse(
            split_may_run(
                ac_assist=False,
                ac_policy="adjust_running",
                held_off=False,
                already_heating=False,
            )
        )
        self.assertTrue(
            split_may_run(
                ac_assist=False,
                ac_policy="adjust_running",
                held_off=False,
                already_heating=True,
            )
        )
        self.assertTrue(
            split_may_run(
                ac_assist=True,
                ac_policy="adjust_running",
                held_off=False,
                already_heating=False,
            )
        )
        self.assertFalse(
            split_may_run(
                ac_assist=True,
                ac_policy="adjust_running",
                held_off=True,
                already_heating=False,
            )
        )
        self.assertFalse(
            split_may_run(
                ac_assist=True,
                ac_policy="adjust_running",
                held_off=True,
                already_heating=True,
            )
        )
        self.assertFalse(
            split_may_run(
                ac_assist=True,
                ac_policy="ignore",
                held_off=False,
                already_heating=True,
            )
        )

    def test_a_missing_price_does_not_become_the_held_source(self) -> None:
        missing = self._choose([_room("bedroom")], electricity=None)
        self.assertEqual(missing.reason, "missing_input")
        self.assertEqual(missing.route, "gas")
        self.assertIsNone(previous_route(missing))
        held = self._choose([_room("bedroom")], previous="electric")
        self.assertEqual(previous_route(held), "electric")


if __name__ == "__main__":
    unittest.main()
