"""Focused checks for the live-match adapter's information and plan boundaries."""
import copy
import unittest

from test_game import game
from experiments.terra_sol.duel import Calls, public_summary, replay, resolve_hider, route_action
from transit_seek.game import Game, Rules


class DuelAdapterTest(unittest.TestCase):
    def test_call_cap_stops_before_inference(self):
        calls = Calls(max_calls=1)
        calls.count = 1
        with self.assertRaisesRegex(RuntimeError, "call cap reached"):
            calls.query(1, "unused-model", "seeker", 0, "", {})

    def test_public_summary_cannot_reveal_target_and_costs_match_engine(self):
        a = game(target="D")
        b = game(target="E")
        self.assertEqual(public_summary(a.network, a.observation(), []),
                         public_summary(b.network, b.observation(), []))
        summary = public_summary(a.network, a.observation(), [])
        for option in summary["legal_actions_with_cost_and_splits"]:
            self.assertEqual(option["seconds"], a._cost(option["action"])[0])
            if "answer_counts" in option:
                self.assertEqual(sum(option["answer_counts"].values()), len(a.candidates))

    def test_model_priorities_only_resolve_legal_cards_in_given_order(self):
        g = game()
        policy = {"priorities": ["interference:next", "supply", "detour:next"], "fallback": "pass"}
        action, matched = resolve_hider(policy, g.hider_observation())
        self.assertEqual((action, matched), ({"type": "play", "card": "supply"}, "supply"))
        g.step({"type": "pass"}, action)
        action, matched = resolve_hider(policy, g.hider_observation())
        self.assertEqual((action, matched), ({"type": "play", "card": "interference", "seeker": 0}, "interference:next"))

    def test_route_plan_honors_model_destination_and_penalty_policy(self):
        g = game(target="D")
        plan = {"target": "D", "remaining": 3, "accept_penalties": False}
        self.assertEqual(route_action(g.network, g.observation(), plan), {"type": "move", "seeker": 0, "to": "C"})
        g.curses[0]["detour"] = True
        self.assertIsNone(route_action(g.network, g.observation(), plan))
        plan["accept_penalties"] = True
        self.assertEqual(route_action(g.network, g.observation(), plan), {"type": "move", "seeker": 0, "to": "C"})
        plan["remaining"] = 0
        self.assertIsNone(route_action(g.network, g.observation(), plan))

    def test_raw_result_replay_rejects_modified_events(self):
        original = game()
        # Use default starts and rules, as the real replay requires.
        g = Game(original.network, 42, Rules())
        while not g.done:
            g.step({"type": "pass"})
        result = g.result()
        self.assertTrue(replay(g.network, result))
        modified = copy.deepcopy(result)
        modified["events"][0]["seconds"] += 1
        with self.assertRaises(ValueError):
            replay(g.network, modified)


if __name__ == "__main__":
    unittest.main()
