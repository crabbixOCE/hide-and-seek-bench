"""Audit live inference evidence against every game decision and public state."""
from __future__ import annotations

import json
from pathlib import Path

from transit_seek.game import Game, Network, Rules
from .duel import hide_offer
from .legacy_duel import (GRAPH, HERE, HIDER_PLAN_TURNS, MODELS, SEED, hide_options,
                   public_summary, replay, resolve_hider, route_action)


def lines(path):
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line]


def observation(record):
    marker = "\nOBSERVATION (JSON):\n"
    assert marker in record["prompt"], "missing observation in prompt"
    return json.loads(record["prompt"].split(marker, 1)[1])


def check_call(record, game_no, model, role, turn):
    assert (record["game"], record["model"], record["role"], record["turn"]) == (game_no, model, role, turn)
    events = record["codex_events"]
    assert any(e.get("type") == "thread.started" for e in events)
    assert any(e.get("type") == "turn.completed" for e in events)
    items = [e.get("item", {}) for e in events if e.get("type", "").startswith("item.")]
    assert all(item.get("type") in ("agent_message", "reasoning", "error") for item in items)
    messages = [item["text"] for item in items if item.get("type") == "agent_message"]
    assert messages and json.loads(messages[-1]) == record["response"]


def verify(game_no, network):
    result = json.loads((HERE / f"game-{game_no}.json").read_text(encoding="utf-8"))
    calls_list = lines(HERE / f"game-{game_no}.calls.jsonl")
    decisions = lines(HERE / f"game-{game_no}.decisions.jsonl")
    calls = {c["call_id"]: c for c in calls_list}
    assert len(calls) == len(calls_list), "duplicate call IDs"
    assert len(decisions) == len(result["events"]) + 1
    replay(network, result)
    seeker_model, hider_model = MODELS if game_no == 1 else MODELS[::-1]
    g = Game(network, SEED, Rules())
    hide_decision = decisions[0]
    assert hide_decision["phase"] == "hide"
    hide_call = calls[hide_decision["call_id"]]
    check_call(hide_call, game_no, hider_model, "hide", 0)
    hide_obs = observation(hide_call)
    assert hide_obs["positions"] == g.positions and hide_obs["legal_hiding_stop_count"] == len(g.candidates)
    if "stop_index" in hide_call["response"]:
        expected, offered = hide_offer(network, g.positions, g.candidates, g.rules)
        assert hide_obs == expected
        index = hide_call["response"]["stop_index"]
        assert type(index) is int and 0 <= index < len(offered)
        assert hide_decision["stop_index"] == index
        assert offered[index]["stop"] == hide_decision["stop"] == result["target"]
    else:
        assert hide_obs["offered_stops"] == hide_options(network, g.positions, g.candidates)
        assert hide_call["response"]["stop"] == hide_decision["stop"] == result["target"]
    assert result["seed"] == SEED
    g = Game(network, SEED, Rules(), target=result["target"])
    used = {hide_decision["call_id"]}
    plans = [None, None]
    hider_id = None
    hider_plan = None
    hider_left = 0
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
            rec = calls[call_id]
            check_call(rec, game_no, seeker_model, "seeker", g.actions)
            assert observation(rec) == public()
            choice = rec["response"]["choice"]
            assert source["choice"] == choice
            action = next(o["action"] for o in public()["legal_actions_with_cost_and_splits"] if o["choice"] == choice)
            plans[active] = None
            used.add(call_id)
        else:
            assert source["kind"] == "model_route"
            if plans[active] is None or plans[active]["call_id"] != call_id:
                assert call_id not in used
                rec = calls[call_id]
                check_call(rec, game_no, seeker_model, "seeker", g.actions)
                assert observation(rec) == public()
                chosen = rec["response"]
                target = next(r["stop"] for r in public()["candidate_routes"] if r["choice"] == chosen["choice"])
                plans[active] = {"call_id": call_id, "target": target, "remaining": chosen["max_moves"],
                                 "accept_penalties": chosen["accept_penalties"]}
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
            rec = calls[hider_id]
            check_call(rec, game_no, hider_model, "hider_policy", g.actions)
            hcontext = observation(rec)
            assert hcontext["public"] == public()
            assert hcontext["private_target"] == hobs["target"]
            assert hcontext["private_hand"] == hobs["hand"]
            assert hcontext["hider_legal_actions_now"] == hobs["legal_actions"]
            assert hcontext["plan_duration_turns"] == HIDER_PLAN_TURNS
            hider_plan = rec["response"]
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
    assert used == set(calls), "unused or unrecorded calls"
    tmp = Path(f"/tmp/akl-duel-{game_no}.json")
    if tmp.exists():
        assert json.loads(tmp.read_text(encoding="utf-8")) == result
    return {"game": game_no, "verified_events": len(result["events"]), "verified_calls": len(calls),
            "seeker": seeker_model, "hider": hider_model, "reason": result["reason"]}


def main():
    network = Network(json.loads(GRAPH.read_text(encoding="utf-8")))
    for game_no in (1, 2):
        print(json.dumps(verify(game_no, network), sort_keys=True))


if __name__ == "__main__":
    main()
