"""One local Codex duel. Default mode replays saved choices without model calls."""
import argparse
from collections import Counter
import hashlib
import json
import os
from pathlib import Path
import subprocess
import tempfile

from transit_seek import clues
from transit_seek.game import Network, Rules
from transit_seek.routing import first_hop, routes
from transit_seek.solo import Solo, replay
from transit_seek.timetable import travel_option

HERE = Path(__file__).resolve().parent
GRAPH = HERE.parents[2] / "datasets/auckland_isthmus_2026-12-18.json"
SOL, ASTRA = "gpt-6.2-sol", "gpt-6.3-astra"


def codex(model, prompt, keys):
    schema = {"type": "object", "properties": {"choice": {"type": "string", "enum": keys}},
              "required": ["choice"], "additionalProperties": False}
    command = ["codex", "exec", "--ephemeral", "--ignore-user-config", "-s", "read-only",
               "-m", model, "-c", 'model_reasoning_effort="low"', "--skip-git-repo-check", "--json"]
    for feature in ("shell_tool", "unified_exec", "multi_agent", "multi_agent_v2", "apps", "plugins", "browser_use"):
        command.extend(["--disable", feature])
    env = {k: v for k, v in os.environ.items() if k not in ("OPENAI_API_KEY", "OPENAI_BASE_URL", "CODEX_API_KEY")}
    with tempfile.TemporaryDirectory() as tmp:
        Path(tmp, "schema.json").write_text(json.dumps(schema))
        run = subprocess.run(command + ["--output-schema", "schema.json", "-o", "response.json", "-"],
                             cwd=tmp, input=prompt, capture_output=True, text=True, timeout=180, env=env)
        events = [json.loads(line) for line in run.stdout.splitlines()]
        if run.returncode or not any(e["type"] == "turn.completed" for e in events):
            raise RuntimeError(run.stderr[-800:] + run.stdout[-800:])
        if any(e["type"].startswith("item.") and e["item"]["type"] not in ("agent_message", "reasoning")
               for e in events):
            raise RuntimeError("unexpected tool or error in model turn")
        return json.loads(Path(tmp, "response.json").read_text())["choice"]


class Decisions:
    def __init__(self, live):
        self.path = HERE / "decisions.jsonl"
        self.saved = self.path.read_text().splitlines() if self.path.exists() else []
        self.live = live
        self.count = Counter()

    def choose(self, model, turn, prompt, menu):
        prompt += "\nNo tools. Choose one key from this menu.\n" + json.dumps(menu, separators=(",", ":"))
        entry = dict(model=model, turn=turn, prompt_sha256=hashlib.sha256(prompt.encode()).hexdigest())
        index = self.count.total()
        if index < len(self.saved):
            saved = json.loads(self.saved[index])
            choice = saved["choice"]
            if saved != dict(entry, choice=choice):
                raise ValueError(f"prompt mismatch at decision {index + 1}")
        elif self.live:
            choice = codex(model, prompt, list(menu))
            with self.path.open("a") as out:
                print(json.dumps(dict(entry, choice=choice)), file=out)
        else:
            raise ValueError("missing recorded choice")
        self.count[model] += 1
        print(index + 1, model, turn, choice, menu[choice], flush=True)
        return choice


def path(previous, start, end):
    stops = []
    while end != start:
        stops.append(end)
        end = previous[end]
    return stops[::-1]


def hide(game, decisions):
    net, origin = game.network, game.start
    times, previous = routes(net, origin, 0)
    chase, _ = routes(net, origin, game.hide_budget_seconds)
    # Geographically spread out a menu of long journeys with actual transit.
    best = {}
    for stop in sorted(game.candidates):
        if times[stop] < 2700:
            continue
        steps = path(previous, origin, stop)
        rides = sum(travel_option(net, previous[s], s, times[previous[s]])[1] == "transit" for s in steps)
        if rides < 5:
            continue
        node = net.nodes[stop]
        x, y = node["x_m"], node["y_m"]
        cell = (x // 1500, y // 1500)
        if cell not in best or times[stop] > best[cell]["hide_s"]:
            best[cell] = dict(stop=stop, x=x, y=y, hide_s=times[stop], pursuit_s=chase.get(stop),
                              rides=rides, walks=len(steps)-rides, routes=node["routes"],
                              exits=len(net.edges[stop]))
    menu = {f"H{i}": v for i, v in enumerate(best.values())}
    prompt = ("You are Sol hiding in Auckland against a solo seeker. Choose your scheduled journey and "
              "lock in at its destination. You have 3600 seconds from 08:00. Seeker leaves at 09:00 "
              "with all reachable non-hub stops possible, 5 hours, compass, radius, route, environment, "
              "relative and warmer clues. Maximize survival. pursuit_s is direct trip time at 09:00. "
              "rides and walks count edges. Coordinates in metres.")
    choice = decisions.choose(SOL, "hide", prompt, menu)
    for dest in path(previous, origin, menu[choice]["stop"]):
        game.hide_step({"type": "hider_move", "to": dest})
    if game.phase == "hiding":
        game.hide_step({"type": "lock_in"})


def new_game():
    net = Network(json.loads(GRAPH.read_text()))
    return Solo(net, 913, Rules(18000, 300, 120), hide_budget_seconds=3600)


def coordinates(net, stop):
    return [net.nodes[stop][axis] for axis in ("x_m", "y_m")]


def seek(net, obs, decisions):
    """Only the public observation and graph enter Astra's menu."""
    here, candidates = obs["positions"][0], obs["candidates"]
    now = obs["elapsed_seconds"]
    times, previous = routes(net, here, now)
    menu, actions = {}, {}
    for a in obs["legal_actions"]:
        kind = a["type"]
        key = f"A{len(menu)}"
        if kind in clues.COSTS:
            positions = [here, obs["start"]] if kind == "ask_relative" else [here]
            split = Counter(clues.answer(net, a, positions, obs["last_moves"], 0, s) for s in candidates)
            if len(split) < 2:
                continue
            cost = clues.cost(kind, obs["question_cost_seconds"])
            if obs["curses"]["seekers"][0]["interference"]:
                cost += 180
            menu[key] = dict(a, seconds=cost, counts=split)
        elif kind in ("clear_curse", "pass"):
            menu[key] = a
        else:
            continue
        actions[key] = a

    # Offer nearby visits and candidate stops near the centre of the search area.
    reachable = [s for s in candidates if s in times]
    axes = [sorted(axis) for axis in zip(*(coordinates(net, s) for s in candidates))]
    centre = [axis[len(axis)//2] for axis in axes]

    def centrality(s):
        return sum(abs(v - mid) for v, mid in zip(coordinates(net, s), centre))

    nearest = sorted(reachable, key=times.get)
    central = sorted(reachable, key=centrality)
    balanced = sorted(reachable, key=lambda s: centrality(s) + 2*times[s])
    options = nearest if len(nearest) <= 22 else nearest[:4] + central[:6] + balanced[:6]
    for stop in dict.fromkeys(options):
        steps = path(previous, here, stop)
        split = Counter(clues.answer(net, {"type": "ask_direction"}, [stop], [None], 0, s)
                        for s in candidates if s != stop)
        key = f"R{len(menu)}"
        menu[key] = dict(xy=coordinates(net, stop), seconds=times[stop], hops=len(steps),
                         visits=len(set(steps).intersection(candidates)), compass_after_miss=split)
        actions[key] = stop

    state = dict(xy=coordinates(net, here), median_xy=centre, candidates=len(candidates),
                 seconds_left=obs["time_budget_seconds"]-now, actions_left=obs["max_actions"]-obs["actions"],
                 curses=obs["curses"], cooldowns=obs["cooldowns"], last=obs["last_event"])
    prompt = ("Astra, catch the stationary Auckland hider as fast as possible. Solo. Prioritize capture "
              "before either limit. Each R travels to a candidate, testing stops along the way. Times "
              "include transit waits but omit curses. xy metres east,north. Compass counts at route end "
              "are potential future splits, not automatic clues. For large sets move to a central pivot "
              "and use balanced direction splits. Avoid long sweeps until narrowed. A actions include "
              "truthful questions with answer counts across ALL remaining possibilities. Relative compares "
              "current position vs start. Each question gives hider cards and banks 180s per unit "
              "(direction 3, radius/match 2, others 1) added to score only. Detour or interference adds "
              "180s to next move or question respectively, congestion +90 per affected move, clear costs "
              "90, ward blocks a personal clear once. Pass 60s advances cooldowns. State " + json.dumps(state))
    return actions[decisions.choose(ASTRA, obs["actions"], prompt, menu)]


def card(obs, decisions):
    legal = obs["legal_actions"]
    if len(legal) == 1:
        return legal[0]
    menu = {a.get("card", "pass"): a for a in legal}
    state = {k: obs[k] for k in ("hand", "hider_resources", "curses", "last_event", "actions")}
    state["candidates"] = len(obs["candidates"])
    prompt = ("Sol, defend your hiding stop. Maximize time before capture by a solo seeker, choosing "
              "simultaneously each turn. Effects start NEXT turn. Supply +2 resources (cap 6), detour "
              "taxes next move 180s, interference taxes next question 180s (each costs 2). Congestion "
              "taxes next two moves 90s each (cost 3). Ward blocks one personal clear, recon draws two "
              "(each cost 1). Questions grant 1-3 resources and draws, hand cap 4. Seeker travels in "
              "multi-hop plans, asking questions between trips. Pass saves cards until state changes. "
              "State " + json.dumps(state))
    return menu[decisions.choose(SOL, obs["actions"], prompt, menu)]


def play(decisions):
    game = new_game()
    hide(game, decisions)
    count = len(game.candidates)
    held = None
    while not game.done:
        choice = seek(game.network, game.observation(), decisions)
        while not game.done:
            if isinstance(choice, str):
                here = game.positions[0]
                if here == choice:
                    break
                hop = first_hop(here, choice, routes(game.network, here, game.elapsed)[1])
                if hop is None:
                    break
                action = dict(type="move", seeker=0, to=hop)
            else:
                action = choice
            obs = game.hider_observation()
            signature = (obs["hand"], obs["hider_resources"], obs["curses"], game.questions, len(game.candidates)==1)
            defense = {"type": "pass"} if signature == held else card(obs, decisions)
            held = signature if defense["type"] == "pass" else None
            game.step(action, defense)
            if not isinstance(choice, str):
                break
    result = game.result()
    replay(game.network, result)
    summary = dict(hider=SOL, seeker=ASTRA, effort="low", calls=dict(decisions.count),
                   reachable=count, hiding_stop=game.hiding_stop, hide_elapsed=game.hide_elapsed,
                   reason=game.reason, elapsed_seconds=game.elapsed, seek_seconds=game.elapsed-game.hide_budget_seconds,
                   actions=game.actions, questions=game.questions, banked_seconds=game.bonus,
                   cards_played=game.hider_cards_played, replay_verified=True)
    return result, summary


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--live", action="store_true", help="collect missing decisions with local Codex")
    args = parser.parse_args()
    decisions = Decisions(args.live)
    result, summary = play(decisions)
    if len(decisions.saved) > decisions.count.total():
        raise ValueError("unused decisions")
    for name, data in [("astra_vs_sol.json", result), ("summary.json", summary)]:
        file = HERE / name
        if args.live and not file.exists():
            file.write_text(json.dumps(data, indent=2) + "\n")
        if json.loads(file.read_text()) != data:
            raise ValueError(f"{name} mismatch")
    print(summary)


if __name__ == "__main__":
    main()
