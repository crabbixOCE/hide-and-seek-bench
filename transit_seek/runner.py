"""Run independent players and save evaluator-only, deterministic replays."""
from __future__ import annotations

import copy
import hashlib
from dataclasses import asdict

from .agents import AgentFailure, ProcessAgent, baseline_action, baseline_hide, baseline_hider_action
from .game import Game, InvalidAction, InvalidHiderAction, Rules


RESULTS_FORMAT = "transit-seek-results-v2"


class InvalidHide(AgentFailure):
    """A hider response was a JSON object but did not select a legal stop."""


def _hide_observation(game):
    return {"positions": list(game.positions), "legal_hiding_stops": sorted(game.candidates)}


def _hider_draw(seed):
    digest = hashlib.sha256(f"transit-seek-builtin-hider-v2:{seed}".encode()).digest()
    return int.from_bytes(digest, "big")


def _validate_hide(action, observation):
    if (not isinstance(action, dict) or action.get("type") != "hide"
            or not isinstance(action.get("stop"), str)
            or action["stop"] not in observation["legal_hiding_stops"]):
        raise InvalidHide("hider must choose a legal stop using a hide action")


def _commands(agent_argv, seeker_argvs):
    if agent_argv is not None and seeker_argvs is not None:
        raise ValueError("use agent_argv or seeker_argvs, not both")
    if seeker_argvs is None:
        commands = [agent_argv, agent_argv]
    else:
        if len(seeker_argvs) != 2:
            raise ValueError("exactly two seeker commands are required")
        commands = list(seeker_argvs)
    if any(command is not None and (not isinstance(command, (list, tuple)) or not command)
           for command in commands):
        raise ValueError("seeker commands must be nonempty argument vectors")
    return commands


def _start(argv, timeout, role):
    try:
        return ProcessAgent(argv, timeout_seconds=timeout)
    except (OSError, ValueError) as exc:
        raise AgentFailure(f"could not start {role}: {exc}") from exc


def run_episode(network, seed, rules, *, policy="info", agent_argv=None, seeker_argvs=None,
                hider_argv=None, agent_timeout=5.0):
    """Play one episode. The returned trace contains secrets and must stay private."""
    commands = _commands(agent_argv, seeker_argvs)
    if hider_argv is not None and (not isinstance(hider_argv, (list, tuple)) or not hider_argv):
        raise ValueError("hider command must be a nonempty argument vector")
    game = Game(network, seed, rules)
    seekers = [None, None]
    hider = None
    hide_action = None
    turns = []
    failure = None
    stage = "hide"
    try:
        initial = _hide_observation(game)
        if hider_argv is not None:
            hider = _start(hider_argv, agent_timeout, "hider")
            hide_action = hider.observe(network, initial, role="hider", phase="hide")
        else:
            hide_action = baseline_hide(network, initial, draw=_hider_draw(seed))
        _validate_hide(hide_action, initial)
        game = Game(network, seed, rules, starts=game.positions, target=hide_action["stop"])

        stage = "seeker_start"
        for index, command in enumerate(commands):
            if command is not None:
                seekers[index] = _start(command, agent_timeout, f"seeker {index}")

        messages = [None, None]
        while not game.done:
            active = game.active_seeker
            if active not in (0, 1):
                raise ValueError("engine returned an invalid active seeker")
            stage = "seeker_turn"
            observation = game.observation()
            observation.pop("seed", None)
            if messages[active] is not None:
                observation["teammate_message"] = messages[active]
                messages[active] = None
            action = (seekers[active].act(network, observation) if seekers[active]
                      else baseline_action(network, observation, policy))

            stage = "hider_turn"
            hidden_observation = game.hider_observation()
            hidden_observation.pop("seed", None)
            hider_action = (hider.observe(network, hidden_observation, role="hider", phase="turn") if hider
                            else baseline_hider_action(network, hidden_observation))
            turns.append({"seeker": copy.deepcopy(action), "hider": copy.deepcopy(hider_action)})
            stage = "engine"
            game.step(action, hider_action)
            if "message" in action:
                messages[1 - active] = action["message"]
    except InvalidHide as exc:
        failure = {"stage": "hide", "kind": "invalid_hide", "error": str(exc)}
        game._finish("hider_error")
    except InvalidHiderAction as exc:
        failure = {"stage": "hider_turn", "kind": "invalid_hider_action", "error": str(exc)}
        game._finish("hider_error")
    except InvalidAction as exc:
        failure = {"stage": "seeker_turn", "kind": "invalid_seeker_action", "error": str(exc)}
        game._finish("agent_error")
    except (AgentFailure, ValueError) as exc:
        if stage == "engine" and not isinstance(exc, AgentFailure):
            raise
        failure = {"stage": stage, "kind": "agent_failure", "error": str(exc)}
        game._finish("hider_error" if stage in ("hide", "hider_turn") else "agent_error")
    finally:
        for agent in seekers:
            if agent is not None:
                agent.close()
        if hider is not None:
            hider.close()
    result = game.result()
    result["hide_action"] = copy.deepcopy(hide_action)
    result["turns"] = turns
    if failure:
        result["failure"] = failure
        result["error"] = failure["error"]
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
            "mean_capture_actions": sum(x["actions"] for x in wins) / len(wins) if wins else None,
            "agent_errors": sum(x["reason"] == "agent_error" for x in episodes),
            "hider_errors": sum(x["reason"] == "hider_error" for x in episodes)}


def run_benchmark(network, seeds, rules, *, policy="info", agent_argv=None, seeker_argvs=None,
                  hider_argv=None, agent_timeout=5.0):
    commands = _commands(agent_argv, seeker_argvs)
    episodes = [run_episode(network, seed, rules, policy=policy, seeker_argvs=commands,
                            hider_argv=hider_argv, agent_timeout=agent_timeout)
                for seed in seeds]
    return {"format": RESULTS_FORMAT, "graph_sha256": network.fingerprint,
            "rules": asdict(rules), "policy": "external" if any(c is not None for c in commands) else policy,
            "seekers": ["external" if c is not None else policy for c in commands],
            "hider": "external" if hider_argv is not None else "builtin",
            "summary": summarize(episodes), "episodes": episodes}


def verify_replay(network, report):
    """Replay recorded action pairs and check all state and score fields.

    A process failure is not independently reproducible; its preceding game
    transitions and recorded final state are still checked.
    """
    if report.get("format") == "transit-seek-solo-v3":
        from .solo import replay

        replay(network, report)
        return {"episodes": 1, "verified_episodes": 1, "unverified_process_failures": 0}
    if report.get("format") != RESULTS_FORMAT or report.get("graph_sha256") != network.fingerprint:
        raise ValueError("result format or graph fingerprint does not match")
    rules = Rules(**report["rules"])
    episodes = report["episodes"]
    verified = 0
    process_failures = 0
    for episode in episodes:
        game = Game(network, episode["seed"], rules)
        initial = _hide_observation(game)
        hide_action = episode["hide_action"]
        failure = episode.get("failure")
        failed_hide = bool(failure and failure.get("stage") == "hide")
        if not failed_hide:
            try:
                _validate_hide(hide_action, initial)
            except AgentFailure as exc:
                raise ValueError("recorded hide action is invalid") from exc
            if report.get("hider") == "builtin" and hide_action != baseline_hide(network, initial, draw=_hider_draw(episode["seed"])):
                raise ValueError("recorded hide action does not match built-in hider")
            game = Game(network, episode["seed"], rules, starts=game.positions, target=hide_action["stop"])

        observed_failure = None
        turns = episode["turns"]
        for index, turn in enumerate(turns):
            if game.done:
                raise ValueError("recorded turn after game ended")
            try:
                game.step(turn["seeker"], turn["hider"])
            except (InvalidAction, InvalidHiderAction) as exc:
                if index != len(turns) - 1:
                    raise ValueError("recorded turn after invalid action") from exc
                kind = "invalid_hider_action" if isinstance(exc, InvalidHiderAction) else "invalid_seeker_action"
                stage = "hider_turn" if kind == "invalid_hider_action" else "seeker_turn"
                observed_failure = {"stage": stage, "kind": kind, "error": str(exc)}
                break

        if failure:
            kind = failure.get("kind")
            if kind == "invalid_hide":
                if not failed_hide or turns:
                    raise ValueError("recorded hide failure does not match replay")
                try:
                    _validate_hide(hide_action, initial)
                except InvalidHide as exc:
                    observed = {"stage": "hide", "kind": kind, "error": str(exc)}
                    if failure != observed:
                        raise ValueError("recorded hide failure does not match replay") from exc
                else:
                    raise ValueError("recorded hide action is legal")
                verified += 1
            elif kind in ("invalid_seeker_action", "invalid_hider_action"):
                if failure != observed_failure:
                    raise ValueError("recorded invalid action failure does not match replay")
                verified += 1
            elif kind == "agent_failure":
                if observed_failure is not None or game.done:
                    raise ValueError("recorded process failure does not match replay")
                if failure.get("stage") not in ("hide", "hider_turn", "seeker_start", "seeker_turn", "engine"):
                    raise ValueError("unknown failure stage")
                if failed_hide and turns:
                    raise ValueError("turns recorded after failed hiding selection")
                process_failures += 1
            else:
                raise ValueError("unknown failure kind")
            reason = "hider_error" if failure["stage"] in ("hide", "hider_turn") else "agent_error"
            game._finish(reason)
        else:
            if observed_failure is not None or not game.done:
                raise ValueError("recorded episode did not finish normally")
            verified += 1

        expected = dict(episode)
        expected.pop("hide_action")
        expected.pop("turns")
        expected.pop("failure", None)
        recorded_error = expected.pop("error", None)
        if recorded_error != (failure["error"] if failure else None) or game.result() != expected:
            raise ValueError("recorded episode does not match replay")
    if summarize(episodes) != report["summary"]:
        raise ValueError("recorded summary does not match episodes")
    return {"episodes": len(episodes), "verified_episodes": verified,
            "unverified_process_failures": process_failures}
