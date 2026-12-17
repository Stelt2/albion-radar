from __future__ import annotations

import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from ass_radar.cluster_layout_probe import compare_samples, read_records, select_sample


def layout_event(code: int = 604, **fields: object) -> dict:
    return {"kind": "event", "code": 0, "parameters": {"252": code, **fields}}


def sample(name: str, *events: dict):
    return select_sample(name, [{"zone": {"mapId": "0220"}}, *events], "0220")


class ClusterLayoutProbeTests(unittest.TestCase):
    def test_control_repeats_eliminate_fields_that_change_in_the_same_layout(self):
        a1 = sample("a1", layout_event(**{"0": 1, "1": "control-first", "2": True}))
        a2 = sample("a2", layout_event(**{"0": 1, "1": "control-repeat", "2": True}))
        b = sample("b", layout_event(**{"0": 2, "1": "different", "2": True}))

        report = compare_samples([a1, a2], [b], "0220", None)
        first, second = report["events"]
        self.assertEqual(first["status"], "compared")
        self.assertEqual(
            {item["parameter"]: item["status"] for item in first["parameters"]},
            {0: "candidate", 1: "varies_within_state", 2: "unchanged"},
        )
        self.assertEqual(second["status"], "missing_event_in_sample")
        self.assertNotIn("control-first", json.dumps(report))

    def test_scope_accepts_new_join_and_matches_event_kind_and_exact_slot(self):
        events = [
            {"zone": {"mapId": "0221"}},
            layout_event(**{"0": "instanceslot_00"}),
            {"kind": "response", "code": 0, "parameters": {"253": 41, "0": "0220"}},
            layout_event(**{"0": "instanceslot_00"}),
            {"kind": "response", "code": 0, "parameters": {"253": 2, "8": "0220"}},
            layout_event(**{"0": "instanceslot_02"}),
            {"kind": "response", "code": 0, "parameters": {"253": 604, "0": "instanceslot_00"}},
            layout_event(**{"0": "instanceslot_00", "6": 7}),
        ]
        chosen = select_sample("capture", events, "0220", "instanceslot_00")
        self.assertEqual(chosen.events[604], [{0: "instanceslot_00", 6: 7}])
        self.assertEqual(chosen.events[605], [])
        self.assertEqual(chosen.without_zone, 1)

    def test_order_and_duplicates_do_not_count_as_value_changes(self):
        first = layout_event(605, **{"0": 3})
        second = layout_event(605, **{"0": 4})
        a1 = sample("a1", first, second)
        a2 = sample("a2", second, first, second)
        b = sample("b", first, second)
        result = compare_samples([a1, a2], [b], "0220", None)["events"][1]
        self.assertEqual(result["countsA"], [2, 3])
        self.assertEqual(result["parameters"][0]["status"], "unchanged")

    def test_reads_jsonl_markers_and_typed_event_values(self):
        records = [{"zone": {"mapId": "0220"}}, layout_event(**{"0": "a", "1": None})]
        with TemporaryDirectory() as folder:
            path = Path(folder) / "run.jsonl"
            path.write_text("\n".join(map(json.dumps, records)), encoding="utf-8")
            self.assertEqual(read_records(path), records)

    def test_a_missing_field_is_distinct_from_a_null_value(self):
        a = sample("a", layout_event(605))
        b = sample("b", layout_event(605, **{"0": None}))
        result = compare_samples([a], [b], "0220", None)["events"][1]
        self.assertEqual(result["status"], "single_control")
        self.assertEqual(result["parameters"][0]["status"], "candidate")
        self.assertEqual(result["parameters"][0]["types"], ["NoneType", "missing"])


if __name__ == "__main__":
    unittest.main()
