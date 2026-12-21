from datetime import date
from decimal import Decimal as D
import unittest

from custom_components.balans_energie.finance import Flow, Stock, Tariff, account, components


def segment(*numbers):
    return Flow(*map(D, numbers))


class FinanceTests(unittest.TestCase):
    def test_inventory(self):
        charge = account(Stock(D(0), D(0)), segment(3, 0, 3, 1, 5, 0),
                         D(".20"), D(".10"), D(".8"), D(".9"))
        self.assertEqual(charge["result"], 0)
        self.assertEqual(charge["foregone_export"], D(".2"))
        self.assertEqual(charge["loss"], 1)
        self.assertEqual(charge["stock"], Stock(D(4), D(".8")))
        out = account(charge["stock"], segment(0, "0.8", 0, 1, 0, "1.8"),
                      D(".4"), D(".3"), D(".8"), D(".9"))
        self.assertEqual(out["stock"], Stock(D(2), D(".4")))
        self.assertEqual(out["result"], D(".24"))
        self.assertEqual(out["savings"] + out["trading"], out["result"])
        self.assertEqual(out["loss"], D(".2"))

    def test_negative_and_missing(self):
        stock = Stock(D(0), D(0))
        for price in (D("-.1"), D("0"), D("1.2")):
            charged = account(stock, segment(1,0,0,0,1,0), price, None, D(1), D(1))
            self.assertEqual(charged["stock"].cost, price)
        for flow in (segment(1,0,0,0,1,0), segment(0,1,0,0,0,1),
                     segment(1,1,0,0,0,0), segment(0,0,0,1,0,0)):
            self.assertIsNone(account(stock, flow, None, D(1), D(1), D(1)))

    def test_tariff_boundary(self):
        rates = [Tariff(date(2026,1,1), date(2027,1,1), D(".01"), D(".02"), D(".03"), D(10))]
        self.assertEqual(components(date(2026,12,31), D(".14"), rates)["effective"], D(".22"))
        self.assertIsNone(components(date(2027,1,1), D(".14"), rates))
        self.assertIsNone(components(date(2026,12,31), D(".14"), rates*2))
