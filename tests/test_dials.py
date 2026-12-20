"""Unit tests for extra dials and the w1 weather payload."""

from __future__ import annotations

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
    ha_const.STATE_UNAVAILABLE = "unavailable"
    ha_const.STATE_UNKNOWN = "unknown"
    ha_core = types.ModuleType("homeassistant.core")
    ha_core.HomeAssistant = object
    ha_exc = types.ModuleType("homeassistant.exceptions")
    ha_exc.HomeAssistantError = Exception
    for name, module in {
        "homeassistant": ha,
        "homeassistant.const": ha_const,
        "homeassistant.core": ha_core,
        "homeassistant.exceptions": ha_exc,
    }.items():
        sys.modules.setdefault(name, module)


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
sys.modules.setdefault("abstract_thermostats", pkg)
_load("abstract_thermostats.const", PKG / "const.py")
config_model = _load("abstract_thermostats.config_model", PKG / "config_model.py")
_load("abstract_thermostats.wire_format", PKG / "wire_format.py")
weather = _load("abstract_thermostats.weather", PKG / "weather.py")

ThermostatConfig = config_model.ThermostatConfig
dial_device_ids = config_model.dial_device_ids
split_dial_selection = config_model.split_dial_selection
format_weather_payload = weather.format_weather_payload


def _config(**kwargs: object) -> ThermostatConfig:
    fields = {
        "rooms": (),
        "central_climate": "climate.central_heating",
        "exclude_label": "",
        "limit_trvs_to_central": True,
        "raise_central": False,
        "raise_central_max": 2.0,
        "ac_policy": "ignore",
        "ac_assist": False,
        "ac_assist_gap": 1.0,
        "runaway_guard": False,
        "runaway_guard_tolerance": 1.0,
        "thermostat_device_id": "master",
        "weather_entity": "",
        "outdoor_temperature": "",
        "outdoor_humidity": "",
        "feels_like": "",
    }
    fields.update(kwargs)
    return ThermostatConfig(**fields)


class DialSelectionTests(unittest.TestCase):
    def test_master_stays_first_and_duplicates_drop(self):
        config = _config(extra_dial_device_ids=("master", "screen-2", "screen-2"))
        self.assertEqual(dial_device_ids(config), ("master", "screen-2"))

    def test_split_keeps_master_when_it_remains_selected(self):
        primary, extras = split_dial_selection(
            ["screen-2", "master", "screen-3"], current_primary="master"
        )
        self.assertEqual(primary, "master")
        self.assertEqual(extras, ("screen-2", "screen-3"))

    def test_split_promotes_first_when_master_is_removed(self):
        primary, extras = split_dial_selection(
            ["screen-2", "screen-3"], current_primary="master"
        )
        self.assertEqual(primary, "screen-2")
        self.assertEqual(extras, ("screen-3",))

    def test_empty_selection_keeps_the_current_master(self):
        primary, extras = split_dial_selection((), current_primary="master")
        self.assertEqual(primary, "master")
        self.assertEqual(extras, ())


class WeatherPayloadTests(unittest.TestCase):
    def test_empty_record_is_clear(self):
        self.assertEqual(format_weather_payload(), "w1;")

    def test_record_matches_the_dial_field_order(self):
        payload = format_weather_payload(
            condition="partlycloudy",
            temperature=6.04,
            feels=4.2,
            humidity=81.4,
            wind=12.2,
            wind_unit="km/h",
            high=8,
            low=2.5,
            rain=40,
            precip=1.26,
        )
        self.assertEqual(
            payload,
            "w1;partlycloudy|6.0|4.2|81|12|km/h|8.0|2.5|40|1.3",
        )

    def test_separators_in_condition_are_stripped(self):
        payload = format_weather_payload(condition="rain|storm;now", temperature=1)
        self.assertEqual(payload, "w1;rain storm now|1.0||||||||")


if __name__ == "__main__":
    unittest.main()
