"""Run two interactive Codex players on the Auckland v2 game, or replay results.

The only automatic choices are executing a model-selected navigation target via
an earliest-arrival route and resolving a model-ordered list of hider cards.
Neither mechanism supplies a strategy when the model's plan is exhausted.
"""
from __future__ import annotations

import argparse
import concurrent.futures
import copy
import heapq
import json
import math
import random
import os
import subprocess
import tempfile
import threading
from collections import Counter
from pathlib import Path

from transit_seek import clues
from transit_seek.game import Game, Network, Rules
from transit_seek.timetable import travel_option

ROOT = Path(__file__).resolve().parents[2]
GRAPH = ROOT / "datasets/auckland_isthmus_2026-12-18.json"
HERE = Path(__file__).resolve().parent
MODELS = ("gpt-6.1-terra", "gpt-6.2-sol")
SEED = 20261218
MAX_CALLS = 148  # Plus two initial availability probes: at most 150 by default.
HIDER_PLAN_TURNS = 4
MAX_ROUTE_MOVES = 4

RULES_TEXT = """You are playing the Auckland transit-seek v2 game. The two seekers
alternate turns and share a clock, candidates, and observations. The target is a
stationary stop. Moving onto it captures it; other visited stops are eliminated.
Seekers win by capture within the time_budget_seconds and max_actions in the
observation; otherwise the hider wins. Each event has the selected actions and public result. Questions
have truthful answers, shown as counts of remaining candidates for each answer;
seconds include current penalties. The clock is simulation time. Timetable route
estimates assume uninterrupted travel at the current clock, ignore future turns
and card effects, and can change after each turn. Navigation follows an
up-to-date earliest-arrival route, one edge per turn of that seeker. Costs can
include waiting. The hider chooses simultaneously from the pre-turn state: a
new curse applies only AFTER the currently selected seeker action. Every
answered question gives the hider one resource and draws a card if there is room.
Supply costs 0 and grants 2 resources; detour costs 2 and makes a seeker's next
move cost 180 extra; interference costs 2 and makes a seeker's next question cost
180 extra; congestion costs 3 and makes the next two moves cost 90 extra each;
ward costs 1 and protects an existing personal curse from one clear; recon costs
1 and draws up to 2 cards. A seeker may clear an active curse for 90 seconds.
No delegation, tools, or external information: return only the requested JSON.
"""


def canonical(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


def routes(network, origin, elapsed):
    """Earliest arrivals on the public timetable; ties break by stop ID."""
    distances = {origin: 0}
    previous = {}
    queue = [(0, origin)]
    while queue:
        seconds, here = heapq.heappop(queue)
        if seconds != distances[here]:
            continue
        for dest in sorted(network.edges.get(here, {})):
            option = travel_option(network, here, dest, elapsed + seconds)
            if option is None:
                continue
            arrival = seconds + option[0]
            if arrival < distances.get(dest, math.inf):
                distances[dest] = arrival
                previous[dest] = here
                heapq.heappush(queue, (arrival, dest))
    return distances, previous


def first_hop(origin, target, previous):
    if target == origin:
        return None
    node = target
    while node in previous and previous[node] != origin:
        node = previous[node]
    return node if previous.get(node) == origin else None


def choose_samples(candidates, dist0, dist1, network, active, limit=48):
    """Public, deterministic, diverse candidate sample, not a target selector."""
    candidates = sorted(candidates)
    if len(candidates) <= limit:
        return candidates
    chosen = []
    seen = set()

    def add(sid):
        if sid not in seen and len(chosen) < limit:
            chosen.append(sid)
            seen.add(sid)

    active_dist, other_dist = (dist0, dist1) if active == 0 else (dist1, dist0)
    for sid in sorted(candidates, key=lambda x: (active_dist.get(x, math.inf), x))[:20]:
        add(sid)
    for sid in sorted(candidates, key=lambda x: (other_dist.get(x, math.inf), x))[:10]:
        add(sid)
    spatial = sorted(candidates, key=lambda x: (network.nodes[x]["x_m"], network.nodes[x]["y_m"], x))
    for i in range(24):
        add(spatial[i * (len(spatial) - 1) // 23])
    for sid in candidates:
        add(sid)
    return chosen


def action_cost(network, observation, action):
    seeker = observation["active_seeker"]
    effects = observation["curses"]["seekers"][seeker]
    kind = action["type"]
    if kind == "move":
        option = travel_option(network, observation["positions"][seeker], action["to"], observation["elapsed_seconds"])
        if option is None:
            raise ValueError("legal move has no travel option")
        return option[0] + 180 * bool(effects["detour"]) + 90 * bool(observation["curses"]["congestion_moves"])
    if kind in clues.COSTS:
        return clues.cost(kind, observation["question_cost_seconds"]) + 180 * bool(effects["interference"])
    if kind == "clear_curse":
        return 90
    if kind == "wait":
        return action["seconds"]
    return min(60, observation["time_budget_seconds"] - observation["elapsed_seconds"])


def public_summary(network, observation, events):
    """Derived only from the public graph and the ordinary seeker observation."""
    positions = observation["positions"]
    d0, p0 = routes(network, positions[0], observation["elapsed_seconds"])
    d1, p1 = routes(network, positions[1], observation["elapsed_seconds"])
    active = observation["active_seeker"]
    candidates = observation["candidates"]
    sample = choose_samples(candidates, d0, d1, network, active)
    destinations = []
    for index, sid in enumerate(sample):
        node = network.nodes[sid]
        destinations.append({"choice": f"R{index}", "stop": sid,
                             "x_m": node["x_m"], "y_m": node["y_m"],
                             "area": node.get("area"),
                             "route_seconds_from_0": d0.get(sid), "next_from_0": first_hop(positions[0], sid, p0),
                             "route_seconds_from_1": d1.get(sid), "next_from_1": first_hop(positions[1], sid, p1)})
    options = []
    for index, action in enumerate(observation["legal_actions"]):
        item = {"choice": f"A{index}", "action": action, "seconds": action_cost(network, observation, action)}
        if action["type"] in clues.COSTS:
            answers = Counter(canonical(clues.answer(network, action, positions, observation["last_moves"], active, sid))
                              for sid in candidates)
            item["answer_counts"] = dict(sorted(answers.items()))
            item["expected_bits_uniform"] = round(-sum((n / len(candidates)) * math.log2(n / len(candidates))
                                                      for n in answers.values()), 4)
        options.append(item)
    areas = Counter(network.nodes[sid].get("area", "unknown") for sid in candidates)
    state = {k: copy.deepcopy(v) for k, v in observation.items() if k not in ("legal_actions", "candidates", "last_event")}
    state.update({"candidate_count": len(candidates), "candidate_areas": dict(sorted(areas.items())),
                  "events_most_recent_first": list(reversed(copy.deepcopy(events[-8:]))),
                  "legal_actions_with_cost_and_splits": options,
                  "candidate_routes": destinations,
                  "candidate_route_sample": f"{len(sample)} of {len(candidates)} candidates; nearest and spatially spread"})
    return state


def hide_options(network, positions, candidates, order_seed=SEED):
    """Shuffle every legal hide reproducibly. None preserves the archived order."""
    d0, _ = routes(network, positions[0], 0)
    d1, _ = routes(network, positions[1], 0)
    ordered = sorted(candidates, key=lambda sid: (min(d0.get(sid, math.inf), d1.get(sid, math.inf)), sid))
    if order_seed is not None:
        ordered = sorted(candidates)
        random.Random(order_seed).shuffle(ordered)
    result = []
    for sid in ordered:
        node = network.nodes[sid]
        result.append({"stop": sid, "x_m": node["x_m"], "y_m": node["y_m"],
                       "area": node.get("area"), "routes": node.get("routes", []),
                       "seconds_from_0": d0.get(sid), "seconds_from_1": d1.get(sid)})
    return result


def hide_offer(network, positions, candidates, rules, order_seed=SEED):
    """Encode the entire offer as indexed rows, without an enormous schema enum."""
    stops = hide_options(network, positions, candidates, order_seed)
    areas = sorted({s["area"] for s in stops if s["area"] is not None})
    area_index = {area: index for index, area in enumerate(areas)}
    rows = [[index, s["stop"], s["x_m"], s["y_m"], area_index.get(s["area"]),
             s["routes"], s["seconds_from_0"], s["seconds_from_1"]]
            for index, s in enumerate(stops)]
    context = {"positions": positions, "time_budget_seconds": rules.time_budget_seconds,
               "max_actions": rules.max_actions, "question_cost_seconds": rules.question_cost_seconds,
               "legal_hiding_stop_count": len(candidates),
               "offered_stops": {"columns": ["index", "stop", "x_m", "y_m", "area_index",
                                              "routes", "seconds_from_0", "seconds_from_1"],
                                 "area_legend": areas, "rows": rows},
               "ordering": "all legal non-starting stops, ordered by earliest arrival from the closer starting seeker"}
    if order_seed is not None:
        context["ordering"] = "all legal non-starting stops in shuffled order"
    return context, stops


def hide_query(calls, game_no, model, network, positions, candidates, rules, *, archived=False):
    context, stops = hide_offer(network, positions, candidates, rules, None if archived else SEED + game_no - 1)
    hide_schema = schema({"stop_index": {"type": "integer"}, "reason": {"type": "string"}})
    request = """You are the hider. Every legal non-starting stop is offered in the
indexed table; choose exactly one row by returning its integer index. The columns
and area legend explain each row. Rows are ordered by the closer seeker's earliest
arrival; null means unreachable on that starting timetable. Seconds are estimates
without future questions or effects. The choice is yours. Give a brief reason."""
    if not archived:
        request = request.replace("Rows are ordered by the closer seeker's earliest\narrival;", "Rows are shuffled;")
    call_id, response = calls.query(game_no, model, "hide", 0, prompt_with(context, request), hide_schema)
    index = response.get("stop_index")
    if type(index) is not int or not 0 <= index < len(stops):
        raise ValueError("invalid hiding-stop index")
    return call_id, stops[index]["stop"], index


def schema(properties):
    return {"type": "object", "properties": properties, "required": list(properties), "additionalProperties": False}


def enum(values):
    return {"type": "string", "enum": values}


PRIORITIES = ["supply", "recon", "congestion", "detour:current", "detour:next", "detour:0", "detour:1",
              "interference:current", "interference:next", "interference:0", "interference:1",
              "ward:current", "ward:next", "ward:0", "ward:1", "pass"]


def resolve_hider(plan, observation):
    legal = observation["legal_actions"]
    active = observation["active_seeker"]
    for priority in plan["priorities"] + [plan["fallback"]]:
        if priority == "pass":
            action = {"type": "pass"}
        elif ":" in priority:
            card, target = priority.split(":")
            seeker = active if target == "current" else 1 - active if target == "next" else int(target)
            action = {"type": "play", "card": card, "seeker": seeker}
        else:
            action = {"type": "play", "card": priority}
        if action in legal:
            return action, priority
    raise ValueError("model plan lacks an explicit legal fallback")


class Calls:
    def __init__(self, max_calls=MAX_CALLS):
        if not isinstance(max_calls, int) or isinstance(max_calls, bool) or max_calls < 1:
            raise ValueError("max_calls must be a positive integer")
        self.max_calls = max_calls
        self.lock = threading.Lock()
        self.count = 0
        self.file_lock = threading.Lock()

    def query(self, game_no, model, role, turn, prompt, output_schema):
        with self.lock:
            if self.count >= self.max_calls:
                raise RuntimeError(f"inference call cap reached ({self.max_calls}); no substitute policy")
            self.count += 1
            call_id = self.count
        env = os.environ.copy()
        for key in ("OPENAI_API_KEY", "CODEX_API_KEY", "OPENAI_BASE_URL"):
            env.pop(key, None)
        command = ["codex", "exec", "--ephemeral", "--ignore-user-config", "-s", "read-only",
                   "-m", model, "-c", 'model_reasoning_effort="low"', "-c", 'approval_policy="never"',
                   "--disable", "shell_tool", "--disable", "unified_exec", "--disable", "multi_agent",
                   "--disable", "multi_agent_v2", "--disable", "apps", "--disable", "plugins",
                   "--disable", "browser_use", "--skip-git-repo-check", "--json"]
        with tempfile.TemporaryDirectory(prefix="akl-codex-") as tmp:
            tmpdir = Path(tmp)
            schema_path, output_path = tmpdir / "schema.json", tmpdir / "response.json"
            schema_path.write_text(json.dumps(output_schema), encoding="utf-8")
            command.extend(["--output-schema", str(schema_path), "--output-last-message", str(output_path), "-"])
            try:
                proc = subprocess.run(command, input=prompt, text=True, capture_output=True, cwd=tmp,
                                      env=env, timeout=180, check=False)
            except subprocess.TimeoutExpired as exc:
                raise RuntimeError(f"{model} {role} inference timed out at turn {turn}") from exc
            if proc.returncode:
                raise RuntimeError(f"{model} {role} inference failed (exit {proc.returncode}): {proc.stderr[-3000:]}")
            try:
                events = [json.loads(line) for line in proc.stdout.splitlines() if line.strip()]
                response = json.loads(output_path.read_text(encoding="utf-8"))
            except (ValueError, OSError) as exc:
                raise RuntimeError(f"{model} {role} emitted invalid Codex output: {proc.stderr[-1000:]}") from exc
        forbidden = [e for e in events if e.get("type", "").startswith("item.") and
                     e.get("item", {}).get("type") not in ("agent_message", "reasoning", "error")]
        if forbidden:
            raise RuntimeError(f"{model} attempted an unexpected tool or agent operation: {forbidden}")
        if not any(e.get("type") == "turn.completed" for e in events):
            raise RuntimeError(f"{model} did not complete its Codex turn")
        record = {"call_id": call_id, "game": game_no, "model": model, "role": role, "turn": turn,
                  "prompt": prompt, "schema": output_schema, "response": response, "codex_events": events}
        with self.file_lock:
            with (HERE / f"game-{game_no}.calls.jsonl").open("a", encoding="utf-8") as out:
                out.write(canonical(record) + "\n")
        print(f"game {game_no}: {role} turn {turn}, {model}, call {call_id}", flush=True)
        return call_id, response


def prompt_with(context, request):
    return RULES_TEXT + "\n" + request + "\nOBSERVATION (JSON):\n" + canonical(context)


def hider_query(calls, game_no, model, observation, shared, events, turn):
    context = {"public": shared, "private_target": observation["target"], "private_hand": observation["hand"],
               "hider_legal_actions_now": observation["legal_actions"], "plan_duration_turns": HIDER_PLAN_TURNS}
    request = """You are the hider. Choose an ORDERED conditional card policy for up to
four turns. On each turn the adapter checks your priority tokens in order and
plays the first action legal at the START of that turn; if none is legal it
performs your explicit fallback pass. current means the acting seeker, next means
the other seeker; 0 and 1 mean those fixed seeker IDs. The policy is refreshed
with new observations after at most four turns. You may put pass in the list to
prefer passing over later cards. Choose your own strategy; no baseline is used.
Supply/recon happen before the action; all curses arm afterward. Give a brief
reason, not private reasoning. Available priority tokens are in the schema."""
    out_schema = schema({"priorities": {"type": "array", "items": enum(PRIORITIES)},
                         "fallback": enum(["pass"]), "reason": {"type": "string"}})
    call_id, response = calls.query(game_no, model, "hider_policy", turn, prompt_with(context, request), out_schema)
    if (not isinstance(response.get("priorities"), list) or
            any(p not in PRIORITIES for p in response["priorities"]) or response.get("fallback") != "pass"):
        raise ValueError("invalid hider policy")
    return call_id, response


def seeker_query(calls, game_no, model, shared, turn):
    legal = shared["legal_actions_with_cost_and_splits"]
    routes_available = [r for r in shared["candidate_routes"] if r[f"next_from_{shared['active_seeker']}"] is not None]
    choices = [item["choice"] for item in legal] + [item["choice"] for item in routes_available]
    request = """You control both seekers, taking the indicated active seeker's turn.
Select one choice. A-prefixed choices are exact legal actions. R-prefixed choices
commit the active seeker to navigate toward that listed remaining candidate, via
a recalculated earliest-arrival route, for up to max_moves of THAT seeker's
turns. The plan ends early if the candidate is eliminated, a route is unavailable,
or a penalty applies and accept_penalties is false. The other seeker still acts
on alternating turns. If the goal is reached and is not the target, it is
eliminated. The model is consulted again after the plan ends. For A choices,
max_moves and accept_penalties are ignored. No baseline chooses for you. Use the
question splits and travel estimates to decide; all listed candidates are legal
goals, but the list is a sample if the candidate set is large. The hider's choice
is simultaneous and cannot change this turn's cost. Give a brief reason.
Avoid repeatedly passing and aim to capture before time expires."""
    out_schema = schema({"choice": enum(choices), "max_moves": {"type": "integer", "enum": [1, 2, 3, 4]},
                         "accept_penalties": {"type": "boolean"}, "reason": {"type": "string"}})
    call_id, response = calls.query(game_no, model, "seeker", turn, prompt_with(shared, request), out_schema)
    if response.get("choice") not in choices or response.get("max_moves") not in (1, 2, 3, 4) or type(response.get("accept_penalties")) is not bool:
        raise ValueError("invalid seeker choice")
    return call_id, response


def route_action(network, observation, plan):
    seeker = observation["active_seeker"]
    target = plan["target"]
    if plan["remaining"] <= 0 or target not in observation["candidates"]:
        return None
    effects = observation["curses"]["seekers"][seeker]
    if not plan["accept_penalties"] and (effects["detour"] or observation["curses"]["congestion_moves"]):
        return None
    distances, prev = routes(network, observation["positions"][seeker], observation["elapsed_seconds"])
    if target not in distances:
        return None
    hop = first_hop(observation["positions"][seeker], target, prev)
    action = {"type": "move", "seeker": seeker, "to": hop}
    return action if action in observation["legal_actions"] else None


def write_json(path, value):
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def play(game_no, network, seeker_model, hider_model, calls):
    game = Game(network, SEED, Rules())
    positions = list(game.positions)
    hide_id, stop, stop_index = hide_query(calls, game_no, hider_model, network, positions, game.candidates, game.rules)
    game = Game(network, SEED, Rules(), starts=positions, target=stop)
    hider_plan = None
    hider_left = 0
    plans = [None, None]
    evidence_path = HERE / f"game-{game_no}.decisions.jsonl"
    with evidence_path.open("a", encoding="utf-8") as out:
        out.write(canonical({"phase": "hide", "call_id": hide_id, "stop": stop, "stop_index": stop_index}) + "\n")
    with concurrent.futures.ThreadPoolExecutor(max_workers=2) as pool:
        while not game.done:
            obs = game.observation()
            hobs = game.hider_observation()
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
                        raise ValueError("model-selected route is no longer legal")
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
            evidence = {"phase": "turn", "attempt": len(game.events), "seeker_source": source,
                        "hider_source": {"call_id": hider_call, "matched_priority": matched},
                        "action": action, "hider_action": hider_action}
            with evidence_path.open("a", encoding="utf-8") as out:
                out.write(canonical(evidence) + "\n")
            print(f"game {game_no}: action {game.actions}, {action['type']}, candidates {len(game.candidates)}, clock {game.elapsed}", flush=True)
    result = game.result()
    replay(network, result)
    write_json(HERE / f"game-{game_no}.json", result)
    write_json(Path(f"/tmp/akl-duel-{game_no}.json"), result)
    return {"game": game_no, "seeker": seeker_model, "hider": hider_model, "hide_call": hide_id,
            "result": {k: v for k, v in result.items() if k != "events"}, "replay_verified": True}


def replay(network, result):
    game = Game(network, result["seed"], Rules(), target=result["target"])
    for index, event in enumerate(result["events"]):
        if game.done:
            raise ValueError(f"event {index}: already finished")
        game.step(event["action"], event["hider_action"])
        if game.events[-1] != event:
            raise ValueError(f"event {index}: replay diverged")
    if not game.done or game.result() != result:
        raise ValueError("final result does not match deterministic replay")
    return True


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", choices=["run", "replay"])
    parser.add_argument("results", nargs="*", type=Path)
    args = parser.parse_args()
    network = Network(json.loads(GRAPH.read_text(encoding="utf-8")))
    if args.command == "replay":
        if not args.results:
            parser.error("replay needs one or more result paths")
        for path in args.results:
            result = json.loads(path.read_text(encoding="utf-8"))
            replay(network, result)
            print(f"{path}: verified {len(result['events'])} attempted turns; {result['reason']}")
        return
    if args.results:
        parser.error("run takes no result paths")
    for game_no in (1, 2):
        for suffix in ("calls.jsonl", "decisions.jsonl", "json"):
            if (HERE / f"game-{game_no}.{suffix}").exists():
                raise RuntimeError("existing evidence found; move it before starting a new run")
    calls = Calls()
    with concurrent.futures.ThreadPoolExecutor(max_workers=2) as pool:
        futures = [pool.submit(play, 1, network, MODELS[0], MODELS[1], calls),
                   pool.submit(play, 2, network, MODELS[1], MODELS[0], calls)]
        summaries = [future.result() for future in futures]
    report = {"graph": str(GRAPH.relative_to(ROOT)), "graph_sha256": network.fingerprint,
              "rules": {"time_budget_seconds": 10800, "question_cost_seconds": 300, "max_actions": 100},
              "seed": SEED, "codex_calls": calls.count, "games": summaries}
    write_json(HERE / "summary.json", report)
    print(canonical(report), flush=True)


if __name__ == "__main__":
    main()
