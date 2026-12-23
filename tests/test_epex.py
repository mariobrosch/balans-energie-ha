"""Dutch day-ahead prices and indicative tariffs."""
from datetime import datetime, timedelta, timezone
from decimal import Decimal
import unittest

from custom_components.balans_energie.epex import parse_prices, query, select

NOW = datetime(2026, 12, 18, 12, 7, tzinfo=timezone.utc)
START = int(NOW.timestamp()) // 900 * 900


class PriceTests(unittest.TestCase):
    def rates(self, take=None, feed=None, spot=None, config=None, source="Balans"):
        values = dict(selected_import=take, indicative_export=feed, import_source=source)
        select(values, {} if spot is None else {START: spot}, NOW, config or {})
        return values

    def test_api(self):
        data = {"unit": "EUR / MWh", "unix_seconds": [0, 900, 1800],
                "price": [None, 0, -21.52]}
        self.assertEqual(parse_prices(data), {900: 0, 1800: Decimal("-0.02152")})
        for change in ({"unit": "EUR/kWh"}, {"price": [0]}, {"price": [0, 1, True]},
                       {"unix_seconds": [0, 901, 1800]}):
            with self.assertRaises(ValueError):
                parse_prices({**data, **change})

    def test_priority(self):
        values = self.rates(0, -1, 2)
        self.assertEqual(values["effective_import"], 0)
        self.assertEqual(values["effective_export"], -1)
        self.assertEqual(values["effective_export_source"], "Tenergy")
        values = self.rates(-1, None, 0, source="Tenergy")
        self.assertEqual(values["effective_import_source"], "Tenergy")
        self.assertEqual(values["effective_export_source"], "EPEX")
        self.assertEqual(values["effective_export"], 0)
        self.assertIsNone(self.rates()["effective_import"])

    def test_adjustments(self):
        values = self.rates(spot=Decimal(".10"), config={
            "import_tax": .1, "import_fee": .02, "import_vat": 21, "export_fee": -.01})
        self.assertEqual(values["effective_import"], Decimal(".2662"))
        self.assertEqual(values["effective_export"], Decimal(".09"))

    def test_amsterdam_dst(self):
        for date, count in (("2026-03-28", 92), ("2026-10-24", 100)):
            now = datetime.fromisoformat(date+"T12:00:00+00:00")
            values = self.rates()
            prices = {int(now.timestamp())+i*900: Decimal(i) for i in range(-100, 200)}
            select(values, prices, now, {})
            self.assertEqual(len(values["epex_forecast"]), count)
            self.assertEqual(len(values["epex_history"]), 96)
            self.assertEqual(len(values["epex_next_24h_prices"]), 96)
            self.assertEqual(query(now)["end"], (now.date()+timedelta(days=1)).isoformat())

    def test_next_24h_uses_available_quarters_across_midnight(self):
        values = self.rates()
        prices = {
            START - 900: Decimal("-2"),
            START: Decimal("0.18"),
            START + 900: Decimal("0.12"),
            START + 95 * 900: Decimal("-0.05"),
            START + 96 * 900: Decimal("-1"),
        }
        select(values, prices, NOW, {})
        self.assertEqual(
            [point["value"] for point in values["epex_next_24h_prices"]],
            ["0.18", "0.12", "-0.05"],
        )
        self.assertEqual(values["epex_next_24h"], Decimal("-0.05"))

        select(values, {START: prices[START]}, NOW, {})
        self.assertEqual(values["epex_forecast"], [])
        self.assertEqual(len(values["epex_next_24h_prices"]), 1)
        self.assertEqual(values["epex_next_24h"], Decimal("0.18"))

    def test_no_carry_forward(self):
        values = self.rates()
        select(values, {START-900: Decimal("0.10")}, NOW, {})
        self.assertIsNone(values["effective_import"])
        self.assertIsNone(values["effective_export"])
        self.assertIsNone(values["epex_tomorrow"])
