"""Decisions that stop a room calling for heat once it is already hot."""

from __future__ import annotations

import importlib.util
import sys
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
MODULE_PATH = (
    ROOT
    / "custom_components"
    / "abstract_thermostats"
    / "control_logic.py"
)


def _load():
    name = "abstract_thermostats_control_logic"
    spec = importlib.util.spec_from_file_location(name, MODULE_PATH)
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    assert spec.loader is not None
    spec.loader.exec_module(module)
    return module


logic = _load()
heating_setpoint = logic.heating_setpoint
cooling_setpoint = logic.cooling_setpoint
RoomCall = logic.RoomCall
resolve_central_demand = logic.resolve_central_demand
observe_central_command = logic.observe_central_command
hold_active = logic.hold_active
hold_blocks_demand = logic.hold_blocks_demand
reported_heating_setpoint = logic.reported_heating_setpoint
setpoint_already_applied = logic.setpoint_already_applied
classify_external_sensor = logic.classify_external_sensor
ac_heat_should_stop = logic.ac_heat_should_stop

UTC = timezone.utc


class HeatingSetpointTests(unittest.TestCase):
    def test_study_gap_is_clamped_then_closed(self) -> None:
        # Room 25°C, valve body 19°C, target 20.5°C, heat max 2°C.
        # The old path left the command at 20.5°C and the valve kept heating.
        setpoint, reason = heating_setpoint(20.5, 19.0, 25.0, 2.0, True)
        self.assertLessEqual(setpoint, 18.5)
        self.assertLess(setpoint, 19.0)
        self.assertIn("above target", reason)

    def test_large_cold_valve_is_forced_below_its_own_reading(self) -> None:
        setpoint, _reason = heating_setpoint(20.5, 17.0, 25.0, 2.0, True)
        self.assertEqual(setpoint, 16.5)

    def test_cold_room_still_gets_a_clamped_boost(self) -> None:
        setpoint, reason = heating_setpoint(20.5, 31.7, 18.0, 1.0, True)
        self.assertEqual(setpoint, 21.5)
        self.assertIn("clamped", reason)

    def test_external_sensor_uses_the_room_target(self) -> None:
        setpoint, reason = heating_setpoint(
            20.5, 31.7, 18.0, 1.0, True, external_controls=True
        )
        self.assertEqual(setpoint, 20.5)
        self.assertIn("external sensor", reason)

    def test_small_gap_still_offsets(self) -> None:
        setpoint, reason = heating_setpoint(20.0, 21.0, 19.0, 2.0, True)
        self.assertEqual(setpoint, 22.0)
        self.assertIn("warmer", reason)

    def test_within_half_degree_does_not_force_the_valve_shut(self) -> None:
        setpoint, _reason = heating_setpoint(20.5, 21.0, 20.7, 2.0, True)
        self.assertGreaterEqual(setpoint, 20.5)

    def test_cool_command_stops_when_the_room_is_already_cold(self) -> None:
        # Room already cold, AC sensor still warm: the command must sit at
        # or above that sensor so the unit stops cooling.
        setpoint, reason = cooling_setpoint(21.0, 22.0, 18.0, 2.0, True)
        self.assertGreaterEqual(setpoint, 22.0)
        self.assertIn("below target", reason)


class CentralDemandTests(unittest.TestCase):
    def test_satisfied_house_turns_the_boiler_off(self) -> None:
        mode, setpoint = resolve_central_demand(
            [
                RoomCall("heat", 20.5, 25.0),
                RoomCall("heat", 20.5, 21.5),
                RoomCall("heat", 19.0, 21.0),
            ],
            ceiling=22.0,
        )
        self.assertEqual(mode, "off")
        self.assertIsNone(setpoint)

    def test_short_room_sets_the_boiler_to_its_target(self) -> None:
        mode, setpoint = resolve_central_demand(
            [
                RoomCall("heat", 20.5, 25.0),
                RoomCall("heat", 17.0, 16.0),
            ],
            ceiling=22.0,
        )
        self.assertEqual((mode, setpoint), ("heat", 17.0))

    def test_highest_short_target_wins_and_the_ceiling_holds(self) -> None:
        mode, setpoint = resolve_central_demand(
            [
                RoomCall("heat", 24.0, 18.0),
                RoomCall("heat", 20.5, 19.0),
            ],
            ceiling=22.0,
        )
        self.assertEqual((mode, setpoint), ("heat", 22.0))

    def test_heat_cool_above_target_does_not_demand_heat(self) -> None:
        mode, _setpoint = resolve_central_demand(
            [RoomCall("heat_cool", 20.5, 23.0)],
            ceiling=22.0,
        )
        self.assertEqual(mode, "off")

    def test_off_and_cool_rooms_do_not_demand_heat(self) -> None:
        mode, _setpoint = resolve_central_demand(
            [RoomCall("off", 20.5, 16.0), RoomCall("cool", 20.5, 24.0)],
            ceiling=22.0,
        )
        self.assertEqual(mode, "off")

    def test_unknown_temperature_in_heat_keeps_the_boiler_available(self) -> None:
        mode, setpoint = resolve_central_demand(
            [RoomCall("heat", 20.5, None)],
            ceiling=22.0,
        )
        self.assertEqual((mode, setpoint), ("heat", 20.5))


class CentralHoldTests(unittest.TestCase):
    def test_temperature_tick_does_not_hold(self) -> None:
        store: dict = {}
        first = observe_central_command(
            store,
            mode="heat",
            setpoint=21.0,
            old_mode=None,
            old_setpoint=None,
            next_boundary=datetime(2026, 12, 13, 22, 0, tzinfo=UTC),
        )
        second = observe_central_command(
            store,
            mode="heat",
            setpoint=21.0,
            old_mode="heat",
            old_setpoint=21.0,
            next_boundary=datetime(2026, 12, 13, 22, 0, tzinfo=UTC),
        )
        self.assertEqual(first, "seed")
        self.assertEqual(second, "ignore")
        self.assertNotIn("hold_until", store)

    def test_dial_setpoint_holds_until_the_boundary(self) -> None:
        boundary = datetime(2026, 12, 13, 22, 0, tzinfo=UTC)
        store: dict = {"applied": ("heat", 21.0)}
        kind = observe_central_command(
            store,
            mode="heat",
            setpoint=19.0,
            old_mode="heat",
            old_setpoint=21.0,
            next_boundary=boundary,
        )
        self.assertEqual(kind, "manual")
        self.assertEqual(store["hold_until"], boundary)
        self.assertTrue(hold_active(store, boundary - timedelta(minutes=1)))
        self.assertFalse(hold_active(store, boundary))

    def test_our_write_confirms_and_a_partial_echo_does_not_hold(self) -> None:
        boundary = datetime(2026, 12, 13, 22, 0, tzinfo=UTC)
        store: dict = {
            "applied": ("off", None),
            "expected": ("heat", 20.5),
            "inflight_from": ("off", 21.0),
        }
        partial = observe_central_command(
            store,
            mode="heat",
            setpoint=21.0,
            old_mode="off",
            old_setpoint=21.0,
            next_boundary=boundary,
        )
        self.assertEqual(partial, "inflight")
        self.assertNotIn("hold_until", store)
        confirmed = observe_central_command(
            store,
            mode="heat",
            setpoint=20.5,
            old_mode="heat",
            old_setpoint=21.0,
            next_boundary=boundary,
        )
        self.assertEqual(confirmed, "confirm")
        self.assertIsNone(store["expected"])
        self.assertEqual(store["applied"], ("heat", 20.5))

    def test_every_room_sees_the_same_manual_change(self) -> None:
        boundary = datetime(2026, 12, 13, 22, 0, tzinfo=UTC)
        store: dict = {"applied": ("heat", 21.0)}
        same_update = datetime(2026, 12, 13, 18, 0, tzinfo=UTC)
        kwargs = dict(
            mode="heat",
            setpoint=19.0,
            old_mode="heat",
            old_setpoint=21.0,
            next_boundary=boundary,
            updated_at=same_update,
        )
        first = observe_central_command(store, **kwargs)
        second = observe_central_command(store, **kwargs)
        self.assertEqual(first, "manual")
        self.assertEqual(second, "manual")
        self.assertEqual(store["hold_until"], boundary)
        self.assertEqual(store["generation"], 1)
        later = boundary.replace(hour=20)
        third = observe_central_command(
            store,
            mode="heat",
            setpoint=18.0,
            old_mode="heat",
            old_setpoint=19.0,
            next_boundary=later,
            updated_at=datetime(2026, 12, 13, 19, 0, tzinfo=UTC),
        )
        self.assertEqual(third, "manual")
        self.assertEqual(store["hold_until"], later)
        self.assertEqual(store["generation"], 2)

    def test_first_observation_does_not_start_a_hold(self) -> None:
        boundary = datetime(2026, 12, 13, 22, 0, tzinfo=UTC)
        store: dict = {"hold_until": boundary}
        kind = observe_central_command(
            store,
            mode="heat",
            setpoint=19.0,
            old_mode="heat",
            old_setpoint=21.0,
            next_boundary=datetime(2026, 12, 14, 6, 30, tzinfo=UTC),
            updated_at=datetime(2026, 12, 13, 18, 0, tzinfo=UTC),
        )
        self.assertEqual(kind, "seed")
        self.assertEqual(store["hold_until"], boundary)
        self.assertNotIn("generation", store)

    def test_dial_during_a_write_interrupts_it(self) -> None:
        now = datetime(2026, 12, 13, 12, 0, tzinfo=UTC)
        store: dict = {"generation": 0}
        self.assertFalse(logic.demand_interrupted(store, 0, now))
        store["generation"] = 1
        store["hold_until"] = now + timedelta(hours=2)
        self.assertTrue(logic.demand_interrupted(store, 0, now))


class HoldBlocksDemandTests(unittest.TestCase):
    def test_heat_while_satisfied_does_not_block(self) -> None:
        self.assertFalse(hold_blocks_demand(("heat", 20.5), ("off", None)))

    def test_setpoint_below_a_short_room_does_not_block(self) -> None:
        self.assertFalse(hold_blocks_demand(("heat", 18.0), ("heat", 20.5)))

    def test_boiler_off_does_not_block_a_short_room(self) -> None:
        self.assertFalse(hold_blocks_demand(("off", 20.5), ("heat", 20.5)))

    def test_hotter_than_demand_blocks(self) -> None:
        self.assertTrue(hold_blocks_demand(("heat", 22.0), ("heat", 20.5)))
        self.assertFalse(hold_blocks_demand(("heat", 20.5), ("heat", 20.5)))


class ValveReportTests(unittest.TestCase):
    def test_occupied_setpoint_in_centi_degrees(self) -> None:
        self.assertEqual(reported_heating_setpoint(None, 1900), 19.0)
        self.assertTrue(setpoint_already_applied(19.0, 19.0))
        self.assertFalse(setpoint_already_applied(21.0, 17.0))

    def test_external_sensor_names(self) -> None:
        self.assertEqual(
            classify_external_sensor(
                "switch", "Bedroom back radiator External temperature sensor"
            ),
            "enable",
        )
        self.assertEqual(
            classify_external_sensor(
                "number", "external_temperature_sensor_value"
            ),
            "value",
        )
        self.assertIsNone(
            classify_external_sensor("number", "local_temperature_offset")
        )

    def test_ac_heat_stops_half_a_degree_above_target(self) -> None:
        self.assertTrue(ac_heat_should_stop(21.0, 20.5))
        self.assertFalse(ac_heat_should_stop(20.7, 20.5))
        self.assertFalse(ac_heat_should_stop(None, 20.5))


if __name__ == "__main__":
    unittest.main()
