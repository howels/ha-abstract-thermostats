"""Boiler-card samples use the same demand rule as the controller."""

from __future__ import annotations

import importlib.util
import sys
import types
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PACKAGE = "custom_components.abstract_thermostats"
PKG_DIR = ROOT / "custom_components" / "abstract_thermostats"
UTC = timezone.utc


def _load(name: str):
    if "custom_components" not in sys.modules:
        parent = types.ModuleType("custom_components")
        parent.__path__ = [str(ROOT / "custom_components")]
        sys.modules["custom_components"] = parent
    package = sys.modules.get(PACKAGE)
    if package is None:
        package = types.ModuleType(PACKAGE)
        package.__path__ = [str(PKG_DIR)]
        package.__package__ = PACKAGE
        sys.modules[PACKAGE] = package
    module_name = f"{PACKAGE}.{name}"
    spec = importlib.util.spec_from_file_location(
        module_name, PKG_DIR / f"{name}.py"
    )
    module = importlib.util.module_from_spec(spec)
    module.__package__ = PACKAGE
    sys.modules[module_name] = module
    assert spec is not None and spec.loader is not None
    spec.loader.exec_module(module)
    return module


history = _load("boiler_history")
HistoryPoint = history.HistoryPoint


def _point(hour: int, mode: str, setpoint: float | None, current: float | None):
    return HistoryPoint(
        at=datetime(2026, 12, 8, hour, tzinfo=UTC),
        mode=mode,
        setpoint=setpoint,
        current=current,
    )


class BoilerSampleTests(unittest.TestCase):
    def test_satisfied_rooms_mark_the_boiler_on_without_demand(self) -> None:
        rooms = [
            [
                _point(0, "heat", 20.5, 22.0),
                _point(2, "heat", 20.5, 19.0),
            ]
        ]
        central = [_point(0, "heat", 21.0, 21.0)]
        samples = history.boiler_samples(
            rooms,
            central,
            start=datetime(2026, 12, 8, 0, tzinfo=UTC),
            end=datetime(2026, 12, 8, 2, tzinfo=UTC),
            step=timedelta(hours=1),
            ceiling=22.0,
        )
        self.assertEqual(samples[0]["demand_mode"], "off")
        self.assertIsNone(samples[0]["demand_setpoint"])
        self.assertEqual(samples[0]["recorded_setpoint"], 21.0)
        self.assertEqual(samples[2]["demand_mode"], "heat")
        self.assertEqual(samples[2]["demand_setpoint"], 20.5)
        self.assertEqual(history.hours_on_without_demand(samples, timedelta(hours=1)), 2.0)

    def test_recorded_off_breaks_the_setpoint_line(self) -> None:
        rooms = [[_point(0, "heat", 20.5, 25.0)]]
        central = [_point(0, "off", 18.0, 18.0)]
        samples = history.boiler_samples(
            rooms,
            central,
            start=datetime(2026, 12, 8, 0, tzinfo=UTC),
            end=datetime(2026, 12, 8, 0, tzinfo=UTC),
            step=timedelta(hours=1),
            ceiling=22.0,
        )
        self.assertEqual(samples[0]["recorded_mode"], "off")
        self.assertIsNone(samples[0]["recorded_setpoint"])
        self.assertEqual(samples[0]["demand_mode"], "off")


if __name__ == "__main__":
    unittest.main()
