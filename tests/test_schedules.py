"""Unit tests for schedule parse, resolve, and schema helpers."""

from __future__ import annotations

from datetime import datetime
import importlib.util
import sys
import types
from pathlib import Path
import unittest

ROOT = Path(__file__).resolve().parents[1]
PKG = ROOT / "custom_components" / "abstract_thermostats"


def _stub_homeassistant() -> None:
    ha = types.ModuleType("homeassistant")
    ha.__path__ = []
    ha_const = types.ModuleType("homeassistant.const")
    ha_const.Platform = types.SimpleNamespace(
        CLIMATE="climate", SENSOR="sensor", TEXT="text", NUMBER="number"
    )
    ha_core = types.ModuleType("homeassistant.core")
    ha_core.HomeAssistant = object
    ha_core.callback = lambda f: f
    ha_helpers = types.ModuleType("homeassistant.helpers")
    ha_helpers.__path__ = []
    ha_storage = types.ModuleType("homeassistant.helpers.storage")
    ha_storage.Store = object
    ha_util = types.ModuleType("homeassistant.util")
    ha_util.__path__ = []
    ha_dt = types.ModuleType("homeassistant.util.dt")
    ha_dt.now = datetime.now
    ha_dt.parse_datetime = lambda value: datetime.fromisoformat(value)
    ha_dt.DEFAULT_TIME_ZONE = None
    for name, module in {
        "homeassistant": ha,
        "homeassistant.const": ha_const,
        "homeassistant.core": ha_core,
        "homeassistant.helpers": ha_helpers,
        "homeassistant.helpers.storage": ha_storage,
        "homeassistant.util": ha_util,
        "homeassistant.util.dt": ha_dt,
    }.items():
        sys.modules[name] = module


def _load(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    assert spec.loader is not None
    spec.loader.exec_module(module)
    return module


_stub_homeassistant()
pkg = types.ModuleType("abstract_thermostats")
pkg.__path__ = [str(PKG)]
sys.modules["abstract_thermostats"] = pkg
_load("abstract_thermostats.const", PKG / "const.py")
_load("abstract_thermostats.schedules_models", PKG / "schedules_models.py")
schema = _load("abstract_thermostats.schedule_schema", PKG / "schedule_schema.py")
wire = _load("abstract_thermostats.wire_format", PKG / "wire_format.py")
schedules = _load("abstract_thermostats.schedules", PKG / "schedules.py")

RoomSchedule = schedules.RoomSchedule
ScheduleEntry = schedules.ScheduleEntry
active_schedule = schedules.active_schedule
next_entry_boundary = schedules.next_entry_boundary
parse_room_schedule = schedules.parse_room_schedule
parse_room_schedules = schedules.parse_room_schedules
parse_schedule_entry = schedules.parse_schedule_entry
resolve_entry_at = schedules.resolve_entry_at
validate_room_schedules = schema.validate_room_schedules
validate_schedule_entry = schema.validate_schedule_entry
as_bool = schema.as_bool
format_schedule_list = wire.format_schedule_list
sanitize_pipe_semicolon = wire.sanitize_pipe_semicolon
room_targets_key_ok = wire.room_targets_key_ok
SetRoomsRecord = wire.SetRoomsRecord
format_set_rooms = wire.format_set_rooms


class ScheduleParseTests(unittest.TestCase):
    def test_parse_entry_requires_setpoint_unless_off(self):
        self.assertIsNone(parse_schedule_entry({"time": "07:00", "mode": "heat"}))
        off = parse_schedule_entry({"time": "22:00", "mode": "off"})
        self.assertEqual(off.mode, "off")
        self.assertIsNone(off.setpoint)

    def test_parse_entry_rejects_out_of_range_setpoint(self):
        entry, issues = validate_schedule_entry(
            {"time": "07:00", "mode": "heat", "setpoint": 99}
        )
        self.assertIsNone(entry)
        self.assertTrue(any("between" in i.message for i in issues))

    def test_parse_entry_normalises_time_and_mode(self):
        entry = parse_schedule_entry(
            {"time": "7:05", "mode": "heat_cool", "setpoint": "21"}
        )
        self.assertEqual(entry.time, "07:05")
        self.assertEqual(entry.mode, "heat_cool")
        self.assertEqual(entry.setpoint, 21.0)

    def test_string_false_is_not_active(self):
        self.assertFalse(as_bool("false"))
        schedule = parse_room_schedule(
            {
                "id": "a",
                "name": "A",
                "active": "false",
                "entries": [{"time": "06:00", "mode": "off"}],
            }
        )
        self.assertFalse(schedule.active)

    def test_only_one_active_schedule_kept(self):
        items = parse_room_schedules(
            [
                {
                    "id": "a",
                    "name": "A",
                    "active": True,
                    "entries": [{"time": "06:00", "mode": "heat", "setpoint": 20}],
                },
                {
                    "id": "b",
                    "name": "B",
                    "active": True,
                    "entries": [{"time": "08:00", "mode": "off"}],
                },
            ]
        )
        self.assertTrue(items[0].active)
        self.assertFalse(items[1].active)

    def test_strict_write_rejects_bad_entry(self):
        schedules_out, issues = validate_room_schedules(
            [
                {
                    "id": "a",
                    "name": "A",
                    "active": True,
                    "entries": [{"time": "25:00", "mode": "heat", "setpoint": 20}],
                }
            ],
            strict=True,
        )
        self.assertEqual(schedules_out, [])
        self.assertTrue(issues)


class ScheduleResolveTests(unittest.TestCase):
    def setUp(self):
        self.entries = (
            ScheduleEntry("06:30", "heat", 20.5),
            ScheduleEntry("08:00", "heat", 18.5),
            ScheduleEntry("22:00", "off", None),
        )

    def test_resolve_midday(self):
        entry = resolve_entry_at(self.entries, datetime(2026, 3, 8, 12, 0))
        self.assertEqual(entry.time, "08:00")

    def test_resolve_before_first_wraps(self):
        entry = resolve_entry_at(self.entries, datetime(2026, 3, 8, 5, 0))
        self.assertEqual(entry.time, "22:00")

    def test_resolve_exact_boundary(self):
        entry = resolve_entry_at(self.entries, datetime(2026, 3, 8, 6, 30))
        self.assertEqual(entry.time, "06:30")

    def test_next_boundary_same_day(self):
        boundary = next_entry_boundary(self.entries, datetime(2026, 3, 8, 7, 0))
        self.assertEqual(boundary, datetime(2026, 3, 8, 8, 0))

    def test_next_boundary_wraps_tomorrow(self):
        boundary = next_entry_boundary(self.entries, datetime(2026, 3, 8, 22, 30))
        self.assertEqual(boundary, datetime(2026, 3, 9, 6, 30))

    def test_active_schedule_requires_entries(self):
        items = [
            RoomSchedule("a", "A", True, ()),
            RoomSchedule("b", "B", True, self.entries),
        ]
        self.assertEqual(active_schedule(items).id, "b")
        self.assertIsNone(active_schedule([RoomSchedule("a", "A", True, ())]))


class WireFormatTests(unittest.TestCase):
    def test_format_set_rooms_v1_record(self):
        payload = format_set_rooms(
            [
                SetRoomsRecord(
                    area_id="living_room",
                    name="Living room",
                    temperature=20.5,
                    target=21.0,
                    action="idle",
                    icon="sofa",
                    schedule="Weekday",
                )
            ]
        )
        self.assertTrue(payload.startswith("v1;"))
        self.assertIn(
            "living_room|Living room|20.5|21.0|idle|sofa|Weekday",
            payload,
        )

    def test_format_set_rooms_empty_fields(self):
        payload = format_set_rooms(
            [
                SetRoomsRecord(
                    area_id="bedroom",
                    name="Bedroom",
                    temperature=None,
                    target=None,
                    action="off",
                    icon="",
                    schedule="",
                )
            ]
        )
        self.assertEqual(
            payload,
            "v1;bedroom|Bedroom|||off|||||",
        )

    def test_format_set_rooms_appends_mode_hold_and_schedules(self):
        payload = format_set_rooms(
            [
                SetRoomsRecord(
                    area_id="bedroom",
                    name="Bedroom",
                    temperature=19.4,
                    target=19.0,
                    action="idle",
                    icon="bed",
                    schedule="Heating",
                    mode="heat",
                    hold="",
                    schedules="*heat1~Heating,away~Away",
                )
            ]
        )
        self.assertEqual(
            payload,
            "v1;bedroom|Bedroom|19.4|19.0|idle|bed|Heating|heat||*heat1~Heating,away~Away",
        )

    def test_format_schedule_list_marks_active_and_strips_separators(self):
        self.assertEqual(
            format_schedule_list(
                [("abc", "Weekday", False), ("def", "Heating", True)]
            ),
            "abc~Weekday,*def~Heating",
        )
        encoded = format_schedule_list([("a|b", "Hot, Cold", True)])
        self.assertEqual(encoded, "*a b~Hot Cold")
        self.assertNotIn("|", encoded)
        self.assertNotIn(",", encoded)

    def test_format_schedule_list_marks_omitted_past_the_ring(self):
        items = [(str(i), f"Schedule {i}", i == 0) for i in range(8)]
        encoded = format_schedule_list(items)
        self.assertTrue(encoded.endswith(",+2"))
        self.assertEqual(encoded.split(",+")[0].count(","), 5)

    def test_sanitize_strips_separators_and_truncates(self):
        text = sanitize_pipe_semicolon("Week|day;name", max_len=10)
        self.assertNotIn("|", text)
        self.assertNotIn(";", text)
        self.assertLessEqual(len(text), 10)

    def test_room_targets_key_ok(self):
        self.assertTrue(room_targets_key_ok("living_room"))
        self.assertFalse(room_targets_key_ok("a=b"))
        self.assertFalse(room_targets_key_ok("a;b"))


if __name__ == "__main__":
    unittest.main()
