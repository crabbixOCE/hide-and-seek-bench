"""A textbook seeker for version 4: track every zone and spot the answers allow, split them with each radar and thermometer, sweep what is left.

python3 -m experiments.open.zone_bot v4-game-1         hunt the same hiding places as a recorded game
python3 -m experiments.open.zone_bot --random 24       hunt random ones

It never asks for photos and spends no time thinking. Its hider hoards bonuses and takes a random spot.
"""
import argparse, json, math, random, sys
from concurrent.futures import ProcessPoolExecutor
from statistics import mean, stdev

import numpy as np

from transit_seek.open_game import Illegal, WALK_MPS
from transit_seek.open_game3 import CATCH_M, HUNT, START
from transit_seek.open_game4 import RADARS, THERMOMETERS, ZONE_M, ZONE_START_M, ZoneRound
from . import duel_bot as bot
from .duel import GAMES


KEEN = .3                   # bits a question must teach to be worth spending
PATIENCE = 7200             # seconds. Higher travels further for a better question. One wasted costs hours of sweeping


def possible(g):
    """Street spots of every stop a hider could lock in by 09:00."""
    best = bot.R.arrivals(g.hub, START, HUNT)[0]
    spots = sorted({bot.W.stop_spot[s] for s in best})
    return [s for s in spots if bot.far(g.hub_spot, [s])[0] >= ZONE_START_M]


def bits(p):
    return 0 if p <= 0 or p >= 1 else -p*math.log2(p)-(1-p)*math.log2(1-p)


class Belief:
    """What a perfect reasoner knows without photos. inside maps a zone the seeker has entered to the spots still possible there."""

    def __init__(self, g):
        self.zones, self.inside, self.size, self.seen, self.goal, self.dull = possible(g), {}, {}, 0, None, math.inf
        self.passed = np.full(len(bot.XY), -1)

    def enter(self, z):
        if z not in self.inside:
            self.inside[z] = np.array(bot.W.streets.within(*bot.XY[z], ZONE_M))
            self.size[z] = len(self.inside[z])

    def update(self, g):
        for e in g.events[self.seen:]:
            if e["role"] != "seeker" or e.get("incomplete"):
                continue
            if e["type"] in ("walk", "ride"):
                path = [s for s, _ in bot.W.streets.path(e["origin"], e["to"])] if e["type"] == "walk" else [e["to"]]
                for i, s in enumerate(path):
                    self.passed[list(bot.W.streets.within(*bot.XY[s], CATCH_M))] = i
                for z in self.zones:
                    first = 0 if z in self.inside else next(iter(np.flatnonzero(bot.far(z, path) <= ZONE_M)), None)
                    if first is not None:
                        self.enter(z)
                        self.inside[z] = self.inside[z][self.passed[self.inside[z]] < first]
                for s in path:
                    self.passed[list(bot.W.streets.within(*bot.XY[s], CATCH_M))] = -1
            elif e["type"] == "ask" and e["answer"] in ("yes", "no", "warmer", "colder"):
                if e["kind"] == "radar":
                    fits = lambda spots: (bot.far(e["stop"], spots) <= e["value"]) == (e["answer"] == "yes")
                else:
                    fits = lambda spots: (bot.far(e["stop"], spots) < bot.far(e["value"], spots)) == (e["answer"] == "warmer")
                self.zones = [z for z in self.zones if z in self.inside or fits([z])[0]]
                for z in self.inside:
                    if len(self.inside[z]):
                        self.inside[z] = self.inside[z][fits(self.inside[z])]
        self.seen = len(g.events)
        self.zones = [z for z in self.zones if z not in self.inside or len(self.inside[z])]

    def weight(self, z):
        return len(self.inside[z])/self.size[z] if z in self.inside else 1

    def chance(self, test):
        """How likely a yes is. test says which of some spots would give one."""
        total = yes = 0
        flat = [z for z in self.zones if z not in self.inside]
        if flat:
            total, yes = len(flat), test(flat).sum()
        for z in self.zones:
            if z in self.inside:
                total += self.weight(z)
                yes += self.weight(z)*test(self.inside[z]).mean()
        return yes/total


def best_radar(g, belief, here):
    """(bits learned, metres) for the most useful radar still unanswered, asked from a place."""
    return max(((bits(belief.chance(lambda s: bot.far(here, s) <= m)), m) for m in RADARS if ("radar", m) not in g.done), default=(0, None))


def step(g, belief):
    here, zones = g.at["seeker"], belief.zones
    if not zones:
        raise RuntimeError("ruled everything out")
    left = [m for m in THERMOMETERS if ("thermometer", m) not in g.done]
    if left:
        if g.mark is None:
            return g.start_thermometer("seeker")
        moved = math.dist(bot.XY[here], bot.XY[g.mark])
        reach = max((m for m in left if moved >= m), default=None)
        spent = not any(("radar", m) not in g.done for m in RADARS)
        if reach and bits(belief.chance(lambda s: bot.far(here, s) < bot.far(g.mark, s))) > (KEEN if spent else .95):
            return g.ask("seeker", "thermometer", str(reach))
    # Each radar answers once, so go where one splits what is left about in half.
    size = sum(map(belief.weight, zones))
    if size > belief.dull:                              # nowhere was worth a radar, and little has changed since
        gain, metres = 0, None
    else:
        gain, metres = best_radar(g, belief, here)
    if metres and size > 2.5:
        if belief.goal is None:
            some = random.Random(len(g.events)).sample(zones, min(100, len(zones)))
            worth = {z: best_radar(g, belief, z)[0]/(1+bot.far(here, [z])[0]/4/PATIENCE) for z in some}
            belief.goal = max(worth, key=worth.get)
            if worth[belief.goal] < KEEN and gain < KEEN:
                belief.goal, belief.dull = None, size*.97
            elif gain >= worth[belief.goal]:
                belief.goal = here
        if belief.goal == here:
            belief.goal = None
            if gain > KEEN:
                return g.ask("seeker", "radar", str(metres))
        elif belief.goal is not None:
            return bot.go(g, belief.goal)
    elif gain > .75:
        return g.ask("seeker", "radar", str(metres))
    spots = np.concatenate([belief.inside.get(z, np.array([z])) for z in zones])
    near = spots[np.argsort(bot.far(here, spots))[:40]]
    if bot.far(here, near[:1])[0] <= 1500:
        for reach in (150, 600, 4000):                      # a short search first, because most steps are short
            lengths = [(p[-1][1], int(s)) for s in near[::4] if s != here for p in [bot.W.streets.path(here, int(s), reach)] if p and p[-1][1] <= reach]
            if lengths:
                return g.walk("seeker", ",".join(map(repr, map(float, bot.XY[min(lengths)[1]]))))
    return bot.go(g, int(next(s for s in near if s != here)))


def hunt(job):
    zone, spot, seed, start = job
    if bot.W is None:
        bot.setup()
    g = ZoneRound(bot.W, deck_seed=seed, start_stop=start, timer=lambda: 0)
    g.at["hider"] = zone
    g._hide("", HUNT)
    if spot is None:
        spot = random.Random(seed).choice([s for s in bot.W.streets.within(*bot.XY[zone], ZONE_M) if bot.W.streets.names.get(s)] or [zone])
    g.recorded_spot = spot, "", False
    g.driver = bot.hoard
    belief = Belief(g)
    while g.phase == "hunt":
        belief.update(g)
        try:
            step(g, belief)
        except Illegal as e:
            if g.phase != "hunt":                       # stopped by the three-day limit in the middle of a step
                break
            if "next morning" not in str(e):
                raise
            g.wait("seeker", "20:00")
    r = g.result()
    first = next((e["start"] for e in g.events if e["type"] == "take_spot"), None)
    return {"reason": r["reason"], "hunt": r["hunt_seconds"]/60, "reached": None if first is None else g.elapsed(first)/60, "questions": r["questions"],
            "zones_left": len(belief.zones)}


def main():
    p = argparse.ArgumentParser()
    p.add_argument("names", nargs="*"); p.add_argument("--random", type=int, default=0)
    a = p.parse_args()
    bot.setup()
    jobs, labels = [], []
    for name in a.names:
        for n, r in enumerate(json.loads((GAMES / name / "game.json").read_text())["rounds"]):
            fixed = any(e["type"] == "take_spot" for e in r["events"])
            jobs.append((r["zone"], r["target"] if fixed else None, r["rules"]["deck_seed"], r["rules"]["start_stop"]))
            labels.append(f"{name} round {n+1}: model {r['hunt_seconds']/60:.0f} min ({r['reason']}, {r['questions']} questions)")
    for i in range(a.random):
        start = ZoneRound.setup(bot.W, "bot", i)["start_stop"]
        jobs.append((random.Random(i).choice(possible(ZoneRound(bot.W, start_stop=start))), None, i, start))
    rows = []
    with ProcessPoolExecutor(min(12, len(jobs))) as pool:
        for r in pool.map(hunt, jobs):
            rows.append(r)
            print(f"{len(rows)}/{len(jobs)}", file=sys.stderr, flush=True)
    show = lambda r: f"script {r['hunt']:.0f} min ({r['reason']}, {'never in the zone' if r['reached'] is None else f"in the zone after {r['reached']:.0f}"}, {r['questions']} questions)"
    for label, r in zip(labels, rows):
        print(f"{label}; {show(r)}")
    rest = rows[len(labels):]
    if len(rest) > 1:
        hunts, reached = [r["hunt"] for r in rest], [r["reached"] for r in rest if r["reached"]]
        print(f"Random places and starts: hunt {mean(hunts):.0f} ± {stdev(hunts)/len(hunts)**.5:.0f} min, median {sorted(hunts)[len(hunts)//2]:.0f}, "
              f"longest {max(hunts):.0f}, found {sum(r['reason'] == 'caught' for r in rest)}/{len(rest)}, reached the zone after {mean(reached):.0f}, "
              f"questions {mean(r['questions'] for r in rest):.1f}")


if __name__ == "__main__":
    main()
