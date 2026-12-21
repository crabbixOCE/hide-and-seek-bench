"""Independently audit each Codex call, model decision, and game replay."""
from __future__ import annotations

import json
from collections import Counter

from transit_seek.game import Game, Network
from experiments.terra_sol.duel import (GRAPH, HIDER_PLAN_TURNS, SEED, hide_query, hider_query,
                                       public_summary, resolve_hider, route_action, seeker_query)
from experiments.terra_sol.verify import check_call
from .run import HERE, MATCHES, MAX_GAME_CALLS, MAX_TRANSPORT_RETRIES, RULES, replay, rows


class RecordedCall:
    def __init__(self, record):
        self.record = record

    def query(self, game_no, model, role, turn, prompt, output_schema):
        r = self.record
        check_call(r, game_no, model, role, turn)
        assert r["prompt"] == prompt, "model prompt does not match reconstructed state"
        assert r["schema"] == output_schema, "model schema does not match reconstructed choices"
        return r["call_id"], r["response"]


def verify_game(game_no, network):
    result = json.loads((HERE / f"game-{game_no}.json").read_text(encoding="utf-8"))
    call_rows = rows(HERE / f"game-{game_no}.calls.jsonl")
    decisions = rows(HERE / f"game-{game_no}.decisions.jsonl")
    calls = {c["call_id"]: c for c in call_rows}
    assert len(calls) == len(call_rows), "duplicate call IDs"
    assert len(decisions) == len(result["events"]) + 1
    replay(network, result)
    seeker_model, hider_model = MATCHES[game_no]
    initial = Game(network, SEED, RULES)
    hide_decision = decisions[0]
    assert hide_decision["phase"] == "hide"
    hide_call, stop, stop_index = hide_query(RecordedCall(calls[hide_decision["call_id"]]), game_no, hider_model,
                                              network, initial.positions, initial.candidates, RULES,
                                              archived="ordered by earliest arrival" in calls[hide_decision["call_id"]]["prompt"])
    assert (hide_call, stop, stop_index) == (hide_decision["call_id"], hide_decision["stop"], hide_decision["stop_index"])
    assert stop == result["target"] and result["seed"] == SEED
    g = Game(network, SEED, RULES, target=stop)
    used = {hide_call}
    plans = [None, None]
    hider_id, hider_plan, hider_left = None, None, 0
    for index, (decision, event) in enumerate(zip(decisions[1:], result["events"]), 1):
        assert decision["phase"] == "turn" and decision["attempt"] == index
        obs, hobs = g.observation(), g.hider_observation()
        active = obs["active_seeker"]
        shared = None

        def public():
            nonlocal shared
            if shared is None:
                shared = public_summary(network, obs, g.events)
            return shared

        source = decision["seeker_source"]
        call_id = source["call_id"]
        if source["kind"] == "model_action":
            assert call_id not in used
            _, selected = seeker_query(RecordedCall(calls[call_id]), game_no, seeker_model, public(), g.actions)
            choice = selected["choice"]
            assert source["choice"] == choice
            action = next(o["action"] for o in public()["legal_actions_with_cost_and_splits"] if o["choice"] == choice)
            plans[active] = None
            used.add(call_id)
        else:
            assert source["kind"] == "model_route"
            if plans[active] is None or plans[active]["call_id"] != call_id:
                assert call_id not in used
                _, selected = seeker_query(RecordedCall(calls[call_id]), game_no, seeker_model, public(), g.actions)
                target = next(r["stop"] for r in public()["candidate_routes"] if r["choice"] == selected["choice"])
                plans[active] = {"call_id": call_id, "target": target, "remaining": selected["max_moves"],
                                 "accept_penalties": selected["accept_penalties"]}
                used.add(call_id)
            plan = plans[active]
            assert source["target"] == plan["target"]
            action = route_action(network, obs, plan)
            assert action is not None
            plan["remaining"] -= 1
        assert action == decision["action"] == event["action"]
        hsource = decision["hider_source"]
        if hider_id != hsource["call_id"]:
            hider_id = hsource["call_id"]
            assert hider_id not in used
            _, hider_plan = hider_query(RecordedCall(calls[hider_id]), game_no, hider_model, hobs, public(), g.events, g.actions)
            hider_left = HIDER_PLAN_TURNS
            used.add(hider_id)
        assert hider_left > 0
        hider_action, matched = resolve_hider(hider_plan, hobs)
        hider_left -= 1
        assert hider_action == decision["hider_action"] == event["hider_action"]
        assert matched == hsource["matched_priority"]
        g.step(action, hider_action)
        assert g.events[-1] == event
    assert g.done and g.result() == result
    assert used == set(calls), "unexplained completed model calls"
    return {"game": game_no, "verified_events": len(result["events"]), "verified_calls": len(calls),
            "seeker": seeker_model, "hider": hider_model, "reason": result["reason"]}


def verify_attempts():
    attempts = rows(HERE / "attempts.jsonl")
    grouped = {}
    for event in attempts:
        grouped.setdefault(event["call_id"], []).append(event)
    completed = {}
    failures = Counter()
    for call_id, events in grouped.items():
        starts = [e for e in events if e["status"] == "started"]
        terminals = [e for e in events if e["status"] in ("completed", "failed")]
        assert len(starts) == 1 and len(terminals) == 1, f"call {call_id} has missing/duplicate lifecycle evidence"
        start, terminal = starts[0], terminals[0]
        assert start["game"] == terminal["game"] and start["role"] == terminal["role"] and start["turn"] == terminal["turn"]
        if terminal["status"] == "failed":
            failures[terminal["kind"]] += 1
        else:
            completed[call_id] = start
    call_rows = [r for number in MATCHES for r in rows(HERE / f"game-{number}.calls.jsonl")]
    assert len({r["call_id"] for r in call_rows}) == len(call_rows)
    assert set(completed) == {r["call_id"] for r in call_rows}
    for r in call_rows:
        assert all(completed[r["call_id"]][k] == r[k] for k in ("game", "model", "role", "turn"))
    assert len(grouped) - failures["transport"] <= MAX_GAME_CALLS
    assert failures["transport"] <= MAX_TRANSPORT_RETRIES
    return {"issued_attempts": len(grouped), "completed_calls": len(completed), "failed_calls": dict(failures)}


def main():
    network = Network(json.loads(GRAPH.read_text(encoding="utf-8")))
    print(json.dumps(verify_attempts(), sort_keys=True), flush=True)
    for game_no in MATCHES:
        print(json.dumps(verify_game(game_no, network), sort_keys=True), flush=True)


if __name__ == "__main__":
    main()
