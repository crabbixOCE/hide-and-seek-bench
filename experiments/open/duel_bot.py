"""A textbook seeker for version 3: track every possible spot, halve them with radar, then sweep the streets.

python3 -m experiments.open.duel_bot v3-pilot-1        hunt the same hiding spots as a recorded game
python3 -m experiments.open.duel_bot --random 20       hunt random hiding spots

It never asks for photos and spends no time thinking. The hider bot hoards bonuses.
"""
import argparse, json, math, random
from concurrent.futures import ProcessPoolExecutor
from statistics import mean, stdev

import numpy as np

from transit_seek.open_game import Illegal, WALK_MPS
from transit_seek.open_game2 import BONUS, HAND_LIMIT
from transit_seek.open_game3 import CATCH_M, DAY_END, HUNT, PHOTO_M, PHOTOS_MIN, START, START_M, StreetRound
from transit_seek.open_routes import Routes
from .duel import GAMES, world

W = R = XY = STOPS = None


def setup():
    global W, R, XY, STOPS
    W = world()
    R = Routes(W.city)
    XY = np.array(W.streets.xy)
    STOPS = np.array([[s["x"], s["y"]] for s in W.city.stops])


def hoard(g):
    if g.pending["stage"] == "answer":
        return g._settle("answer")
    best = max(g.pending["drawn"], key=lambda c: BONUS.get(c, 0))
    g._deal(best if best in BONUS and len(g.hand) < HAND_LIMIT else "none", "none", None, "none", "")


def far(a, spots=slice(None)):
    return np.hypot(*(XY[spots]-XY[a]).T)


def reachable(g):
    """Street spots a hider could stand on by 09:00, allowing for the walk from each stop."""
    best = R.arrivals(g.hub, START, HUNT)[0]
    ok = np.zeros(len(XY), bool)
    for s, t in best.items():
        metres = (HUNT-t)*WALK_MPS/1.25
        ok[W.streets.within(*STOPS[s], min(metres, 2500))] = True
    return ok & (far(g.hub_spot) >= START_M)


def go(g, goal):
    """One leg of the quickest trip to a street spot."""
    here, now = g.at["seeker"], max(g.now["seeker"], g.busy["seeker"])
    day = now//86400*86400              # later rules carry on the next morning, on the same timetable
    now -= day
    direct = now+far(here, [goal])[0]*1.3/WALK_MPS
    d0, d1 = np.hypot(*(STOPS-XY[here]).T), np.hypot(*(STOPS-XY[goal]).T)
    s0 = int(d0.argmin())
    best, leg = R.arrivals(s0, math.ceil(now+d0[s0]*1.3/WALK_MPS), min(g.deadline-day, DAY_END), {r: t-day for r, t in g.closed.items()})
    end = min((s for s in best if d1[s] < 2500), key=lambda s: best[s]+d1[s]*1.3/WALK_MPS, default=None)
    if end is None or best[end]+d1[end]*1.3/WALK_MPS >= direct:
        return g.walk("seeker", ",".join(map(str, XY[goal])))
    path = R.path(leg, end)
    if d0[s0] > 40 and W.stop_spot[s0] != here:
        return g.walk("seeker", f"S{s0}")
    if not path:
        return g.walk("seeker", ",".join(map(str, XY[goal])))
    # Two stops can share one street spot, and then the walk between them is no walk at all.
    step = next((p for p in path if p[0] == "ride" or W.stop_spot[p[2]] != here), None)
    if step is None:
        return g.walk("seeker", ",".join(map(str, XY[goal])))
    try:
        if step[0] == "ride":
            return g.ride("seeker", f"T{step[3]}", f"S{step[2]}")
        return g.walk("seeker", f"S{step[2]}")
    except Illegal:
        g.wait("seeker", f"{int(now//3600):02d}:{int(now//60 % 60)+1:02d}" if now//60 % 60 < 59 else f"{int(now//3600)+1:02d}:00")


def seek(g):
    left, seen = reachable(g), 0
    while g.phase == "hunt":
        for e in g.events[seen:]:
            if e["role"] != "seeker" or e.get("incomplete"):
                continue
            if e["type"] == "ask":
                inside = far(e["stop"]) <= e["value"]
                left &= inside if e["answer"] == "yes" else ~inside
            elif e["type"] == "walk":
                for s, _ in W.streets.path(e["origin"], e["to"]):
                    left[W.streets.within(*XY[s], CATCH_M)] = False
            elif e["type"] == "ride":
                left[W.streets.within(*XY[e["to"]], CATCH_M)] = False
        seen = len(g.events)
        spots = np.flatnonzero(left)
        if not len(spots):
            raise RuntimeError("ruled everything out")
        here, some = g.at["seeker"], spots[::max(1, len(spots)//300)]
        sweep = len(spots)*18/WALK_MPS          # seconds to walk past every spot left, roughly
        reach = far(here, some)
        middle = some[np.argmin([far(s, some).mean() for s in some])]
        spread = far(middle, some).mean()
        if sweep/2 > g.price("radar"):
            split = float(np.median(far(here, spots)))
            # Ask from where the split is compact: at the start, or once near what is left.
            if not any(e["type"] == "ask" for e in g.events) or far(here, [middle])[0] <= max(300, spread*.6):
                if split >= 30:
                    g.ask("seeker", "radar", str(int(split)))
                    continue
            else:
                go(g, middle)
                continue
        near = spots[np.argsort(far(here, spots))[:40]]
        if far(here, near[:1])[0] > 1500:
            go(g, int(near[0]))
            continue
        lengths = [(p[-1][1], s) for s in near[::4] for p in [W.streets.path(here, int(s), 4000)] if p]
        if lengths:
            g.walk("seeker", ",".join(map(repr, map(float, XY[min(lengths)[1]]))))
        else:
            go(g, int(near[0]))


def hunt(job):
    target, seed = job
    if W is None:
        setup()
    g = StreetRound(W, deck_seed=seed, timer=lambda: 0)
    g.at["hider"] = target
    g._hide("", HUNT)
    g.driver = hoard
    seek(g)
    r = g.result()
    return {"target": target, "reason": r["reason"], "hunt": r["hunt_seconds"]/60, "score": r["score_seconds"]/60, "questions": r["questions"]}


def main():
    p = argparse.ArgumentParser()
    p.add_argument("names", nargs="*"); p.add_argument("--random", type=int, default=0)
    a = p.parse_args()
    setup()
    jobs, labels = [], []
    for name in a.names:
        for n, r in enumerate(json.loads((GAMES / name / "game.json").read_text())["rounds"]):
            jobs.append((r["target"], r["rules"]["deck_seed"]))
            labels.append(f"{name} round {n+1}: model {r['hunt_seconds']/60:.0f} min ({r['reason']}, {r['questions']} questions)")
    if a.random:
        g = StreetRound(W)
        named = [i for i in np.flatnonzero(reachable(g)) if W.streets.names.get(int(i))]
        rng = random.Random(1)
        while len(jobs) < len(labels)+a.random:
            s = int(rng.choice(named))
            if len(W.photos_near(XY[s], PHOTO_M)) >= PHOTOS_MIN:
                jobs.append((s, len(jobs)))
    with ProcessPoolExecutor(min(12, len(jobs))) as pool:
        rows = list(pool.map(hunt, jobs))
    for label, r in zip(labels, rows):
        print(f"{label}; script {r['hunt']:.0f} min ({r['reason']}, {r['questions']} questions)")
    rest = rows[len(labels):]
    if len(rest) > 1:
        hunts = [r["hunt"] for r in rest]
        print(f"random spots: hunt {mean(hunts):.0f} ± {stdev(hunts)/len(hunts)**.5:.0f} min, median {sorted(hunts)[len(hunts)//2]:.0f}, "
              f"found {sum(r['reason'] == 'caught' for r in rest)}/{len(rest)}, questions {mean(r['questions'] for r in rest):.1f}")


if __name__ == "__main__":
    main()
