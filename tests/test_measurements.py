"""Sensor history must cover a quarter before it can be used."""
from unittest import TestCase
from custom_components.balans_energie.measurements import INPUTS, build_rows, configured


class MeasurementTests(TestCase):
    def test_six_distinct_inputs_and_missing_data(self):
        config = {k: "sensor."+k for k in INPUTS.values()}
        self.assertTrue(configured(config))
        config["inverter_ac_power"] = config["battery_power"]
        self.assertFalse(configured(config))
        series = {key: [(t,value) for t in range(0, 900, 60)] for key,value in
                  zip(INPUTS, (-1000, -900, 1000, 55, 12, 7))}
        rows = build_rows(series, 0, 1800)
        self.assertEqual(rows[0]["covered"], 900)
        self.assertAlmostEqual(rows[0]["grid_charge"], .225)
        self.assertEqual(rows[0]["soc"], 55)
        self.assertLess(rows[900]["covered"], 90)

    def test_incomplete_quarter_names_the_power_input(self):
        series = {key: [(t, 0) for t in range(0, 900, 60)] for key in INPUTS}
        series["ac"] = [(0, 0), (600, 0), (660, 0), (720, 0), (780, 0), (840, 0)]
        row = build_rows(series, 0, 900)[0]
        self.assertEqual(row["covered"], 390)
        self.assertEqual(row["missing_inputs"], ["ac"])
