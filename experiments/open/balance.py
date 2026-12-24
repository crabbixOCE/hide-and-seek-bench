"""Check the version 2 rules with bots before spending model quota.

python3 -m experiments.open.balance --stops 24 --decks 4
python3 -m experiments.open.balance --stops 24 --decks 4 --try CLOSED_SECONDS=3600

The seeker bot knows exactly which stops remain, so it is faster than a model. Hold it
fixed and compare hiders that never play a card, play at random, follow rules of thumb,
or look ahead by playing each option out. Looking ahead uses fresh shuffles and seekers
with varied habits, so it cannot foresee the real deck or the real seeker's moves. The gap
between random play and looking ahead is roughly what the cards are worth.
"""
import argparse, copy, json, math, random, threading
from collections import Counter
from concurrent.futures import ProcessPoolExecutor
from statistics import mean, median, stdev

from transit_seek import open_game2 as rules
from transit_seek.city import City
from transit_seek.open_game import CATCH_M, clock
from transit_seek.open_game2 import BONUS, HAND_LIMIT, NONE_DUE, CardGame, Questions, RADARS, THERMOMETER_M, VETO, replay
from .run import CITY


class Table:
    """Public information, tracked perfectly."""

    def __init__(self, g):
        self.g, self.q = g, g.q
        self.left = {s for s in range(len(g.city.stops)) if g.city.distance(s, g.hub) > CATCH_M}
        self.seen = 0

    def update(self):
        for e in self.g.events[self.seen:]:
            if e["type"] == "ask" and not e.get("incomplete"):
                if e["answer"] is None:
                    break
                self.left = self.q.fits(e, self.left)
            elif e["role"] == "seeker" and e.get("to") is not None:
                self.left = {s for s in self.left if self.g.city.distance(s, e["to"]) > CATCH_M}
            self.seen += 1
        return self.left


def minutes(q, stop, now):
    return {clock(d)[:5] for d, _ in q.due(stop, now)} or {NONE_DUE}


def bits(g, kind, value, left):
    """Expected information from a question asked here and now."""
    now, n = g.now["seeker"]+g.price(kind), len(left)
    if kind == "clue":
        by = {s: minutes(g.q, s, now) for s in left}
        count = Counter(m for ms in by.values() for m in ms)
        return mean(math.log2(n/max(count[m] for m in ms)) for ms in by.values())
    split = Counter(g.q.answer(kind, value, g.at["seeker"], now, s) for s in left)
    return sum(c/n*math.log2(n/c) for c in split.values())


def options(g):
    here, new = g.at["seeker"], lambda k, v: (k, v) not in g.answered
    if g.away_from is not None and g.city.distance(here, g.away_from) < rules.MOVE_ALONG_M:
        return
    yield from (("radar", r) for r in RADARS if new("radar", r))
    yield from (("reach", s) for s in g.q.stations if new("reach", s))
    if g.mark is not None and g.city.distance(g.mark, here) >= THERMOMETER_M:
        yield "thermometer", g.mark
    if new("station", here) and g.q.choices(here):
        yield "station", None
    if new("clue", ""):
        yield "clue", None


def move(g, role, step):
    if step[0] == "walk":
        g.walk(role, f"S{step[2]}")
    else:
        g.ride(role, f"T{step[3]}", f"S{step[2]}")


def seek(g, vary=None):
    """Play the hunt out. vary, a random generator, gives this seeker its own habits and whims."""
    table = Table(g)
    rate = vary.uniform(.08, .2) if vary else .13
    whim = (lambda size: vary.uniform(0, size)) if vary else (lambda size: 0)
    while g.phase == "hunt":
        left, here, now = table.update(), g.at["seeker"], g.now["seeker"]
        if len(left) > 3:
            best = max(((bits(g, k, v, left)/(g.price(k)/60)*(1+whim(.5)), k, v) for k, v in options(g)), default=(0, "", None), key=lambda o: o[0])
            if best[0] >= rate:
                g.ask("seeker", best[1], best[2])
                continue
        best, leg = g.q.routes.arrivals(here, now, g.deadline, g.closed)
        goals = [s for s in left if s in best]
        if not goals:
            g.wait("seeker", 5)
            continue
        if len(left) > 3:
            sample = random.Random(len(left)).sample(sorted(left), min(60, len(left)))
            goal = min(goals, key=lambda s: mean(g.city.distance(s, o) for o in sample)/6 + (best[s]-now) + whim(900))
        else:
            goal = min(goals, key=lambda s: best[s] + whim(300))
        if g.mark is None:
            g.start_thermometer("seeker")
        move(g, "seeker", g.q.routes.path(leg, goal)[0])


def idle(table, rng):
    def play(g):
        if g.pending["stage"] == "answer":
            return g._default() if g.pending["due"] else g._settle("answer")
        best = max(g.pending["drawn"], key=lambda c: BONUS.get(c, 0))
        g._deal(best if best in BONUS and len(g.hand) < HAND_LIMIT else "none", "none", None, "none", "")
    return play


def careless(table, rng):
    def play(g):
        p = g.pending
        if p["stage"] == "answer":
            choices = ([f"T{t}" for _, t in p["due"]] or ["answer"]) + [VETO]*(VETO in g.hand)
            return g._settle(rng.choice(choices))
        keep = rng.choice(p["drawn"])
        hand = g.hand+[keep]
        can = ["none"] + [c for c in set(hand) if c == "close_route" or c == "move_along" and g.away_from is None]
        play = rng.choice(can)
        near = sorted(r for r in g.city.stops[g.at["seeker"]]["routes"] if g.closed.get(r, 0) <= g.now["seeker"])
        if play == "close_route" and not near:
            play = "none"
        if play != "none":
            hand.remove(play)
        g._deal(keep, play, rng.choice(near) if play == "close_route" else None,
                rng.choice(hand) if len(hand) > HAND_LIMIT else "none", "")
    return play


WORTH = {"bonus15": 15, "close_route": 11, "bonus10": 10, "veto": 9, "move_along": 8, "bonus5": 5}


def careful(table, rng):
    def play(g):
        p, e, here, now = g.pending, g.pending["event"], g.at["seeker"], g.now["seeker"]
        left = table.update() if p["stage"] == "cards" else table.left
        if p["stage"] == "answer":
            if p["due"]:
                size = lambda m: len(g.q.fits({**e, "answer": m}, left))
                n, trip = max((size(clock(d)[:5]), t) for d, t in p["due"])
                choice = f"T{trip}"
            else:
                n, choice = len(g.q.fits({**e, "answer": p["truth"]}, left)), "answer"
            return g._settle(VETO if VETO in g.hand and n < .3*len(left) and len(left) > 4 else choice)
        held = list(g.hand)
        value = lambda c: WORTH[c]-(4 if c in held and c not in BONUS else 0)
        keep = max(p["drawn"], key=value)
        hand, play, route = held+[keep], "none", None
        if "close_route" in hand:
            routes, t = g.q.routes, g.target
            open_at, leg = routes.arrivals(here, now, now+10800, g.closed, t)
            used = {g.city.trips[s[3]][0] for s in routes.path(leg, t) if s[0] == "ride"}
            gain, best = max(((routes.arrivals(here, now, now+10800, {**g.closed, r: now+rules.CLOSED_SECONDS}, t)[0].get(t, now+10800)
                               - open_at.get(t, now+10800), r) for r in sorted(used)), default=(0, None))
            if gain >= 480 and g.closed.get(best, 0) <= now:
                play, route = "close_route", best
        if play == "none" and "move_along" in hand and g.away_from is None and 4 < len(left) < 150:
            play = "move_along"
        if play != "none":
            hand.remove(play)
        discard = min(hand, key=lambda c: WORTH[c]) if len(hand) > HAND_LIMIT else "none"
        g._deal(keep, play, route, discard, "")
    return play


def branch(g, rng):
    """A copy of a game that is waiting for the hider, with the unseen cards reshuffled."""
    c = copy.copy(g)
    c.cv = threading.Condition(threading.RLock())
    asked = dict(g.pending["event"])
    c.events = [asked if e is g.pending["event"] else e for e in g.events]
    c.pending = {**g.pending, "event": asked}
    for name in ("hand", "deck", "spent", "visited"):
        setattr(c, name, list(getattr(g, name)))
    for name in ("at", "now", "uses", "closed"):
        setattr(c, name, dict(getattr(g, name)))
    c.answered, c.random = set(g.answered), random.Random(rng.random())
    c.random.shuffle(c.deck)
    return c


def ahead(table, rng, futures=4):
    def finish(g, option, seed):
        return mean(one(g, option, random.Random(seed+i)) for i in range(futures))

    def one(g, option, vary):
        c = branch(g, vary)
        with c.cv:
            option(c)
            c.driver = careful(Table(c), None)
            while c.pending:
                c.driver(c)
        seek(c, vary)
        return c.result()["score_seconds"]

    def play(g):
        p, seed, options = g.pending, rng.randrange(2**32), []
        if p["stage"] == "answer":
            left = table.update()
            size = {f"T{t}": len(g.q.fits({**p["event"], "answer": clock(d)[:5]}, left)) for d, t in p["due"]}
            for choice in (sorted(size, key=size.get)[-2:] or ["answer"]) + [VETO]*(VETO in g.hand):
                options.append(lambda c, choice=choice: c._settle(choice))
        else:
            here, now, routes = g.at["seeker"], g.now["seeker"], g.q.routes
            _, leg = routes.arrivals(here, now, now+10800, g.closed, g.target)
            used = [g.city.trips[s[3]][0] for s in routes.path(leg, g.target) if s[0] == "ride"]
            for keep in sorted(set(p["drawn"])):
                hand = g.hand+[keep]
                plays = [("none", None)] + [("move_along", None)]*("move_along" in hand and g.away_from is None)
                plays += [("close_route", r) for r in dict.fromkeys(used) if "close_route" in hand and g.closed.get(r, 0) <= now]
                for card, route in plays:
                    after = list(hand)
                    if card != "none":
                        after.remove(card)
                    drop = min(after, key=lambda c: WORTH[c]) if len(after) > HAND_LIMIT else "none"
                    options.append(lambda c, a=(keep, card, route, drop, ""): c._deal(*a))
        (options[0] if len(options) == 1 else max(options, key=lambda o: finish(g, o, seed)))(g)
    return play


HIDERS = {"idle": idle, "random": careless, "careful": careful, "ahead": ahead}
Q = None


def game(job):
    global Q
    target, seed, hider = job
    Q = Q or Questions(City.load(CITY))
    g = CardGame(Q.city, deck_seed=seed, questions=Q)
    for step in Q.routes.path(Q.routes.arrivals(g.hub, g.start, g.hunt_start)[1], target):
        move(g, "hider", step)
    g.lock_in("hider")
    table = Table(g)
    g.driver = HIDERS[hider](table, random.Random(seed))
    seek(g)
    r = g.result()
    replay(Q.city, json.loads(json.dumps(r)), Q)
    return job, {k: r[k] for k in ("caught", "hunt_seconds", "bonus_seconds", "score_seconds", "questions")}, \
        Counter(e["kind"] for e in r["events"] if e["type"] == "ask"), \
        Counter(e["play"] for e in r["events"] if e["type"] == "cards") + Counter(VETO for e in r["events"] if e.get("choice") == VETO)


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--stops", type=int, default=10); p.add_argument("--decks", type=int, default=3)
    p.add_argument("--try", dest="changes", action="append", default=[], metavar="NAME=VALUE", help="change a rule constant for this run")
    a = p.parse_args()
    for change in a.changes:
        name, value = change.split("=", 1)
        if not hasattr(rules, name):
            p.error(f"no rule constant {name}")
        setattr(rules, name, json.loads(value))
    g = CardGame(City.load(CITY))
    city = g.city
    far = [s for s in sorted(g.q.routes.arrivals(g.hub, g.start, g.hunt_start)[0]) if 7000 <= city.distance(s, city.hub) <= 12500]
    stops = random.Random(1).sample(far, a.stops)
    jobs = [(s, d, h) for s in stops for d in range(a.decks) for h in HIDERS]
    with ProcessPoolExecutor() as pool:
        rows = list(pool.map(game, jobs, chunksize=3))
    print("| Hider | Score (min) | Hunt | Bonus | Questions | Caught |\n|---|---:|---:|---:|---:|---:|")
    for h in HIDERS:
        r = [x[1] for x in rows if x[0][2] == h]
        cell = lambda k: mean(x[k] for x in r)
        print(f"| {h} | {cell('score_seconds')/60:.0f} | {cell('hunt_seconds')/60:.0f} | {cell('bonus_seconds')/60:.0f} | "
              f"{cell('questions'):.1f} | {sum(x['caught'] for x in r)}/{len(r)} |")
    score = {x[0]: x[1]["score_seconds"]/60 for x in rows}
    for better in ("careful", "ahead"):
        gap = [score[s, d, better]-score[s, d, "random"] for s in stops for d in range(a.decks)]
        print(f"{better} minus random: mean {mean(gap):.1f} (standard error {stdev(gap)/len(gap)**.5:.1f}), median {median(gap):.1f} min over {len(gap)} pairs")
    for h in HIDERS:
        print(h, "asked", dict(sum((x[2] for x in rows if x[0][2] == h), Counter())), "played", dict(sum((x[3] for x in rows if x[0][2] == h), Counter())))


if __name__ == "__main__":
    main()
