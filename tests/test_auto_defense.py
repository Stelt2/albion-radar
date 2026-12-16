"""Headless tests for the auto defense feed, target choice and combat flow.

These tests do not open a Tk window and do not send gamepad input to Windows.
They build a ``RadarGui`` without ``__init__`` and drive the defense methods
with fake snapshots and a fake pad.
"""

import time
import unittest
from types import SimpleNamespace

from ass_radar.events import RadarEvent
from ass_radar.mobile_core import MobileDomainRouter
from ass_radar.relay import defense as defense_rules
from ass_radar.relay.casting import DEFAULT_ROTATION, CooldownTracker
from ass_radar.relay.gui import (
    DEFENSE_DISMOUNT_TIMEOUT_SECONDS,
    DEFENSE_RETREAT_COOLDOWN_SECONDS,
    RadarGui,
)

from test_gather_flow import FakeGamepad, make_gui, snapshot, walk_to_target

NODE = {"id": 1, "type": "log", "tier": 5, "x": 10.0, "y": 10.0, "amount": 6}
ATTACKER = {"id": 50, "kind": "mob", "type": "mob:1", "x": 12.0, "y": 10.0, "health": 100.0}
CLOSER = {"id": 51, "kind": "mob", "type": "mob:1", "x": 10.5, "y": 10.0, "health": 100.0}
NEXT_ENEMY = {"id": 52, "kind": "mob", "type": "mob:1", "x": 13.0, "y": 10.0, "health": 80.0}
PLAYER = {"id": 60, "kind": "player", "label": "Kram", "x": 10.4, "y": 10.0, "health": 100.0}


class DefensePad(FakeGamepad):
    """A fake pad that records every combat button."""

    def press_button(self, name: str) -> None:
        self.calls.append(("press", name))

    def release_button(self, name: str) -> None:
        self.calls.append(("release_button", name))

    def set_left_trigger(self, value: int) -> None:
        self.calls.append(("trigger", value))

    def press_left_trigger(self) -> None:
        self.calls.append(("lt",))

    def tap_button(self, name: str) -> None:
        self.calls.append(("tap_button", name))

    def tap_left_thumb(self) -> None:
        self.calls.append(("thumb",))


def combat_snapshot(
    mobs=(),
    players=(),
    resources=(),
    *,
    player=(10.0, 10.0),
    under_attack=True,
    mounted=False,
    health=900.0,
    max_health=1000.0,
    combat=None,
):
    data = snapshot(list(resources), player=player, under_attack=under_attack)
    data["localPlayer"]["id"] = 7
    data["localPlayer"]["mounted"] = mounted
    data["localPlayer"]["health"] = health
    data["localPlayer"]["maxHealth"] = max_health
    data["mobs"] = list(mobs)
    data["players"] = list(players)
    if combat is not None:
        data["combat"] = combat
    return data


def defense_gui(
    *,
    enabled=True,
    retreat=30,
    potion="off",
    interrupt="spell_3",
    casting=True,
):
    gui = make_gui()
    gui._virtual_gamepad = DefensePad()
    gui._player_alert_range = SimpleNamespace(get=lambda: 60.0)
    gui._auto_defense_enabled = SimpleNamespace(get=lambda: enabled)
    gui._retreat_health_percent = SimpleNamespace(get=lambda: str(retreat))
    gui._heal_potion_button = SimpleNamespace(get=lambda: potion)
    gui._interrupt_spell = SimpleNamespace(get=lambda: interrupt)
    gui._combat_casting_enabled = SimpleNamespace(get=lambda: casting)
    gui._require_mount_to_walk = SimpleNamespace(get=lambda: True)
    gui._combat_cooldowns = CooldownTracker()
    gui._spells = list(DEFAULT_ROTATION)
    gui._next_action_at = 0.0
    gui._cast_release_at = None
    gui._ability_hold_until = None
    gui._fight_active = False
    gui._fight_target_id = None
    gui._fight_target_kind = None
    gui._fight_flag_latched = False
    gui._fight_last_health = None
    gui._defense_active = False
    gui._defense_retreating = False
    gui._defense_node = None
    gui._defense_target_id = None
    gui._defense_target_kind = None
    gui._defense_potion_at = None
    gui._defense_last_harvest_cancel_ms = None
    gui._defense_resume_node_id = None
    gui._defense_status_text = None
    gui._defense_dismounting = False
    gui._defense_dismount_started_at = None
    gui._defense_dismount_assumed = False
    gui._defense_dismounted_by_defense = False
    gui._defense_retreat_until = None
    gui._defense_retreat_cooldown_until = None
    gui._defense_retreat_kind = None
    gui._defense_retreat_reason = ""
    gui._defense_retreat_dirs = []
    gui._last_mounted = None
    gui._mount_lost = False
    gui._mount_returning = False
    gui._mount_return_waypoints = []
    gui._mount_lost_position = None
    gui._mount_attempts = 0
    gui._mount_press_at = None
    gui._mount_return_started_at = None
    gui._combat_ended_at = None
    gui._walk_mount_ok = True
    gui._walk_mount_presses = 0
    gui._walk_mount_press_at = None
    return gui


def run_poll(gui: RadarGui, data: dict) -> None:
    """Run the combat pause and defense steps in the poll order."""
    gui._update_combat_pause(data)
    gui._update_auto_defense(data)


def walk_under_attack(
    gui: RadarGui,
    target: dict,
    start: tuple[float, float],
    *,
    attacked: bool = True,
    step: float = 0.5,
    max_steps: int = 120,
):
    """Walk the route with the poll steps and return the end point."""
    x, y = start
    moved = False
    defense_started = False
    moves_before = gui._virtual_gamepad.count("move")
    for _ in range(max_steps):
        combat = {
            "inCombat": attacked,
            "attackers": [50] if attacked else [],
            "lastAttackerId": 50 if attacked else None,
        }
        data = combat_snapshot(
            [ATTACKER] if attacked else [],
            resources=[target],
            player=(x, y),
            mounted=True,
            under_attack=attacked,
            combat=combat,
        )
        gui._latest_snapshot = data
        combat_paused = gui._update_combat_pause(data)
        gui._update_auto_defense(data)
        mount_returning = gui._update_mount(data)
        mount_waiting = False
        if (
            gui._auto_move_enabled
            and gui._auto_move_phase == "travel"
            and not gui._path_arrived
            and not combat_paused
            and not mount_returning
            and not getattr(gui, "_defense_active", False)
        ):
            mount_waiting = not gui._ensure_mounted_for_walk(data)
        if (
            not combat_paused
            and not mount_returning
            and not mount_waiting
            and not getattr(gui, "_defense_active", False)
        ):
            gui._update_resource_path(data)
        gui._update_casting(data)
        gui._update_virtual_gamepad()
        if getattr(gui, "_defense_active", False) or gui._defense_node is not None:
            defense_started = True
        if gui._auto_move_phase != "travel":
            return (x, y), moved, defense_started
        dirs = list(gui._active_dirs)
        if not dirs:
            return (x, y), moved, defense_started
        if gui._virtual_gamepad.count("move") > moves_before:
            moved = True
            moves_before = gui._virtual_gamepad.count("move")
        if "right" in dirs:
            x += step
        if "left" in dirs:
            x -= step
        if "down" in dirs:
            y += step
        if "up" in dirs:
            y -= step
    return (x, y), moved, defense_started


class MobileCombatFeedTests(unittest.TestCase):
    def setUp(self) -> None:
        self.now = [1_000_000]
        self.router = MobileDomainRouter(clock_ms=lambda: self.now[0])
        self.router.state.local_player_id = 7
        self.router.state.local_player = {"id": 7, "x": 0.0, "y": 0.0}

    def send(self, code: int, parameters: dict) -> None:
        self.router.dispatch(RadarEvent(kind="event", code=code, parameters=parameters))

    def combat(self):
        return self.router.state.snapshot()["combat"]

    def test_energy_event_fills_the_feed(self) -> None:
        self.send(8, {0: 7, 1: 42.0, 2: 100.0})
        combat = self.combat()
        self.assertEqual(combat["energy"], 42.0)
        self.assertEqual(combat["maxEnergy"], 100.0)

    def test_spell_cooldown_event_sets_the_remaining_time(self) -> None:
        self.send(249, {0: 0, 1: 5.0})
        self.assertEqual(self.combat()["cooldowns"], {"0": 5000})
        self.now[0] += 1000
        self.assertEqual(self.combat()["cooldowns"], {"0": 4000})

    def test_cast_start_and_finished_for_the_local_player(self) -> None:
        self.send(14, {0: 7, 1: 1, 2: 50})
        self.assertIsNotNone(self.combat()["casting"])
        self.assertIsNone(self.combat()["enemyCast"])
        self.send(18, {0: 7, 1: 1})
        self.assertIsNone(self.combat()["casting"])

    def test_enemy_cast_is_marked_dangerous_when_it_targets_you(self) -> None:
        self.send(14, {0: 50, 1: 9, 2: 7})
        enemy = self.combat()["enemyCast"]
        self.assertIsNotNone(enemy)
        self.assertTrue(enemy["dangerous"])
        self.assertEqual(enemy["casterId"], 50)

    def test_died_removes_the_mob_and_lists_the_dead_id(self) -> None:
        self.send(123, {0: 41, 1: 20, 2: 100.0, 7: [5.0, 5.0]})
        self.assertTrue(self.router.state.snapshot()["mobs"])
        self.send(164, {0: 41})
        data = self.router.state.snapshot()
        self.assertEqual(data["mobs"], [])
        self.assertIn(41, data["combat"]["deadIds"])

    def test_stun_and_knockdown_set_the_disabled_flags(self) -> None:
        self.send(165, {0: 7, 1: 2.0})
        self.assertTrue(self.combat()["stunned"])
        self.assertFalse(self.combat()["knockedDown"])
        self.now[0] += 2500
        self.send(166, {0: 7, 1: 3.0})
        combat = self.combat()
        self.assertFalse(combat["stunned"])
        self.assertTrue(combat["knockedDown"])

    def test_in_combat_flag_and_harvest_cancel(self) -> None:
        self.send(277, {1: True})
        self.assertTrue(self.combat()["inCombat"])
        self.send(277, {1: False})
        self.assertFalse(self.combat()["inCombat"])
        self.send(60, {})
        self.assertEqual(self.combat()["harvestCancelledAtMs"], self.now[0])

    def test_damage_event_records_the_attacker_id(self) -> None:
        self.send(123, {0: 50, 1: 20, 2: 100.0, 7: [2.0, 0.0]})
        self.send(6, {0: 7, 3: 1000.0})
        self.send(6, {0: 7, 1: 50, 3: 800.0})
        combat = self.combat()
        self.assertEqual(combat["attackers"], [50])
        self.assertEqual(combat["lastAttackerId"], 50)
        self.assertEqual(combat["attackerAgesMs"], {"50": 0})

    def test_attacker_hit_age_grows_and_expires(self) -> None:
        self.send(123, {0: 50, 1: 20, 2: 100.0, 7: [2.0, 0.0]})
        self.send(6, {0: 7, 3: 1000.0})
        self.send(6, {0: 7, 1: 50, 3: 800.0})
        self.assertEqual(self.combat()["attackers"], [50])
        self.now[0] += 2000
        combat = self.combat()
        self.assertEqual(combat["attackers"], [50])
        self.assertEqual(combat["attackerAgesMs"], {"50": 2000})
        self.now[0] += 1500
        combat = self.combat()
        self.assertEqual(combat["attackers"], [])
        self.assertEqual(combat["attackerAgesMs"], {})
        self.assertIsNone(combat["lastAttackerId"])


class DefenseStartTests(unittest.TestCase):
    def test_attack_while_gathering_stops_harvest_and_drops_the_route(self) -> None:
        gui = defense_gui()
        start = combat_snapshot([ATTACKER, CLOSER], resources=[NODE])
        gui._latest_snapshot = start
        gui._begin_gathering(start, NODE)
        gui._active_dirs = ["right"]
        gui._waypoints = [(1, 1)]
        gui._path_goal_grid = (1, 1)
        data = combat_snapshot(
            [ATTACKER, CLOSER],
            resources=[NODE],
            combat={"inCombat": True, "attackers": [50], "lastAttackerId": 50},
        )
        run_poll(gui, data)
        self.assertTrue(gui._defense_active)
        # Who hit you wins over the closer mob.
        self.assertEqual(gui._defense_target_id, 50)
        self.assertEqual(gui._defense_target_kind, "mob")
        self.assertEqual(gui._defense_node["id"], NODE["id"])
        self.assertEqual(gui._active_dirs, [])
        self.assertEqual(gui._waypoints, [])
        self.assertIsNone(gui._path_goal_grid)
        self.assertEqual(gui._auto_move_phase, "travel")
        self.assertTrue(gui._gather_resume_needed)
        self.assertIn("Auto defense", gui._status_override or "")

    def test_attack_while_walking_does_not_start_defense_or_change_route(self) -> None:
        gui = defense_gui(retreat=90, potion="dpad_up")
        gui._auto_move_phase = "travel"
        gui._gather_target = None
        gui._target_resource = dict(NODE)
        gui._active_dirs = ["right"]
        gui._waypoints = [(1, 1)]
        gui._path_goal_grid = (1, 1)
        data = combat_snapshot(
            [ATTACKER, CLOSER],
            resources=[NODE],
            player=(4.0, 4.0),
            under_attack=True,
            health=200.0,
            max_health=1000.0,
            combat={"inCombat": True, "attackers": [50, 51], "lastAttackerId": 51},
        )
        run_poll(gui, data)
        gui._update_casting(data)
        self.assertFalse(gui._defense_active)
        self.assertFalse(gui._defense_retreating)
        self.assertFalse(gui._fight_active)
        self.assertFalse(gui._combat_pause_active)
        self.assertIsNone(gui._defense_node)
        self.assertIsNone(gui._defense_target_id)
        self.assertIsNone(gui._fight_target_id)
        self.assertIsNone(gui._defense_resume_node_id)
        self.assertEqual(gui._auto_move_phase, "travel")
        self.assertEqual(gui._waypoints, [(1, 1)])
        self.assertEqual(gui._active_dirs, ["right"])
        self.assertEqual(gui._path_goal_grid, (1, 1))
        self.assertFalse(gui._gather_resume_needed)
        self.assertEqual(gui._virtual_gamepad.count("press"), 0)
        self.assertEqual(gui._virtual_gamepad.count("tap_button"), 0)
        self.assertNotIn("Auto defense", gui._status_override or "")
        self.assertNotIn("returning to", (gui._status_override or "").lower())

    def test_closest_hostile_includes_players(self) -> None:
        gui = defense_gui()
        data = combat_snapshot(
            [],
            [PLAYER],
            resources=[NODE],
            under_attack=True,
            combat={"inCombat": True, "attackers": []},
        )
        gui._latest_snapshot = data
        gui._begin_gathering(data, NODE)
        run_poll(gui, data)
        self.assertTrue(gui._defense_active)
        self.assertEqual(gui._defense_target_id, PLAYER["id"])
        self.assertEqual(gui._defense_target_kind, "player")

    def test_harvest_cancel_event_stops_gathering(self) -> None:
        gui = defense_gui()
        start = combat_snapshot([ATTACKER], resources=[NODE], under_attack=False)
        gui._latest_snapshot = start
        gui._begin_gathering(start, NODE)
        gui._active_dirs = ["right"]
        gui._waypoints = [(1, 1)]
        data = combat_snapshot(
            [ATTACKER],
            resources=[NODE],
            under_attack=False,
            combat={"harvestCancelledAtMs": 12345},
        )
        gui._update_auto_defense(data)
        self.assertTrue(gui._gather_resume_needed)
        self.assertEqual(gui._active_dirs, [])
        self.assertEqual(gui._waypoints, [])

    def test_attack_with_switch_off_does_nothing_new(self) -> None:
        gui = defense_gui(enabled=False)
        data = combat_snapshot(
            [ATTACKER],
            resources=[NODE],
            combat={"inCombat": True, "attackers": [50], "lastAttackerId": 50},
        )
        gui._update_auto_defense(data)
        self.assertFalse(gui._defense_active)


class DefenseDismountTests(unittest.TestCase):
    def test_mounted_defense_dismounts_first_and_casts_nothing_until_unmounted(self) -> None:
        gui = defense_gui(retreat=10, potion="dpad_up")
        start = combat_snapshot(
            [ATTACKER],
            resources=[NODE],
            mounted=True,
            health=400.0,
            max_health=1000.0,
            combat={"inCombat": True, "attackers": [50], "lastAttackerId": 50},
        )
        gui._latest_snapshot = start
        gui._begin_gathering(start, NODE)
        gui._virtual_gamepad.calls.clear()
        run_poll(gui, start)
        self.assertTrue(gui._defense_active)
        self.assertTrue(gui._defense_dismounting)
        self.assertEqual(gui._virtual_gamepad.count("bumper"), 1)
        self.assertEqual(gui._virtual_gamepad.calls[-1][0], "bumper")
        self.assertIsNone(gui._defense_target_id)
        self.assertIsNone(gui._fight_target_id)
        self.assertEqual(gui._defense_node["id"], NODE["id"])
        self.assertIn("dismounting", (gui._status_override or "").lower())
        # While mounted, no target, spell or potion is used.
        gui._update_casting(start)
        self.assertEqual(gui._virtual_gamepad.count("press"), 0)
        self.assertEqual(gui._virtual_gamepad.count("tap_button"), 0)
        run_poll(gui, start)
        self.assertTrue(gui._defense_dismounting)
        self.assertIsNone(gui._defense_target_id)
        self.assertEqual(gui._virtual_gamepad.count("bumper"), 1)
        # The feed now shows the character on foot: pick the target and cast.
        on_foot = combat_snapshot(
            [ATTACKER],
            resources=[NODE],
            mounted=False,
            health=400.0,
            max_health=1000.0,
            combat={"inCombat": True, "attackers": [50], "lastAttackerId": 50},
        )
        run_poll(gui, on_foot)
        self.assertFalse(gui._defense_dismounting)
        self.assertEqual(gui._defense_target_id, ATTACKER["id"])
        self.assertEqual(gui._fight_target_id, ATTACKER["id"])
        gui._update_casting(on_foot)
        self.assertEqual(gui._virtual_gamepad.count("press"), 1)
        self.assertEqual(gui._virtual_gamepad.count("bumper"), 1)
        taps = [call for call in gui._virtual_gamepad.calls if call[0] == "tap_button"]
        self.assertEqual(taps, [("tap_button", "dpad_up")])

    def test_on_foot_defense_casts_at_once(self) -> None:
        gui = defense_gui()
        data = combat_snapshot(
            [ATTACKER],
            resources=[NODE],
            mounted=False,
            combat={"inCombat": True, "attackers": [50], "lastAttackerId": 50},
        )
        gui._latest_snapshot = data
        gui._begin_gathering(data, NODE)
        gui._virtual_gamepad.calls.clear()
        run_poll(gui, data)
        self.assertFalse(gui._defense_dismounting)
        self.assertEqual(gui._virtual_gamepad.count("bumper"), 0)
        self.assertEqual(gui._defense_target_id, ATTACKER["id"])
        gui._update_casting(data)
        self.assertEqual(gui._virtual_gamepad.count("press"), 1)

    def test_dismount_timeout_fallback_targets_without_another_press(self) -> None:
        gui = defense_gui()
        data = combat_snapshot(
            [ATTACKER],
            resources=[NODE],
            mounted=True,
            combat={"inCombat": True, "attackers": [50], "lastAttackerId": 50},
        )
        gui._latest_snapshot = data
        gui._begin_gathering(data, NODE)
        gui._virtual_gamepad.calls.clear()
        run_poll(gui, data)
        self.assertTrue(gui._defense_dismounting)
        gui._defense_dismount_started_at = (
            time.monotonic() - DEFENSE_DISMOUNT_TIMEOUT_SECONDS - 0.01
        )
        run_poll(gui, data)
        self.assertFalse(gui._defense_dismounting)
        self.assertTrue(gui._defense_dismount_assumed)
        self.assertEqual(gui._defense_target_id, ATTACKER["id"])
        self.assertEqual(gui._virtual_gamepad.count("bumper"), 1)


class DelayedRoot:
    """A Tk-like root that holds the scheduled callback until it is called."""

    def __init__(self) -> None:
        self.callbacks: list = []
        self.bells = 0

    def after(self, delay_ms: int, callback) -> None:
        self.callbacks.append((delay_ms, callback))

    def bell(self) -> None:
        self.bells += 1


class DefenseWalkToNodeTests(unittest.TestCase):
    def test_attack_on_walk_arrival_presses_gather_before_defense_starts(self) -> None:
        gui = defense_gui()
        gui._root = DelayedRoot()
        gui._walkable_grid = [[True] * 200 for _ in range(200)]
        gui._grid_zone_key = (None, None, False)
        start = combat_snapshot(
            [ATTACKER],
            resources=[NODE],
            player=(30.0, 30.0),
            mounted=True,
            under_attack=True,
            combat={"inCombat": True, "attackers": [50], "lastAttackerId": 50},
        )
        gui._latest_snapshot = start
        gui._update_resource_path(start)
        end, moved, defense_started = walk_under_attack(
            gui, NODE, (30.0, 30.0), attacked=True
        )
        self.assertTrue(moved)
        self.assertFalse(defense_started)
        self.assertEqual(gui._auto_move_phase, "gathering")
        self.assertEqual(gui._gather_target["id"], NODE["id"])
        # The arrival gather press waits on the Tk timer. The attack is still
        # there, but defense must not start before the gather key goes out.
        self.assertEqual(gui._gather_presses, 0)
        arrived = combat_snapshot(
            [ATTACKER],
            resources=[NODE],
            player=end,
            mounted=True,
            under_attack=True,
            combat={"inCombat": True, "attackers": [50], "lastAttackerId": 50},
        )
        gui._latest_snapshot = arrived
        run_poll(gui, arrived)
        self.assertFalse(gui._defense_active)
        self.assertIsNone(gui._defense_node)
        self.assertEqual(gui._auto_move_phase, "gathering")
        # The gather step sends the normal arrival press (dismount/gather).
        bumper_before = gui._virtual_gamepad.count("bumper")
        gui._update_gathering(arrived)
        self.assertGreater(gui._virtual_gamepad.count("bumper"), bumper_before)
        self.assertEqual(gui._gather_presses, 1)
        self.assertIn("Gathering", gui._status_override or "")
        self.assertEqual(gui._auto_move_phase, "gathering")
        self.assertFalse(gui._defense_active)
        # Now gathering has started and the attack is still there: defense runs.
        run_poll(gui, arrived)
        self.assertTrue(gui._defense_active)
        self.assertEqual(gui._defense_node["id"], NODE["id"])

    def test_normal_walk_without_attack_still_dismounts_and_gathers(self) -> None:
        gui = defense_gui()
        gui._walkable_grid = [[True] * 200 for _ in range(200)]
        gui._grid_zone_key = (None, None, False)
        start = combat_snapshot(
            [],
            resources=[NODE],
            player=(30.0, 30.0),
            mounted=True,
            under_attack=False,
            combat={"inCombat": False},
        )
        gui._latest_snapshot = start
        gui._update_resource_path(start)
        end, moved, defense_started = walk_under_attack(
            gui, NODE, (30.0, 30.0), attacked=False
        )
        self.assertTrue(moved)
        self.assertFalse(defense_started)
        self.assertEqual(gui._auto_move_phase, "gathering")
        self.assertEqual(gui._gather_target["id"], NODE["id"])
        self.assertEqual(gui._gather_presses, 1)
        self.assertGreaterEqual(gui._virtual_gamepad.count("bumper"), 1)
        self.assertFalse(gui._defense_active)
        calm = combat_snapshot(
            [],
            resources=[NODE],
            player=end,
            mounted=True,
            under_attack=False,
            combat={"inCombat": False},
        )
        run_poll(gui, calm)
        gui._update_gathering(calm)
        self.assertFalse(gui._defense_active)
        self.assertIsNone(gui._defense_node)
        self.assertEqual(gui._auto_move_phase, "gathering")

    def test_attack_while_walking_keeps_walking_and_gathers_then_defends(self) -> None:
        gui = defense_gui()
        gui._walkable_grid = [[True] * 200 for _ in range(200)]
        gui._grid_zone_key = (None, None, False)
        start = combat_snapshot(
            [ATTACKER],
            resources=[NODE],
            player=(30.0, 30.0),
            mounted=True,
            under_attack=True,
            combat={"inCombat": True, "attackers": [50], "lastAttackerId": 50},
        )
        gui._latest_snapshot = start
        gui._update_resource_path(start)
        self.assertEqual(gui._auto_move_phase, "travel")
        self.assertTrue(gui._waypoints)
        end, moved, defense_started = walk_under_attack(
            gui, NODE, (30.0, 30.0), attacked=True
        )
        self.assertTrue(moved)
        self.assertFalse(defense_started)
        self.assertEqual(gui._auto_move_phase, "gathering")
        self.assertEqual(gui._gather_target["id"], NODE["id"])
        self.assertFalse(gui._defense_active)
        self.assertIsNone(gui._defense_node)
        self.assertIsNone(gui._defense_resume_node_id)
        self.assertNotIn("Auto defense", gui._status_override or "")
        # Still attacked while gathering at the node: defense starts now.
        still = combat_snapshot(
            [ATTACKER],
            resources=[NODE],
            player=end,
            mounted=True,
            under_attack=True,
            combat={"inCombat": True, "attackers": [50], "lastAttackerId": 50},
        )
        gui._latest_snapshot = still
        run_poll(gui, still)
        self.assertTrue(gui._defense_active)
        self.assertEqual(gui._defense_node["id"], NODE["id"])

    def test_attack_only_on_walk_gathers_normally_at_the_node(self) -> None:
        gui = defense_gui()
        gui._walkable_grid = [[True] * 200 for _ in range(200)]
        gui._grid_zone_key = (None, None, False)
        start = combat_snapshot(
            [ATTACKER],
            resources=[NODE],
            player=(30.0, 30.0),
            mounted=True,
            under_attack=True,
            combat={"inCombat": True, "attackers": [50], "lastAttackerId": 50},
        )
        gui._latest_snapshot = start
        gui._update_resource_path(start)
        end, moved, defense_started = walk_under_attack(
            gui, NODE, (30.0, 30.0), attacked=True
        )
        self.assertTrue(moved)
        self.assertFalse(defense_started)
        self.assertEqual(gui._auto_move_phase, "gathering")
        calm = combat_snapshot(
            [],
            resources=[NODE],
            player=end,
            mounted=True,
            under_attack=False,
            combat={"inCombat": False},
        )
        gui._latest_snapshot = calm
        run_poll(gui, calm)
        gui._update_gathering(calm)
        self.assertFalse(gui._defense_active)
        self.assertIsNone(gui._defense_node)
        self.assertEqual(gui._auto_move_phase, "gathering")
        self.assertEqual(gui._gather_target["id"], NODE["id"])


class DefenseMovementTests(unittest.TestCase):
    def test_fight_after_dismount_does_not_walk_back_or_move(self) -> None:
        gui = defense_gui()
        start = combat_snapshot(
            [ATTACKER],
            resources=[NODE],
            mounted=True,
            combat={"inCombat": True, "attackers": [50], "lastAttackerId": 50},
        )
        gui._latest_snapshot = start
        gui._begin_gathering(start, NODE)
        gui._virtual_gamepad.calls.clear()
        run_poll(gui, start)
        self.assertTrue(gui._defense_dismounting)
        on_foot = combat_snapshot(
            [ATTACKER],
            resources=[NODE],
            player=(4.0, 4.0),
            mounted=False,
            combat={"inCombat": True, "attackers": [50], "lastAttackerId": 50},
        )
        gui._latest_snapshot = on_foot
        for _ in range(4):
            gui._update_combat_pause(on_foot)
            gui._update_auto_defense(on_foot)
            gui._update_mount(on_foot)
            gui._update_resource_path(on_foot)
            gui._update_casting(on_foot)
            gui._update_virtual_gamepad()
        self.assertTrue(gui._defense_active)
        self.assertEqual(gui._defense_target_id, ATTACKER["id"])
        self.assertIsNone(gui._defense_resume_node_id)
        self.assertEqual(gui._waypoints, [])
        self.assertEqual(gui._active_dirs, [])
        self.assertEqual(gui._virtual_gamepad.count("move"), 0)
        self.assertNotIn("returning to", (gui._status_override or "").lower())
        # The feed drops the combat flag, but the target is still alive near:
        # the walk back to the node still must not start.
        quiet = combat_snapshot(
            [ATTACKER],
            resources=[NODE],
            player=(4.0, 4.0),
            under_attack=False,
            mounted=False,
            combat={"inCombat": False},
        )
        for _ in range(4):
            gui._update_combat_pause(quiet)
            gui._update_auto_defense(quiet)
            gui._update_mount(quiet)
            gui._update_resource_path(quiet)
            gui._update_virtual_gamepad()
            self.assertTrue(gui._defense_active)
            self.assertIsNone(gui._defense_resume_node_id)
            self.assertEqual(gui._waypoints, [])
        self.assertEqual(gui._virtual_gamepad.count("move"), 0)

    def test_retreat_does_not_flip_every_tick(self) -> None:
        gui = defense_gui(retreat=50)
        low = combat_snapshot(
            [ATTACKER],
            resources=[NODE],
            mounted=False,
            health=300.0,
            max_health=1000.0,
            combat={"inCombat": True, "attackers": [50], "lastAttackerId": 50},
        )
        gui._latest_snapshot = low
        gui._begin_gathering(low, NODE)
        gui._virtual_gamepad.calls.clear()
        run_poll(gui, low)
        self.assertTrue(gui._defense_retreating)
        self.assertEqual(gui._active_dirs, ["left"])
        for _ in range(3):
            run_poll(gui, low)
            gui._update_virtual_gamepad()
            self.assertTrue(gui._defense_retreating)
            self.assertEqual(gui._active_dirs, ["left"])
            self.assertEqual(gui._virtual_gamepad.count("press"), 0)
        moves = [call for call in gui._virtual_gamepad.calls if call[0] == "move"]
        self.assertEqual(len(moves), 3)
        self.assertTrue(all(call[1] == ("left",) for call in moves))
        # Health is back above the threshold, but the short hold keeps retreat
        # on once; after the hold it stops and the cooldown blocks a quick flip.
        high = combat_snapshot(
            [ATTACKER],
            resources=[NODE],
            mounted=False,
            health=800.0,
            max_health=1000.0,
            combat={"inCombat": True, "attackers": [50], "lastAttackerId": 50},
        )
        run_poll(gui, high)
        self.assertTrue(gui._defense_retreating)
        gui._defense_retreat_until = time.monotonic() - 0.01
        run_poll(gui, high)
        self.assertFalse(gui._defense_retreating)
        self.assertEqual(gui._active_dirs, [])
        self.assertIsNotNone(gui._defense_retreat_cooldown_until)
        run_poll(gui, low)
        self.assertFalse(gui._defense_retreating)
        self.assertAlmostEqual(
            gui._defense_retreat_cooldown_until - time.monotonic(),
            DEFENSE_RETREAT_COOLDOWN_SECONDS,
            delta=0.5,
        )
        gui._defense_retreat_cooldown_until = time.monotonic() - 0.01
        run_poll(gui, low)
        self.assertTrue(gui._defense_retreating)
        # The enemies are gone: retreat stops at once.
        alone = combat_snapshot(
            [],
            resources=[NODE],
            mounted=False,
            health=300.0,
            max_health=1000.0,
            combat={"inCombat": False},
        )
        run_poll(gui, alone)
        self.assertFalse(gui._defense_retreating)
        run_poll(gui, alone)
        self.assertFalse(gui._defense_active)
        self.assertEqual(gui._defense_resume_node_id, NODE["id"])

    def test_after_mounted_fight_remounts_walks_back_once_and_gathers(self) -> None:
        gui = defense_gui()
        start = combat_snapshot(
            [ATTACKER],
            resources=[NODE],
            mounted=True,
            combat={"inCombat": True, "attackers": [50], "lastAttackerId": 50},
        )
        gui._latest_snapshot = start
        gui._begin_gathering(start, NODE)
        gui._virtual_gamepad.calls.clear()
        run_poll(gui, start)
        self.assertTrue(gui._defense_dismounting)
        on_foot = combat_snapshot(
            [ATTACKER],
            resources=[NODE],
            player=(30.0, 30.0),
            mounted=False,
            combat={"inCombat": True, "attackers": [50], "lastAttackerId": 50},
        )
        gui._latest_snapshot = on_foot
        run_poll(gui, on_foot)
        self.assertFalse(gui._update_mount(on_foot))
        self.assertTrue(gui._mount_returning)
        self.assertEqual(gui._mount_lost_position, (30.0, 30.0))
        self.assertEqual(gui._virtual_gamepad.count("move"), 0)
        killed = combat_snapshot(
            [],
            resources=[NODE],
            player=(30.0, 30.0),
            under_attack=False,
            mounted=False,
            combat={"inCombat": False, "deadIds": [50]},
        )
        gui._latest_snapshot = killed
        run_poll(gui, killed)
        self.assertFalse(gui._defense_active)
        self.assertEqual(gui._defense_resume_node_id, NODE["id"])
        bumper_before = gui._virtual_gamepad.count("bumper")
        self.assertTrue(gui._update_mount(killed))
        self.assertEqual(gui._virtual_gamepad.count("bumper"), bumper_before + 1)
        mounted = combat_snapshot(
            [],
            resources=[NODE],
            player=(30.0, 30.0),
            under_attack=False,
            mounted=True,
            combat={"inCombat": False},
        )
        self.assertFalse(gui._update_mount(mounted))
        self.assertFalse(gui._mount_returning)
        self.assertTrue(gui._ensure_mounted_for_walk(mounted))
        gui._walkable_grid = [[True] * 200 for _ in range(200)]
        gui._grid_zone_key = (None, None, False)
        gui._latest_snapshot = mounted
        gui._update_resource_path(mounted)
        self.assertEqual(gui._target_resource["id"], NODE["id"])
        self.assertEqual(gui._auto_move_phase, "travel")
        self.assertTrue(gui._waypoints)
        walk_to_target(gui, NODE, (30.0, 30.0))
        self.assertEqual(gui._auto_move_phase, "gathering")
        self.assertEqual(gui._gather_target["id"], NODE["id"])
        self.assertIsNone(gui._defense_resume_node_id)


class DefenseFightEndTests(unittest.TestCase):
    def start_defense(self, gui):
        data = combat_snapshot(
            [ATTACKER],
            resources=[NODE],
            combat={"inCombat": True, "attackers": [50], "lastAttackerId": 50},
        )
        gui._latest_snapshot = data
        gui._begin_gathering(data, NODE)
        run_poll(gui, data)
        self.assertTrue(gui._defense_active)
        return data

    def test_stays_in_combat_without_remount_until_combat_ends(self) -> None:
        gui = defense_gui()
        self.start_defense(gui)
        in_combat = combat_snapshot(
            [ATTACKER],
            resources=[NODE],
            under_attack=True,
            mounted=False,
            combat={"inCombat": True, "attackers": [50]},
        )
        self.assertFalse(gui._ensure_mounted_for_walk(in_combat))
        self.assertEqual(gui._virtual_gamepad.count("bumper"), 1)

        killed = combat_snapshot(
            [],
            resources=[NODE],
            under_attack=False,
            mounted=False,
            combat={"inCombat": False, "deadIds": [50]},
        )
        run_poll(gui, killed)
        self.assertFalse(gui._defense_active)
        self.assertEqual(gui._auto_move_phase, "travel")
        self.assertEqual(gui._defense_resume_node_id, NODE["id"])
        self.assertEqual(gui._target_resource["id"], NODE["id"])
        self.assertIn("returning to", (gui._status_override or "").lower())

    def test_kill_does_not_switch_to_another_hostile(self) -> None:
        gui = defense_gui()
        self.start_defense(gui)
        after_kill = combat_snapshot(
            [NEXT_ENEMY],
            resources=[NODE],
            under_attack=False,
            combat={"inCombat": True, "attackers": [50], "deadIds": [50]},
        )
        run_poll(gui, after_kill)
        self.assertFalse(gui._defense_active)
        self.assertFalse(gui._fight_active)
        self.assertIsNone(gui._defense_target_id)
        self.assertIsNone(gui._fight_target_id)
        self.assertEqual(gui._virtual_gamepad.count("bumper"), 1)

    def test_remount_then_walk_back_and_resume_the_same_node(self) -> None:
        gui = defense_gui()
        self.start_defense(gui)
        killed = combat_snapshot(
            [],
            resources=[NODE],
            player=(30.0, 30.0),
            under_attack=False,
            mounted=False,
            combat={"inCombat": False, "deadIds": [50]},
        )
        run_poll(gui, killed)
        bumper_before = gui._virtual_gamepad.count("bumper")
        self.assertFalse(gui._ensure_mounted_for_walk(killed))
        self.assertEqual(gui._virtual_gamepad.count("bumper"), bumper_before + 1)
        self.assertIn("Mounting before walk", gui._status_override or "")
        mounted = combat_snapshot(
            [],
            resources=[NODE],
            player=(30.0, 30.0),
            under_attack=False,
            mounted=True,
            combat={"inCombat": False},
        )
        self.assertTrue(gui._ensure_mounted_for_walk(mounted))
        gui._walkable_grid = [[True] * 200 for _ in range(200)]
        gui._grid_zone_key = (None, None, False)
        far = combat_snapshot(
            [],
            resources=[NODE],
            player=(30.0, 30.0),
            under_attack=False,
            mounted=True,
            combat={"inCombat": False},
        )
        gui._update_resource_path(far)
        self.assertEqual(gui._auto_move_phase, "travel")
        self.assertEqual(gui._target_resource["id"], NODE["id"])
        self.assertTrue(gui._waypoints)
        walk_to_target(gui, NODE, (30.0, 30.0))
        self.assertEqual(gui._auto_move_phase, "gathering")
        self.assertEqual(gui._gather_target["id"], NODE["id"])
        self.assertIsNone(gui._defense_resume_node_id)


class DefenseCastingTests(unittest.TestCase):
    def ready_fight(self, gui, **kwargs):
        data = combat_snapshot(
            [ATTACKER],
            resources=[NODE],
            combat={"inCombat": True, "attackers": [50], "lastAttackerId": 50, **kwargs},
        )
        gui._latest_snapshot = data
        gui._begin_gathering(data, NODE)
        run_poll(gui, data)
        return data

    def test_feed_cooldown_blocks_the_spell(self) -> None:
        gui = defense_gui()
        data = self.ready_fight(gui, cooldowns={"0": 5000, "1": 5000, "2": 5000})
        gui._update_casting(data)
        self.assertEqual(gui._virtual_gamepad.count("press"), 0)

    def test_feed_cooldown_skips_to_the_next_ready_spell(self) -> None:
        gui = defense_gui()
        data = self.ready_fight(gui, cooldowns={"0": 5000})
        gui._update_casting(data)
        self.assertEqual(gui._virtual_gamepad.calls[-1], ("press", "y"))

    def test_feed_ready_spell_casts(self) -> None:
        gui = defense_gui()
        data = self.ready_fight(gui, cooldowns={})
        gui._update_casting(data)
        self.assertEqual(gui._virtual_gamepad.calls[-1], ("press", "x"))

    def test_zero_energy_blocks_a_spell(self) -> None:
        gui = defense_gui()
        data = self.ready_fight(gui, energy=0.0, maxEnergy=100.0)
        gui._update_casting(data)
        self.assertEqual(gui._virtual_gamepad.count("press"), 0)

    def test_no_spell_while_stunned_or_knocked_down(self) -> None:
        for flag in ("stunned", "knockedDown"):
            gui = defense_gui()
            data = self.ready_fight(gui, **{flag: True})
            gui._update_casting(data)
            self.assertEqual(gui._virtual_gamepad.count("press"), 0, flag)

    def test_dangerous_enemy_cast_triggers_the_interrupt_spell(self) -> None:
        gui = defense_gui(interrupt="spell_3")
        data = self.ready_fight(
            gui,
            enemyCast={
                "casterId": 50,
                "spellId": 9,
                "targetId": 7,
                "startedAtMs": 1,
                "dangerous": True,
            },
        )
        gui._next_action_at = time.monotonic() + 10.0
        gui._update_casting(data)
        self.assertEqual(gui._virtual_gamepad.calls[-1], ("press", "b"))
        self.assertIn("interrupt", (gui._status_override or "").lower())

    def test_potion_is_used_at_low_health_when_set(self) -> None:
        gui = defense_gui(potion="dpad_up", retreat=10)
        data = combat_snapshot(
            [ATTACKER],
            resources=[NODE],
            health=400.0,
            max_health=1000.0,
            combat={"inCombat": True, "attackers": [50], "lastAttackerId": 50},
        )
        gui._latest_snapshot = data
        gui._begin_gathering(data, NODE)
        run_poll(gui, data)
        taps = [call for call in gui._virtual_gamepad.calls if call[0] == "tap_button"]
        self.assertEqual(taps, [("tap_button", "dpad_up")])

    def test_no_potion_when_no_heal_is_set(self) -> None:
        gui = defense_gui(potion="off", retreat=10)
        data = combat_snapshot(
            [ATTACKER],
            resources=[NODE],
            health=400.0,
            max_health=1000.0,
            combat={"inCombat": True, "attackers": [50], "lastAttackerId": 50},
        )
        gui._latest_snapshot = data
        gui._begin_gathering(data, NODE)
        run_poll(gui, data)
        taps = [call for call in gui._virtual_gamepad.calls if call[0] == "tap_button"]
        self.assertEqual(taps, [])


class DefenseStaleHitTests(unittest.TestCase):
    def test_old_hit_with_far_enemy_does_not_start_defense(self) -> None:
        gui = defense_gui()
        far = dict(ATTACKER, x=200.0, y=10.0)
        start = combat_snapshot(
            [far], resources=[NODE], under_attack=False, mounted=False
        )
        gui._latest_snapshot = start
        gui._begin_gathering(start, NODE)
        gui._virtual_gamepad.calls.clear()
        gui._last_snapshot_received_at = time.monotonic()
        data = combat_snapshot(
            [far],
            resources=[NODE],
            mounted=False,
            under_attack=True,
            combat={
                "inCombat": True,
                "attackers": [50],
                "attackerAgesMs": {"50": 500},
                "lastAttackerId": 50,
            },
        )
        run_poll(gui, data)
        gui._update_casting(data)
        self.assertFalse(gui._defense_active)
        self.assertFalse(gui._fight_active)
        self.assertFalse(gui._combat_pause_active)
        self.assertIsNone(gui._defense_target_id)
        self.assertEqual(gui._virtual_gamepad.count("press"), 0)

    def test_no_recent_hit_does_not_start_defense(self) -> None:
        gui = defense_gui()
        start = combat_snapshot(
            [ATTACKER], resources=[NODE], under_attack=False, mounted=False
        )
        gui._latest_snapshot = start
        gui._begin_gathering(start, NODE)
        gui._virtual_gamepad.calls.clear()
        gui._last_snapshot_received_at = time.monotonic()
        data = combat_snapshot(
            [ATTACKER],
            resources=[NODE],
            mounted=False,
            under_attack=True,
            combat={
                "inCombat": True,
                "attackers": [50],
                "attackerAgesMs": {"50": 3500},
                "lastAttackerId": 50,
            },
        )
        run_poll(gui, data)
        gui._update_casting(data)
        self.assertFalse(gui._defense_active)
        self.assertFalse(gui._fight_active)
        self.assertIsNone(gui._defense_target_id)
        self.assertEqual(gui._virtual_gamepad.count("press"), 0)

    def _start_fight(self, gui):
        data = combat_snapshot(
            [ATTACKER],
            resources=[NODE],
            mounted=False,
            under_attack=True,
            combat={
                "inCombat": True,
                "attackers": [50],
                "attackerAgesMs": {"50": 100},
                "lastAttackerId": 50,
            },
        )
        gui._last_snapshot_received_at = time.monotonic()
        gui._latest_snapshot = data
        gui._begin_gathering(data, NODE)
        run_poll(gui, data)
        self.assertTrue(gui._defense_active)
        return data

    def test_fresh_close_attacker_starts_defense(self) -> None:
        gui = defense_gui()
        start = combat_snapshot(
            [ATTACKER], resources=[NODE], under_attack=False, mounted=False
        )
        gui._latest_snapshot = start
        gui._begin_gathering(start, NODE)
        gui._virtual_gamepad.calls.clear()
        gui._last_snapshot_received_at = time.monotonic()
        data = combat_snapshot(
            [ATTACKER],
            resources=[NODE],
            mounted=False,
            under_attack=True,
            combat={
                "inCombat": True,
                "attackers": [50],
                "attackerAgesMs": {"50": 100},
                "lastAttackerId": 50,
            },
        )
        run_poll(gui, data)
        gui._update_casting(data)
        self.assertTrue(gui._defense_active)
        self.assertTrue(gui._fight_active)
        self.assertEqual(gui._defense_target_id, ATTACKER["id"])
        self.assertEqual(gui._virtual_gamepad.count("press"), 1)

    def test_fresh_close_attacker_with_unmatched_id_starts_defense(self) -> None:
        gui = defense_gui()
        start = combat_snapshot(
            [ATTACKER], resources=[NODE], under_attack=False, mounted=False
        )
        gui._latest_snapshot = start
        gui._begin_gathering(start, NODE)
        gui._virtual_gamepad.calls.clear()
        gui._last_snapshot_received_at = time.monotonic()
        data = combat_snapshot(
            [ATTACKER],
            resources=[NODE],
            mounted=False,
            under_attack=True,
            combat={
                "inCombat": True,
                "attackers": [999],
                "attackerAgesMs": {"999": 100},
                "lastAttackerId": 999,
            },
        )
        run_poll(gui, data)
        gui._update_casting(data)
        self.assertTrue(gui._defense_active)
        self.assertTrue(gui._fight_active)
        self.assertEqual(gui._defense_target_id, ATTACKER["id"])
        self.assertEqual(gui._virtual_gamepad.count("press"), 1)

    def test_fresh_under_attack_without_attacker_id_starts_defense(self) -> None:
        gui = defense_gui()
        start = combat_snapshot(
            [ATTACKER], resources=[NODE], under_attack=False, mounted=False
        )
        gui._latest_snapshot = start
        gui._begin_gathering(start, NODE)
        gui._virtual_gamepad.calls.clear()
        gui._last_snapshot_received_at = time.monotonic()
        data = combat_snapshot(
            [ATTACKER],
            resources=[NODE],
            mounted=False,
            under_attack=True,
            combat={
                "inCombat": True,
                "attackers": [],
                "attackerAgesMs": {},
                "lastAttackerId": None,
            },
        )
        data["capturedAtMs"] = 10_000
        data["localPlayer"]["lastDamagedMs"] = 9_800
        run_poll(gui, data)
        gui._update_casting(data)
        self.assertTrue(gui._defense_active)
        self.assertEqual(gui._defense_target_id, ATTACKER["id"])
        self.assertEqual(gui._virtual_gamepad.count("press"), 1)

    def test_stale_unmatched_attacker_still_ends_the_fight(self) -> None:
        gui = defense_gui()
        start = combat_snapshot(
            [ATTACKER], resources=[NODE], under_attack=False, mounted=False
        )
        gui._latest_snapshot = start
        gui._begin_gathering(start, NODE)
        gui._last_snapshot_received_at = time.monotonic()
        fresh = combat_snapshot(
            [ATTACKER],
            resources=[NODE],
            mounted=False,
            under_attack=True,
            combat={
                "inCombat": True,
                "attackers": [999],
                "attackerAgesMs": {"999": 100},
                "lastAttackerId": 999,
            },
        )
        run_poll(gui, fresh)
        self.assertTrue(gui._defense_active)
        self.assertEqual(gui._defense_target_id, ATTACKER["id"])
        gui._last_snapshot_received_at = time.monotonic()
        stale = combat_snapshot(
            [ATTACKER],
            resources=[NODE],
            mounted=False,
            under_attack=True,
            combat={
                "inCombat": True,
                "attackers": [999],
                "attackerAgesMs": {"999": 3500},
                "lastAttackerId": 999,
            },
        )
        run_poll(gui, stale)
        self.assertFalse(gui._defense_active)
        self.assertFalse(gui._fight_active)
        self.assertIsNone(gui._defense_target_id)
        self.assertEqual(gui._defense_resume_node_id, NODE["id"])

    def test_fight_ends_when_attacker_leaves_range(self) -> None:
        gui = defense_gui()
        self._start_fight(gui)
        far = dict(ATTACKER, x=200.0, y=10.0)
        gui._last_snapshot_received_at = time.monotonic()
        gone = combat_snapshot(
            [far],
            resources=[NODE],
            mounted=False,
            under_attack=True,
            combat={
                "inCombat": True,
                "attackers": [50],
                "attackerAgesMs": {"50": 100},
                "lastAttackerId": 50,
            },
        )
        run_poll(gui, gone)
        self.assertFalse(gui._defense_active)
        self.assertFalse(gui._fight_active)
        self.assertIsNone(gui._defense_target_id)
        self.assertIsNone(gui._fight_target_id)
        self.assertEqual(gui._defense_resume_node_id, NODE["id"])
        self.assertIn("returning to", (gui._status_override or "").lower())

    def test_fight_ends_when_attacker_is_unconscious(self) -> None:
        gui = defense_gui()
        self._start_fight(gui)
        gui._last_snapshot_received_at = time.monotonic()
        down = combat_snapshot(
            [dict(ATTACKER, health=0.0)],
            resources=[NODE],
            mounted=False,
            under_attack=True,
            combat={
                "inCombat": True,
                "attackers": [50],
                "attackerAgesMs": {"50": 100},
                "lastAttackerId": 50,
            },
        )
        run_poll(gui, down)
        self.assertFalse(gui._defense_active)
        self.assertFalse(gui._fight_active)
        self.assertIsNone(gui._defense_target_id)
        self.assertEqual(gui._defense_resume_node_id, NODE["id"])

    def test_fight_ends_after_no_hit_for_a_few_seconds(self) -> None:
        gui = defense_gui()
        active = self._start_fight(gui)
        gui._update_casting(active)
        self.assertEqual(gui._virtual_gamepad.count("press"), 1)
        presses = gui._virtual_gamepad.count("press")
        gui._last_snapshot_received_at = time.monotonic()
        stale = combat_snapshot(
            [ATTACKER],
            resources=[NODE],
            mounted=False,
            under_attack=True,
            combat={
                "inCombat": True,
                "attackers": [50],
                "attackerAgesMs": {"50": 3500},
                "lastAttackerId": 50,
            },
        )
        run_poll(gui, stale)
        self.assertFalse(gui._defense_active)
        self.assertFalse(gui._fight_active)
        self.assertIsNone(gui._defense_target_id)
        self.assertIsNone(gui._fight_target_id)
        self.assertIsNone(gui._cast_spec)
        self.assertEqual(gui._defense_resume_node_id, NODE["id"])
        # The finished fight does not press another spell on the old hit.
        gui._update_casting(stale)
        self.assertEqual(gui._virtual_gamepad.count("press"), presses)

    def test_frozen_snapshot_hit_expires_with_time(self) -> None:
        gui = defense_gui()
        active = combat_snapshot(
            [ATTACKER],
            resources=[NODE],
            mounted=False,
            under_attack=True,
            combat={
                "inCombat": True,
                "attackers": [50],
                "attackerAgesMs": {"50": 200},
                "lastAttackerId": 50,
            },
        )
        gui._last_snapshot_received_at = time.monotonic()
        gui._latest_snapshot = active
        gui._begin_gathering(active, NODE)
        run_poll(gui, active)
        self.assertTrue(gui._defense_active)
        # The snapshot does not change, but time passes without a new hit.
        gui._last_snapshot_received_at = time.monotonic() - 3.2
        run_poll(gui, active)
        self.assertFalse(gui._defense_active)
        self.assertFalse(gui._fight_active)
        self.assertEqual(gui._defense_resume_node_id, NODE["id"])

    def test_no_stray_spell_when_target_leaves_before_cast(self) -> None:
        gui = defense_gui()
        self._start_fight(gui)
        presses = gui._virtual_gamepad.count("press")
        far = dict(ATTACKER, x=200.0, y=10.0)
        gui._virtual_gamepad.calls.clear()
        gui._last_snapshot_received_at = time.monotonic()
        gone = combat_snapshot(
            [far],
            resources=[NODE],
            mounted=False,
            under_attack=True,
            combat={
                "inCombat": True,
                "attackers": [50],
                "attackerAgesMs": {"50": 100},
                "lastAttackerId": 50,
            },
        )
        gui._update_casting(gone)
        self.assertEqual(gui._virtual_gamepad.count("press"), presses)
        self.assertIsNone(gui._defense_target_id)
        self.assertIsNone(gui._cast_spec)


class DefensePostGatherMountTests(unittest.TestCase):
    def _next_node(self) -> dict:
        return {
            "id": 9,
            "type": "log",
            "tier": 5,
            "x": 40.0,
            "y": 40.0,
            "amount": 8,
        }

    def test_fight_ends_node_finishes_mounts_then_walks_to_next_node(self) -> None:
        gui = defense_gui()
        gui._walkable_grid = [[True] * 200 for _ in range(200)]
        gui._grid_zone_key = (None, None, False)
        next_node = self._next_node()
        start = combat_snapshot(
            [],
            resources=[dict(NODE, amount=6), next_node],
            player=(10.0, 10.0),
            mounted=False,
            under_attack=False,
            combat={
                "inCombat": True,
                "attackers": [],
                "attackerAgesMs": {},
                "lastAttackerId": None,
            },
        )
        gui._latest_snapshot = start
        gui._begin_gathering(start, NODE)
        # State left behind by the ended fight during the gather.
        gui._defense_dismounting = True
        gui._defense_dismount_started_at = time.monotonic()
        gui._defense_dismount_assumed = True
        gui._defense_dismounted_by_defense = True
        gui._defense_resume_node_id = NODE["id"]
        gui._mount_returning = True
        gui._mount_lost_position = (10.0, 10.0)
        gui._mount_attempts = 1
        gui._mount_press_at = time.monotonic() + 5.0
        gui._walk_mount_ok = False
        gui._active_dirs = ["right"]
        gui._cast_spec = DEFAULT_ROTATION[0]
        gui._cast_confirmed = False
        gui._cast_release_at = time.monotonic() + 0.1
        gui._virtual_gamepad.calls.clear()
        # The fight is over (stale inCombat stays on) and the node is empty.
        finished = combat_snapshot(
            [],
            resources=[dict(NODE, amount=0), next_node],
            player=(10.0, 10.0),
            mounted=False,
            under_attack=False,
            combat={
                "inCombat": True,
                "attackers": [],
                "attackerAgesMs": {},
                "lastAttackerId": None,
            },
        )
        gui._latest_snapshot = finished
        run_poll(gui, finished)
        gui._update_resource_path(finished)
        self.assertEqual(gui._auto_move_phase, "post_gather")
        self.assertFalse(gui._defense_active)
        self.assertFalse(gui._defense_dismounting)
        self.assertIsNone(gui._defense_resume_node_id)
        self.assertFalse(gui._mount_returning)
        self.assertIsNone(gui._mount_lost_position)
        self.assertEqual(gui._active_dirs, [])
        self.assertIsNone(gui._cast_spec)
        self.assertIn(("release_button", "x"), gui._virtual_gamepad.calls)
        gui._remount_deadline = time.monotonic() - 1.0
        bumpers = gui._virtual_gamepad.count("bumper")
        # On foot after the node: press the mount key and wait.
        gui._update_mount(finished)
        gui._update_resource_path(finished)
        self.assertEqual(gui._virtual_gamepad.count("bumper"), bumpers + 1)
        self.assertEqual(gui._auto_move_phase, "post_gather")
        self.assertEqual(gui._active_dirs, [])
        gui._update_virtual_gamepad()
        self.assertEqual(gui._virtual_gamepad.count("move"), 0)
        # Feed shows mounted: no new press, travel to the next node starts.
        mounted = combat_snapshot(
            [],
            resources=[next_node],
            player=(10.0, 10.0),
            mounted=True,
            under_attack=False,
            combat={
                "inCombat": True,
                "attackers": [],
                "attackerAgesMs": {},
                "lastAttackerId": None,
            },
        )
        gui._latest_snapshot = mounted
        self.assertFalse(gui._update_mount(mounted))
        gui._update_resource_path(mounted)
        self.assertEqual(gui._auto_move_phase, "travel")
        self.assertEqual(gui._target_resource["id"], next_node["id"])
        self.assertEqual(gui._virtual_gamepad.count("bumper"), bumpers + 1)
        # The bot now walks to the next node.
        x, y = 10.0, 10.0
        for _ in range(400):
            data = combat_snapshot(
                [],
                resources=[next_node],
                player=(x, y),
                mounted=True,
                under_attack=False,
                combat={
                    "inCombat": True,
                    "attackers": [],
                    "attackerAgesMs": {},
                    "lastAttackerId": None,
                },
            )
            gui._latest_snapshot = data
            self.assertFalse(gui._update_combat_pause(data))
            gui._update_auto_defense(data)
            self.assertFalse(gui._update_mount(data))
            self.assertTrue(gui._ensure_mounted_for_walk(data))
            gui._update_resource_path(data)
            gui._update_virtual_gamepad()
            if gui._auto_move_phase == "gathering":
                break
            dirs = list(gui._active_dirs)
            self.assertTrue(dirs, f"stopped while walking at {(x, y)}")
            if "right" in dirs:
                x += 0.5
            if "left" in dirs:
                x -= 0.5
            if "down" in dirs:
                y += 0.5
            if "up" in dirs:
                y -= 0.5
        self.assertEqual(gui._auto_move_phase, "gathering")
        self.assertEqual(gui._gather_target["id"], next_node["id"])
        self.assertGreater(gui._virtual_gamepad.count("move"), 0)

    def test_mount_press_is_retried_while_feed_still_shows_not_mounted(self) -> None:
        gui = defense_gui()
        gui._auto_move_phase = "post_gather"
        gui._remount_deadline = time.monotonic() - 1.0
        next_node = self._next_node()
        data = combat_snapshot(
            [],
            resources=[next_node],
            player=(10.0, 10.0),
            mounted=False,
            under_attack=False,
            combat={
                "inCombat": True,
                "attackers": [],
                "attackerAgesMs": {},
                "lastAttackerId": None,
            },
        )
        gui._latest_snapshot = data
        gui._virtual_gamepad.calls.clear()
        gui._update_mount(data)
        gui._update_resource_path(data)
        self.assertEqual(gui._virtual_gamepad.count("bumper"), 1)
        self.assertEqual(gui._auto_move_phase, "post_gather")
        self.assertEqual(gui._active_dirs, [])
        self.assertGreater(gui._walk_mount_press_at, time.monotonic())
        # A poll inside the mount wait does not press again or move.
        gui._update_resource_path(data)
        self.assertEqual(gui._virtual_gamepad.count("bumper"), 1)
        self.assertEqual(gui._auto_move_phase, "post_gather")
        gui._update_virtual_gamepad()
        self.assertEqual(gui._virtual_gamepad.count("move"), 0)
        # The wait ends and the feed still says not mounted: press again.
        gui._walk_mount_press_at = time.monotonic() - 0.01
        gui._update_resource_path(data)
        self.assertEqual(gui._virtual_gamepad.count("bumper"), 2)
        self.assertEqual(gui._auto_move_phase, "post_gather")
        self.assertEqual(gui._active_dirs, [])
        gui._update_virtual_gamepad()
        self.assertEqual(gui._virtual_gamepad.count("move"), 0)
        # Mounted arrives: no extra press, travel starts.
        mounted = combat_snapshot(
            [],
            resources=[next_node],
            player=(10.0, 10.0),
            mounted=True,
            under_attack=False,
            combat={
                "inCombat": True,
                "attackers": [],
                "attackerAgesMs": {},
                "lastAttackerId": None,
            },
        )
        gui._update_resource_path(mounted)
        self.assertEqual(gui._auto_move_phase, "travel")
        self.assertEqual(gui._target_resource["id"], next_node["id"])
        self.assertEqual(gui._virtual_gamepad.count("bumper"), 2)


class DefenseKillCastTests(unittest.TestCase):
    SPELL = DEFAULT_ROTATION[0]

    def _start_fight_with_cast(self, gui: RadarGui) -> dict:
        start = combat_snapshot(
            [ATTACKER, NEXT_ENEMY],
            resources=[NODE],
            mounted=False,
            under_attack=False,
        )
        gui._latest_snapshot = start
        gui._begin_gathering(start, NODE)
        gui._virtual_gamepad.calls.clear()
        gui._last_snapshot_received_at = time.monotonic()
        hit = combat_snapshot(
            [ATTACKER, NEXT_ENEMY],
            resources=[NODE],
            mounted=False,
            under_attack=True,
            combat={
                "inCombat": True,
                "attackers": [50],
                "attackerAgesMs": {"50": 100},
                "lastAttackerId": 50,
            },
        )
        gui._latest_snapshot = hit
        run_poll(gui, hit)
        gui._update_casting(hit)
        self.assertTrue(gui._defense_active)
        self.assertEqual(gui._defense_target_id, ATTACKER["id"])
        self.assertEqual(gui._virtual_gamepad.count("press"), 1)
        self.assertIsNotNone(gui._cast_spec)
        return hit

    def test_target_death_stops_cast_and_does_not_pick_idle_mob(self) -> None:
        gui = defense_gui()
        self._start_fight_with_cast(gui)
        killed = combat_snapshot(
            [NEXT_ENEMY],
            resources=[NODE],
            mounted=False,
            under_attack=False,
            combat={
                "inCombat": True,
                "attackers": [50],
                "attackerAgesMs": {"50": 100},
                "lastAttackerId": 50,
                "deadIds": [50],
            },
        )
        gui._latest_snapshot = killed
        gui._last_snapshot_received_at = time.monotonic()
        # Same poll order as the app: fight state, defense, then casting.
        run_poll(gui, killed)
        gui._update_casting(killed)
        self.assertFalse(gui._defense_active)
        self.assertFalse(gui._fight_active)
        self.assertIsNone(gui._defense_target_id)
        self.assertIsNone(gui._fight_target_id)
        self.assertIsNone(gui._cast_spec)
        self.assertEqual(gui._virtual_gamepad.count("press"), 1)
        # A second tick with the same stale kill feed must not start again.
        run_poll(gui, killed)
        gui._update_casting(killed)
        self.assertFalse(gui._defense_active)
        self.assertIsNone(gui._defense_target_id)
        self.assertEqual(gui._virtual_gamepad.count("press"), 1)

    def test_death_snapshot_cancels_a_pending_cast_press(self) -> None:
        gui = defense_gui()
        self._start_fight_with_cast(gui)
        gui._spells = [
            SimpleNamespace(
                name="spell_1",
                button="x",
                cooldown=8.0,
                cast_time=0.0,
                enabled=True,
                modifier=None,
                confirm=True,
            )
        ]
        gui._cast_spec = self.SPELL
        gui._cast_confirmed = False
        gui._cast_release_at = time.monotonic() - 1.0
        killed = combat_snapshot(
            [NEXT_ENEMY],
            resources=[NODE],
            mounted=False,
            under_attack=False,
            combat={
                "inCombat": True,
                "attackers": [50],
                "attackerAgesMs": {"50": 100},
                "lastAttackerId": 50,
                "deadIds": [50],
            },
        )
        gui._latest_snapshot = killed
        gui._last_snapshot_received_at = time.monotonic()
        # Cast release time is due, but validation runs first: no confirm.
        gui._update_casting(killed)
        self.assertIsNone(gui._cast_spec)
        self.assertFalse(gui._cast_confirmed)
        self.assertEqual(gui._virtual_gamepad.count("press"), 1)
        self.assertIn(("release_button", "x"), gui._virtual_gamepad.calls)

    def test_new_hit_from_another_mob_starts_defense_again(self) -> None:
        gui = defense_gui()
        self._start_fight_with_cast(gui)
        killed = combat_snapshot(
            [NEXT_ENEMY],
            resources=[NODE],
            mounted=False,
            under_attack=False,
            combat={
                "inCombat": True,
                "attackers": [50],
                "attackerAgesMs": {"50": 100},
                "lastAttackerId": 50,
                "deadIds": [50],
            },
        )
        gui._latest_snapshot = killed
        run_poll(gui, killed)
        gui._update_casting(killed)
        self.assertFalse(gui._defense_active)
        # The bot is back at the node gathering when the next mob hits.
        gui._auto_move_phase = "gathering"
        gui._gather_target = dict(NODE)
        gui._gather_presses = 1
        gui._combat_pause_active = False
        gui._defense_resume_node_id = None
        gui._next_action_at = 0.0
        press_before = gui._virtual_gamepad.count("press")
        new_hit = combat_snapshot(
            [NEXT_ENEMY],
            resources=[NODE],
            mounted=False,
            under_attack=True,
            combat={
                "inCombat": True,
                "attackers": [52],
                "attackerAgesMs": {"52": 100},
                "lastAttackerId": 52,
                "deadIds": [50],
            },
        )
        gui._latest_snapshot = new_hit
        gui._last_snapshot_received_at = time.monotonic()
        run_poll(gui, new_hit)
        gui._update_casting(new_hit)
        self.assertTrue(gui._defense_active)
        self.assertTrue(gui._fight_active)
        self.assertEqual(gui._defense_target_id, NEXT_ENEMY["id"])
        self.assertEqual(gui._fight_target_id, NEXT_ENEMY["id"])
        self.assertEqual(gui._virtual_gamepad.count("press"), press_before + 1)


class DefenseRetreatTests(unittest.TestCase):
    def test_low_health_retreats_away_and_does_not_cast(self) -> None:
        gui = defense_gui(retreat=40)
        data = combat_snapshot(
            [ATTACKER],
            resources=[NODE],
            health=300.0,
            max_health=1000.0,
            combat={"inCombat": True, "attackers": [50], "lastAttackerId": 50},
        )
        gui._latest_snapshot = data
        gui._begin_gathering(data, NODE)
        run_poll(gui, data)
        self.assertTrue(gui._defense_retreating)
        self.assertEqual(gui._active_dirs, ["left"])
        self.assertIn("retreating", (gui._status_override or "").lower())
        gui._path_arrived = False
        gui._update_virtual_gamepad()
        self.assertEqual(gui._virtual_gamepad.count("move"), 1)
        gui._update_casting(data)
        self.assertEqual(gui._virtual_gamepad.count("press"), 0)

    def test_two_attackers_retreat_even_at_good_health(self) -> None:
        gui = defense_gui(retreat=10)
        data = combat_snapshot(
            [ATTACKER, CLOSER],
            resources=[NODE],
            health=950.0,
            max_health=1000.0,
            combat={
                "inCombat": True,
                "attackers": [50, 51],
                "lastAttackerId": 51,
            },
        )
        gui._latest_snapshot = data
        gui._begin_gathering(data, NODE)
        run_poll(gui, data)
        self.assertTrue(gui._defense_retreating)
        self.assertIn("2 attackers", gui._status_override or "")

    def test_retreat_avoids_a_no_walk_zone(self) -> None:
        gui = defense_gui(retreat=50)
        grid = [[True] * 200 for _ in range(200)]
        # A pink no-walk area to the left of the player, where the direct
        # away direction points (attacker is on the right).
        for row in range(85, 120):
            for col in range(85, 102):
                grid[row][col] = False
        gui._walkable_grid = grid
        gui._grid_width = 200
        gui._grid_height = 200
        gui._mask_missing = False
        attacker = dict(ATTACKER, x=15.0, y=12.5)
        data = combat_snapshot(
            [attacker],
            resources=[NODE],
            player=(12.5, 12.5),
            health=300.0,
            max_health=1000.0,
            combat={"inCombat": True, "attackers": [50], "lastAttackerId": 50},
        )
        gui._latest_snapshot = data
        gui._begin_gathering(data, NODE)
        run_poll(gui, data)
        self.assertTrue(gui._defense_retreating)
        self.assertNotIn("left", gui._active_dirs)
        self.assertIn(gui._active_dirs, (["up"], ["down"]))
        # The chosen direction moves into a walkable cell.
        step = (0, 1) if "down" in gui._active_dirs else (0, -1)
        if "right" in gui._active_dirs:
            step = (1, step[1])
        elif "left" in gui._active_dirs:
            step = (-1, step[1])
        self.assertTrue(grid[102 + step[1]][102 + step[0]])

    def test_retreat_presses_dismount_ability_with_cooldown(self) -> None:
        gui = defense_gui(retreat=50)
        gui._dismount_ability_enabled = SimpleNamespace(get=lambda: True)
        gui._dismount_cooldown = SimpleNamespace(get=lambda: "0.0")
        gui._ability_cooldown = SimpleNamespace(get=lambda: "0.0")
        low = combat_snapshot(
            [ATTACKER],
            resources=[NODE],
            mounted=False,
            health=300.0,
            max_health=1000.0,
            combat={"inCombat": True, "attackers": [50], "lastAttackerId": 50},
        )
        gui._latest_snapshot = low
        gui._begin_gathering(low, NODE)
        gui._virtual_gamepad.calls.clear()
        # The dismount cooldown still runs: no LT press yet.
        gui._ability_ready_at = time.monotonic() + 5.0
        run_poll(gui, low)
        self.assertTrue(gui._defense_retreating)
        self.assertEqual(gui._virtual_gamepad.count("lt"), 0)
        # Cooldown over: one LT press while retreating.
        gui._ability_ready_at = time.monotonic() - 0.1
        run_poll(gui, low)
        self.assertEqual(gui._virtual_gamepad.count("lt"), 1)
        gui._update_dismount_ability(low)
        self.assertEqual(gui._virtual_gamepad.count("lt"), 1)
        # The ability cooldown blocks a press on the next retreat.
        gui._ability_cooldown = SimpleNamespace(get=lambda: "30.0")
        gui._ability_last_press_at = time.monotonic()
        gui._defense_retreating = False
        gui._defense_retreat_cooldown_until = None
        run_poll(gui, low)
        self.assertTrue(gui._defense_retreating)
        self.assertEqual(gui._virtual_gamepad.count("lt"), 1)
        # After the ability cooldown, the retreat presses LT again.
        gui._ability_last_press_at = time.monotonic() - 31.0
        run_poll(gui, low)
        self.assertEqual(gui._virtual_gamepad.count("lt"), 2)

    def test_settings_helpers_clamp_and_normalize(self) -> None:
        self.assertEqual(defense_rules.clamp_retreat_percent(100, 30), 90)
        self.assertEqual(defense_rules.clamp_retreat_percent(1, 30), 5)
        self.assertEqual(defense_rules.clamp_retreat_percent("bad", 30), 30)
        self.assertEqual(defense_rules.normalize_potion_button("dpad_up"), "dpad_up")
        self.assertEqual(defense_rules.normalize_potion_button("bad"), "off")
        self.assertEqual(defense_rules.normalize_interrupt_spell("spell_2"), "spell_2")
        self.assertEqual(defense_rules.normalize_interrupt_spell(None), "spell_3")
        self.assertEqual(defense_rules.normalize_interrupt_spell("bad"), "off")


class DefenseFullLoopTests(unittest.TestCase):
    def test_walk_gather_defend_finish_saved_node_then_walk_to_next(self) -> None:
        gui = defense_gui()
        gui._walkable_grid = [[True] * 200 for _ in range(200)]
        gui._grid_zone_key = (None, None, False)
        node = dict(NODE, amount=6)
        next_node = {
            "id": 9,
            "type": "log",
            "tier": 5,
            "x": 40.0,
            "y": 40.0,
            "amount": 8,
        }
        start = combat_snapshot(
            [],
            resources=[node, next_node],
            player=(30.0, 30.0),
            mounted=True,
            under_attack=False,
            combat={"inCombat": False},
        )
        gui._latest_snapshot = start
        gui._update_resource_path(start)
        end, moved, defense_started = walk_under_attack(
            gui, node, (30.0, 30.0), attacked=False
        )
        self.assertTrue(moved)
        self.assertFalse(defense_started)
        self.assertEqual(gui._auto_move_phase, "gathering")
        self.assertEqual(gui._gather_target["id"], node["id"])
        self.assertEqual(gui._gather_presses, 1)
        self.assertEqual(gui._virtual_gamepad.count("bumper"), 1)

        # The arrival gather press dismounted the character and the first
        # charge drop took the node below the normal pick limit. The gather
        # must keep going on this node.
        first_tick = combat_snapshot(
            [],
            resources=[dict(node, amount=2), next_node],
            player=end,
            mounted=False,
            under_attack=False,
            combat={"inCombat": False},
        )
        gui._latest_snapshot = first_tick
        gui._update_resource_path(first_tick)
        self.assertEqual(gui._auto_move_phase, "gathering")
        self.assertEqual(gui._gather_target["id"], node["id"])
        self.assertEqual(gui._gather_presses, 1)

        # An attack while gathering starts defense and saves the node.
        attacked = combat_snapshot(
            [ATTACKER],
            resources=[dict(node, amount=2), next_node],
            player=end,
            mounted=False,
            under_attack=True,
            combat={
                "inCombat": True,
                "attackers": [50],
                "lastAttackerId": 50,
            },
        )
        gui._latest_snapshot = attacked
        run_poll(gui, attacked)
        self.assertTrue(gui._defense_active)
        self.assertEqual(gui._defense_node["id"], node["id"])
        self.assertEqual(gui._auto_move_phase, "travel")
        run_poll(gui, attacked)

        # The attacker dies. Defense must return to the same half-empty node,
        # not drop it because it is now below the pick limit.
        killed = combat_snapshot(
            [],
            resources=[dict(node, amount=2), next_node],
            player=end,
            mounted=True,
            under_attack=False,
            combat={"inCombat": False, "deadIds": [50]},
        )
        gui._latest_snapshot = killed
        run_poll(gui, killed)
        self.assertFalse(gui._defense_active)
        self.assertEqual(gui._defense_resume_node_id, node["id"])
        self.assertEqual(gui._target_resource["id"], node["id"])

        x, y = end
        for _ in range(120):
            data = combat_snapshot(
                [],
                resources=[dict(node, amount=2), next_node],
                player=(x, y),
                mounted=True,
                under_attack=False,
                combat={"inCombat": False},
            )
            gui._latest_snapshot = data
            gui._update_resource_path(data)
            if gui._auto_move_phase == "gathering":
                break
            dirs = list(gui._active_dirs)
            self.assertTrue(dirs, f"stopped while returning at {(x, y)}")
            if "right" in dirs:
                x += 0.5
            if "left" in dirs:
                x -= 0.5
            if "down" in dirs:
                y += 0.5
            if "up" in dirs:
                y -= 0.5
        self.assertEqual(gui._auto_move_phase, "gathering")
        self.assertEqual(gui._gather_target["id"], node["id"])
        self.assertIsNone(gui._defense_resume_node_id)
        self.assertEqual(gui._gather_presses, 1)

        # The node is still not empty: one more gather tick keeps it.
        still_there = combat_snapshot(
            [],
            resources=[dict(node, amount=2), next_node],
            player=(x, y),
            mounted=True,
            under_attack=False,
            combat={"inCombat": False},
        )
        gui._latest_snapshot = still_there
        gui._update_resource_path(still_there)
        self.assertEqual(gui._auto_move_phase, "gathering")
        self.assertEqual(gui._gather_target["id"], node["id"])

        # Now the node is empty. The loop picks the next node and walks there.
        done = combat_snapshot(
            [],
            resources=[next_node],
            player=(x, y),
            mounted=True,
            under_attack=False,
            combat={"inCombat": False},
        )
        gui._latest_snapshot = done
        gui._update_resource_path(done)
        self.assertEqual(gui._auto_move_phase, "post_gather")
        gui._remount_deadline = time.monotonic() - 1.0
        gui._update_resource_path(done)
        self.assertEqual(gui._auto_move_phase, "travel")
        self.assertEqual(gui._target_resource["id"], next_node["id"])
        self.assertEqual(gui._selected_resource_id, next_node["id"])
        self.assertTrue(gui._waypoints)
        for _ in range(400):
            data = combat_snapshot(
                [],
                resources=[next_node],
                player=(x, y),
                mounted=True,
                under_attack=False,
                combat={"inCombat": False},
            )
            gui._latest_snapshot = data
            gui._update_resource_path(data)
            if gui._auto_move_phase == "gathering":
                break
            dirs = list(gui._active_dirs)
            self.assertTrue(dirs, f"stopped while walking to next at {(x, y)}")
            if "right" in dirs:
                x += 0.5
            if "left" in dirs:
                x -= 0.5
            if "down" in dirs:
                y += 0.5
            if "up" in dirs:
                y -= 0.5
        self.assertEqual(gui._auto_move_phase, "gathering")
        self.assertEqual(gui._gather_target["id"], next_node["id"])

    def test_saved_node_that_was_skipped_does_not_block_the_next_node(self) -> None:
        gui = defense_gui()
        gui._walkable_grid = [[True] * 200 for _ in range(200)]
        gui._grid_zone_key = (None, None, False)
        node = dict(NODE, amount=6)
        next_node = {
            "id": 9,
            "type": "log",
            "tier": 5,
            "x": 40.0,
            "y": 40.0,
            "amount": 8,
        }
        gui._defense_resume_node_id = node["id"]
        gui._unreachable_ids[node["id"]] = time.monotonic()
        data = combat_snapshot(
            [],
            resources=[node, next_node],
            player=(30.0, 30.0),
            mounted=True,
            under_attack=False,
            combat={"inCombat": False},
        )
        gui._latest_snapshot = data
        gui._update_resource_path(data)
        self.assertIsNone(gui._defense_resume_node_id)
        self.assertEqual(gui._target_resource["id"], next_node["id"])
        self.assertTrue(gui._active_dirs or gui._waypoints)

    def test_skipping_a_target_clears_the_saved_defense_node(self) -> None:
        gui = defense_gui()
        gui._defense_resume_node_id = NODE["id"]
        gui._skip_unreachable_target(NODE)
        self.assertIsNone(gui._defense_resume_node_id)
        gui._defense_resume_node_id = NODE["id"]
        gui._skip_empty_target(NODE)
        self.assertIsNone(gui._defense_resume_node_id)


if __name__ == "__main__":
    unittest.main()
