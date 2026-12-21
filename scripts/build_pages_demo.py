"""Rebuild the static viewer with stdlib Python. Run from any directory."""
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from transit_seek import clues
from transit_seek.game import CARD_COSTS, CARD_CYCLE, Network, Rules
from transit_seek.metrics import measure
from transit_seek.routing import routes
from transit_seek.solo import Solo, replay_start

OUTPUT = ROOT / "docs/demo/data"
ARCHIVE = ROOT / "experiments/nine_hour"
GRAPHS = {"auckland": "auckland_isthmus_2026-12-18", "helsinki": "second_city"}


def read(path):
    return json.loads(path.read_text(encoding="utf-8"))


def names_for(nodes):
    # The archive has AT stop names in graph order. Never guess on a changed graph.
    archive = (ARCHIVE / "replay.html").read_text(encoding="utf-8")
    obj, _ = json.JSONDecoder().raw_decode(archive.split(",D=", 1)[1])
    names = {}
    for node, (x, y, name) in zip(nodes, obj["points"], strict=True):
        if (x, y) != (node["x_m"], node["y_m"]):
            raise ValueError("Auckland replay coordinates no longer match graph")
        names[node["id"]] = name
    return names


def schedule(edge, start):
    # Keep the lower envelope of possible arrivals. A later departure with
    # an earlier arrival dominates the earlier trip at every playable clock.
    trips = []
    for dep, arr in reversed(sorted(edge.get("departures", []))):
        if dep >= start and (not trips or arr <= trips[-1][1]):
            trips.append((dep, arr))
    encoded = []
    for dep, arr in reversed(trips):
        encoded.extend((dep - start, arr - dep))
        start = dep
    return encoded


def bundles(city):
    graph = read(ROOT / "datasets" / (GRAPHS[city] + ".json"))
    net = Network(graph)
    names = names_for(graph["nodes"]) if city == "auckland" else {}
    ids = sorted(net.nodes)
    index = {sid: i for i, sid in enumerate(ids)}
    areas = sorted({n["area"] for n in net.nodes.values()})
    amenities = sorted({a for n in net.nodes.values() for a in n["amenities"]})
    nodes = [[sid, n["x_m"], n["y_m"], names.get(sid), areas.index(n["area"]),
              n["routes"], [amenities.index(a) for a in n["amenities"]]]
             for sid in ids for n in [net.nodes[sid]]]
    start = graph["schedule"]["start_time_seconds"]
    links, times = [], {}
    for i, edge in enumerate(graph["edges"]):
        links.append([index[edge["from"]], index[edge["to"]],
                      edge.get("walk_seconds"), int(bool(edge.get("departures")))])
        if trips := schedule(edge, start):
            times[i] = trips
    solo = Rules()
    hunt = Solo(net, 0, solo, hide_budget_seconds=3600)
    questions = {k: [clues.cost(k, solo.question_cost_seconds), cooldown, hunt.payout(k)]
                 for k, cooldown in clues.COOLDOWNS.items()}
    yield city, dict(city=city, nodes=nodes, hiding=hunt.hide_budget_seconds,
                     reachable=sorted(index[s] for s in hunt.candidates), areas=areas, amenities=amenities, links=links,
                     starts=net.starts(), start=start, date=graph["schedule"]["service_date"],
                     questions=questions, radii=clues.RADII_METRES, deck=CARD_CYCLE,
                     costs=CARD_COSTS, budget=solo.time_budget_seconds, limit=solo.max_actions)
    yield city + "-times", times
    if city == "auckland":
        result = read(ROOT / "experiments/solo/auckland_llm/astra_vs_sol.json")
        game = replay_start(net, result)
        if game.candidates != hunt.candidates:
            raise ValueError("Timed replay requires a different reachable set")
        oracle = None
        for event in result["events"]:
            game.step(event["action"], event["hider_action"])
            if not game.done and len(game.candidates) == 1 and oracle is None:
                oracle = routes(net, game.positions[0], game.elapsed)[0].get(result["target"])
        if game.result() != result:
            raise ValueError("Timed solo replay mismatch")
        yield "astra-vs-sol", dict(result=result, oracle=oracle, budget=game.deadline,
                                   limit=game.rules.max_actions)
        rules = Rules(**read(ARCHIVE / "summary.json")["rules"])
        games = [(f"game-{i}", read(ARCHIVE / f"game-{i}.json")) for i in (3, 1, 2)]
    else:
        rules = solo
        games = [("smoke", read(ROOT / "experiments/solo/helsinki/smoke.json")["episodes"][0])]
    for key, result in games:
        stats = measure(net, result, rules)  # validates all events and the final result
        yield key, dict(result=result, oracle=stats.get("oracle_s"), budget=rules.time_budget_seconds,
                        limit=rules.max_actions)


def main():
    OUTPUT.mkdir(parents=True, exist_ok=True)
    for city in GRAPHS:
        for name, data in bundles(city):
            path = OUTPUT / (name + ".json")
            path.write_text(json.dumps(data, separators=(",", ":"), ensure_ascii=False) + "\n",
                            encoding="utf-8")
            print(f"{path.name}: {path.stat().st_size:,} bytes")


if __name__ == "__main__":
    main()
