"""Run or resume three recorded, full-map nine-hour Codex matches."""
from __future__ import annotations

import argparse
import concurrent.futures
import json
import math
import os
import re
import subprocess
import tempfile
import threading
import time
from collections import Counter
from pathlib import Path

from transit_seek.game import Game, Network, Rules
from experiments.terra_sol.duel import (GRAPH, HIDER_PLAN_TURNS, SEED, canonical, hide_query,
                                       hider_query, public_summary, resolve_hider,
                                       route_action, seeker_query, write_json)

HERE = Path(__file__).resolve().parent
RULES = Rules(time_budget_seconds=32400, question_cost_seconds=300, max_actions=300)
MATCHES = {1: ("gpt-6.1-terra", "gpt-6.2-sol"),
           2: ("gpt-6.2-sol", "gpt-6.1-terra"),
           3: ("gpt-6.3-astra", "gpt-6.2-sol")}
MAX_GAME_CALLS = 3 * 376
MAX_TRANSPORT_RETRIES = 18


def rows(path):
    if not path.exists():
        return []
    with path.open(encoding="utf-8") as source:
        return [json.loads(line) for line in source if line.strip()]


def append(path, obj):
    with path.open("a", encoding="utf-8") as out:
        out.write(canonical(obj) + "\n")
        out.flush()
        os.fsync(out.fileno())


def atomic_json(path, obj):
    temp = path.with_suffix(path.suffix + ".tmp")
    write_json(temp, obj)
    os.replace(temp, path)


def safe_error(output):
    # Avoid persisting possible authorization values in diagnostics.
    output = re.sub(r'(?i)(authorization\s*[:=]\s*(?:bearer\s+)?|(?:api[_ -]?key|access[_ -]?token)\s*[:=]\s*)[^\s,;]+', r'\1[REDACTED]', output)
    return output[-3000:]


def classify_error(text):
    lower = text.lower()
    if any(s in lower for s in ("usage limit", "usage cap", "quota exceeded", "quota exhausted", "you've hit your", "you have hit your", "credits exhausted", "limit resets")):
        return "quota"
    if any(s in lower for s in ("timed out", "timeout", "transport", "stream disconnected", "connection reset", "connection refused", "connection closed", "invalid peer certificate", "unknownissuer", "broken pipe", "rate limit", "too many requests", "http 429", "status 429", "http 502", "http 503", "http 504", "service unavailable")):
        return "transport"
    return "other"


class DurableCalls:
    """The original Codex adapter with durable call IDs and resumable evidence."""
    def __init__(self, evidence_dir=HERE, max_calls=MAX_GAME_CALLS):
        self.here = evidence_dir
        self.max_calls = max_calls
        self.lock = threading.Lock()
        self.file_lock = threading.Lock()
        self.stop = threading.Event()
        self.journal = self.here / "attempts.jsonl"
        attempts = rows(self.journal)
        recorded = {r["call_id"] for number in MATCHES for r in rows(self.here / f"game-{number}.calls.jsonl")}
        terminals = {r["call_id"] for r in attempts if r["status"] in ("completed", "failed")}
        # A process can stop between starting a call and journaling its outcome.
        # Recover a fully saved response, or mark the missing response explicitly.
        for start in [r for r in attempts if r["status"] == "started" and r["call_id"] not in terminals]:
            terminal = {k: start[k] for k in ("call_id", "game", "role", "turn")}
            if start["call_id"] in recorded:
                terminal.update({"status": "completed", "recovered": True})
            else:
                terminal.update({"status": "failed", "kind": "interrupted", "detail": "process stopped before recording a response"})
            append(self.journal, terminal)
            attempts.append(terminal)
        self.count = max((r["call_id"] for r in attempts), default=0)
        self.transports = sum(r.get("status") == "failed" and r.get("kind") == "transport" for r in attempts)
        self.charged = sum(r.get("status") == "started" for r in attempts) - self.transports
        self.available = {}
        for number in MATCHES:
            decisions = rows(self.here / f"game-{number}.decisions.jsonl")
            used = set()
            for decision in decisions:
                if decision["phase"] == "hide":
                    used.add(decision["call_id"])
                else:
                    used.update((decision["seeker_source"]["call_id"], decision["hider_source"]["call_id"]))
            for record in rows(self.here / f"game-{number}.calls.jsonl"):
                self.count = max(self.count, record["call_id"])
                if record["call_id"] not in used:
                    key = (number, record["model"], record["role"], record["turn"], record["prompt"], canonical(record["schema"]))
                    self.available.setdefault(key, []).append(record)

    def query(self, game_no, model, role, turn, prompt, output_schema):
        key = (game_no, model, role, turn, prompt, canonical(output_schema))
        with self.lock:
            cached = self.available.get(key, [])
            if cached:
                record = cached.pop(0)
                append(self.journal, {"status": "reused", "call_id": record["call_id"], "game": game_no, "role": role, "turn": turn})
                print(f"game {game_no}: recovered {role} turn {turn}, call {record['call_id']}", flush=True)
                return record["call_id"], record["response"]
        retries = 0
        while True:
            with self.lock:
                if self.stop.is_set():
                    raise RuntimeError("match run stopped after another call reached quota or the call cap")
                if self.charged >= self.max_calls:
                    self.stop.set()
                    raise RuntimeError(f"game call cap reached ({self.max_calls}); no substitute policy")
                self.count += 1
                self.charged += 1
                call_id = self.count
                append(self.journal, {"status": "started", "call_id": call_id, "game": game_no,
                                      "model": model, "role": role, "turn": turn})
            env = os.environ.copy()
            for name in ("OPENAI_API_KEY", "CODEX_API_KEY", "OPENAI_BASE_URL", "OPENAI_API_BASE",
                         "HTTP_PROXY", "HTTPS_PROXY", "ALL_PROXY", "http_proxy", "https_proxy", "all_proxy"):
                env.pop(name, None)
            command = ["codex", "exec", "--ephemeral", "--ignore-user-config", "-s", "read-only",
                       "-m", model, "-c", 'model_reasoning_effort="low"', "-c", 'approval_policy="never"',
                       "--disable", "shell_tool", "--disable", "unified_exec", "--disable", "multi_agent",
                       "--disable", "multi_agent_v2", "--disable", "apps", "--disable", "plugins",
                       "--disable", "browser_use", "--skip-git-repo-check", "--json"]
            error = None
            try:
                with tempfile.TemporaryDirectory(prefix="akl-codex-") as tmp:
                    schema_path, output_path = Path(tmp) / "schema.json", Path(tmp) / "response.json"
                    schema_path.write_text(json.dumps(output_schema), encoding="utf-8")
                    proc = subprocess.run(command + ["--output-schema", str(schema_path), "--output-last-message", str(output_path), "-"],
                                          input=prompt, text=True, capture_output=True, cwd=tmp, env=env, timeout=180, check=False)
                    if proc.returncode:
                        error = f"exit {proc.returncode}: {safe_error(proc.stderr + chr(10) + proc.stdout)}"
                    else:
                        try:
                            events = [json.loads(line) for line in proc.stdout.splitlines() if line.strip()]
                            response = json.loads(output_path.read_text(encoding="utf-8"))
                        except (ValueError, OSError) as exc:
                            error = f"invalid Codex output: {exc}; {safe_error(proc.stderr)}"
            except subprocess.TimeoutExpired:
                error = "Codex inference timed out after 180 seconds"
            except OSError as exc:
                error = f"Codex process could not start: {exc}"
            if error is None:
                forbidden = [e for e in events if e.get("type", "").startswith("item.") and
                             e.get("item", {}).get("type") not in ("agent_message", "reasoning", "error")]
                if forbidden:
                    error = "unexpected tool or agent operation in Codex events"
                elif not any(e.get("type") == "turn.completed" for e in events):
                    error = "Codex did not complete its turn"
            if error is None:
                record = {"call_id": call_id, "game": game_no, "model": model, "role": role, "turn": turn,
                          "prompt": prompt, "schema": output_schema, "response": response, "codex_events": events}
                with self.file_lock:
                    append(self.here / f"game-{game_no}.calls.jsonl", record)
                with self.lock:
                    append(self.journal, {"status": "completed", "call_id": call_id, "game": game_no, "role": role, "turn": turn})
                print(f"game {game_no}: {role} turn {turn}, {model}, call {call_id}", flush=True)
                return call_id, response
            kind = classify_error(error)
            with self.lock:
                append(self.journal, {"status": "failed", "call_id": call_id, "game": game_no, "model": model,
                                      "role": role, "turn": turn, "kind": kind, "detail": safe_error(error)})
                if kind == "transport":
                    self.transports += 1
                    self.charged -= 1
                if kind == "quota":
                    self.stop.set()
                can_retry = kind == "transport" and retries < 2 and self.transports < MAX_TRANSPORT_RETRIES and not self.stop.is_set()
            if not can_retry:
                raise RuntimeError(f"{model} {role} turn {turn} failed ({kind}): {safe_error(error)}")
            retries += 1
            print(f"game {game_no}: retrying transient {role} failure (attempt {call_id})", flush=True)
            time.sleep(min(2 * retries, 4))


def replay(network, result):
    g = Game(network, result["seed"], RULES, target=result["target"])
    for index, event in enumerate(result["events"]):
        if g.done:
            raise ValueError(f"event {index}: game already finished")
        g.step(event["action"], event["hider_action"])
        if g.events[-1] != event:
            raise ValueError(f"event {index}: replay diverged")
    if not g.done or g.result() != result:
        raise ValueError("final result does not match deterministic replay")
    return True


def reconstruct(game_no, network):
    decisions = rows(HERE / f"game-{game_no}.decisions.jsonl")
    if not decisions:
        return None, [None, None], None, None, 0
    calls = {r["call_id"]: r for r in rows(HERE / f"game-{game_no}.calls.jsonl")}
    first = decisions[0]
    assert first["phase"] == "hide" and first["stop"] in network.nodes
    assert calls[first["call_id"]]["response"]["stop_index"] == first["stop_index"]
    g = Game(network, SEED, RULES, target=first["stop"])
    plans, hider_id, hider_plan, hider_left = [None, None], None, None, 0
    for index, row in enumerate(decisions[1:], 1):
        assert row["phase"] == "turn" and row["attempt"] == index
        obs, hobs = g.observation(), g.hider_observation()
        active = obs["active_seeker"]
        src = row["seeker_source"]
        if src["kind"] == "model_route":
            if plans[active] is None or plans[active]["call_id"] != src["call_id"]:
                result = calls[src["call_id"]]["response"]
                plans[active] = {"target": src["target"], "remaining": result["max_moves"],
                                 "accept_penalties": result["accept_penalties"], "call_id": src["call_id"]}
            assert route_action(network, obs, plans[active]) == row["action"]
            plans[active]["remaining"] -= 1
        else:
            assert src["kind"] == "model_action" and calls[src["call_id"]]["response"]["choice"] == src["choice"]
            plans[active] = None
        hsource = row["hider_source"]
        if hider_id != hsource["call_id"]:
            hider_id = hsource["call_id"]
            hider_plan = calls[hider_id]["response"]
            hider_left = HIDER_PLAN_TURNS
        action, matched = resolve_hider(hider_plan, hobs)
        assert hider_left > 0 and action == row["hider_action"] and matched == hsource["matched_priority"]
        hider_left -= 1
        g.step(row["action"], action)
    return g, plans, hider_id, hider_plan, hider_left


def play(game_no, network, calls):
    output = HERE / f"game-{game_no}.json"
    if output.exists():
        result = json.loads(output.read_text(encoding="utf-8"))
        replay(network, result)
        print(f"game {game_no}: existing completed result verified", flush=True)
        return result
    seeker_model, hider_model = MATCHES[game_no]
    game, plans, hider_call, hider_plan, hider_left = reconstruct(game_no, network)
    evidence = HERE / f"game-{game_no}.decisions.jsonl"
    if game is None:
        initial = Game(network, SEED, RULES)
        hide_id, stop, stop_index = hide_query(calls, game_no, hider_model, network, initial.positions, initial.candidates, RULES)
        append(evidence, {"phase": "hide", "call_id": hide_id, "stop": stop, "stop_index": stop_index})
        game = Game(network, SEED, RULES, target=stop)
    print(f"game {game_no}: continuing after {game.actions} actions and {game.elapsed} seconds", flush=True)
    with concurrent.futures.ThreadPoolExecutor(max_workers=2) as pool:
        while not game.done:
            obs, hobs = game.observation(), game.hider_observation()
            active = obs["active_seeker"]
            planned_action = route_action(network, obs, plans[active]) if plans[active] else None
            if planned_action is None:
                plans[active] = None
            shared = public_summary(network, obs, game.events) if planned_action is None or hider_left <= 0 else None
            seeker_future = (pool.submit(seeker_query, calls, game_no, seeker_model, shared, game.actions)
                             if planned_action is None else None)
            hider_future = (pool.submit(hider_query, calls, game_no, hider_model, hobs, shared, game.events, game.actions)
                            if hider_left <= 0 else None)
            if seeker_future:
                seeker_call, selection = seeker_future.result()
                choice = selection["choice"]
                if choice.startswith("A"):
                    action = next(x["action"] for x in shared["legal_actions_with_cost_and_splits"] if x["choice"] == choice)
                    source = {"kind": "model_action", "call_id": seeker_call, "choice": choice}
                else:
                    target = next(x["stop"] for x in shared["candidate_routes"] if x["choice"] == choice)
                    plans[active] = {"target": target, "remaining": selection["max_moves"],
                                     "accept_penalties": selection["accept_penalties"], "call_id": seeker_call}
                    action = route_action(network, obs, plans[active])
                    if action is None:
                        raise ValueError("model-selected route is not legal under its penalty policy")
                    plans[active]["remaining"] -= 1
                    source = {"kind": "model_route", "call_id": seeker_call, "target": target}
            else:
                action = planned_action
                plans[active]["remaining"] -= 1
                source = {"kind": "model_route", "call_id": plans[active]["call_id"], "target": plans[active]["target"]}
            if hider_future:
                hider_call, hider_plan = hider_future.result()
                hider_left = HIDER_PLAN_TURNS
            hider_action, matched = resolve_hider(hider_plan, hobs)
            hider_left -= 1
            game.step(action, hider_action)
            append(evidence, {"phase": "turn", "attempt": len(game.events), "seeker_source": source,
                              "hider_source": {"call_id": hider_call, "matched_priority": matched},
                              "action": action, "hider_action": hider_action})
            print(f"game {game_no}: action {game.actions}, {action['type']}, candidates {len(game.candidates)}, clock {game.elapsed}", flush=True)
    result = game.result()
    replay(network, result)
    atomic_json(output, result)
    return result


def summarize(network, calls):
    games = []
    total_tokens = Counter()
    for game_no, (seeker, hider) in MATCHES.items():
        path = HERE / f"game-{game_no}.json"
        if not path.exists():
            continue
        result = json.loads(path.read_text(encoding="utf-8"))
        replay(network, result)
        g = Game(network, SEED, RULES, target=result["target"])
        target = network.nodes[result["target"]]
        best = None
        crossing = None
        for attempt in range(len(result["events"]) + 1):
            for seeker_index, sid in enumerate(g.positions):
                node = network.nodes[sid]
                meters = math.hypot(node["x_m"] - target["x_m"], node["y_m"] - target["y_m"])
                if best is None or meters < best["meters"]:
                    best = {"meters": meters, "stop": sid, "seeker": seeker_index, "attempt": attempt,
                            "elapsed_seconds": g.elapsed}
            if crossing is None and g.elapsed >= 10800:
                crossing = {"elapsed_seconds": g.elapsed, "actions": g.actions,
                            "remaining_candidates": len(g.candidates), "captured": g.reason == "capture"}
            if attempt < len(result["events"]):
                e = result["events"][attempt]
                g.step(e["action"], e["hider_action"])
        best["meters"] = round(best["meters"], 1)
        game_calls = rows(HERE / f"game-{game_no}.calls.jsonl")
        token_usage = Counter()
        for call in game_calls:
            for event in call["codex_events"]:
                if event.get("type") == "turn.completed":
                    token_usage.update({key: value for key, value in event.get("usage", {}).items()
                                        if type(value) is int})
        total_tokens.update(token_usage)
        games.append({"game": game_no, "seeker": seeker, "hider": hider,
                      "result": {k: v for k, v in result.items() if k != "events"},
                      "hide_call": rows(HERE / f"game-{game_no}.decisions.jsonl")[0]["call_id"],
                      "completed_model_calls": len(game_calls),
                      "call_roles": dict(Counter(c["role"] for c in game_calls)),
                      "tokens": dict(token_usage),
                      "closest_approach": best, "first_state_at_or_after_three_hours": crossing,
                      "action_types": dict(Counter(e["type"] for e in result["events"] if not e.get("denied"))),
                      "replay_verified": True})
    attempts = rows(HERE / "attempts.jsonl")
    report = {"graph": str(GRAPH.relative_to(HERE.parents[1])), "graph_sha256": network.fingerprint,
              "rules": {"time_budget_seconds": RULES.time_budget_seconds, "question_cost_seconds": RULES.question_cost_seconds,
                        "max_actions": RULES.max_actions}, "seed": SEED, "starts": network.starts(),
              "game_call_budget": MAX_GAME_CALLS, "issued_attempts": sum(x["status"] == "started" for x in attempts),
              "tokens": dict(total_tokens),
              "transport_failures": sum(x["status"] == "failed" and x["kind"] == "transport" for x in attempts),
              "failures": [x for x in attempts if x["status"] == "failed"], "games": games}
    atomic_json(HERE / "summary.json", report)
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--games", nargs="+", type=int, choices=sorted(MATCHES), default=sorted(MATCHES))
    args = parser.parse_args()
    if len(set(args.games)) != len(args.games):
        parser.error("each game can only be listed once")
    status = subprocess.run(["codex", "login", "status"], text=True, capture_output=True, check=False)
    if status.returncode or "Logged in using ChatGPT" not in status.stdout + status.stderr:
        raise SystemExit("Codex is not authenticated with ChatGPT; no game calls were made")
    network = Network(json.loads(GRAPH.read_text(encoding="utf-8")))
    calls = DurableCalls()
    errors = {}
    with concurrent.futures.ThreadPoolExecutor(max_workers=len(args.games)) as pool:
        futures = {pool.submit(play, n, network, calls): n for n in args.games}
        for future in concurrent.futures.as_completed(futures):
            n = futures[future]
            try:
                future.result()
            except Exception as exc:
                errors[n] = safe_error(str(exc))
                print(f"game {n} paused: {errors[n]}", flush=True)
    report = summarize(network, calls)
    print(f"completed {len(report['games'])}/3 games; issued {report['issued_attempts']} game-call attempts", flush=True)
    if errors:
        print("Resume from the checkpoint with: python3 -u -m experiments.nine_hour.run", flush=True)
        raise SystemExit(1)


if __name__ == "__main__":
    main()
