"""Scheduled solo hiding, public information boundaries and offline replay."""
import copy
import json
import unittest
from pathlib import Path

from transit_seek.agents import baseline_action, baseline_hide_transit
from transit_seek.game import InvalidAction, InvalidHiderAction, Network, Rules
from transit_seek.runner import verify_replay
from transit_seek.solo import Solo, replay, replay_start


def network():
    # A later express overtakes the first departure. C can be reached by
    # transferring at B, but the direct trip exceeds the hiding deadline.
    edges = [
        ("A", "B", [[100, 145], [110, 120], [160, 180]], None),
        ("A", "C", [[115, 170], [165, 185]], None),
        ("A", "D", [[90, 101]], None),
        ("B", "C", [[120, 160], [180, 200]], None),
        ("B", "D", [[119, 123]], None),
        ("B", "E", [], 15),
        ("E", "A", [], 25),
    ]
    return Network({
        "format": "transit-seek-graph-v2",
        "schedule": {"format": "transit-seek-timetable-v1", "start_time_seconds": 100},
        "nodes": [dict(id=s, x_m=i * 300, y_m=i, routes=["X"]) for i, s in enumerate("ABCDE")],
        "edges": [dict({"from": a, "to": b}, mode="transit", seconds=1, departures=departures,
                       walk_seconds=walk) for a, b, departures, walk in edges],
    })


def move(stop):
    return {"type": "hider_move", "to": stop}


LOCK = {"type": "lock_in"}


class HiderTransitTest(unittest.TestCase):
    def setUp(self):
        self.net = network()
        self.game = Solo(self.net, 10, hide_budget_seconds=60)

    def test_illegal_actions_are_atomic(self):
        g = self.game
        self.assertEqual(g.phase, "hiding")
        self.assertEqual((g.hiding_stop, g.hide_elapsed), ("A", 0))
        self.assertEqual(g.hider_observation()["legal_actions"], [move("B")])
        for action in [LOCK, move("C"), move("D"), move("E"), {"type": "pass"}, move("B") | {"extra": 1}]:
            with self.assertRaises(InvalidHiderAction):
                g.hide_step(action)
        with self.assertRaises(InvalidAction):
            g.step({"type": "pass"})
        self.assertEqual(g.hiding_events, [])
        self.assertEqual(g.elapsed, 0)
        g.hide_step(move("B"))
        self.assertEqual(g.hider_observation()["legal_actions"], [move("C"), move("E"), LOCK])
        self.assertEqual(g.hiding_events, [{"type": "hider_move", "from": "A", "to": "B",
                                            "mode": "transit", "seconds": 20,
                                            "depart_elapsed": 0, "arrive_elapsed": 20}])
        g.hide_step(move("C"))
        self.assertEqual(g.phase, "seeking")
        self.assertEqual(g.hiding_events[-1], dict(type="lock_in", stop="C", hide_elapsed=60))
        self.assertEqual(g.candidates, {"B", "C", "E"})
        with self.assertRaises(InvalidHiderAction):
            g.hide_step(LOCK)

    def test_private_paths_same_public_view(self):
        views = []
        for end in ("B", "C", "E"):
            g = Solo(self.net, 10, hide_budget_seconds=60)
            public = g.observation()
            g.hide_step(move("B"))
            self.assertEqual(public, g.observation())
            if end == "B":
                g.hide_step(LOCK)
            else:
                g.hide_step(move(end))
            self.assertEqual(g.hider_observation()["target"], end)
            self.assertIn(end, g.candidates)
            self.assertEqual(g.positions, ["A"])
            self.assertEqual((g.elapsed, g.actions, g.travel_seconds), (60, 0, 0))
            views.append(g.observation())
            for field in ("hide_elapsed", "hiding_stop", "hiding_events", "target", "seed", "hand"):
                self.assertNotIn(field, views[-1])
        self.assertEqual(views[0], views[1])
        self.assertEqual(views[0], views[2])
        self.assertEqual(g.hiding_events[-2]["mode"], "walk")

    def test_hunt_clock_and_capture(self):
        for budget in (19, 20):
            g = Solo(self.net, 8, Rules(budget), hide_budget_seconds=60)
            g.hide_step(move("B"))
            g.hide_step(LOCK)
            g.step(dict(type="move", seeker=0, to="B"))
            self.assertEqual(g.reason, "capture" if budget == 20 else "time_budget")
            self.assertEqual(g.result()["survival_seconds"], budget)
            replay(self.net, g.result())

    def test_baseline_relative_and_replay(self):
        g = self.game
        while g.phase == "hiding":
            g.hide_step(baseline_hide_transit(self.net, g.hider_observation()))
        self.assertEqual(g.hiding_stop, "C")
        g.step(dict(type="move", seeker=0, to="B"), dict(type="play", card="supply"))
        self.assertEqual(len({a["type"] for a in g.legal_actions() if a["type"].startswith("ask_")}), 6)
        self.assertIn(baseline_action(self.net, g.observation()), g.legal_actions())
        g.step({"type": "ask_relative"}, dict(type="play", card="detour", seeker=0))
        self.assertEqual(g.last_event["answer"], "seeker_0")
        self.assertEqual(g.bonus, 180)
        self.assertTrue(g.curses[0]["detour"])
        while not g.done:
            g.step(dict(type="wait", seconds=300))
        result = json.loads(json.dumps(g.result()))
        self.assertEqual(replay(self.net, result).result(), result)
        for field, value in [("hide_budget_seconds", 59), ("hiding_stop", "E"), ("target", "E"),
                             ("hiding_events", result["hiding_events"][:-1])]:
            with self.assertRaises(ValueError):
                replay(self.net, result | {field: value})
        for field, value in [("mode", "walk"), ("seconds", 1), ("depart_elapsed", 1),
                             ("arrive_elapsed", 1), ("from", "D"), ("to", "D")]:
            bad = copy.deepcopy(result)
            bad["hiding_events"][0][field] = value
            with self.assertRaises(ValueError):
                replay(self.net, bad)

    def test_budget_validation_and_legacy(self):
        for budget in (True, -1, 0.1, 19):
            with self.assertRaises(ValueError):
                Solo(self.net, 1, hide_budget_seconds=budget)
        for kwargs in (dict(prior=["B"]), dict(target="C")):
            with self.assertRaises(ValueError):
                Solo(self.net, 1, hide_budget_seconds=60, **kwargs)
        g = Solo(self.net, 1, target="B", hide_budget_seconds=0)
        g.play(dict(type="move", seeker=0, to="B"))
        for field in ("hide_budget_seconds", "hiding_events", "hiding_stop", "start"):
            self.assertNotIn(field, g.result())
        replay(self.net, g.result())

    def test_saved_auckland_match(self):
        root = Path(__file__).resolve().parents[1]
        net = Network(json.loads((root / "datasets/auckland_isthmus_2026-12-18.json").read_text()))
        trace = json.loads((root / "experiments/solo/auckland_llm/astra_vs_sol.json").read_text())
        game = replay_start(net, trace)
        self.assertEqual((game.elapsed, len(game.candidates)), (3600, 1681))
        self.assertEqual(verify_replay(net, trace)["verified_episodes"], 1)
        self.assertTrue(trace["captured"])
        self.assertEqual(trace["elapsed_seconds"], 19440)
