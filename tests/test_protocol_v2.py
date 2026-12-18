"""Protocol, isolation, failure and replay tests for the v2 runner."""
import copy
import json
import sys
import unittest
from unittest.mock import patch

from transit_seek.agents import AgentFailure, ProcessAgent, baseline_action, baseline_hide
from transit_seek.game import Game, InvalidAction, InvalidHiderAction, Network, Rules
from transit_seek.runner import run_benchmark, verify_replay


def network():
    nodes = [{"id": name, "x_m": x, "y_m": 0} for name, x in
             [("A", 0), ("B", 10), ("C", 20), ("D", 30), ("E", 40)]]
    pairs = [(a, b) for a in "ABCDE" for b in "ABCDE" if a != b]
    return Network({"format": "transit-seek-graph-v1", "metadata": {"source": "private"}, "nodes": nodes,
                    "edges": [{"from": a, "to": b, "seconds": 1, "mode": "transit"} for a, b in pairs]})


class FakeGame:
    """Small deterministic contract fake: action pairs and failures are observable."""

    def __init__(self, network, seed, rules, *, starts=None, target=None):
        self.network, self.seed, self.rules = network, seed, rules
        self.positions = list(starts or ["A", "B"])
        self.candidates = set("CDE")
        self.target = target or "D"
        self.active_seeker = 0
        self.done, self.reason = False, None
        self.events = []

    def observation(self):
        return {"active_seeker": self.active_seeker, "positions": self.positions[:],
                "seed": self.seed, "candidates": sorted(self.candidates), "legal_actions": [{"type": "wait"}]}

    def hider_observation(self):
        return {"target": self.target, "seed": self.seed,
                "legal_actions": [{"type": "pass"}, {"type": "card", "name": "slow"}]}

    def step(self, action, hider_action=None):
        if hider_action not in (None, {"type": "pass"}, {"type": "card", "name": "slow"}):
            raise InvalidHiderAction("invalid hider action")
        if action.get("type") != "wait":
            raise InvalidAction("invalid seeker action")
        if "message" in action and (not isinstance(action["message"], str) or len(action["message"]) > 160):
            raise InvalidAction("invalid message")
        self.events.append({"seeker": copy.deepcopy(action), "hider": copy.deepcopy(hider_action)})
        self.active_seeker = 1 - self.active_seeker
        if len(self.events) >= self.rules.max_actions:
            self._finish("action_limit")

    def _finish(self, reason):
        self.done, self.reason = True, reason

    def result(self):
        assert self.done
        return {"seed": self.seed, "target": self.target, "captured": False, "reason": self.reason,
                "actions": len(self.events), "questions": 0, "elapsed_seconds": len(self.events),
                "travel_seconds": 0, "information_bits": 0.0, "remaining_candidates": len(self.candidates),
                "events": copy.deepcopy(self.events)}


SEEKER = r'''
import json, sys
count = 0
for line in sys.stdin:
    r = json.loads(line)
    assert r['protocol'] == 'transit-seek-agent-v2' and r['role'] == 'seeker' and r['phase'] == 'turn'
    assert ('network' in r) == (count == 0)
    if count == 0:
        assert 'metadata' not in r['network']
    o = r['observation']; who = r['seeker']
    assert o['active_seeker'] == who and 'seed' not in o and 'target' not in o
    if who == 0 and count == 0:
        assert 'teammate_message' not in o
    else:
        assert o['teammate_message'] == f'{1-who}-{count - (1 if who == 0 else 0)}'
    print(json.dumps({'type':'wait', 'message':f'{who}-{count}'}), flush=True)
    count += 1
'''

HIDER = r'''
import json, sys
count = 0
for line in sys.stdin:
    r = json.loads(line); o = r['observation']
    assert r['role'] == 'hider' and 'seed' not in o
    assert ('network' in r) == (count == 0)
    if count == 0:
        assert r['phase'] == 'hide' and 'C' in o['legal_hiding_stops']
        action = {'type':'hide', 'stop':'C'}
    else:
        assert r['phase'] == 'turn' and o['target'] == 'C'
        action = {'type':'card', 'name':'slow'}
    print(json.dumps(action), flush=True)
    count += 1
'''


class ProtocolTest(unittest.TestCase):
    def setUp(self):
        self.patcher = patch("transit_seek.runner.Game", FakeGame)
        self.patcher.start()
        self.addCleanup(self.patcher.stop)
        self.graph = network()
        self.rules = Rules(100, 10, 4)

    def command(self, source):
        return [sys.executable, "-u", "-c", source]

    def test_independent_persistent_players_message_and_replay(self):
        report = run_benchmark(self.graph, [42], self.rules,
                               seeker_argvs=[self.command(SEEKER), self.command(SEEKER)],
                               hider_argv=self.command(HIDER))
        episode = report["episodes"][0]
        self.assertEqual(episode["reason"], "action_limit")
        self.assertEqual(episode["hide_action"], {"type": "hide", "stop": "C"})
        self.assertEqual([turn["seeker"]["message"] for turn in episode["turns"]],
                         ["0-0", "1-0", "0-1", "1-1"])
        self.assertTrue(all(turn["hider"] == {"type": "card", "name": "slow"} for turn in episode["turns"]))
        self.assertEqual(verify_replay(self.graph, report)["verified_episodes"], 1)
        changed = copy.deepcopy(report)
        changed["episodes"][0]["turns"][0]["hider"] = {"type": "pass"}
        with self.assertRaisesRegex(ValueError, "episode does not match"):
            verify_replay(self.graph, changed)
        changed = copy.deepcopy(report)
        changed["episodes"][0]["events"][0]["seeker"]["message"] = "tampered"
        with self.assertRaisesRegex(ValueError, "episode does not match"):
            verify_replay(self.graph, changed)

    def test_builtin_players_and_hide_tampering(self):
        report = run_benchmark(self.graph, [1, 2], self.rules, policy="search")
        self.assertEqual(report, run_benchmark(self.graph, [1, 2], self.rules, policy="search"))
        self.assertEqual(verify_replay(self.graph, report)["verified_episodes"], 2)
        altered = copy.deepcopy(report)
        altered["episodes"][0]["hide_action"]["stop"] = "C"
        if report["episodes"][0]["hide_action"]["stop"] == "C":
            altered["episodes"][0]["hide_action"]["stop"] = "D"
        with self.assertRaisesRegex(ValueError, "built-in hider"):
            verify_replay(self.graph, altered)
        varied = run_benchmark(self.graph, range(10), self.rules, policy="search")
        self.assertGreater(len({episode["hide_action"]["stop"] for episode in varied["episodes"]}), 1)

    def test_invalid_engine_actions_are_recorded_and_replayed(self):
        bad_seeker = self.command("import json; input(); print(json.dumps({'type':'bad'}), flush=True)")
        report = run_benchmark(self.graph, [1], self.rules, agent_argv=bad_seeker)
        self.assertEqual(report["episodes"][0]["failure"]["kind"], "invalid_seeker_action")
        self.assertEqual(len(report["episodes"][0]["turns"]), 1)
        self.assertEqual(verify_replay(self.graph, report)["verified_episodes"], 1)
        bad_hider = self.command("import json,sys\nfor i,line in enumerate(sys.stdin):\n print(json.dumps({'type':'hide','stop':'C'} if i == 0 else {'type':'bad'}),flush=True)")
        report = run_benchmark(self.graph, [1], self.rules, hider_argv=bad_hider)
        self.assertEqual(report["episodes"][0]["reason"], "hider_error")
        self.assertEqual(verify_replay(self.graph, report)["verified_episodes"], 1)

    def test_process_and_selection_failures_are_not_counted_as_verified(self):
        bad_seeker = self.command("input(); print('not json', flush=True)")
        report = run_benchmark(self.graph, [1], self.rules, agent_argv=bad_seeker)
        self.assertEqual(report["summary"]["agent_errors"], 1)
        self.assertEqual(verify_replay(self.graph, report)["unverified_process_failures"], 1)
        bad_hider = self.command("import json; input(); print(json.dumps({'type':'hide','stop':[]}))")
        report = run_benchmark(self.graph, [1], self.rules, hider_argv=bad_hider)
        self.assertEqual(report["summary"]["hider_errors"], 1)
        self.assertEqual(verify_replay(self.graph, report)["verified_episodes"], 1)
        crashed_hider = self.command("input()")
        report = run_benchmark(self.graph, [1], self.rules, hider_argv=crashed_hider)
        self.assertEqual(verify_replay(self.graph, report)["unverified_process_failures"], 1)

    def test_one_external_seeker_and_one_builtin(self):
        source = "import json,sys\nfor line in sys.stdin:\n r=json.loads(line); assert r['seeker']==0; print(json.dumps({'type':'wait'}),flush=True)"
        report = run_benchmark(self.graph, [1], self.rules, seeker_argvs=[self.command(source), None], policy="search")
        self.assertEqual(report["seekers"], ["external", "search"])
        self.assertEqual(report["summary"]["agent_errors"], 0)
        self.assertEqual(verify_replay(self.graph, report)["verified_episodes"], 1)

    def test_timeout_includes_blocked_map_write(self):
        big = Network({"format": "transit-seek-graph-v1", "nodes":
                       [{"id": str(i), "x_m": i, "y_m": i} for i in range(5000)], "edges": []})
        agent = ProcessAgent(self.command("import time; time.sleep(5)"), timeout_seconds=0.1)
        try:
            with self.assertRaises(AgentFailure):
                agent.observe(big, {}, role="seeker", phase="turn", seeker=0)
        finally:
            agent.close()

    def test_oversized_messages_and_deep_json_fail_cleanly(self):
        too_long = self.command("import json; input(); print(json.dumps({'type':'wait','message':'x'*161}),flush=True)")
        report = run_benchmark(self.graph, [1], self.rules, agent_argv=too_long)
        self.assertEqual(report["summary"]["agent_errors"], 1)
        self.assertEqual(verify_replay(self.graph, report)["verified_episodes"], 1)
        deep = self.command("input(); print('{\"x\":'*60 + '0' + '}'*60,flush=True)")
        report = run_benchmark(self.graph, [1], self.rules, agent_argv=deep)
        self.assertIn("nested too deeply", report["episodes"][0]["error"])
        self.assertEqual(verify_replay(self.graph, report)["unverified_process_failures"], 1)


class BaselineTest(unittest.TestCase):
    def test_information_policy_selects_only_legal_questions_and_search_uses_active_seeker(self):
        graph = network()
        obs = {"positions": ["A", "B"], "active_seeker": 1, "candidates": ["C", "D", "E"],
               "last_moves": [None, None], "question_cost_seconds": 10, "elapsed_seconds": 0,
               "time_budget_seconds": 100,
               "legal_actions": [{"type": "ask_radius", "radius_m": 15},
                                 {"type": "move", "seeker": 1, "to": "C"}, {"type": "wait"}]}
        self.assertEqual(baseline_action(graph, obs, "info"), obs["legal_actions"][0])
        self.assertEqual(baseline_action(graph, obs, "search"), obs["legal_actions"][1])
        self.assertIn(baseline_hide(graph, {"positions": ["A", "B"], "legal_hiding_stops": ["C", "D"]})["stop"], ["C", "D"])

    @unittest.skipUnless(hasattr(Game, "hider_observation"), "requires the v2 engine")
    def test_real_engine_examples_and_replay(self):
        graph = network()
        for policy in ("info", "search"):
            report = run_benchmark(graph, [1, 2], Rules(100, 10, 8), policy=policy)
            self.assertEqual(report["summary"]["agent_errors"], 0)
            self.assertEqual(report["summary"]["hider_errors"], 0)
            self.assertEqual(verify_replay(graph, report)["verified_episodes"], 2)
        report = run_benchmark(graph, [1], Rules(100, 10, 8),
                               agent_argv=[sys.executable, "-u", "-m", "examples.baseline_agent"],
                               hider_argv=[sys.executable, "-u", "-m", "examples.hider_agent"])
        self.assertEqual(report["summary"]["agent_errors"], 0)
        self.assertEqual(report["summary"]["hider_errors"], 0)
        self.assertEqual(verify_replay(graph, report)["verified_episodes"], 1)


if __name__ == "__main__":
    unittest.main()
