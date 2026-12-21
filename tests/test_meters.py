from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
import unittest

from custom_components.balans_energie.meters import readings


class MeterTests(unittest.TestCase):
    def test_normalization(self):
        now = datetime.now(timezone.utc)
        def state(value, unit, age=0):
            return SimpleNamespace(state=value, attributes={"unit_of_measurement": unit},
                                   last_reported=now-timedelta(seconds=age))
        states = {"power": state("-1.3", "kW"), "energy": state("800", "Wh"),
                  "old": state("42", "%", 601), "bad": state("unknown", "W")}
        config = {"grid_power": "power", "invert_grid_power": True, "grid_export": "energy",
                  "battery_soc": "old", "battery_power": "bad", "solar_power": "energy"}
        self.assertEqual(readings(config, states, now), {"grid_power": 1300, "grid_export": 0.8})
        self.assertEqual(readings({}, states, now), {})
