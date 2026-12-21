"""Sanitized empty discovery and simulated direction/revision cases."""
from datetime import datetime, timedelta, timezone
from decimal import Decimal
import unittest
from zoneinfo import ZoneInfo

from custom_components.balans_energie.market import observations, select
from custom_components.balans_energie.dashboard import parse_snapshot

START = 1797874200000
NOW = datetime.fromtimestamp(START // 1000 + 240, timezone.utc)


def sample(active=(), planned=(), fields=None):
    interval = {"start": START, "end": START + 900000}
    return {
        "prices": [{**interval, "values": fields or {}, "fresh": False, "provisional": True}],
        "generatedAt": START + 240000, "afrrAvailable": True,
        "afrrDiscovery": [{"start": START, "directions": list(active),
                           "observedUntil": START + 240000, "complete": True}],
        "dayAheadPlans": [{**interval, "direction": d} for d in planned],
        "dayAheadUnavailableWindows": [],
    }


def evaluate(data, now=NOW):
    parse_snapshot(data)
    t = START // 1000 + 180
    return select(observations(data), now, ({t: 0, t + 120: 15}, {t: -2}), Decimal("0.04"))


class MarketTests(unittest.TestCase):
    def test_sides(self):
        for active, expected in [((), (0, -2)), (("import",), (-2, -2)),
                                 (("export",), (0, 0)), (("import", "export"), (-2, 0))]:
            result = evaluate(sample(active))
            self.assertEqual(tuple(result["estimates"][d][0] for d in ("import", "export")), expected)

    def test_mixed(self):
        self.assertEqual(evaluate(sample(planned=["import"]))["estimates"]["import"][1], "EPEX")
        for active, planned, fields in [
            (["import"], ["import"], {}), ([], ["import"], {"day_ahead_import": 0}),
            ([], ["export"], {}), (["export"], ["export"], {})]:
            self.assertNotIn(planned[0], evaluate(sample(active, planned, fields))["estimates"])

    def test_coverage(self):
        for key in ("afrrAvailable", "afrrDiscovery", "dayAheadPlans", "generatedAt"):
            data = sample()
            del data[key]
            self.assertIsNone(evaluate(data)["market_mode"])
            self.assertFalse(evaluate(data)["estimates"])
        for change in ({"complete": False}, {"directions": None}, {"observedUntil": 0}):
            data = sample()
            data["afrrDiscovery"][0].update(change)
            self.assertFalse(evaluate(data)["estimates"])

    def test_discovery_before_price_row(self):
        data = sample(["export"])
        data["prices"] = [{"start": START-900000, "end": START}]
        result = evaluate(data)
        self.assertEqual(result["market_mode"], "afrr_export")
        self.assertEqual(result["raw"], {})

    def test_unordered_and_expired(self):
        data = sample(["export"])
        data["prices"].append({"start": START-900000, "end": START, "values": {"afrr_import": 1}})
        self.assertEqual(evaluate(data)["market_mode"], "afrr_export")
        for seconds in (181, 660, -241):
            self.assertFalse(evaluate(data, NOW+timedelta(seconds=seconds))["estimates"])

    def test_revision_and_restart(self):
        for price in (-15, 0, 15, None, False):
            result = evaluate(sample(fields={"onbalans_export": price}))
            self.assertEqual(result["raw"], {"onbalans_export": price} if type(price) is int else {})
        self.assertFalse(select((None, {}), NOW, ({}, {}), None)["estimates"])

    def test_dst(self):
        for month, day, count in [(3, 29, 92), (6, 1, 96), (10, 25, 100)]:
            midnight = datetime(2026, month, day, tzinfo=ZoneInfo("Europe/Amsterdam"))
            starts = range(int(midnight.timestamp()), int((midnight+timedelta(days=1)).timestamp()), 900)
            data = {"prices": [{"start": t*1000, "end": t*1000+900000} for t in starts]}
            self.assertEqual(len(parse_snapshot(data)), count)
            self.assertEqual(len(observations(data)[1]), count)

    def test_capture_before_close(self):
        import json
        from custom_components.balans_energie.market import archive, archive_summary
        data = sample(fields={"onbalans_import": Decimal("-0.05")})
        data.pop("afrrDiscovery")
        history = archive({}, observations(data), NOW)
        self.assertEqual(archive_summary(history)["covered_quarters"], 0)
        self.assertTrue(history[str(START)]["pending"])
        data = sample(fields={"onbalans_export": 0})
        data["generatedAt"] = START + 900000
        data["afrrDiscovery"][0]["observedUntil"] = data["generatedAt"]
        now = NOW + timedelta(hours=1)
        history = archive(json.loads(json.dumps(history)), observations(data), now)
        self.assertEqual(archive_summary(history)["covered_quarters"], 1)
        row = history[str(START)]["evidence"]
        self.assertEqual(row["prices"], {"onbalans_import": "-0.05", "onbalans_export": "0"})
        data["generatedAt"] += 1
        data["prices"][0]["values"] = {"onbalans_import": Decimal("0.12")}
        changed = archive(history, observations(data), now)
        self.assertEqual(changed[str(START)]["evidence"]["prices"]["onbalans_import"], "0.12")

    def test_closed_discovery_revision(self):
        from custom_components.balans_energie.market import archive, archive_summary
        data = sample(["export"])
        end = START + 900000
        now = NOW + timedelta(hours=1)
        self.assertFalse(archive({}, observations(data), now))
        data["generatedAt"] = end
        data["afrrDiscovery"][0]["observedUntil"] = end
        first = observations(data)
        history = archive({}, first, now)
        self.assertEqual(archive_summary(history)["afrr_quarters"], 1)
        data["generatedAt"] += 1
        data["afrrDiscovery"][0]["directions"] = []
        changed = archive(history, observations(data), now)
        self.assertEqual(changed[str(START)]["revisions"], 1)
        self.assertEqual(archive_summary(changed)["afrr_quarters"], 0)
        self.assertEqual(archive(changed, first, now), changed)
        self.assertFalse(archive(changed, first, now + timedelta(days=91)))
