"""Checks for the full hiding offer and durable nine-hour match state."""
import copy
import json
import subprocess
import tempfile
import threading
import unittest
from pathlib import Path
from unittest.mock import patch

from test_game import network
from transit_seek.game import Game, Rules
from experiments.terra_sol.duel import GRAPH, hide_offer, hide_query, public_summary, resolve_hider, route_action
from experiments.nine_hour import run as nine_run, verify as nine_verify
from experiments.nine_hour.run import DurableCalls, RULES, append, reconstruct, replay


class FakeCalls:
    def __init__(self, index):
        self.index = index
        self.prompt = None
        self.schema = None

    def query(self, game_no, model, role, turn, prompt, output_schema):
        self.prompt, self.schema = prompt, output_schema
        return 1, {"stop_index": self.index, "reason": "test"}


class NineHourTest(unittest.TestCase):
    def test_auckland_offer_contains_each_legal_stop_once(self):
        from transit_seek.game import Network
        net = Network(json.loads(GRAPH.read_text(encoding="utf-8")))
        g = Game(net, 20261218, RULES)
        context, stops = hide_offer(net, g.positions, g.candidates, RULES)
        table = context["offered_stops"]
        self.assertEqual(context["legal_hiding_stop_count"], 1760)
        self.assertEqual(len(table["rows"]), 1760)
        self.assertEqual({r[1] for r in table["rows"]}, g.candidates)
        self.assertEqual([r[0] for r in table["rows"]], list(range(1760)))
        self.assertEqual([r[1] for r in table["rows"]], [s["stop"] for s in stops])
        self.assertEqual((context["time_budget_seconds"], context["max_actions"]), (32400, 300))

    def test_index_validation_includes_last_stop_and_rejects_invalid(self):
        net = network()
        g = Game(net, 20261218, RULES)
        _, stops = hide_offer(net, g.positions, g.candidates, RULES)
        calls = FakeCalls(len(stops) - 1)
        call, stop, index = hide_query(calls, 1, "model", net, g.positions, g.candidates, RULES)
        self.assertEqual((call, stop, index), (1, stops[-1]["stop"], len(stops) - 1))
        self.assertEqual(calls.schema["properties"]["stop_index"], {"type": "integer"})
        self.assertNotIn("10,800 seconds and 100 actions", calls.prompt)
        for invalid in (-1, len(stops), True, 1.0, "1"):
            with self.subTest(invalid=invalid), self.assertRaises(ValueError):
                hide_query(FakeCalls(invalid), 1, "model", net, g.positions, g.candidates, RULES)

    def test_checkpoint_reuses_a_completed_uncommitted_call(self):
        with tempfile.TemporaryDirectory() as tmp:
            here = Path(tmp)
            schema = {"type": "object"}
            append(here / "attempts.jsonl", {"status": "started", "call_id": 9, "game": 1,
                                               "model": "model", "role": "seeker", "turn": 0})
            record = {"call_id": 9, "game": 1, "model": "model", "role": "seeker", "turn": 0,
                      "prompt": "the exact observation", "schema": schema, "response": {"choice": "A0"}}
            append(here / "game-1.calls.jsonl", record)
            calls = DurableCalls(here)
            with patch("subprocess.run", side_effect=AssertionError("must reuse call")):
                self.assertEqual(calls.query(1, "model", "seeker", 0, "the exact observation", schema),
                                 (9, {"choice": "A0"}))
            self.assertEqual(calls.count, 9)
            self.assertEqual(json.loads((here / "attempts.jsonl").read_text().splitlines()[1])["status"], "completed")

    def test_checkpoint_records_a_call_interrupted_before_its_response(self):
        with tempfile.TemporaryDirectory() as tmp:
            here = Path(tmp)
            append(here / "attempts.jsonl", {"status": "started", "call_id": 4, "game": 1,
                                               "model": "model", "role": "hide", "turn": 0})
            calls = DurableCalls(here)
            terminal = json.loads((here / "attempts.jsonl").read_text().splitlines()[-1])
            self.assertEqual((terminal["status"], terminal["kind"]), ("failed", "interrupted"))
            self.assertEqual((calls.count, calls.charged), (4, 1))

    def test_checkpoint_restores_still_active_model_plans(self):
        net = network()
        g = Game(net, 20261218, RULES)
        stop = sorted(g.candidates)[-1]
        g = Game(net, 20261218, RULES, target=stop)
        public = public_summary(net, g.observation(), [])
        active = g.active_seeker
        route = next(r for r in public["candidate_routes"] if r[f"next_from_{active}"] is not None)
        plan = {"target": route["stop"], "remaining": 4, "accept_penalties": True, "call_id": 2}
        action = route_action(net, g.observation(), plan)
        policy = {"priorities": ["supply"], "fallback": "pass", "reason": "test"}
        hider_action, matched = resolve_hider(policy, g.hider_observation())
        with tempfile.TemporaryDirectory() as tmp, patch("experiments.nine_hour.run.HERE", Path(tmp)):
            here = Path(tmp)
            append(here / "game-1.calls.jsonl", {"call_id": 1, "response": {"stop_index": 0}})
            append(here / "game-1.calls.jsonl", {"call_id": 2, "response": {"choice": route["choice"],
                       "max_moves": 4, "accept_penalties": True}})
            append(here / "game-1.calls.jsonl", {"call_id": 3, "response": policy})
            append(here / "game-1.decisions.jsonl", {"phase": "hide", "call_id": 1, "stop": stop, "stop_index": 0})
            append(here / "game-1.decisions.jsonl", {"phase": "turn", "attempt": 1, "action": action,
                       "hider_action": hider_action, "seeker_source": {"kind": "model_route", "call_id": 2,
                       "target": route["stop"]}, "hider_source": {"call_id": 3, "matched_priority": matched}})
            g.step(action, hider_action)
            restored, plans, hider_id, hider_plan, hider_left = reconstruct(1, net)
            self.assertEqual(restored.events, g.events)
            self.assertEqual(plans[active]["remaining"], 3)
            self.assertEqual((hider_id, hider_plan, hider_left), (3, policy, 3))

    def test_transient_call_failure_is_journaled_and_retried(self):
        def process(command, **kwargs):
            if process.count == 0:
                process.count += 1
                return subprocess.CompletedProcess(command, 1, "", "connection reset by peer")
            output = Path(command[command.index("--output-last-message") + 1])
            output.write_text('{"choice":"A0"}', encoding="utf-8")
            events = [{"type": "thread.started"}, {"type": "turn.completed"}]
            return subprocess.CompletedProcess(command, 0, "\n".join(json.dumps(e) for e in events), "")
        process.count = 0
        with tempfile.TemporaryDirectory() as tmp, patch("subprocess.run", side_effect=process), patch("time.sleep"):
            calls = DurableCalls(Path(tmp))
            self.assertEqual(calls.query(1, "model", "seeker", 0, "state", {}), (2, {"choice": "A0"}))
            journal = [json.loads(s) for s in (Path(tmp) / "attempts.jsonl").read_text().splitlines()]
            self.assertEqual([r["status"] for r in journal], ["started", "failed", "started", "completed"])
            self.assertEqual((journal[1]["kind"], calls.transports, calls.charged), ("transport", 1, 1))

    def test_quota_failure_does_not_retry_or_substitute(self):
        failed = subprocess.CompletedProcess([], 1, "", "You've hit your usage limit. Try again at 17:30.")
        with tempfile.TemporaryDirectory() as tmp, patch("subprocess.run", return_value=failed) as process:
            calls = DurableCalls(Path(tmp))
            with self.assertRaisesRegex(RuntimeError, "quota"):
                calls.query(1, "model", "hide", 0, "state", {})
            process.assert_called_once()
            self.assertTrue(calls.stop.is_set())
            journal = [json.loads(s) for s in (Path(tmp) / "attempts.jsonl").read_text().splitlines()]
            self.assertEqual((journal[-1]["kind"], calls.count), ("quota", 1))

    def test_auditor_reconstructs_prompts_and_rejects_tampering(self):
        class ScriptedCalls:
            def __init__(self, here):
                self.here, self.count, self.lock = here, 0, threading.Lock()

            def query(self, game, model, role, turn, prompt, output_schema):
                context = json.loads(prompt.split("\nOBSERVATION (JSON):\n", 1)[1])
                if role == "hide":
                    response = {"stop_index": 0, "reason": "test"}
                elif role == "hider_policy":
                    response = {"priorities": ["pass"], "fallback": "pass", "reason": "test"}
                else:
                    choice = next(x["choice"] for x in context["legal_actions_with_cost_and_splits"]
                                  if x["action"]["type"] == "pass")
                    response = {"choice": choice, "max_moves": 1, "accept_penalties": True, "reason": "test"}
                events = [{"type": "thread.started"}, {"type": "item.completed", "item": {
                    "type": "agent_message", "text": json.dumps(response)}}, {"type": "turn.completed"}]
                with self.lock:
                    self.count += 1
                    call_id = self.count
                    append(self.here / f"game-{game}.calls.jsonl", {"call_id": call_id, "game": game,
                           "model": model, "role": role, "turn": turn, "prompt": prompt, "schema": output_schema,
                           "response": response, "codex_events": events})
                return call_id, response

        with tempfile.TemporaryDirectory() as tmp:
            here, rules, net = Path(tmp), Rules(180, 300, 3), network()
            with patch.object(nine_run, "HERE", here), patch.object(nine_verify, "HERE", here), \
                 patch.object(nine_run, "RULES", rules), patch.object(nine_verify, "RULES", rules):
                nine_run.play(1, net, ScriptedCalls(here))
                self.assertEqual(nine_verify.verify_game(1, net)["verified_events"], 3)
                path = here / "game-1.calls.jsonl"
                calls = [json.loads(line) for line in path.read_text().splitlines()]
                calls[-1]["prompt"] += "tampered"
                path.write_text("\n".join(json.dumps(call) for call in calls) + "\n")
                with self.assertRaisesRegex(AssertionError, "prompt"):
                    nine_verify.verify_game(1, net)

    def test_nine_hour_replay_uses_scaled_limits_and_checks_events(self):
        net = network()
        g = Game(net, 20261218, RULES)
        while not g.done:
            g.step({"type": "pass"})
        self.assertEqual((g.reason, g.actions, g.elapsed), ("action_limit", 300, 18000))
        result = g.result()
        self.assertTrue(replay(net, result))
        changed = copy.deepcopy(result)
        changed["events"][4]["seconds"] += 1
        with self.assertRaises(ValueError):
            replay(net, changed)


if __name__ == "__main__":
    unittest.main()
