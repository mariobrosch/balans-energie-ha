"""End-to-end rolling calculation without Recorder, a network or secrets."""
from datetime import datetime
import json
import unittest

from custom_components.balans_energie.battery import calculate
from custom_components.balans_energie.history import NL


def feed(quarters=290):
    anchor = int(datetime(2026, 12, 17, tzinfo=NL).timestamp())
    rows = {}
    for i in range(-96, quarters):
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
    return dict(rows=rows, anchor=anchor, generated=anchor+quarters*900,
                terms=[{"from":"2026-12-15","until":"2027-01-01","fee":0,"multiplier":1}])


class BatteryTests(unittest.TestCase):
    def test_running(self):
        data = feed()
        now = data["generated"]
        result = calculate(data, now)
        self.assertAlmostEqual(result["cycle"], .72)
        self.assertAlmostEqual(result["previous"]["charge_loss_kwh"], 1.2)
        self.assertAlmostEqual(result["previous"]["discharge_loss_kwh"], .96)
        self.assertNotIn("standby_kwh", result)
        self.assertAlmostEqual(result["eta_in"], .9)
        self.assertAlmostEqual(result["eta_out"], .9)
        self.assertAlmostEqual(result["opening_kwh"], 24)
        self.assertEqual(result["quarters"], 2)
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
    def test_independent_prices(self):
        from custom_components.balans_energie.battery import priced_result
        data = feed()
        now = data["generated"]
        cache = {}
        for stamp, item in data["rows"].items():
            item["price"] = [999, 999, "legacy"]
            day = datetime.fromtimestamp(int(stamp), NL).date().isoformat()
            cache.setdefault(day, {"TenneT":{}})["TenneT"][stamp] = [.1,.2]
        r = priced_result(data, now, cache, {})
        self.assertEqual(r["missing_quarters"], 0)
        self.assertAlmostEqual(r["previous"]["result"], 8.64*.2-12*.1)
        self.assertEqual(set(r["price_sources"]), {"TenneT"})
        archive = {}
        r = priced_result(data, now, cache, {}, archive=archive)
        self.assertEqual(len(archive), 3)
        self.assertEqual(r["periods"]["year"]["counts"], {"settlement":290})
        self.assertEqual(r["periods"]["month"]["days"], 4)
        self.assertAlmostEqual(r["periods"]["month"]["result"], sum(x["result"] for x in r["history"]))
        day = cache["2026-12-20"]
        day["Balans"] = day["TenneT"].copy()
        r = priced_result(data, now, cache, {}, archive=archive)
        self.assertEqual(r["periods"]["day"]["counts"], {"final":2})
        self.assertEqual(r["periods"]["year"]["days"], 4)
        del cache["2026-12-20"]
        r = priced_result(data, now, cache, {})
        self.assertEqual(r["missing_quarters"], 2)
        self.assertIsNone(r["periods"]["day"]["result"])
        self.assertEqual(r["periods"]["day"]["counts"], {"missing":2})
        self.assertEqual(r["date"], "2026-12-19")
        self.assertTrue(r["complete"])

    def test_measurement_gap_returns_prior_quarters_and_recovers(self):
        from custom_components.balans_energie.battery import priced_result

        data = feed()
        now = data["generated"]
        gap = now - 900
        original = data["rows"][str(gap)].copy()
        data["input_entities"] = {"ac": "sensor.inverter_power"}
        data["rows"][str(gap)].update(covered=667, missing_inputs=["ac"])
        cache = {}
        for stamp in data["rows"]:
            day = datetime.fromtimestamp(int(stamp), NL).date().isoformat()
            cache.setdefault(day, {"TenneT": {}})["TenneT"][stamp] = [.1, .2]
        report = priced_result(data, now, cache, {})
        self.assertEqual(report["stamp"], gap)
        self.assertEqual(report["quarters"], 1)
        self.assertEqual(report["measurement_gap"], {
            "timestamp": gap, "quarter": datetime.fromtimestamp(gap, NL).isoformat(),
            "meters": ["sensor.inverter_power"],
        })
        data["rows"][str(gap)] = original
        fresh = priced_result(data, now, cache, {})
        self.assertEqual(fresh["stamp"], now)
        self.assertNotIn("measurement_gap", fresh)

    def test_resume_after_measurement_and_price_gaps(self):
        from custom_components.balans_energie.battery import priced_result

        data = feed(310)
        now = data["generated"]
        gap = now - 8 * 900
        unpriced = now - 6 * 900
        data["rows"][str(gap)]["covered"] = 700
        cache = {}
        for stamp in data["rows"]:
            day = datetime.fromtimestamp(int(stamp), NL).date().isoformat()
            if int(stamp) != unpriced:
                cache.setdefault(day, {"TenneT": {}})["TenneT"][stamp] = [.1, .2]
        archive = {}
        result = priced_result(data, now, cache, {}, archive)
        self.assertEqual(result["resumed_at"], datetime.fromtimestamp(unpriced + 1800, NL).isoformat())
        self.assertEqual(result["stamp"], now)
        self.assertEqual(result["quarters"], 4)
        self.assertEqual(result["historical_missing_quarters"], 1)
        self.assertEqual(result["historical_measurement_gap"]["timestamp"], gap)
        self.assertEqual(result["missing_quarters"], 0)
        self.assertNotIn("measurement_gap", result)
        self.assertFalse(result["complete"])
        self.assertEqual(len(archive), 3)

    def test_market_protection(self):
        from custom_components.balans_energie.direct import choose, weighted
        self.assertEqual(choose([0,None],[2,-1],{})[0], [0,-1])
        for evidence in ({"plans":["import"]}, {"directions":["import"]}):
            self.assertEqual(choose(None,[1,-1],evidence)[0], [None,-1])
        self.assertEqual(choose(None,[1,-1],{"plans":["import"],
            "prices":{"day_ahead_import":"0"}})[0], [0,-1])
        self.assertEqual(weighted([{"volume_kwh":3,"price_eur_per_kwh":-1},
                                   {"volume_kwh":1,"price_eur_per_kwh":1}]),-.5)
        with self.assertRaises(ValueError):
            weighted([{"volume_kwh":2,"price_eur_per_kwh":None}])

    def test_calendar_boundary(self):
        from custom_components.balans_energie.battery import periods
        end = int(datetime(2027,1,1,0,15,tzinfo=NL).timestamp())
        rows = {str(end-900):{"quality":"provisional"}}
        archive = {"2026-12-31":{"result":12}}
        days = {"2027-01-01":dict(result=-1,trading=-2,savings=1,reference=False,complete=False)}
        result = periods(days,rows,end,archive)
        self.assertEqual(result["year"]["result"], -1)
        self.assertEqual(result["day"]["counts"], {"provisional":1})
        self.assertFalse(archive)

    def test_contract_start(self):
        from custom_components.balans_energie.battery import priced_result
        data = feed()
        cache = {}
        for stamp in data["rows"]:
            label = datetime.fromtimestamp(int(stamp), NL).date().isoformat()
            cache.setdefault(label, {"Balans":{}})["Balans"][stamp] = [.1,.2]
        r = priced_result(data,data["generated"],cache,{},contract="2026-12-18",
                          provider={"2026-12-18":{"total_buy_eur":1,"total_sell_eur":2}})
        self.assertEqual(r["periods"]["year"]["expected"],3)
        self.assertEqual(r["periods"]["year"]["days"],3)
        self.assertEqual(len(r["trend"]),3)
        self.assertAlmostEqual(r["contract_totals"]["result"],r["trend"][-1][2],4)
        check, = r["checks"]
        self.assertEqual(check["provider_net"],-1)
        self.assertAlmostEqual(check["spent"]-check["released"],check["stock_change"])

    def test_be_all_in_preset(self):
        from decimal import Decimal
        from custom_components.balans_energie.battery import tariffs
        from custom_components.balans_energie.history import day_bounds

        term = {"from":"2025-01-01", "be_all_in":True, "be_net_metering":True}
        prices = [-.10, .20, "history"]
        for date, expected_buy, expected_sell in (
            ("2026-12-31","0.0098481","0.3328481"),
            ("2027-01-01","0.0055042","0.1834710743801652892561983471"),
        ):
            self.assertEqual(tariffs([term],day_bounds(date)[0],prices),
                             (Decimal(expected_buy),Decimal(expected_sell),"history"))
        term["be_net_metering"] = False
        self.assertEqual(tariffs([term],day_bounds("2026-12-31")[0],prices)[1],Decimal(".222"))
        with self.assertRaises(ValueError):
            tariffs([term],day_bounds("2028-01-01")[0],prices)

    def test_monthly_tax_credit_requires_complete_month_to_date(self):
        from custom_components.balans_energie.battery import monthly_tax_credit
        from custom_components.balans_energie.history import day_bounds

        start, _ = day_bounds("2027-01-01")
        typical = {"covered": 900, "grid_charge": 0, "battery_export": 0}
        rows = {
            start - 900: dict(typical, grid_charge=20),
            start: dict(typical, grid_charge=1),
            start + 900: dict(typical, battery_export=.5),
        }
        end = start + 1800
        terms = [{"from": "0001-01-01", "be_all_in": True}]
        self.assertIsNone(monthly_tax_credit(rows, end, terms))
        terms[0]["be_reexport_credit"] = True
        credit = monthly_tax_credit(rows, end, terms)
        self.assertEqual(credit["month"], "2027-01")
        self.assertEqual(credit["kwh"], .55)
        self.assertAlmostEqual(credit["amount"], .55 * .08802 * 1.21)
        rows[start + 900]["battery_export"] = 2
        self.assertEqual(monthly_tax_credit(rows, end, terms)["kwh"], 1)
        rows[start]["covered"] = 600
        self.assertIsNone(monthly_tax_credit(rows, end, terms))
