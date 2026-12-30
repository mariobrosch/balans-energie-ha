import unittest
from custom_components.balans_energie.history import capacity, day_bounds, integrate


class OfflineTests(unittest.TestCase):
    def test_capacity(self):
        points = [(0,0,50)]
        for i in range(8):
            x,y,z = points[-1]
            points.append((x+5,y,z+10) if i%2 else (x,y+4.8,z-10))
        a,b = capacity(points)
        self.assertAlmostEqual(a,50)
        self.assertAlmostEqual(b,48)
        with self.assertRaises(ValueError):
            capacity(points[:3])

    def test_meter_direction_and_gaps(self):
        series = {"dc":[(0,-900),(60,1000)], "ac":[(0,-1000),(60,800)],
                  "grid":[(0,600),(60,-400)]}
        totals, runs = integrate(series,0,180)
        self.assertEqual(totals["covered"],150)
        self.assertEqual([r[0] for r in runs],["in","out"])
        self.assertAlmostEqual(totals["battery_export"],0.01)
        self.assertAlmostEqual(totals["grid_charge"],0.01)

def scenario():
    label = "2026-12-17"
    start, end = day_bounds(label)
    series = {k: [] for k in ("charged", "discharged", "soc", "ac", "dc", "grid")}
    for t in range(start, end+1, 60):
        block = (t-start)//10800
        charging = block % 2 == 0
        if (t-start) % 10800 == 0:
            series["charged"].append((t, 2.7*((block+1)//2)))
            series["discharged"].append((t, 2.4*(block//2)))
            series["soc"].append((t, 50 if charging else 55))
        series["ac"].append((t, -1000 if charging else 720))
        series["dc"].append((t, -900 if charging else 800))
        series["grid"].append((t, 1000 if charging else -360))
    rows = {str(t): {"buy": .10, "sell": .20, "import": .25, "export": 0,
                     "charged": .225, "discharged": .2} for t in range(start, end, 900)}
    return {"series": series, "public": {}, "days": {label: rows}, "valid_from": label,
            "valid_until": "2026-12-18", "multiplier": 1, "fee": 0}


class AccountingTests(unittest.TestCase):
    def test_round_trip(self):
        from custom_components.balans_energie.history import replay
        data = scenario()
        r = replay(data, opening_rate=.125)
        self.assertAlmostEqual(r["calibration"]["cycle"], .72)
        self.assertAlmostEqual(r["opening_kwh"], 24)
        day = r["days"]["2026-12-17"]
        self.assertAlmostEqual(day["stock_kwh"], 24)
        self.assertAlmostEqual(day["stock_cost"], 3)
        self.assertAlmostEqual(day["result"], 4.32*.3 - 1.2)
        self.assertAlmostEqual(day["trading"]+day["savings"], day["result"])
        self.assertEqual(r, replay(data, opening_rate=.125))
        rows = data["days"]["2026-12-17"]
        rows[min(rows)]["buy"] = -.10
        changed = replay(data, opening_rate=.125)["days"]["2026-12-17"]
        self.assertGreater(changed["result"], day["result"])
        self.assertLess(changed["stock_cost"], day["stock_cost"])

    def test_fail_closed(self):
        from custom_components.balans_energie.history import replay
        data = scenario()
        with self.assertRaises(ValueError):
            replay(data)
        data["days"]["2026-12-17"].popitem()
        with self.assertRaises(ValueError):
            replay(data, opening_rate=.1)
        data = scenario()
        del data["series"]["ac"][1:25]
        with self.assertRaises(ValueError):
            replay(data, opening_rate=.1)
