"""Headless tests for the LT press at an attacked node in ``RadarGui``.

These tests do not open a Tk window and do not send gamepad input to Windows.
They build a ``RadarGui`` without ``__init__`` and drive
``_update_dismount_ability`` with fake snapshots.
"""

import time
import unittest
from types import SimpleNamespace

from ass_radar.relay.gui import RadarGui

from test_gather_flow import FakeGamepad, TARGET, make_gui, snapshot


NODE = dict(TARGET)
NEXT_NODE = {"id": 5, "type": "log", "tier": 5, "x": 12.0, "y": 10.0}
MOB = {"id": 41, "type": "mob:1", "x": 12.0, "y": 10.0, "health": 90.0}


class AbilityPad(FakeGamepad):
    """A fake pad that also records the LT press."""

    def press_left_trigger(self) -> None:
        self.calls.append(("lt",))


def node_snapshot(node=NODE, mounted=False, under_attack=False):
    data = snapshot([node], under_attack=under_attack)
    data["localPlayer"]["id"] = 7
    data["localPlayer"]["mounted"] = mounted
    data["localPlayer"]["health"] = 900.0
    data["localPlayer"]["maxHealth"] = 1000.0
    data["mobs"] = [MOB]
    return data


def ability_gui(dismount: float = 5.0, ability: float = 0.0, enabled: bool = True) -> RadarGui:
    gui = make_gui()
    gui._virtual_gamepad = AbilityPad()
    gui._player_alert_range = SimpleNamespace(get=lambda: 60.0)
    gui._dismount_ability_enabled = SimpleNamespace(get=lambda: enabled)
    gui._dismount_cooldown = SimpleNamespace(get=lambda: str(dismount))
    gui._ability_cooldown = SimpleNamespace(get=lambda: str(ability))
    gui._fight_active = False
    gui._mount_returning = False
    return gui


def logged(gui: RadarGui) -> list[str]:
    """Collect every run log line that the test writes, instead of a file."""
    lines: list[str] = []

    def record(action: str, detail: str = "") -> None:
        lines.append(f"{action}: {detail}" if detail else action)

    gui._debug_log_enabled = SimpleNamespace(get=lambda: True)
    gui._log = record
    return lines


def arrive(gui: RadarGui, node=NODE, *, mounted: bool = False) -> dict:
    """Start a gather at ``node``, as the arrival at the node does."""
    data = node_snapshot(node=node, mounted=mounted)
    gui._latest_snapshot = data
    gui._begin_gathering(data, node)
    return data


class DismountAbilityTests(unittest.TestCase):
    def test_press_at_an_attacked_node_after_the_cooldown(self) -> None:
        gui = ability_gui()
        arrive(gui)
        gui._fight_active = True
        # The dismount cooldown is not over: no press yet.
        self.assertFalse(gui._update_dismount_ability(node_snapshot()))
        self.assertEqual(gui._virtual_gamepad.count("lt"), 0)
        gui._ability_ready_at = time.monotonic() - 0.1
        self.assertTrue(gui._update_dismount_ability(node_snapshot()))
        self.assertEqual(gui._virtual_gamepad.count("lt"), 1)
        self.assertIn("pressing LT", gui._status_override or "")

    def test_no_press_at_a_node_without_attack(self) -> None:
        gui = ability_gui()
        arrive(gui)
        gui._fight_active = False
        gui._ability_ready_at = time.monotonic() - 0.1
        self.assertFalse(gui._update_dismount_ability(node_snapshot()))
        self.assertEqual(gui._virtual_gamepad.count("lt"), 0)
        self.assertFalse(gui._ability_attacked)

    def test_no_second_press_at_the_same_node(self) -> None:
        gui = ability_gui()
        arrive(gui)
        gui._fight_active = True
        gui._ability_ready_at = time.monotonic() - 0.1
        gui._update_dismount_ability(node_snapshot())
        gui._ability_ready_at = time.monotonic() - 0.1
        self.assertFalse(gui._update_dismount_ability(node_snapshot()))
        self.assertEqual(gui._virtual_gamepad.count("lt"), 1)

    def test_a_new_node_presses_again(self) -> None:
        gui = ability_gui()
        arrive(gui)
        gui._fight_active = True
        gui._ability_ready_at = time.monotonic() - 0.1
        gui._update_dismount_ability(node_snapshot())
        gui._start_post_gather()
        arrive(gui, NEXT_NODE)
        gui._fight_active = True
        gui._ability_ready_at = time.monotonic() - 0.1
        self.assertTrue(gui._update_dismount_ability(node_snapshot(NEXT_NODE)))
        self.assertEqual(gui._virtual_gamepad.count("lt"), 2)

    def test_ability_cooldown_blocks_an_early_press(self) -> None:
        gui = ability_gui(ability=30.0)
        arrive(gui)
        gui._fight_active = True
        gui._ability_ready_at = time.monotonic() - 0.1
        gui._update_dismount_ability(node_snapshot())
        gui._start_post_gather()
        arrive(gui, NEXT_NODE)
        gui._fight_active = True
        gui._ability_ready_at = time.monotonic() - 0.1
        self.assertFalse(gui._update_dismount_ability(node_snapshot(NEXT_NODE)))
        self.assertEqual(gui._virtual_gamepad.count("lt"), 1)
        # 0 means no limit: every attacked node gets its press.
        gui._ability_cooldown = SimpleNamespace(get=lambda: "0.0")
        self.assertTrue(gui._update_dismount_ability(node_snapshot(NEXT_NODE)))
        self.assertEqual(gui._virtual_gamepad.count("lt"), 2)

    def test_press_is_cancelled_when_the_node_is_left_early(self) -> None:
        gui = ability_gui()
        arrive(gui)
        gui._fight_active = True
        gui._update_dismount_ability(node_snapshot())
        # The node ends before the cooldown: the press and its state go.
        gui._start_post_gather()
        self.assertIsNone(gui._ability_node_id)
        self.assertFalse(gui._ability_attacked)
        arrive(gui, NEXT_NODE)
        gui._fight_active = True
        # No late press at the new node: its own dismount cooldown is running.
        self.assertFalse(gui._update_dismount_ability(node_snapshot(NEXT_NODE)))
        self.assertEqual(gui._virtual_gamepad.count("lt"), 0)

    def test_press_at_an_attacked_node_while_the_feed_says_mounted(self) -> None:
        # A character keeps its mount while it gathers, so a real feed says
        # mounted at the node. The LT press is the dismount and must still run.
        gui = ability_gui()
        arrive(gui, mounted=True)
        gui._fight_active = True
        data = node_snapshot(mounted=True)
        self.assertFalse(gui._update_dismount_ability(data))
        self.assertEqual(gui._virtual_gamepad.count("lt"), 0)
        self.assertEqual(gui._ability_node_id, NODE["id"])
        # The dismount cooldown passes: the press runs.
        gui._ability_ready_at = time.monotonic() - 0.1
        self.assertTrue(gui._update_dismount_ability(data))
        self.assertEqual(gui._virtual_gamepad.count("lt"), 1)
        self.assertIn("pressing LT", gui._status_override or "")

    def test_the_mount_flag_keeps_the_node_press(self) -> None:
        gui = ability_gui()
        gui._last_mounted = True
        gui._combat_pause_active = False
        gui._combat_ended_at = None
        arrive(gui, mounted=True)
        gui._update_mount(node_snapshot(mounted=True))
        self.assertEqual(gui._ability_node_id, NODE["id"])
        gui._fight_active = True
        gui._ability_ready_at = time.monotonic() - 0.1
        self.assertTrue(gui._update_dismount_ability(node_snapshot(mounted=True)))
        self.assertEqual(gui._virtual_gamepad.count("lt"), 1)

    def test_press_waits_two_seconds_before_any_other_key(self) -> None:
        gui = ability_gui()
        arrive(gui)
        gui._fight_active = True
        gui._ability_ready_at = time.monotonic() - 0.1
        self.assertTrue(gui._update_dismount_ability(node_snapshot()))
        remaining = gui._ability_hold_until - time.monotonic()
        self.assertGreater(remaining, 1.5)
        self.assertLessEqual(remaining, 2.1)
        self.assertTrue(gui._ability_holding())
        # The hold blocks the arrival gather press.
        bumper_calls = gui._virtual_gamepad.count("bumper")
        gui._press_gather_after_arrival(dict(NODE))
        self.assertEqual(gui._virtual_gamepad.count("bumper"), bumper_calls)
        # After the 2 s, the hold ends and the gather can go on.
        gui._ability_hold_until = time.monotonic() - 0.1
        self.assertFalse(gui._ability_holding())
        self.assertIsNone(gui._ability_hold_until)

    def test_switch_off_sends_nothing(self) -> None:
        gui = ability_gui(enabled=False)
        arrive(gui)
        gui._fight_active = True
        gui._ability_ready_at = time.monotonic() - 0.1
        self.assertFalse(gui._update_dismount_ability(node_snapshot()))
        self.assertEqual(gui._virtual_gamepad.count("lt"), 0)


class DismountAbilityLogTests(unittest.TestCase):
    def test_each_skip_reason_is_written_to_the_run_log(self) -> None:
        # The switch is off.
        gui = ability_gui(enabled=False)
        lines = logged(gui)
        arrive(gui)
        gui._fight_active = True
        gui._update_dismount_ability(node_snapshot())
        self.assertTrue(any("LT skip: switch off" in line for line in lines), lines)

        # The phase is not gathering.
        gui = ability_gui()
        lines = logged(gui)
        gui._fight_active = True
        gui._update_dismount_ability(node_snapshot())
        self.assertTrue(
            any(line.startswith("LT skip: not gathering") for line in lines), lines
        )

        # The gather target is not the node of the press.
        gui = ability_gui()
        lines = logged(gui)
        arrive(gui)
        gui._gather_target = dict(NEXT_NODE)
        gui._fight_active = True
        gui._update_dismount_ability(node_snapshot(NEXT_NODE))
        self.assertTrue(
            any(line.startswith("LT skip: no node press") for line in lines), lines
        )

        # The return-to-dismount path owns the pad.
        gui = ability_gui()
        lines = logged(gui)
        arrive(gui)
        gui._mount_returning = True
        gui._fight_active = True
        gui._update_dismount_ability(node_snapshot())
        self.assertTrue(
            any(line.startswith("LT skip: returning to mount") for line in lines), lines
        )

        # The dismount cooldown still runs, and it reports the time left.
        gui = ability_gui()
        lines = logged(gui)
        arrive(gui)
        gui._fight_active = True
        gui._update_dismount_ability(node_snapshot())
        cooldown = [line for line in lines if line.startswith("LT skip: dismount cooldown")]
        self.assertTrue(cooldown, lines)
        self.assertIn(" s ", cooldown[0])
        self.assertIn("mounted=", cooldown[0])

        # The ability cooldown blocks a second press.
        gui = ability_gui(ability=30.0)
        lines = logged(gui)
        arrive(gui)
        gui._fight_active = True
        gui._ability_ready_at = time.monotonic() - 0.1
        gui._update_dismount_ability(node_snapshot())
        gui._ability_last_press_at = time.monotonic()
        gui._start_post_gather()
        arrive(gui, NEXT_NODE)
        gui._fight_active = True
        gui._ability_ready_at = time.monotonic() - 0.1
        gui._update_dismount_ability(node_snapshot(NEXT_NODE))
        self.assertTrue(
            any(line.startswith("LT skip: ability cooldown") for line in lines), lines
        )

        # The press already ran at this node.
        gui = ability_gui()
        lines = logged(gui)
        arrive(gui)
        gui._fight_active = True
        gui._ability_ready_at = time.monotonic() - 0.1
        gui._update_dismount_ability(node_snapshot())
        gui._update_dismount_ability(node_snapshot())
        self.assertTrue(
            any(line.startswith("LT skip: already pressed") for line in lines), lines
        )

        # There is no pad to press.
        gui = ability_gui()
        lines = logged(gui)
        arrive(gui)
        gui._fight_active = True
        gui._ability_ready_at = time.monotonic() - 0.1
        gui._virtual_gamepad = None
        gui._update_dismount_ability(node_snapshot())
        self.assertTrue(
            any(line.startswith("LT skip: no gamepad") for line in lines), lines
        )

    def test_the_press_is_written_to_the_run_log(self) -> None:
        gui = ability_gui()
        lines = logged(gui)
        arrive(gui)
        gui._fight_active = True
        gui._ability_ready_at = time.monotonic() - 0.1
        self.assertTrue(gui._update_dismount_ability(node_snapshot(mounted=True)))
        press = [line for line in lines if line.startswith("LT press")]
        self.assertEqual(len(press), 1, lines)
        self.assertIn("mounted=True", press[0])

    def test_no_lt_line_without_a_fight(self) -> None:
        gui = ability_gui()
        lines = logged(gui)
        arrive(gui)
        for _ in range(3):
            self.assertFalse(gui._update_dismount_ability(node_snapshot()))
        self.assertEqual([line for line in lines if line.startswith("LT")], [])

    def test_a_running_cooldown_writes_one_line(self) -> None:
        gui = ability_gui()
        lines = logged(gui)
        arrive(gui)
        gui._fight_active = True
        for _ in range(5):
            self.assertFalse(gui._update_dismount_ability(node_snapshot()))
        skips = [line for line in lines if line.startswith("LT skip")]
        self.assertEqual(len(skips), 1, lines)
        self.assertTrue(skips[0].startswith("LT skip: dismount cooldown"))


if __name__ == "__main__":
    unittest.main()
