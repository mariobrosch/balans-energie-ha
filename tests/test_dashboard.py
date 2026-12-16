import json
import unittest
from decimal import Decimal

from custom_components.balans_energie.dashboard import apply_dashboard_response, parse_quarter_updates

SAMPLE = """{"quarterUpdates":[{"start":1797342300000,"price":{
    "start":1797342300000,"end":1797343200000,"provisional":true,
    "fresh":false,"values":{"onbalans_import":0.09111}
},"activated":false}],"removedQuarters":[]}"""


class DashboardTests(unittest.TestCase):
    def test_observed_update(self):
        quarter, = parse_quarter_updates(SAMPLE)
        self.assertEqual(quarter.start.isoformat(), "2026-12-15T13:45:00+00:00")
        self.assertEqual(quarter.end.isoformat(), "2026-12-15T14:00:00+00:00")
        self.assertEqual(quarter.onbalans_import, Decimal("0.09111"))
        self.assertTrue(quarter.provisional)
        self.assertFalse(quarter.fresh)

    def test_partial_and_negative_updates(self):
        self.assertEqual(parse_quarter_updates('{"quarterUpdates":[]}'), ())
        missing = SAMPLE.replace("onbalans_import", "other")
        self.assertIsNone(parse_quarter_updates(missing)[0].onbalans_import)
        negative = "-0.01234567890123456789"
        self.assertEqual(parse_quarter_updates(SAMPLE.replace("0.09111", negative))[0].onbalans_import,
                         Decimal(negative))

    def test_invalid_data(self):
        for key, value in [("start", 1797343200000), ("end", 1797343200001),
                           ("fresh", 0), ("values", {"onbalans_import": True})]:
            data = json.loads(SAMPLE)
            data["quarterUpdates"][0]["price"][key] = value
            with self.subTest(key=key), self.assertRaises(ValueError):
                parse_quarter_updates(json.dumps(data))

    def test_sparse_snapshot_and_repeated_updates(self):
        start = 1797342300000
        rows = [{"start": start + i * 900000, "end": start + (i + 1) * 900000,
                 "values": {"onbalans_import": 0} if i < 11 else {}}
                for i in range(157)]
        initial = apply_dashboard_response({}, json.dumps({"prices": rows}))
        self.assertEqual(len(initial), 157)
        self.assertEqual(sum(q.onbalans_import is not None for q in initial.values()), 11)
        first = min(initial)
        self.assertIsNone(initial[first].fresh)
        current = apply_dashboard_response(initial, SAMPLE)
        self.assertEqual(current, apply_dashboard_response(current, SAMPLE))
        self.assertEqual(len(current), 157)
        self.assertEqual(current[first].onbalans_import, Decimal("0.09111"))
        self.assertEqual(initial[first].onbalans_import, 0)
        self.assertEqual(apply_dashboard_response(current, '{"prices":[]}'), {})

    def test_unknown_removals_and_ambiguous_responses(self):
        for body in ['{"prices":[],"quarterUpdates":[]}', '{}',
                     '{"quarterUpdates":[],"removedQuarters":[1]}']:
            with self.assertRaises(ValueError):
                apply_dashboard_response({}, body)

    def test_latest_import(self):
        from dataclasses import replace
        from datetime import timedelta
        from custom_components.balans_energie.dashboard import latest_import
        quarter, = parse_quarter_updates(SAMPLE.replace('"fresh"', '"updatedAt":"2026-12-15T13:47:12.973Z","fresh"'))
        self.assertEqual(quarter.updated_at.isoformat(), "2026-12-15T13:47:12.973000+00:00")
        later = replace(quarter, start=quarter.end, end=quarter.end+timedelta(minutes=15))
        missing = replace(later, onbalans_import=None)
        self.assertIsNone(latest_import([later], quarter.start))
        self.assertEqual(latest_import([later, quarter], quarter.start), quarter)
        self.assertEqual(latest_import([missing], later.start, quarter), quarter)
        self.assertEqual(latest_import([later, quarter], later.start), later)
        zero = replace(later, onbalans_import=Decimal(0))
        self.assertEqual(latest_import([zero], later.start, later), zero)
