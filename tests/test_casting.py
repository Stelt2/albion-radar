"""Headless tests for the cooldown tracker used by combat casting."""

import unittest

from ass_radar.relay.casting import CastSpec, CooldownTracker


class CooldownTrackerTests(unittest.TestCase):
    def setUp(self) -> None:
        self.now = 100.0
        self.tracker = CooldownTracker(clock=lambda: self.now)
        self.spec = CastSpec("spell_1", "x", cooldown=8.0)

    def test_ability_starts_ready(self) -> None:
        self.assertTrue(self.tracker.is_ready("spell_1"))
        self.assertEqual(self.tracker.remaining("spell_1"), 0.0)

    def test_cast_waits_for_hold_and_cooldown(self) -> None:
        self.tracker.mark_cast(self.spec, hold=0.5)
        self.assertFalse(self.tracker.is_ready("spell_1"))
        self.now = 108.4
        self.assertFalse(self.tracker.is_ready("spell_1"))
        self.now = 108.5
        self.assertTrue(self.tracker.is_ready("spell_1"))

    def test_penalize_never_shortens_the_wait(self) -> None:
        self.tracker.mark_cast(self.spec)
        self.now = 105.0
        self.tracker.penalize("spell_1", 5.0)
        self.assertEqual(self.tracker.remaining("spell_1"), 5.0)
        self.tracker.penalize("spell_1", 1.0)
        self.assertEqual(self.tracker.remaining("spell_1"), 5.0)

    def test_reset_makes_every_ability_ready(self) -> None:
        self.tracker.mark_cast(self.spec)
        self.tracker.reset()
        self.assertTrue(self.tracker.is_ready("spell_1"))


if __name__ == "__main__":
    unittest.main()
