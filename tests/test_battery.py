"""End-to-end rolling calculation without Recorder, a network or secrets."""
from datetime import datetime
import json
import unittest

from custom_components.balans_energie.battery import calculate
from custom_components.balans_energie.history import NL
from tools.collect_meter_data import prices


def feed():
    anchor = int(datetime(2026, 12, 17, tzinfo=NL).timestamp())
    rows = {}
    for i in range(-96, 290):
        charging = (i // 12) % 2 == 0
        ac, dc = (.25, .225) if charging else (.18, .2)
        n = i + 97
        charged = 12*(n//24) + min(n % 24, 12)
        dis = n - charged
        rows[str(anchor+i*900)] = dict(
            covered=900, ac_in=ac if charging else 0, ac_out=0 if charging else ac,
            dc_in=dc if charging else 0, dc_out=0 if charging else dc,
            charged=charged*.225, discharged=dis*.2,
            soc=50+(charged-dis)*5/12, price=[.1,.2,"estimate"],
            runs=[["in" if charging else "out", ac, ac]],
            grid_in=ac if charging else 0, grid_out=0 if charging else ac,
            grid_charge=ac if charging else 0)
    return dict(rows=rows, anchor=anchor, generated=anchor+290*900,
                terms=[{"from":"2026-12-15","until":"2027-01-01","fee":0,"multiplier":1}])


class BatteryTests(unittest.TestCase):
    def test_running(self):
        data = feed()
        now = data["generated"]
        result = calculate(data, now)
        self.assertAlmostEqual(result["cycle"], .72)
        self.assertAlmostEqual(result["eta_in"], .9)
        self.assertAlmostEqual(result["eta_out"], .9)
        self.assertAlmostEqual(result["opening_kwh"], 24)
        self.assertEqual(result["quarters"], 2)
        self.assertEqual(result["simulated"], 7)
        self.assertFalse(result["uploaded"])
        self.assertAlmostEqual(result["previous"]["result"], 8.64*.2-12*.1)
        self.assertEqual(result, calculate(json.loads(json.dumps(data)), now))
        data["rows"][str(now-900)]["price"][0] = -.1
        revised = calculate(data, now)
        self.assertAlmostEqual(result["cost"]-revised["cost"], .05)
        self.assertEqual(result["result"],revised["result"])

    def test_future_reference(self):
        data = feed()
        data["terms"][0]["until"] = "2026-12-20"
        with self.assertRaises(ValueError):
            calculate(data,data["generated"])
        data["terms"].append(dict(data["terms"][0], **{
            "from": "2026-12-20", "until": None, "reference": True}))
        self.assertTrue(calculate(data,data["generated"])["reference"])

    def test_stale(self):
        data = feed()
        with self.assertRaises(ValueError):
            calculate(data,data["generated"]+3600)
        data["rows"][str(data["generated"]-900)]["covered"]=0
        with self.assertRaises(ValueError):
            calculate(data,data["generated"])

    def test_price_protection(self):
        sample = {"tennet":{"a":{"compleet":True,"rows":{"900000":{"ki":1,"ke":2}}}},
                  "prijzen":{"900000":{"mi":"day_ahead_import","ki":0,
                                       "me":"onbalans_export","ke":-1}}}
        self.assertEqual(prices(sample)[900], [0,2,"estimate"])
        sample["prijzen"]["900000"]["ki"] = None
        self.assertIsNone(prices(sample)[900][0])
