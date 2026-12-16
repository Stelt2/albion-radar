"""Headless tests for the smart node pick score and the recent-node memory.

The pure tests call ``pick_node`` and ``NodeMemory`` directly. The GUI tests
build a bare ``RadarGui`` without ``__init__`` and use fake snapshots, so they
do not open a Tk window or need the game.
"""

import time
import unittest

from ass_radar.relay.node_priority import (
    DANGER_MEMORY_SECONDS,
    RECENT_NODE_COOLDOWN_SECONDS,
    NodeMemory,
    pick_node,
    zone_is_dangerous,
)

from test_gather_flow import make_gui, snapshot


def node(
    node_id,
    x,
    y=0.0,
    *,
    tier=5,
    amount=None,
    enchantment=0,
    node_type="log",
):
    """Return a candidate node like the ones the radar snapshot holds."""
    data = {
        "id": node_id,
        "type": node_type,
        "x": float(x),
        "y": float(y),
        "tier": tier,
    }
    if amount is not None:
        data["amount"] = amount
    if enchantment:
        data["enchantment"] = enchantment
    return data


class RouteDistanceScoreTests(unittest.TestCase):
    def test_the_route_distance_decides_not_the_straight_line(self) -> None:
        shorter_line = node(1, 20.0)
        longer_line = node(2, 40.0)
        # The route to node 1 goes around a wall, so it is longer in real walk
        # distance even though the straight line is shorter.
        picked = pick_node(
            [shorter_line, longer_line],
            [],
            route_distances={1: 100.0, 2: 20.0},
            route_times={1: 12.5, 2: 2.5},
        )
        self.assertEqual(picked["id"], 2)

    def test_the_walk_time_is_part_of_the_score(self) -> None:
        slow = node(1, 20.0)
        fast = node(2, 20.0)
        picked = pick_node(
            [slow, fast],
            [],
            route_distances={1: 20.0, 2: 20.0},
            route_times={1: 20.0, 2: 4.0},
        )
        self.assertEqual(picked["id"], 2)

    def test_the_live_pick_walks_around_a_wall_not_through_it(self) -> None:
        gui = make_gui()
        grid = [[True] * 200 for _ in range(200)]
        # A wall column blocks the straight line to the nearer node at x=30.
        for y in range(0, 107):
            grid[y][105] = False
        gui._walkable_grid = grid
        gui._grid_zone_key = (None, None, False)
        behind_wall = node(1, 30.0, 0.0)  # straight 30, route goes around
        open_ground = node(2, -40.0, 0.0)  # straight 40, route 40
        picked = gui._select_next_resource(
            {"resources": [behind_wall, open_ground]}, 0.0, 0.0, set()
        )
        self.assertEqual(picked["id"], 2)


class NearbyGroupTests(unittest.TestCase):
    def test_a_small_group_beats_a_single_nearer_node(self) -> None:
        single = node(1, 20.0)
        group_a = node(2, 33.0)
        group_b = node(3, 34.0)
        picked = pick_node([single, group_a, group_b], [])
        self.assertEqual(picked["id"], 2)

    def test_a_group_does_not_hide_a_much_shorter_walk(self) -> None:
        single = node(1, 2.0)
        group_a = node(2, 80.0)
        group_b = node(3, 81.0)
        picked = pick_node([single, group_a, group_b], [])
        self.assertEqual(picked["id"], 1)


class TieBreakTests(unittest.TestCase):
    def test_more_charges_wins_an_equal_score(self) -> None:
        few = node(1, 20.0, amount=5)
        many = node(2, 20.0, amount=9)
        picked = pick_node([few, many], [])
        self.assertEqual(picked["id"], 2)

    def test_higher_tier_wins_when_charges_are_equal(self) -> None:
        low = node(1, 20.0, tier=5, amount=6)
        high = node(2, 20.0, tier=7, amount=6)
        picked = pick_node([low, high], [])
        self.assertEqual(picked["id"], 2)

    def test_higher_enchantment_wins_when_tier_and_charges_are_equal(self) -> None:
        base = node(1, 20.0, tier=5, amount=6)
        enchanted = node(2, 20.0, tier=5, amount=6, enchantment=2)
        picked = pick_node([base, enchanted], [])
        self.assertEqual(picked["id"], 2)

    def test_the_type_order_still_wins_over_the_score(self) -> None:
        near_log = node(1, 5.0, node_type="log")
        far_rock = node(2, 60.0, node_type="rock")
        picked = pick_node([near_log, far_rock], ["rock", "log"])
        self.assertEqual(picked["id"], 2)

    def test_prefer_higher_tier_still_wins_over_the_walk_distance(self) -> None:
        near_low = node(1, 2.0, tier=7)
        far_high = node(2, 40.0, tier=8)
        picked = pick_node(
            [near_low, far_high],
            [],
            prefer_higher_tier=True,
            route_distances={1: 2.0, 2: 40.0},
        )
        self.assertEqual(picked["id"], 2)


class DangerScoreTests(unittest.TestCase):
    def test_a_mob_near_a_node_adds_a_penalty(self) -> None:
        near_mob = node(1, 20.0, 0.0)
        safe = node(2, 0.0, 20.0)
        picked = pick_node(
            [near_mob, safe],
            [],
            mob_positions=[(20.0, 2.0)],
        )
        self.assertEqual(picked["id"], 2)

    def test_a_far_mob_does_not_change_the_pick(self) -> None:
        near_node = node(1, 10.0, 0.0)
        far_node = node(2, 30.0, 0.0)
        picked = pick_node(
            [near_node, far_node],
            [],
            mob_positions=[(100.0, 100.0)],
        )
        self.assertEqual(picked["id"], 1)

    def test_a_red_or_restricted_zone_is_detected(self) -> None:
        for pvp_type in ("red", "black", "RESTRICTED"):
            with self.subTest(pvp_type=pvp_type):
                self.assertTrue(zone_is_dangerous(pvp_type, ""))
        self.assertTrue(zone_is_dangerous("yellow", "CORRUPTED_DUNGEON"))
        self.assertTrue(zone_is_dangerous("", "HARDCORE"))
        self.assertFalse(zone_is_dangerous("safe", "PLAYERCITY_SAFEAREA"))
        self.assertFalse(zone_is_dangerous("yellow", "OPENPVP_YELLOW"))
        self.assertFalse(zone_is_dangerous(None, None))

    def test_a_node_in_a_safe_zone_beats_a_node_in_a_red_zone(self) -> None:
        red_node = dict(node(1, 20.0), pvpType="red")
        safe_node = dict(node(2, 20.0), pvpType="safe")
        picked = pick_node(
            [red_node, safe_node],
            [],
            zone_pvp_type="red",
        )
        self.assertEqual(picked["id"], 2)

    def test_a_recent_danger_place_adds_a_penalty(self) -> None:
        dangerous = node(1, 10.0, 0.0)
        safe = node(2, 50.0, 0.0)
        now = 1000.0
        picked = pick_node(
            [dangerous, safe],
            [],
            recent_danger=[(10.0, 0.0, now - 30.0)],
            now=now,
        )
        self.assertEqual(picked["id"], 2)

    def test_an_old_danger_place_is_forgotten(self) -> None:
        nearer = node(1, 10.0, 0.0)
        farther = node(2, 12.0, 0.0)
        now = 1000.0
        picked = pick_node(
            [nearer, farther],
            [],
            recent_danger=[(10.0, 0.0, now - DANGER_MEMORY_SECONDS - 1.0)],
            now=now,
        )
        self.assertEqual(picked["id"], 1)


class RecentNodeMemoryTests(unittest.TestCase):
    def test_memory_keeps_a_node_for_the_cooldown_and_then_drops_it(self) -> None:
        memory = NodeMemory()
        memory.remember_node(7, 100.0)
        self.assertTrue(memory.is_recent(7, 100.0 + RECENT_NODE_COOLDOWN_SECONDS - 1.0))
        self.assertFalse(memory.is_recent(7, 100.0 + RECENT_NODE_COOLDOWN_SECONDS))
        memory.prune(100.0 + RECENT_NODE_COOLDOWN_SECONDS)
        self.assertEqual(memory.recent_nodes, {})

    def test_danger_memory_keeps_a_spot_for_a_few_minutes(self) -> None:
        memory = NodeMemory()
        memory.remember_danger(12.0, -4.0, 100.0)
        memory.prune(100.0 + DANGER_MEMORY_SECONDS - 1.0)
        self.assertEqual(len(memory.danger_spots), 1)
        memory.prune(100.0 + DANGER_MEMORY_SECONDS)
        self.assertEqual(memory.danger_spots, [])

    def test_a_recent_node_is_not_picked_while_another_exists(self) -> None:
        nearer_recent = node(1, 5.0)
        farther_fresh = node(2, 30.0)
        now = 500.0
        picked = pick_node(
            [nearer_recent, farther_fresh],
            [],
            recent_nodes={1: now - 10.0},
            now=now,
        )
        self.assertEqual(picked["id"], 2)

    def test_a_recent_node_comes_back_after_the_cooldown(self) -> None:
        nearer = node(1, 5.0)
        farther = node(2, 30.0)
        now = 500.0
        stale = now - RECENT_NODE_COOLDOWN_SECONDS - 1.0
        picked = pick_node(
            [nearer, farther],
            [],
            recent_nodes={1: stale},
            now=now,
        )
        self.assertEqual(picked["id"], 1)

    def test_the_only_recent_node_is_still_picked(self) -> None:
        only = node(1, 5.0)
        now = 500.0
        picked = pick_node(
            [only],
            [],
            recent_nodes={1: now},
            now=now,
        )
        self.assertEqual(picked["id"], 1)

    def test_the_gather_start_remembers_the_node(self) -> None:
        gui = make_gui()
        target = node(1, 10.0, 10.0, amount=8)
        other = node(2, 40.0, 10.0, amount=8)
        gui._begin_gathering(snapshot([target, other]), target)
        memory = gui._memory()
        self.assertTrue(memory.is_recent(1, time.monotonic()))
        # The finished node is skipped while a fresh node is in view.
        picked = gui._select_next_resource(
            {"resources": [target, other]}, 10.0, 10.0, set()
        )
        self.assertEqual(picked["id"], 2)

    def test_the_gather_end_remembers_the_cluster(self) -> None:
        gui = make_gui()
        target = node(1, 10.0, 10.0, amount=8)
        neighbour = node(2, 10.4, 10.2, amount=8)
        fresh = node(3, 40.0, 10.0, amount=8)
        data = snapshot([target, neighbour, fresh])
        gui._latest_snapshot = data
        gui._begin_gathering(data, target)
        gui._start_post_gather()
        memory = gui._memory()
        now = time.monotonic()
        self.assertTrue(memory.is_recent(1, now))
        self.assertTrue(memory.is_recent(2, now))
        picked = gui._select_next_resource(
            {"resources": [target, neighbour, fresh]}, 10.0, 10.0, set()
        )
        self.assertEqual(picked["id"], 3)


class DefenseDangerMemoryTests(unittest.TestCase):
    def test_defense_start_remembers_the_player_place(self) -> None:
        from test_auto_defense import ATTACKER, CLOSER, NODE, combat_snapshot, defense_gui, run_poll

        gui = defense_gui()
        start = combat_snapshot([ATTACKER, CLOSER], resources=[NODE])
        gui._latest_snapshot = start
        gui._begin_gathering(start, NODE)
        data = combat_snapshot(
            [ATTACKER, CLOSER],
            resources=[NODE],
            combat={"inCombat": True, "attackers": [50], "lastAttackerId": 50},
        )
        run_poll(gui, data)
        self.assertTrue(gui._defense_active)
        memory = gui._memory()
        self.assertEqual(len(memory.danger_spots), 1)
        x, y, _stamp = memory.danger_spots[0]
        self.assertAlmostEqual(x, NODE["x"])
        self.assertAlmostEqual(y, NODE["y"])


if __name__ == "__main__":
    unittest.main()
