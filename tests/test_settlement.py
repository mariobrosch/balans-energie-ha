from datetime import datetime, timedelta, timezone
from decimal import Decimal
import unittest

from custom_components.balans_energie.settlement import parse, compare, NL


class SettlementTests(unittest.TestCase):
    def report(self, label, count):
        day = datetime.fromisoformat(label).replace(tzinfo=NL)
        start = day.astimezone(timezone.utc)
        html = f'<input name="P90035_PTU_DATE_LOC" value="{day:%d-%m-%Y}">'
        html += '<th id="PRICE_SHORTAGE">EUR/MWh</th><th id="PRICE_SURPLUS">EUR/MWh</th>'
        for i in range(count):
            stamp = (start + timedelta(minutes=i*15)).astimezone(NL)
            html += (f'<tr><td headers="PTU">{i+1}</td><td headers="PERIODE">{stamp:%H:%M}-</td>'
                     '<td headers="PRICE_SHORTAGE">0</td><td headers="PRICE_SURPLUS">-17.5</td></tr>')
        return html

    def test_calendar(self):
        for label, count in (("2026-03-29",92), ("2026-12-19",96), ("2026-10-25",100)):
            html = self.report(label, count)
            prices = parse(html, label)
            self.assertEqual(len(prices), count)
            self.assertEqual(next(iter(prices.values())), (0, Decimal("-0.0175")))
            with self.assertRaises(ValueError):
                parse(html.replace("EUR/MWh", "EUR/kWh"), label)
            with self.assertRaises(ValueError):
                parse(self.report(label, count-1), label)

    def test_partial(self):
        label = "2026-12-21"
        html = self.report(label, 3)
        rows = html.split("<tr>")
        partial = rows[0] + "<tr>" + rows[3]
        self.assertEqual(parse(partial, label, True).keys(), {max(parse(html, label, True))})
        with self.assertRaises(ValueError):
            parse(partial + "<tr>" + rows[3], label, True)

    def test_only_imbalance(self):
        label = "2026-12-19"
        prices = parse(self.report(label,96), label)
        entries = [{"timestamp": stamp.isoformat(), "market_breakdown": {
            "available": True, "include_vat": False,
            "purchases": [{"market": "imbalance", "price_eur_per_kwh": 0},
                          {"market": "afrr", "price_eur_per_kwh": 1}],
            "sales": [{"market": "day_ahead", "price_eur_per_kwh": 2}]}} for stamp in prices]
        data = {"pricing":{"include_vat":False, "include_delivery_cost":False},
                "interval":"day", "period":label, "day_detail":{"intervals":entries}}
        self.assertEqual(compare(prices,data,label), {"tennet_compared":96, "tennet_matched":96})
        entries[0]["market_breakdown"]["purchases"][0]["price_eur_per_kwh"] = 1
        self.assertEqual(compare(prices,data,label)["tennet_matched"], 95)
        entries.pop()
        with self.assertRaises(ValueError):
            compare(prices,data,label)
