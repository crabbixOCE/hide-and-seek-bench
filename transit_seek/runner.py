"""Run reference or external policies against the evaluator-owned game."""
from __future__ import annotations

from .agents import AgentFailure, ProcessAgent, baseline_action
from .game import Game, InvalidAction, Rules


def run_episode(network, seed, rules, *, policy="info", agent_argv=None, hider_argv=None, agent_timeout=5.0):
    game = Game(network, seed, rules)
    agent = None
    hider = None
    error = None
    stage = "hider" if hider_argv else "seeker"
    try:
        if hider_argv:
            try:
                hider = ProcessAgent(hider_argv, timeout_seconds=agent_timeout)
            except OSError as exc:
                raise AgentFailure(f"could not start hider: {exc}") from exc
            choice = hider.request({"protocol": "transit-seek-hider-v1", "network": network.public,
                                    "observation": {"positions": list(game.positions),
                                                    "legal_hiding_stops": sorted(game.candidates), "seed": seed}})
            if choice.get("type") != "hide" or not isinstance(choice.get("stop"), str) or choice["stop"] not in game.candidates:
                raise AgentFailure("hider must choose a legal stop using a hide action")
            game = Game(network, seed, rules, starts=game.positions, target=choice["stop"])
            hider.close()
            hider = None
        stage = "seeker"
        if agent_argv:
            try:
                agent = ProcessAgent(agent_argv, timeout_seconds=agent_timeout)
            except OSError as exc:
                raise AgentFailure(f"could not start agent: {exc}") from exc
        while not game.done:
            action = agent.act(network, game.observation()) if agent else baseline_action(network, game.observation(), policy)
            game.step(action)
    except (InvalidAction, AgentFailure, ValueError) as exc:
        error = str(exc)
        game._finish("hider_error" if stage == "hider" else "agent_error")
    finally:
        if agent:
            agent.close()
        if hider:
            hider.close()
    result = game.result()
    if error:
        result["error"] = error
    return result


def summarize(episodes):
    valid = [episode for episode in episodes if episode["reason"] != "hider_error"]
    wins = [episode for episode in valid if episode["captured"]]
    n = len(episodes)
    if not n:
        raise ValueError("at least one seed is required")
    return {"episodes": n, "valid_episodes": len(valid), "captures": len(wins),
               "capture_rate": len(wins) / len(valid) if valid else None,
               "hider_survival_rate": (len(valid) - len(wins)) / len(valid) if valid else None,
               "mean_actions": sum(x["actions"] for x in valid) / len(valid) if valid else None,
               "mean_questions": sum(x["questions"] for x in valid) / len(valid) if valid else None,
               "mean_information_bits": round(sum(x["information_bits"] for x in valid) / len(valid), 9) if valid else None,
               "mean_capture_actions": (sum(x["actions"] for x in wins) / len(wins)) if wins else None,
               "agent_errors": sum(x["reason"] == "agent_error" for x in episodes),
               "hider_errors": sum(x["reason"] == "hider_error" for x in episodes)}


def run_benchmark(network, seeds, rules, *, policy="info", agent_argv=None, hider_argv=None, agent_timeout=5.0):
    episodes = [run_episode(network, seed, rules, policy=policy, agent_argv=agent_argv,
                            hider_argv=hider_argv, agent_timeout=agent_timeout)
                for seed in seeds]
    return {"format": "transit-seek-results-v1", "graph_sha256": network.fingerprint,
            "rules": {"time_budget_seconds": rules.time_budget_seconds, "question_cost_seconds": rules.question_cost_seconds,
                      "max_actions": rules.max_actions}, "policy": "external" if agent_argv else policy,
            "hider": "external" if hider_argv else "seeded",
            "summary": summarize(episodes), "episodes": episodes}


def verify_replay(network, report):
    """Recompute game transitions and scoring; external process failures cannot be replayed."""
    if report.get("format") != "transit-seek-results-v1" or report.get("graph_sha256") != network.fingerprint:
        raise ValueError("result format or graph fingerprint does not match")
    rules = Rules(**report["rules"])
    episodes = report["episodes"]
    verified = 0
    errors = 0
    for episode in episodes:
        if episode["reason"] in ("agent_error", "hider_error"):
            errors += 1
            continue
        if report.get("hider") == "seeded" and Game(network, episode["seed"], rules)._target != episode["target"]:
            raise ValueError("recorded target does not match the seeded hider")
        game = Game(network, episode["seed"], rules, target=episode["target"])
        for event in episode["events"]:
            game.step(event)
            if not game.events or game.events[-1] != event:
                raise ValueError("recorded event does not match replay")
        if "terminal_action" in episode:
            game.step(episode["terminal_action"])
        if not game.done or game.result() != episode:
            raise ValueError("recorded episode does not match replay")
        verified += 1
    if summarize(episodes) != report["summary"]:
        raise ValueError("recorded summary does not match episodes")
    return {"episodes": len(episodes), "verified_episodes": verified, "unverified_process_failures": errors}
