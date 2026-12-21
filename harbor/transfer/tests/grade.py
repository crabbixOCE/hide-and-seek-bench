import json, sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from transit_seek.solo import Solo
from transit_seek.game import Network, Rules

nodes = [
    dict(id=k, x_m=x, y_m=0, routes=["r"] if k in "OAC" else ["b"])
    for k, x in zip("OABCDXY", [0, 310, 440, 650, 840, 160, 550])
]
edges = [
    {"from": a, "to": b, "seconds": t, "mode": "walk", "walk_seconds": t}
    for a, b, t in [("X", "A", 180), ("A", "B", 240), ("Y", "C", 200), ("C", "D", 260)]
]
for dest, d, a in [("X", 310, 400), ("Y", 350, 470)]:
    edges.append(
        {
            "from": "O",
            "to": dest,
            "seconds": a - d,
            "mode": "transit",
            "departures": [[d, a]],
        }
    )
net = Network(
    dict(
        format="transit-seek-graph-v1",
        nodes=nodes,
        edges=edges,
        schedule=dict(format="transit-seek-timetable-v1", start_time_seconds=0),
    )
)


def trial(plan, target):
    g = Solo(net, 0, Rules(1200, 300, 8), target=target)
    g.candidates = set("ABCD")
    clue = {
        "radius": dict(type="ask_radius", radius_m=500),
        "route": dict(type="ask_match", attribute="route"),
    }[plan["clue"]]
    g.step(clue, dict(type="play", card="supply"))
    for i, dest in enumerate(plan["yes" if g.last_event["answer"] else "no"]):
        g.step(
            dict(type="move", seeker=0, to=dest),
            dict(type="play", card="detour", seeker=0) if i == 0 else None,
        )
        if g.done:
            break
    return g.events, g.reason == "capture" and g.result()["survival_seconds"] <= 1500


def grade(path):
    try:
        if path.is_symlink() or not path.is_file() or path.stat().st_size > 4096:
            return 0
        plan = json.loads(path.read_text())
        if set(plan) != {"clue", "yes", "no"} or any(
            type(plan[k]) is not list or len(plan[k]) > 4 for k in ("yes", "no")
        ):
            return 0
        wins = 0
        for target in "ABCD":
            events, win = trial(plan, target)
            if (events, win) != trial(plan, target):
                raise RuntimeError("Replay mismatch")
            wins += win
        return wins / 4
    except (KeyError, ValueError, TypeError, RecursionError):
        return 0


if __name__ == "__main__":
    Path("/logs/verifier/reward.txt").write_text(str(grade(Path("/app/plan.json"))))
