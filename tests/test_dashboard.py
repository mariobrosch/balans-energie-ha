import json
import unittest
from decimal import Decimal

from custom_components.balans_energie.dashboard import parse_quarter_updates, parse_snapshot

SAMPLE = """{"quarterUpdates":[{"start":1797342300000,"price":{
    "start":1797342300000,"end":1797343200000,"provisional":true,
    "fresh":false,"values":{"onbalans_import":0.09111}
},"activated":false}],"removedQuarters":[]}"""


class DashboardTests(unittest.TestCase):
    def test_observed_update(self):
        quarter, = parse_quarter_updates(json.loads(SAMPLE, parse_float=Decimal))
        self.assertEqual(quarter.start.isoformat(), "2026-12-15T13:45:00+00:00")
        self.assertEqual(quarter.end.isoformat(), "2026-12-15T14:00:00+00:00")
        self.assertEqual(quarter.onbalans_import, Decimal("0.09111"))
        self.assertTrue(quarter.provisional)
        self.assertFalse(quarter.fresh)

    def test_partial_and_negative_updates(self):
        self.assertEqual(parse_quarter_updates({"quarterUpdates": []}), ())
        missing = SAMPLE.replace("onbalans_import", "other")
        self.assertIsNone(parse_quarter_updates(json.loads(missing, parse_float=Decimal))[0].onbalans_import)
        negative = "-0.01234567890123456789"
        self.assertEqual(parse_quarter_updates(json.loads(SAMPLE.replace("0.09111", negative), parse_float=Decimal))[0].onbalans_import,
                         Decimal(negative))

    def test_invalid_data(self):
        for key, value in [("start", 1797343200000), ("end", 1797343200001),
                           ("fresh", 0), ("values", {"onbalans_import": True})]:
            data = json.loads(SAMPLE)
            data["quarterUpdates"][0]["price"][key] = value
            with self.subTest(key=key), self.assertRaises(ValueError):
                parse_quarter_updates(data)

    def test_sparse_snapshot(self):
        start = 1797342300000
        rows = [{"start": start + i * 900000, "end": start + (i + 1) * 900000,
                 "values": {"onbalans_import": 0} if i < 11 else {}}
                for i in range(157)]
        snapshot = parse_snapshot({"prices": rows})
        self.assertEqual(len(snapshot), 157)
        self.assertEqual(sum(q.onbalans_import is not None for q in snapshot), 11)
        self.assertIsNone(snapshot[0].fresh)
        self.assertEqual(parse_snapshot({"prices": []}), ())

    def test_unknown_removals_and_ambiguous_responses(self):
        for data in ({"prices": [], "quarterUpdates": []}, {},
                     {"quarterUpdates": [], "removedQuarters": [1]}):
            with self.subTest(data=data), self.assertRaises(ValueError):
                parse_quarter_updates(data)

    def test_latest_import(self):
        from dataclasses import replace
        from datetime import timedelta
        from custom_components.balans_energie.dashboard import latest_import
        data = json.loads(SAMPLE, parse_float=Decimal)
        data["quarterUpdates"][0]["price"]["updatedAt"] = "2026-12-15T13:47:12.973Z"
        quarter, = parse_quarter_updates(data)
        self.assertEqual(quarter.updated_at.isoformat(), "2026-12-15T13:47:12.973000+00:00")
        later = replace(quarter, start=quarter.end, end=quarter.end+timedelta(minutes=15))
        missing = replace(later, onbalans_import=None)
        self.assertIsNone(latest_import([later], quarter.start))
        self.assertEqual(latest_import([later, quarter], quarter.start), quarter)
        self.assertEqual(latest_import([missing], later.start, quarter), quarter)
        self.assertEqual(latest_import([later, quarter], later.start), later)
        zero = replace(later, onbalans_import=Decimal(0))
        self.assertEqual(latest_import([zero], later.start, later), zero)
