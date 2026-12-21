from datetime import date
from decimal import Decimal
import unittest

from custom_components.balans_energie.results import provider_results


class ResultTests(unittest.TestCase):
    def setUp(self):
        self.payload = {
            "interval": "month", "period": "2026-12", "timezone": "Europe/Amsterdam",
            "pricing": {"include_vat": True, "include_delivery_cost": True},
            "range_end": "2026-12-20T00:00:00+01:00", "granularity": "day",
            "series": [{"date": "2026-12-19", "status": "complete", "savings_vs_fixed_eur": 0},
                       {"date": "2026-12-17", "status": "complete"},
                       {"date": "2026-12-20", "status": "pending"}],
            "totals": {"savings_vs_fixed_eur": Decimal("-0.55"), "total_buy_eur": None},
        }

    def parse(self):
        return provider_results(self.payload, "month", "2026-12", date(2026, 12, 21))

    def test_partial(self):
        values = self.parse()
        self.assertEqual(values["provider_day"]["period"], "2026-12-19")
        self.assertEqual(values["provider_day"]["savings_vs_fixed_eur"], 0)
        self.assertEqual(values["provider_month"]["completed_rows"], 2)
        self.assertNotIn("total_buy_eur", values["provider_month"])
        self.assertEqual(values["provider_month"]["savings_vs_fixed_eur"], Decimal("-0.55"))

    def test_bad_period(self):
        for key, bad in [("period", "2026-11"), ("series", self.payload["series"] * 2),
                         ("totals", {"total_buy_eur": True}), ("pricing", {"include_vat": False})]:
            with self.subTest(key=key):
                original = self.payload[key]
                self.payload[key] = bad
                with self.assertRaises(ValueError):
                    self.parse()
                self.payload[key] = original

    def test_year(self):
        self.payload.update(interval="year", period="2026", granularity="month",
                            series=[{"month": "2026-12", "status": "complete"}])
        result = provider_results(self.payload, "year", "2026", date(2026, 12, 21))
        self.assertEqual(result["provider_year"]["completed_rows"], 1)

    def test_empty(self):
        self.payload["series"] = []
        self.assertFalse(self.parse())

    def test_day_audit(self):
        from datetime import datetime, timedelta, timezone
        from custom_components.balans_energie.results import day_audit
        start = datetime(2026, 12, 18, 23, tzinfo=timezone.utc)
        rows = [{"timestamp": (start + timedelta(minutes=15*i)).isoformat(),
                 "end_timestamp": (start + timedelta(minutes=15*(i+1))).isoformat(),
                 "import_cost_eur": Decimal("-0.01"), "export_revenue_eur": 0,
                 "afrr_import_kwh": int(i == 2), "afrr_export_kwh": 0}
                for i in reversed(range(96))]
        data = dict(self.payload, period="2026-12-19", interval="day",
                    series=self.payload["series"][:1], day_detail={"intervals": rows},
                    totals={"total_buy_eur": Decimal("-0.96"), "total_sell_eur": 0})
        audit = day_audit(data, data["period"])
        self.assertTrue(audit["amounts_match"])
        self.assertEqual(audit["afrr_import_quarters"], 1)
        rows[0] = rows[1]
        with self.assertRaises(ValueError):
            day_audit(data, data["period"])
