"""Matched short solo games. Default mode is offline replay only."""

import json, random, sys
from pathlib import Path
from transit_seek.solo import Solo, replay
from transit_seek.game import Network, Rules
from transit_seek.routing import routes, first_hop
from transit_seek import clues
from experiments.field.request import request

HERE = Path(__file__).resolve().parent
CITIES = {"auckland": "auckland_isthmus_2026-12-18", "helsinki": "second_city"}
MODELS = ["claude-opus-5-5", "gemini-4-neon-low", "gpt-6.1-terra", "gpt-6.3-astra"]


def scenario(city):
    net = Network(
        json.loads(
            (HERE.parents[1] / "datasets" / (CITIES[city] + ".json")).read_text()
        )
    )
    start = net.starts()[0]
    times = routes(net, start, 0)[0]
    options = sorted(s for s, t in times.items() if 240 < t <= 3000)
    stops = random.Random(913).sample(options, 12 if city == "auckland" else 6)
    target = sorted(stops, key=times.get)[3 * len(stops) // 4]
    return Solo(net, 913, Rules(10800, 300, 120), prior=stops, target=target), dict(
        zip("ABCDEFGHIJKL", stops)
    )


def menu(g, labels, last):
    options = {}
    lines = []
    net = g.network
    remaining = {k: s for k, s in labels.items() if s in g.candidates}
    distances = routes(net, g.positions[0], g.elapsed)[0]
    prompt = """Single seeker. Catch the stationary hider. All remaining lettered stops equally likely. Minimize effective survival seconds: capture time (timeout charged full budget) plus permanent bank. Clock costs and bank are separate. A question adds its bank even if uninformative. It also gives the hider 1 resource and draw per 180 bank seconds, capped at 6 resources and 4 cards. Automated hider may tax next ride or question 180s, next two rides 90s, or block a clear. Listed costs include current effects. Destination estimates omit penalties. A letter routes toward that stop up to 3 hops; travel includes scheduled waiting. Options show question cost, bank, then truthful answers for remaining letters in listed order. No tools. Return only JSON. """
    if last:
        prompt += 'Final decision: choose any option, then the scheduler visits remaining stops in your specified priority order, skipping eliminated stops. Include every remaining letter once. Example format {"choice":"Q0","order":"BAC"}.'
    else:
        prompt += 'Choose one option. Example format {"choice":"Q0"}.'
    prompt += f" Remaining clock {g.rules.time_budget_seconds - g.elapsed}s. Bank {g.bonus}s. Stops and travel seconds {[(k, distances.get(s)) for k, s in remaining.items()]}."
    options.update(remaining)
    for a in g.legal_actions():
        kind = a["type"]
        if kind.startswith("ask"):
            key = "Q" + str(len(lines))
            answers = [
                clues.answer(net, a, g.positions, g.last_moves, 0, s)
                for s in remaining.values()
            ]
            lines.append(
                f"{key} {kind} {g._cost(a)[0]} +{180 * g.payout(kind)} {answers}"
            )
        elif kind in ("clear_curse", "wait", "pass"):
            key = "X" + str(len(lines))
            lines.append(f"{key} {a} {g._cost(a)[0]}")
        else:
            continue
        options[key] = a
    return prompt + "\n" + "\n".join(lines), options, remaining


def drive(g, dest, hops):
    for _ in range(hops):
        if g.done or dest not in g.candidates:
            return
        src = g.positions[0]
        prev = routes(g.network, src, g.elapsed)[1]
        hop = first_hop(src, dest, prev)
        if hop is None:
            g.play({"type": "pass"})
        else:
            g.play({"type": "move", "seeker": 0, "to": hop})


def play(city, model, live=False):
    g, labels = scenario(city)
    folder = HERE / city / model
    rounds = 3 if city == "auckland" else 2
    for i in range(rounds):
        if g.done:
            break
        last = i == rounds - 1
        prompt, opts, left = menu(g, labels, last)
        turn = folder / str(i + 1)
        answer = turn / (model + ".policy")
        if not answer.exists():
            if not live:
                raise ValueError(f"missing decision {turn}")
            turn.mkdir(parents=True, exist_ok=True)
            (turn / "prompt.txt").write_text(prompt)
            request(turn, model)
            if not last:
                return
        assert (turn / "prompt.txt").read_text() == prompt
        policy = json.loads(answer.read_text())
        choice = opts[policy["choice"]]
        if isinstance(choice, str):
            drive(g, choice, 3)
        else:
            g.play(choice)
        if last:
            assert sorted(policy["order"]) == sorted(left)
            for key in policy["order"]:
                drive(g, left[key], g.rules.max_actions)
    result = g.result()
    replay(g.network, result)
    path = folder / "trace.json"
    if live and not path.exists():
        path.write_text(json.dumps(result, indent=2) + "\n")
    assert json.loads(path.read_text()) == result
    print(city, model, g.reason, g.elapsed, g.bonus, g.questions, len(g.candidates))


if __name__ == "__main__":
    if len(sys.argv) == 4 and sys.argv[1] == "collect" and sys.argv[3] in MODELS:
        play(sys.argv[2], sys.argv[3], True)
    elif len(sys.argv) == 1:
        for city in CITIES:
            for model in MODELS:
                folder = HERE / city / model
                if (folder / "trace.json").exists():
                    play(city, model)
                elif (folder / "1").exists():
                    g, labels = scenario(city)
                    prompt, opts, _ = menu(g, labels, False)
                    assert prompt == (folder / "1" / "prompt.txt").read_text()
                    assert (
                        json.loads((folder / "1" / (model + ".policy")).read_text())[
                            "choice"
                        ]
                        in opts
                    )
                    print(city, model, "partial decision only, excluded from scores")
    else:
        raise SystemExit("Expected collect CITY MODEL or no arguments")
