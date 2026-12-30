"""Indicative import and export tariffs."""
from decimal import Decimal
import unittest

from custom_components.balans_energie.prices import apply_tariffs


class TariffTests(unittest.TestCase):
    def rates(self, take=None, feed=None, config=None, source="Balans"):
        values = dict(selected_import=take, indicative_export=feed, import_source=source)
        apply_tariffs(values, config or {})
        return values

    def test_available_values(self):
        values = self.rates(0, -1, source="Tenergy")
        self.assertEqual(values["effective_import"], 0)
        self.assertEqual(values["effective_export"], -1)
        self.assertEqual(values["effective_import_source"], "Tenergy")
        self.assertEqual(values["effective_export_source"], "Tenergy")

    def test_adjustments(self):
        values = self.rates(Decimal(".10"), Decimal(".10"), config={
            "import_tax": .1, "import_fee": .02, "import_vat": 21, "export_fee": -.01})
        self.assertEqual(values["effective_import"], Decimal(".2662"))
        self.assertEqual(values["effective_export"], Decimal(".09"))

    def test_missing_values(self):
        values = self.rates()
        for direction in ("import", "export"):
            self.assertIsNone(values[f"effective_{direction}"])
            self.assertEqual(values[f"effective_{direction}_source"], "none")
