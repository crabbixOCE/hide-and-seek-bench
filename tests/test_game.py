import copy
import json
import sys
import unittest

from transit_seek.agents import AgentFailure, ProcessAgent
from transit_seek.game import Game, InvalidAction, Network, Rules
from transit_seek.runner import run_benchmark, verify_replay


def network():
    nodes = [{"id": name, "x_m": x, "y_m": y} for name, x, y in
             [("A", 0, 0), ("B", 100, 0), ("C", 0, 100), ("D", 100, 100)]]
    pairs = [("A", "C"), ("C", "A"), ("C", "D"), ("D", "C"),
             ("D", "B"), ("B", "D"), ("B", "A"), ("A", "B")]
    return Network({"format": "transit-seek-graph-v1", "metadata": {"source": "private metadata"}, "nodes": nodes,
                    "edges": [{"from": a, "to": b, "seconds": 5, "mode": "transit"} for a, b in pairs]})


class GameTest(unittest.TestCase):
    def test_truthful_question_information_and_capture(self):
        game = Game(network(), 42, Rules(100, 10, 10), starts=["A", "B"], target="C")
        before = json.dumps(game.observation())
        self.assertNotIn('"target"', before)
        self.assertNotIn('"seed"', before)
        game.step({"type": "ask_axis", "axis": "x", "threshold_m": 50})
        self.assertEqual(game.observation()["candidates"], ["C"])
        self.assertEqual(game.last_event["answer"], True)
        self.assertEqual(game.last_event["information_bits"], 1.0)
        game.step({"type": "move", "seeker": 0, "to": "C"})
        result = game.result()
        self.assertEqual((result["captured"], result["actions"], result["elapsed_seconds"]), (True, 2, 15))
        self.assertEqual(result["information_bits"], 1.0)

    def test_radius_negative_answer_and_atomic_invalid_action(self):
        game = Game(network(), 2, Rules(100, 10, 10), starts=["A", "B"], target="D")
        before = copy.deepcopy(game.observation())
        with self.assertRaises(InvalidAction):
            game.step({"type": "move", "seeker": 0, "to": "D"})
        self.assertEqual(game.observation(), before)
        game.step({"type": "ask_radius", "center": "C", "radius_m": 10})
        self.assertFalse(game.last_event["answer"])
        self.assertEqual(game.observation()["candidates"], ["D"])

    def test_limits_do_not_partially_execute_actions(self):
        game = Game(network(), 2, Rules(4, 10, 1), starts=["A", "B"], target="D")
        game.step({"type": "move", "seeker": 0, "to": "C"})
        self.assertEqual(game.reason, "time_budget")
        self.assertEqual((game.actions, game.elapsed, game.positions), (0, 0, ["A", "B"]))
        game = Game(network(), 2, Rules(100, 10, 1), starts=["A", "B"], target="D")
        game.step({"type": "ask_axis", "axis": "x", "threshold_m": 50})
        self.assertEqual(game.reason, "action_limit")

    def test_baselines_are_deterministic_and_find_targets(self):
        first = run_benchmark(network(), [1, 2, 3, 4], Rules())
        self.assertEqual(first, run_benchmark(network(), [1, 2, 3, 4], Rules()))
        self.assertEqual(first["summary"]["capture_rate"], 1.0)
        control = run_benchmark(network(), [1, 2, 3, 4], Rules(), policy="search")
        self.assertEqual(control["summary"]["mean_questions"], 0)
        self.assertEqual(control["summary"]["capture_rate"], 1.0)

    def test_external_agent_sees_no_secrets_and_runs(self):
        # The child checks the exact payload it received before returning an action.
        program = '''import json, sys\nfor line in sys.stdin:\n r=json.loads(line); assert "metadata" not in r["network"]; assert "seed" not in r["observation"] and "target" not in r["observation"]; print(json.dumps({"type":"ask_axis","axis":"x","threshold_m":50}),flush=True)\n'''
        result = run_benchmark(network(), [42], Rules(20, 10, 1), agent_argv=[sys.executable, "-u", "-c", program])
        self.assertEqual(result["episodes"][0]["reason"], "action_limit")
        self.assertEqual(result["summary"]["agent_errors"], 0)
        sample = run_benchmark(network(), [1, 2], Rules(), agent_argv=[sys.executable, "-u", "-m", "examples.baseline_agent"])
        self.assertEqual(sample["summary"]["capture_rate"], 1.0)

    def test_external_agent_timeout_covers_blocked_input(self):
        big = {"format": "transit-seek-graph-v1", "nodes": [{"id": str(i), "x_m": i, "y_m": i} for i in range(5000)], "edges": []}
        agent = ProcessAgent([sys.executable, "-c", "import time; time.sleep(10)"], timeout_seconds=0.2)
        try:
            with self.assertRaises(AgentFailure):
                agent.act(Network(big), {"positions": ["0", "1"], "candidates": ["2"]})
        finally:
            agent.close()

    def test_hider_can_choose_and_invalid_hider_does_not_win(self):
        report = run_benchmark(network(), [1, 2], Rules(), hider_argv=[sys.executable, "-u", "-m", "examples.hider_agent"])
        self.assertEqual(report["summary"]["hider_errors"], 0)
        self.assertEqual(report["summary"]["capture_rate"], 1.0)
        self.assertTrue(all(e["target"] not in network().starts() for e in report["episodes"]))
        bad = 'import json; input(); print(json.dumps({"type":"hide", "stop":[]}))'
        report = run_benchmark(network(), [1], Rules(), hider_argv=[sys.executable, "-u", "-c", bad])
        self.assertEqual(report["summary"]["hider_errors"], 1)
        self.assertIsNone(report["summary"]["hider_survival_rate"])
        self.assertEqual(verify_replay(network(), report)["unverified_process_failures"], 1)

    def test_replay_checks_actions_answers_and_scoring(self):
        report = run_benchmark(network(), [1, 2], Rules())
        self.assertEqual(verify_replay(network(), report)["verified_episodes"], 2)
        tampered = copy.deepcopy(report)
        tampered["episodes"][0]["events"][0]["answer"] ^= True
        with self.assertRaisesRegex(ValueError, "event does not match"):
            verify_replay(network(), tampered)
        tampered = copy.deepcopy(report)
        starts = network().starts()
        tampered["episodes"][0]["target"] = next(s for s in sorted(network().nodes)
                                                  if s not in starts and s != report["episodes"][0]["target"])
        with self.assertRaisesRegex(ValueError, "seeded hider"):
            verify_replay(network(), tampered)
        denied = run_benchmark(network(), [1], Rules(4, 10, 1))
        self.assertEqual(denied["episodes"][0]["reason"], "time_budget")
        self.assertEqual(verify_replay(network(), denied)["verified_episodes"], 1)


if __name__ == "__main__":
    unittest.main()
