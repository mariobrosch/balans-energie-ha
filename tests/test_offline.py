import json
import unittest
from datetime import datetime
from custom_components.balans_energie.history import NL, capacity, day_bounds, integrate
from custom_components.balans_energie.mijnbatterij import drafts, simulate


def sample(label="2026-10-25"):
    start, end = day_bounds(label)
    return drafts(label, dict(intervals=[
        dict(start=datetime.fromtimestamp(t, NL).isoformat(), charged=0.25, discharged=0.1,
             **{"import": 0.4, "export": 0.12}, password="not-exported")
        for t in range(start, end, 900)],
        result=-1.755, savings=-0.2, observed_soc=60, cookie="not-exported"))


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

    def test_contract(self):
        for label,n in [("2026-03-29",92),("2026-06-01",96),("2026-10-25",100)]:
            payload = sample(label)
            self.assertNotIn("not-exported",json.dumps(payload))
            daily = payload["/api/results/daily"]
            self.assertEqual(daily["batteryResult"],"-1.76")
            self.assertEqual(len(daily["intervals"]), n)
            self.assertEqual(len(set(row["start"] for row in daily["intervals"])),n)
            for msg in payload.values():
                self.assertTrue(msg["test"] and msg["invalid"])

    def test_restart_errors_and_revisions(self):
        for path,body in sample().items():
            ledger = {}
            for code,expected in [(401,"auth_error"),(403,"auth_error"),(429,"retry_later"),
                                  (500,"retry_later"),(503,"retry_later"),(400,"rejected")]:
                self.assertEqual(simulate(ledger,path,body,.9,code),expected)
                self.assertFalse(ledger)
            self.assertEqual(simulate(ledger,path,body,.9),"new_preview")
            ledger = json.loads(json.dumps(ledger))
            self.assertEqual(simulate(ledger,path,body,.9),"duplicate")
            revised = dict(body,batteryResult="0.50")
            self.assertEqual(simulate(ledger,path,revised,.7),"lower_quality")
            self.assertEqual(simulate(ledger,path,revised,1),"revision_preview")
            with self.assertRaises(ValueError):
                simulate(ledger,path,dict(body,test=False),1)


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
