import unittest
from datetime import datetime, timezone
from decimal import Decimal

from custom_components.balans_energie.dashboard import dashboard_values, parse_snapshot
from custom_components.balans_energie.tenergy import combined


class IndicationTests(unittest.TestCase):
    def select(self, value=None, now=1500):
        rows = parse_snapshot({"prices": [{"start": 900000, "end": 1800000,
            "values": {"onbalans_import": value}, "fresh": False}]})
        instant = datetime.fromtimestamp(now, timezone.utc)
        series = ({1020: Decimal("-0.2"), 1080: Decimal("-0.1"), 1560: 1}, {1080: 0})
        return combined(dashboard_values(rows, instant), series, instant)

    def test_priority(self):
        data = self.select(0)
        self.assertEqual(data["selected_import"], 0)
        self.assertEqual(data["import_quality"], "stale")
        self.assertEqual([p["source"] for p in data["selected_history"]], ["Tenergy", "Balans"])

    def test_fallback(self):
        data = self.select()
        self.assertEqual(data["selected_import"], Decimal("-0.1"))
        self.assertEqual(data["indicative_export"], 0)
        self.assertEqual(data["import_quality"], "indicative")
        self.assertEqual(data["import_source"], "Tenergy")

    def test_old_and_future(self):
        self.assertIsNone(self.select(now=1020)["selected_import"])
        self.assertIsNone(self.select(now=1740)["indicative_export"])
        self.assertEqual(self.select(now=1800)["import_quality"], "missing")
