"""Tests for the market watch ring buffer, its dump file and its router hook."""

import tempfile
import unittest
from pathlib import Path

from ass_radar.events import RadarEvent
from ass_radar.mobile_core import MarketWatch, MobileDomainRouter


class MarketWatchTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.dump = Path(self._tmp.name) / "market-dump.log"

    def watch(self, **kwargs: object) -> MarketWatch:
        """Return a watch that never writes the user run log."""
        watch = MarketWatch(
            log=lambda _line: None,
            log_codes=lambda _line: None,
            dump_path=self.dump,
            **kwargs,  # type: ignore[arg-type]
        )
        self.addCleanup(watch.set_enabled, False)
        return watch

    def router(self, watch: MarketWatch) -> MobileDomainRouter:
        return MobileDomainRouter(clock_ms=lambda: 1_000_000, market_watch=watch)

    def dump_text(self) -> str:
        return self.dump.read_text(encoding="utf-8")

    def test_the_switch_off_records_nothing(self) -> None:
        watch = self.watch()
        router = self.router(watch)
        router.dispatch(
            RadarEvent(
                kind="event",
                code=39,
                parameters={
                    0: [1, 2, 3],
                    1: [1, 2, 3],
                    2: [2, 2, 2],
                    3: [0.0, 0.0, 1.0, 1.0, 2.0, 2.0],
                    4: [5, 6, 7],
                },
            )
        )
        self.assertFalse(watch.enabled)
        self.assertEqual(watch.lines(), [])
        self.assertFalse(self.dump.exists())

    def test_the_switch_on_keeps_the_newest_five_hundred(self) -> None:
        watch = self.watch()
        watch.set_enabled(True)
        for index in range(520):
            watch.observe("event", 900 + index, {key: index for key in range(8)})
        lines = watch.lines()
        self.assertEqual(len(lines), 500)
        self.assertTrue(lines[0].startswith("code 920,"))
        self.assertTrue(lines[-1].startswith("code 1419,"))

    def test_an_unknown_long_event_is_marked_unreadable(self) -> None:
        watch = self.watch()
        watch.set_enabled(True)
        line = watch.observe(
            "event", 999, {0: {"type": "Buffer", "data": [0] * 64}}
        )
        self.assertEqual(line, "code 999, 64 bytes, unreadable")

    def test_a_market_shaped_event_keeps_its_readable_part(self) -> None:
        watch = self.watch()
        watch.set_enabled(True)
        line = watch.observe(
            "event",
            701,
            {
                0: [
                    {"item_id": 1, "price": 120, "amount": 5},
                    {"item_id": 2, "price": 90, "amount": 8},
                ]
            },
        )
        self.assertIsNotNone(line)
        self.assertIn("readable", line or "")
        self.assertIn("list of 2 entries", line or "")

    def test_the_counter_keeps_one_line_per_code_with_a_growing_count(self) -> None:
        watch = self.watch()
        watch.set_enabled(True)
        watch.observe("event", 46, {0: 1, 1: 2})
        watch.observe("event", 46, {0: 1, 1: 2, 2: 3})
        watch.observe("event", 46, {0: 1})
        lines = watch.code_lines()
        self.assertEqual(len(lines), 1)
        self.assertIn("count 3", lines[0])
        self.assertIn("params 1-3", lines[0])

    def test_the_hex_is_taken_only_once(self) -> None:
        watch = self.watch()
        watch.set_enabled(True)
        watch.observe("event", 77, {0: {"type": "Buffer", "data": [1, 2, 3]}})
        watch.observe("event", 77, {0: {"type": "Buffer", "data": [9, 9, 9]}})
        line = watch.code_lines()[0]
        self.assertIn("first 01 02 03", line)
        self.assertNotIn("09", line)

    def test_clearing_resets_the_counter_and_logs_once(self) -> None:
        logged: list[str] = []
        watch = MarketWatch(
            log=lambda _line: None,
            log_codes=logged.append,
            dump_path=self.dump,
        )
        self.addCleanup(watch.set_enabled, False)
        watch.set_enabled(True)
        watch.note_packet()
        watch.observe("event", 46, {0: 1})
        watch.clear()
        self.assertEqual(watch.code_lines(), [])
        self.assertEqual(watch.lines(), [])
        self.assertEqual(watch.packet_count(), 0)
        self.assertEqual(len(logged), 2)
        self.assertIn("packets 1", logged[-1])

    def test_a_new_code_writes_one_market_codes_line(self) -> None:
        logged: list[str] = []
        watch = MarketWatch(
            log=lambda _line: None,
            log_codes=logged.append,
            dump_path=self.dump,
        )
        self.addCleanup(watch.set_enabled, False)
        watch.set_enabled(True)
        watch.observe("event", 46, {0: 1})
        watch.observe("event", 46, {0: 1})
        self.assertEqual(len(logged), 1)
        self.assertIn("count 1", logged[0])

    def test_the_summary_does_not_raise_on_a_short_payload(self) -> None:
        watch = self.watch()
        watch.set_enabled(True)
        watch.observe("event", 5, {0: b"\x01"})
        watch.observe("event", 5, None)
        watch.observe("event", 5, {0: {"type": "Buffer", "data": [1]}})
        lines = watch.summary_lines()
        self.assertTrue(lines[0].startswith("packets 0"))
        self.assertEqual(len(lines), 2)

    def test_the_packet_count_grows_only_while_the_watch_is_on(self) -> None:
        watch = self.watch()
        watch.note_packet()
        self.assertEqual(watch.packet_count(), 0)
        watch.set_enabled(True)
        watch.note_packet()
        watch.note_packet()
        self.assertEqual(watch.packet_count(), 2)

    def test_a_list_value_is_written_with_the_first_forty_entries(self) -> None:
        watch = self.watch()
        watch.set_enabled(True)
        watch.observe("event", 46, {0: list(range(50)), 1: "x"})
        watch.set_enabled(False)
        message = [
            line
            for line in self.dump_text().splitlines()
            if "| code 46 |" in line and "first seen" not in line
        ][0]
        self.assertIn("0=[50] 0, 1, 2", message)
        self.assertIn("39", message)
        self.assertNotIn(", 40", message)
        self.assertIn('1="x"', message)

    def test_a_list_of_dicts_shows_its_fields(self) -> None:
        watch = self.watch()
        watch.set_enabled(True)
        watch.observe(
            "response",
            41,
            {0: [{"item_id": 1234, "price": 5000, "amount": 3}]},
        )
        watch.set_enabled(False)
        text = self.dump_text()
        self.assertIn("item_id=1234", text)
        self.assertIn("price=5000", text)
        self.assertIn("amount=3", text)

    def test_a_bytes_value_is_written_as_hex(self) -> None:
        watch = self.watch()
        watch.set_enabled(True)
        watch.observe("event", 47, {0: b"\x01\x02\x03"})
        watch.set_enabled(False)
        self.assertIn("0=01 02 03", self.dump_text())

    def test_a_bad_payload_writes_bad_and_does_not_raise(self) -> None:
        class _BadKey:
            def __str__(self) -> str:
                raise ValueError("bad key")

        watch = self.watch()
        watch.set_enabled(True)
        watch.observe("event", 49, {0: {_BadKey(): 1}})
        watch.set_enabled(False)
        self.assertIn("| bad", self.dump_text())

    def test_the_first_sight_line_is_written_once(self) -> None:
        watch = self.watch()
        watch.set_enabled(True)
        watch.observe("event", 50, {0: 1})
        watch.observe("event", 50, {0: 2})
        watch.set_enabled(False)
        text = self.dump_text()
        self.assertEqual(text.count("code 50 first seen"), 1)
        self.assertIn("params 0", text)
        self.assertIn("sample ", text)

    def test_the_dump_file_closes_when_the_watch_turns_off(self) -> None:
        watch = self.watch()
        watch.set_enabled(True)
        self.assertTrue(watch.dump_open)
        self.assertTrue(self.dump.exists())
        watch.set_enabled(False)
        self.assertFalse(watch.dump_open)

    def test_the_dump_stops_at_the_size_cap(self) -> None:
        watch = self.watch(dump_limit=200)
        watch.set_enabled(True)
        for _index in range(100):
            watch.observe("event", 60, {0: "x" * 50})
        self.assertTrue(watch.dump_stopped)
        self.assertIn("dump stopped at 20 MB", watch.lines())
        self.assertLessEqual(self.dump.stat().st_size, 200)

    def test_save_dump_writes_the_detail_lines(self) -> None:
        watch = self.watch()
        watch.set_enabled(True)
        watch.observe("event", 46, {0: [1, 2, 3], 1: [4, 5, 6]})
        target = Path(self._tmp.name) / "saved.log"
        path = watch.save_dump(target)
        self.assertEqual(path, target)
        self.assertIn("readable", target.read_text(encoding="utf-8"))

    def test_a_bad_payload_does_not_raise(self) -> None:
        watch = self.watch()
        watch.set_enabled(True)
        router = self.router(watch)
        for parameters in (
            None,
            {},
            {"0": None, "1": object()},
            {0: {"type": "Buffer", "data": "not a list"}},
            {0: [None, object(), []], 1: "", 2: 1e309},
            {0: [1, 2], 1: [None], 2: {"price": object()}},
        ):
            router.dispatch(
                RadarEvent(kind="event", code=999, parameters=parameters)  # type: ignore[arg-type]
            )
        self.assertIsInstance(watch.lines(), list)


if __name__ == "__main__":
    unittest.main()
