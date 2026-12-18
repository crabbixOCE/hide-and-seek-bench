import copy
import json
import sys
import types
import unittest
from unittest.mock import patch

from transit_seek.game import Game, InvalidAction, InvalidHiderAction, Network, Rules


def graph_data():
    nodes = [
        {"id": "A", "x_m": 0, "y_m": 0, "routes": ["R1"], "area": "central", "amenities": ["shelter"]},
        {"id": "B", "x_m": 4000, "y_m": 0, "routes": ["R2"], "area": "east", "amenities": ["bench"]},
        {"id": "C", "x_m": 1000, "y_m": 0, "routes": ["R1", "R3"], "area": "central", "amenities": ["shelter"]},
        {"id": "D", "x_m": 2000, "y_m": 1000, "routes": ["R2"], "area": "east", "amenities": ["bench"]},
        {"id": "E", "x_m": -1000, "y_m": 1000, "routes": ["R3"], "area": "central", "amenities": []},
        {"id": "F", "x_m": 3000, "y_m": -1000, "routes": ["R2"], "area": "east", "amenities": ["shelter"]},
    ]
    pairs = [("A", "C", "transit"), ("A", "E", "walk"), ("B", "D", "transit"),
             ("B", "F", "walk"), ("C", "A", "transit"), ("C", "D", "transit"),
             ("D", "B", "transit"), ("D", "C", "transit"), ("D", "F", "walk"),
             ("E", "A", "walk"), ("E", "F", "transit"), ("F", "B", "walk"),
             ("F", "D", "walk"), ("F", "E", "transit")]
    return {"format": "transit-seek-graph-v1", "metadata": {"source": "private source", "service_date": "2026-12-18"},
            "nodes": nodes, "edges": [{"from": a, "to": b, "seconds": 10, "mode": mode} for a, b, mode in pairs]}


def network():
    return Network(graph_data())


def game(target="D", rules=Rules(10000, 20, 100)):
    return Game(network(), 42, rules, starts=["A", "B"], target=target)


class NetworkTest(unittest.TestCase):
    def test_public_fields_and_fingerprint_cover_full_graph(self):
        data = graph_data()
        data["edges"][0]["departures"] = [10, 20]
        data["timetable"] = {"start_seconds": 100}
        net = Network(data)
        self.assertIs(net.data, data)
        self.assertEqual(net.nodes["A"]["routes"], ["R1"])
        self.assertEqual(net.public["nodes"][0]["amenities"], ["shelter"])
        self.assertEqual(net.public["edges"][0]["departures"], [10, 20])
        self.assertEqual(net.public["timetable"], {"start_seconds": 100})
        self.assertEqual(net.public["metadata"], {"service_date": "2026-12-18"})
        changed = copy.deepcopy(data)
        changed["metadata"]["source"] = "other private source"
        self.assertNotEqual(net.fingerprint, Network(changed).fingerprint)
        changed = copy.deepcopy(data)
        changed["edges"][0]["departures"].append(30)
        self.assertNotEqual(net.fingerprint, Network(changed).fingerprint)
        changed = copy.deepcopy(data)
        changed["nodes"][0]["routes"] = "not a list"
        with self.assertRaises(ValueError):
            Network(changed)

    def test_legacy_graph_keeps_static_edges_and_question_options(self):
        data = graph_data()
        for node in data["nodes"]:
            for key in ("routes", "area", "amenities"):
                del node[key]
        net = Network(data)
        g = Game(net, 1, starts=["A", "B"], target="D")
        legal = g.observation()["legal_actions"]
        self.assertIn({"type": "move", "seeker": 0, "to": "C"}, legal)
        self.assertIn({"type": "ask_environment", "feature": "transit"}, legal)
        self.assertFalse(any(a["type"] == "ask_match" for a in legal))
        g.step({"type": "move", "seeker": 0, "to": "C"})
        self.assertEqual(g.elapsed, 10)

    def test_timetable_availability_and_elapsed_are_respected(self):
        module = types.ModuleType("transit_seek.timetable")
        calls = []
        def travel(net, origin, destination, elapsed):
            calls.append((origin, destination, elapsed))
            return 15 + elapsed if destination == "C" else None
        module.travel_seconds = travel
        with patch.dict(sys.modules, {"transit_seek.timetable": module}):
            g = game(target="E")
            legal = g.observation()["legal_actions"]
            self.assertIn({"type": "move", "seeker": 0, "to": "C"}, legal)
            self.assertNotIn({"type": "move", "seeker": 0, "to": "E"}, legal)
            g.step({"type": "wait", "seconds": 60})
            g.step({"type": "pass"})
            g.step({"type": "move", "seeker": 0, "to": "C"})
            self.assertEqual(g.last_event["seconds"], 135)
            self.assertIn(("A", "C", 120), calls)


class ScheduledIntegrationTest(unittest.TestCase):
    def scheduled_network(self, edges):
        data = graph_data()
        data["schedule"] = {"format": "transit-seek-timetable-v1", "start_time_seconds": 0}
        data["edges"] = edges
        return Network(data)

    def test_move_events_report_the_actual_option_and_replay(self):
        net = self.scheduled_network([
            {"from": "A", "to": "C", "seconds": 5, "mode": "transit",
             "walk_seconds": 20, "departures": [[100, 110]]},
            {"from": "B", "to": "F", "seconds": 5, "mode": "walk",
             "walk_seconds": 50, "departures": [[20, 25]]},
        ])
        rules = Rules(1000, 20, 2)
        g = Game(net, 1, rules, starts=["A", "B"], target="D")
        g.step({"type": "move", "seeker": 0, "to": "C"})
        self.assertEqual((g.last_event["seconds"], g.last_event["mode"]), (20, "walk"))
        g.step({"type": "move", "seeker": 1, "to": "F"})
        self.assertEqual((g.last_event["seconds"], g.last_event["mode"]), (5, "transit"))
        replay = Game(net, 1, rules, starts=["A", "B"], target="D")
        for event in g.events:
            replay.step(event["action"], event["hider_action"])
        self.assertEqual(replay.result(), g.result())

    def test_mode_is_chosen_before_time_and_detour_are_applied(self):
        net = self.scheduled_network([
            {"from": "A", "to": "C", "seconds": 5, "mode": "walk",
             "walk_seconds": 300, "departures": [[120, 130]]},
        ])
        g = Game(net, 1, Rules(1000, 20, 10), starts=["A", "B"], target="D")
        g.step({"type": "pass"}, {"type": "play", "card": "supply"})
        g.step({"type": "pass"}, {"type": "play", "card": "detour", "seeker": 0})
        g.step({"type": "move", "seeker": 0, "to": "C"})
        self.assertEqual((g.last_event["seconds"], g.last_event["mode"]), (190, "transit"))
        self.assertEqual(g.last_event["modifiers"], [{"type": "detour", "seconds": 180}])

        tie = self.scheduled_network([
            {"from": "A", "to": "C", "seconds": 5, "mode": "transit",
             "walk_seconds": 20, "departures": [[0, 20]]},
        ])
        g = Game(tie, 1, starts=["A", "B"], target="D")
        g.step({"type": "move", "seeker": 0, "to": "C"})
        self.assertEqual((g.last_event["seconds"], g.last_event["mode"]), (20, "walk"))

    def test_zero_duration_trips_are_legal_and_action_limit_still_ends_cycles(self):
        net = self.scheduled_network([
            {"from": a, "to": b, "seconds": 1, "mode": "transit", "departures": [[0, 0]]}
            for a, b in [("A", "C"), ("B", "E"), ("C", "A"), ("E", "B")]
        ])
        rules = Rules(1000, 20, 4)
        g = Game(net, 1, rules, starts=["A", "B"], target="D")
        actions = [{"type": "move", "seeker": seeker, "to": destination}
                   for seeker, destination in [(0, "C"), (1, "E"), (0, "A"), (1, "B")]]
        for action in actions:
            self.assertIn(action, g.observation()["legal_actions"])
            g.step(action)
            self.assertEqual((g.last_event["seconds"], g.last_event["mode"]), (0, "transit"))
        self.assertEqual((g.elapsed, g.actions, g.reason), (0, 4, "action_limit"))
        replay = Game(net, 1, rules, starts=["A", "B"], target="D")
        for event in g.events:
            replay.step(event["action"], event["hider_action"])
        self.assertEqual(replay.result(), g.result())

    def test_invalid_optional_timetable_times_are_rejected(self):
        for value in (-1, True, 1.5):
            with self.subTest(value=value):
                module = types.ModuleType("transit_seek.timetable")
                module.travel_seconds = lambda *args: value
                with patch.dict(sys.modules, {"transit_seek.timetable": module}):
                    with self.assertRaisesRegex(ValueError, "invalid travel option"):
                        game().observation()

    def test_scheduled_environment_clues_use_all_outgoing_options(self):
        net = self.scheduled_network([
            {"from": "A", "to": "C", "seconds": 5, "mode": "transit",
             "walk_seconds": 20, "departures": [[100, 110]]},
            {"from": "C", "to": "D", "seconds": 5, "mode": "walk",
             "walk_seconds": 30, "departures": [[0, 10]]},
            {"from": "D", "to": "E", "seconds": 5, "mode": "transit", "walk_seconds": 40},
            {"from": "E", "to": "F", "seconds": 5, "mode": "walk", "departures": [[0, 10]]},
            {"from": "F", "to": "A", "seconds": 5, "mode": "transit", "departures": []},
        ])
        self.assertEqual(net.outgoing_modes["A"], {"transit", "walk"})
        self.assertEqual(net.outgoing_modes["C"], {"transit", "walk"})
        self.assertEqual(net.outgoing_modes["D"], {"walk"})
        self.assertEqual(net.outgoing_modes["E"], {"transit"})
        self.assertEqual(net.outgoing_modes.get("F", set()), set())
        g = Game(net, 1, starts=["A", "B"], target="E")
        walk = {"type": "ask_environment", "feature": "walk"}
        transit = {"type": "ask_environment", "feature": "transit"}
        self.assertIn(walk, g.observation()["legal_actions"])
        self.assertIn(transit, g.observation()["legal_actions"])
        g.step(walk)
        self.assertFalse(g.last_event["answer"])
        self.assertEqual(g.candidates, {"E", "F"})
        g = Game(net, 1, starts=["A", "B"], target="E")
        g.step(transit)
        self.assertTrue(g.last_event["answer"])
        self.assertEqual(g.candidates, {"C", "E"})


class GameTest(unittest.TestCase):
    def test_questions_are_truthful_and_candidates_match_evidence(self):
        examples = [
            ({"type": "ask_direction"}, "north-east", {"D"}),
            ({"type": "ask_radius", "radius_m": 1000}, False, {"D", "E", "F"}),
            ({"type": "ask_match", "attribute": "route"}, False, {"D", "E", "F"}),
            ({"type": "ask_match", "attribute": "area"}, False, {"D", "F"}),
            ({"type": "ask_relative"}, "equal", {"D"}),
            ({"type": "ask_environment", "feature": "walk"}, True, {"D", "E", "F"}),
            ({"type": "ask_environment", "feature": "amenity", "amenity": "shelter"}, False, {"D", "E"}),
        ]
        for action, answer, candidates in examples:
            with self.subTest(action=action):
                g = game()
                self.assertIn(action, g.observation()["legal_actions"])
                g.step(action)
                self.assertEqual(g.last_event["answer"], answer)
                self.assertEqual(g.candidates, candidates)
                self.assertIn("D", g.candidates)

    def test_thermometer_uses_the_active_seekers_last_move(self):
        g = game()
        self.assertNotIn({"type": "ask_thermometer"}, g.legal_actions())
        g.step({"type": "move", "seeker": 0, "to": "C"})
        g.step({"type": "move", "seeker": 1, "to": "F"})
        self.assertIn({"type": "ask_thermometer"}, g.legal_actions())
        g.step({"type": "ask_thermometer"})
        self.assertEqual(g.last_event["answer"], "warmer")
        self.assertEqual(g.candidates, {"D"})
        self.assertEqual(g.last_event["seconds"], 10)

    def test_turns_cooldowns_and_communication(self):
        g = game(target="E")
        g.step({"type": "ask_radius", "radius_m": 500, "message": "Try the east side"})
        self.assertEqual(g.active_seeker, 1)
        self.assertEqual(g.observation()["last_event"]["action"]["message"], "Try the east side")
        self.assertEqual(g.observation()["cooldowns"]["ask_radius"], 2)
        self.assertNotIn({"type": "ask_radius", "radius_m": 1000}, g.legal_actions())
        g.step({"type": "pass", "message": "Moving next"})
        self.assertEqual(g.observation()["cooldowns"]["ask_radius"], 1)
        g.step({"type": "wait", "seconds": 60})
        self.assertEqual(g.observation()["cooldowns"]["ask_radius"], 0)
        self.assertIn({"type": "ask_radius", "radius_m": 1000}, g.legal_actions())
        self.assertEqual(g.active_seeker, 1)

    def test_illegal_choices_are_atomic_and_cannot_use_arbitrary_thresholds(self):
        g = game()
        before, before_hider = g.observation(), g.hider_observation()
        invalid = [
            {"type": "move", "seeker": 1, "to": "D"},
            {"type": "move", "seeker": False, "to": "C"},
            {"type": "ask_axis", "axis": "x", "threshold_m": 100},
            {"type": "ask_radius", "radius_m": 1234},
            {"type": "ask_radius", "radius_m": 500, "center": "C"},
            {"type": "pass", "message": "x" * 161},
        ]
        for action in invalid:
            with self.subTest(action=action), self.assertRaises(InvalidAction):
                g.step(action, {"type": "play", "card": "supply"})
            self.assertEqual(g.observation(), before)
            self.assertEqual(g.hider_observation(), before_hider)
        with self.assertRaises(InvalidHiderAction):
            g.step({"type": "pass"}, {"type": "play", "card": "detour", "seeker": 0})
        self.assertEqual(g.observation(), before)
        self.assertEqual(g.hider_observation(), before_hider)

    def test_observations_do_not_leak_or_allow_mutation_of_private_state(self):
        g = game(target="C")
        other = Game(network(), 987654, g.rules, starts=["A", "B"], target="E")
        self.assertEqual(g.observation(), other.observation())
        for instance in (g, other):
            instance.step({"type": "ask_match", "attribute": "area"})
        self.assertEqual(g.observation(), other.observation())
        obs = g.observation()
        encoded = json.dumps(obs)
        for name in ('"target"', '"seed"', '"hand"', '"deck"'):
            self.assertNotIn(name, encoded)
        obs["positions"][0] = "B"
        obs["curses"]["seekers"][0]["detour"] = True
        obs["last_event"]["action"]["attribute"] = "route"
        hider = g.hider_observation()
        hider["hand"].clear()
        self.assertEqual(g.positions, ["A", "B"])
        self.assertFalse(g.curses[0]["detour"])
        self.assertEqual(g.last_event["action"]["attribute"], "area")
        self.assertTrue(g.hider_observation()["hand"])

    def test_capture_and_both_limit_types_are_finite(self):
        g = game(target="E")
        g.step({"type": "ask_direction"})
        g.step({"type": "pass"})
        g.step({"type": "move", "seeker": 0, "to": "E"})
        self.assertTrue(g.result()["captured"])
        self.assertEqual(g.result()["target"], "E")
        with self.assertRaises(InvalidAction):
            g.step({"type": "pass"})
        limited = game(rules=Rules(10000, 20, 2))
        limited.step({"type": "pass"})
        limited.step({"type": "pass"})
        self.assertEqual(limited.reason, "action_limit")
        timed = game(rules=Rules(4, 20, 10))
        timed.step({"type": "pass"})
        self.assertEqual((timed.elapsed, timed.reason), (4, "time_budget"))

    def test_denied_turn_records_both_actions_and_replays_once(self):
        g = game(rules=Rules(4, 20, 10))
        action = {"type": "move", "seeker": 0, "to": "C", "message": "go"}
        hider = {"type": "play", "card": "supply"}
        g.step(action, hider)
        result = g.result()
        self.assertEqual((g.reason, g.actions, g.elapsed, g.positions), ("time_budget", 0, 0, ["A", "B"]))
        self.assertEqual(result["terminal_action"], action)
        self.assertTrue(result["events"][0]["denied"])
        self.assertEqual(result["events"][0]["hider_action"], hider)
        replay = game(rules=Rules(4, 20, 10))
        for event in result["events"]:
            replay.step(event["action"], event["hider_action"])
            self.assertEqual(replay.events[-1], event)
        self.assertEqual(replay.result(), result)


if __name__ == "__main__":
    unittest.main()
