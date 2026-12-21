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


class QuarterPrices(unittest.TestCase):
    def test_priority(self):
        from custom_components.balans_energie.direct import choose
        evidence = {"plans": [], "prices": {"onbalans_import": "0"}}
        self.assertEqual(choose(None, None, evidence, [.1, -.2])[0], [0, -.2])
        self.assertEqual(choose([.4, None], [.3, .2], evidence, [.1, -.2])[0], [.4, .2])
        protected = {"plans": ["import"], "directions": ["export"]}
        self.assertEqual(choose(None, None, protected, [.1, -.2])[0], [None, None])

    def test_regulation(self):
        from custom_components.balans_energie.tenergy import quarter_estimates
        minutes = range(0, 900, 60)
        series = ({t:t for t in minutes}, {t:t-100 for t in minutes})
        signals = {t:(t == 120, False) for t in minutes}
        def pair():
            return next(quarter_estimates(series, signals, 900))[1]
        self.assertFalse(list(quarter_estimates(series, signals, 899)))
        self.assertEqual(pair(), [120,120])
        signals[60] = (False, True)
        self.assertEqual(pair(), [840,-100])
        signals[120] = (False, False)
        self.assertEqual(pair(), [-40,-40])
        signals.clear()
        self.assertEqual(pair(), [840,740])
