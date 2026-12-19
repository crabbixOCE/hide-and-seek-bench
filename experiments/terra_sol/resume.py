"""Resume a partially recorded live game without reselecting earlier actions."""
from __future__ import annotations

import argparse
import concurrent.futures
import json
from pathlib import Path

from transit_seek.game import Game, Network, Rules
from .legacy_duel import (Calls, GRAPH, HERE, HIDER_PLAN_TURNS, MAX_CALLS, MODELS, SEED, canonical,
                   hider_query, public_summary, replay, resolve_hider,
                   route_action, seeker_query, write_json)


def rows(path):
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line]


def reconstruct(game_no, network):
    decisions = rows(HERE / f"game-{game_no}.decisions.jsonl")
    calls = {r["call_id"]: r for r in rows(HERE / f"game-{game_no}.calls.jsonl")}
    game = Game(network, SEED, Rules(), target=decisions[0]["stop"])
    plans = [None, None]
    hider_id = None
    hider_plan = None
    hider_left = 0
    for row in decisions[1:]:
        obs, hobs = game.observation(), game.hider_observation()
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
            assert src["kind"] == "model_action"
            plans[active] = None
        hsource = row["hider_source"]
        if hider_id != hsource["call_id"]:
            hider_id = hsource["call_id"]
            hider_plan = calls[hider_id]["response"]
            hider_left = HIDER_PLAN_TURNS
        action, matched = resolve_hider(hider_plan, hobs)
        assert hider_left > 0 and action == row["hider_action"] and matched == hsource["matched_priority"]
        hider_left -= 1
        game.step(row["action"], action)
    assert not game.done, "game already finished"
    return game, plans, hider_id, hider_plan, hider_left


def resume(game_no, network, calls):
    if (HERE / f"game-{game_no}.json").exists():
        raise ValueError("completed game already exists")
    game, plans, hider_call, hider_plan, hider_left = reconstruct(game_no, network)
    seeker_model, hider_model = MODELS if game_no == 1 else MODELS[::-1]
    evidence_path = HERE / f"game-{game_no}.decisions.jsonl"
    print(f"resuming game {game_no} after {game.actions} actions and {game.elapsed} seconds", flush=True)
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
                        raise ValueError("model-selected route is not legal under its requested penalty policy")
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


def summarize(network, count, incident=None):
    games = []
    for game_no, (seeker, hider) in enumerate((MODELS, MODELS[::-1]), 1):
        result = json.loads((HERE / f"game-{game_no}.json").read_text(encoding="utf-8"))
        replay(network, result)
        hide_id = rows(HERE / f"game-{game_no}.decisions.jsonl")[0]["call_id"]
        games.append({"game": game_no, "seeker": seeker, "hider": hider, "hide_call": hide_id,
                      "result": {k: v for k, v in result.items() if k != "events"}, "replay_verified": True})
    report = {"graph": str(GRAPH.relative_to(HERE.parents[1])), "graph_sha256": network.fingerprint,
              "rules": {"time_budget_seconds": 10800, "question_cost_seconds": 300, "max_actions": 100},
              "seed": SEED, "codex_calls": count, "games": games}
    if incident:
        report["incident"] = incident
    write_json(HERE / "summary.json", report)
    print(canonical(report), flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("game", type=int, choices=[1, 2])
    parser.add_argument("--max-game-calls", type=int, default=MAX_CALLS,
                        help="game calls allowed in total, excluding the two availability probes")
    parser.add_argument("--last-issued-call-id", type=int,
                        help="include any failed calls after the latest successfully recorded call")
    parser.add_argument("--incident-note", help="optional note to include in the completed summary")
    args = parser.parse_args()
    network = Network(json.loads(GRAPH.read_text(encoding="utf-8")))
    all_calls = [r for p in HERE.glob("game-*.calls.jsonl") for r in rows(p)]
    latest_recorded = max(r["call_id"] for r in all_calls)
    if args.last_issued_call_id is not None and args.last_issued_call_id < latest_recorded:
        parser.error("last issued call ID cannot be less than the latest recorded call ID")
    calls = Calls(max_calls=args.max_game_calls)
    calls.count = args.last_issued_call_id or latest_recorded
    resume(args.game, network, calls)
    if all((HERE / f"game-{n}.json").exists() for n in (1, 2)):
        summarize(network, calls.count, args.incident_note)


if __name__ == "__main__":
    main()
