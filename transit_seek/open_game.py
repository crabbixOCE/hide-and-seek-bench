"""Unassisted hide and seek. Players look things up and decide everything themselves.

The engine enforces time, movement and truthful answers. It never lists the
remaining possibilities, scores a question, suggests a route or gives advice.
"""
import math
import threading

WALK_MPS = 5 / 3.6
WALK_DETOUR = 1.25          # straight line to street distance
WALK_LIMIT_M = 1500
CATCH_M = 100
HAND_LIMIT, POWER_LIMIT = 4, 6
CARDS = {"supply": 0, "detour": 2, "interference": 2, "congestion": 3}
DECK = ("detour", "supply", "interference", "congestion")
# kind: (seconds, cards drawn and power gained by the hider). Each unit also banks 3 minutes.
QUESTIONS = {"direction": (600, 3), "radius": (300, 2), "route": (300, 2),
             "compare": (300, 1), "thermometer": (150, 1)}
BANK_SECONDS = 180


class Illegal(ValueError):
    pass


def clock(t):
    t = math.ceil(t)
    if t >= (24+8)*3600:            # no timetable runs this late, so it is a later day of a long hunt
        return f"day {t//86400+1} {clock(t % 86400)}"
    return f"{t//3600:02d}:{t//60%60:02d}:{t%60:02d}"


class Match:
    """Timetable lookups, travel and the clock. Shared by every version of the rules."""

    def __init__(self, city, *, hide_seconds=3600, hunt_seconds=18000, start=8*3600, hider_timeout=600):
        self.city, self.hub = city, city.hub
        self.start, self.hunt_start = start, start + hide_seconds
        self.deadline = self.hunt_start + hunt_seconds
        self.hider_timeout = hider_timeout
        self.phase, self.reason = "hiding", None
        self.at = {"hider": self.hub, "seeker": self.hub}
        self.now = {"hider": start, "seeker": self.hunt_start}
        self.target = None
        self.visited = [self.hub]
        self.pending = None          # question waiting for the hider
        self.hider_live = False
        self.events = []             # complete private trace; written only after the game
        self.cv = threading.Condition(threading.RLock())

    # ---- differences between rule versions ----
    def _penalty(self, role):
        return 0

    def _pay_travel(self, role):
        pass

    def _check_board(self, role, route, depart):
        pass

    def _clock(self, role):
        return self.now[role]

    # ---- information tools: free of game time, no analysis ----
    def describe(self, s):
        v = self.city.stops[s]
        return {"id": v["id"], "name": v["name"], "x": v["x"], "y": v["y"], "routes": sorted(v["routes"])}

    def find_stops(self, role, name="", near="", within_m=500, route="", limit=30):
        origin = self.city.stop(near) if near else None
        out = []
        for i, s in enumerate(self.city.stops):
            if name and not all(w in s["name"].lower() for w in name.lower().split()):
                continue
            if route and route not in s["routes"]:
                continue
            d = None if origin is None else round(self.city.distance(origin, i))
            if d is not None and d > within_m:
                continue
            out.append((d or 0, i, {**self.describe(i), **({} if d is None else {"metres": d})}))
        if not (name or near or route):
            raise Illegal("give a name, a stop to search near, or a route")
        out.sort(key=lambda r: r[:2])
        limit = max(1, min(int(limit), 60))
        return {"matches": len(out), "stops": [r[2] for r in out[:limit]]}

    def departures(self, role, stop="", after="", route="", limit=15):
        s = self.city.stop(stop) if stop else self.at[role]
        t = self._clock(role)
        if after:
            parts = [int(p) for p in after.split(":")]
            t = parts[0]*3600 + (parts[1] if len(parts) > 1 else 0)*60
        rows = []
        for dep, trip, _ in self.city.departures(s, t):
            r, head, _ = self.city.trips[trip]
            if route and r != route:
                continue
            rows.append({"departs": clock(dep), "route": r, "towards": head, "trip": f"T{trip}"})
            if len(rows) >= max(1, min(int(limit), 40)):
                break
        return {"stop": self.describe(s), "departures": rows}

    def _trip(self, ref):
        ref = str(ref).strip().upper()
        if not ref.startswith("T") or not ref[1:].isdigit() or int(ref[1:]) >= len(self.city.trips):
            raise Illegal("unknown trip. Use an id such as T12 from departures")
        return int(ref[1:])

    def trip(self, role, trip, from_stop=""):
        route, head, calls = self.city.trips[self._trip(trip)]
        if from_stop:
            s = self.city.stop(from_stop)
            k = next((i for i, c in enumerate(calls) if c[0] == s), None)
            if k is None:
                raise Illegal("that trip does not call there")
            calls = calls[k:]
        return {"route": route, "towards": head,
                "calls": [[self.city.stops[s]["id"], self.city.stops[s]["name"], clock(a)] for s, a, _, _, _ in calls]}

    # ---- actions: spend game time ----
    def _turn(self, role):
        if self.phase == "over":
            raise Illegal(f"game over: {self.reason}")
        if role == "hider" and self.phase != "hiding":
            raise Illegal("you are hidden and cannot move")
        if role == "seeker" and self.phase != "hunt":
            raise Illegal("the hunt has not started")

    def _limit(self, role):
        return self.hunt_start if role == "hider" else self.deadline

    def _log(self, role, action, before, why, **data):
        self.events.append(dict(role=role, type=action, start=before, end=self.now[role], why=str(why)[:600], **data))

    def _finish(self, reason):
        self.phase, self.reason = "over", reason
        self.cv.notify_all()

    def _arrive(self, role, stop, t):
        self.at[role], self.now[role] = stop, t
        out = {"time": clock(t), "you_are_at": self.describe(stop)}
        if role == "seeker":
            self.visited.append(stop)
            if self.city.distance(stop, self.target) <= CATCH_M:
                self._finish("caught")
                out["result"] = "You caught the hider!"
            else:
                out["result"] = f"The hider is not within {CATCH_M} m."
        return out

    def _over_time(self, role, action, before, why, **data):
        if role == "hider":
            raise Illegal(f"you would not arrive by {clock(self.hunt_start)}")
        self.now[role] = self.deadline
        self._log(role, action, before, why, incomplete=True, **data)
        self._finish("time ran out")
        return {"time": clock(self.deadline), "result": "Time ran out before that finished. The hider escaped."}

    def ride(self, role, trip, to_stop, why=""):
        with self.cv:
            self._turn(role)
            t, dest = self._trip(trip), self.city.stop(to_stop)
            route, head, calls = self.city.trips[t]
            here, before, extra = self.at[role], self.now[role], self._penalty(role)
            boards = [i for i, c in enumerate(calls) if c[0] == here and c[3] and c[2] >= before+extra]
            if not boards:
                raise Illegal("you cannot board that trip here at or after your current time"
                              + (f" plus your {extra//60:g} minute travel penalty" if extra else ""))
            k = boards[0]
            self._check_board(role, route, calls[k][2])
            j = next((i for i in range(k+1, len(calls)) if calls[i][0] == dest and calls[i][4]), None)
            if j is None:
                raise Illegal("that trip does not let you off there after this stop")
            data = dict(trip=f"T{t}", route=route, towards=head, origin=here, to=dest, depart=calls[k][2], penalty=extra)
            if calls[j][1] > self._limit(role):
                return self._over_time(role, "ride", before, why, **data)
            self._pay_travel(role)
            out = self._arrive(role, dest, calls[j][1])
            self._log(role, "ride", before, why, **data)
            return out

    def walk(self, role, to_stop, why=""):
        with self.cv:
            self._turn(role)
            dest, here, before = self.city.stop(to_stop), self.at[role], self.now[role]
            metres = self.city.distance(here, dest)
            if dest == here or metres > WALK_LIMIT_M:
                raise Illegal(f"walk to another stop within {WALK_LIMIT_M} m in a straight line; that is {metres:.0f} m")
            extra = self._penalty(role)
            end = before + extra + max(1, math.ceil(metres*WALK_DETOUR/WALK_MPS))
            data = dict(origin=here, to=dest, penalty=extra)
            if end > self._limit(role):
                return self._over_time(role, "walk", before, why, **data)
            self._pay_travel(role)
            out = self._arrive(role, dest, end)
            self._log(role, "walk", before, why, **data)
            return out

    def wait(self, role, minutes, why=""):
        with self.cv:
            self._turn(role)
            minutes = int(minutes)
            if not 1 <= minutes <= 60:
                raise Illegal("wait 1 to 60 minutes")
            before = self.now[role]
            if before + minutes*60 > self._limit(role):
                return self._over_time(role, "wait", before, why)
            self.now[role] += minutes*60
            self._log(role, "wait", before, why)
            return {"time": clock(self.now[role])}

    def lock_in(self, role, why=""):
        with self.cv:
            if role != "hider" or self.phase != "hiding":
                raise Illegal("only the hider can lock in, once")
            if self.city.distance(self.at["hider"], self.hub) <= CATCH_M:
                raise Illegal("you cannot hide at the start")
            self.target = self.at["hider"]
            self._log("hider", "lock_in", self.now["hider"], why, stop=self.target)
            self.phase = "hunt"
            self.cv.notify_all()
            return {"hidden_at": self.describe(self.target), "hunt_starts": clock(self.hunt_start)}

    def abandon(self, reason):
        with self.cv:
            if self.phase != "over":
                self._finish(reason)


class OpenGame(Match):
    """Rules version 1, kept so the first recorded games still replay."""

    def __init__(self, city, **options):
        super().__init__(city, **options)
        self.last_question = None
        self.bank, self.power, self.hand, self.drawn = 0, 0, [], 0
        self.effects = {"detour": 0, "interference": 0, "congestion": 0}

    def status(self, role):
        with self.cv:
            out = {"phase": self.phase, "time": clock(self.now[role]), "you_are_at": self.describe(self.at[role])}
            if role == "hider":
                out.update(hide_by=clock(self.hunt_start), power=self.power, hand=list(self.hand),
                           banked_minutes=self.bank//60, seeker_at=self.describe(self.at["seeker"]))
                if self.target is not None:
                    out["hidden_at"] = self.describe(self.target)
            else:
                out.update(deadline=clock(self.deadline), penalties_waiting=dict(self.effects),
                           hider_banked_minutes=self.bank//60)
            if self.phase == "over":
                out["result"] = self.reason
            return out

    def _penalty(self, role):
        if role == "hider":
            return 0
        extra = 180*self.effects["detour"] + (90 if self.effects["congestion"] else 0)
        return extra

    def _pay_travel(self, role):
        if role == "seeker":
            self.effects["detour"] = 0
            self.effects["congestion"] = max(0, self.effects["congestion"]-1)

    # ---- questions ----
    def answer(self, kind, at, value, stop):
        a, b, city = self.city.stops[at], self.city.stops[stop], self.city
        if kind == "direction":
            dx, dy = b["x"]-a["x"], b["y"]-a["y"]
            return "-".join(p for p in ("north" if dy > 0 else "south" if dy < 0 else "",
                                        "east" if dx > 0 else "west" if dx < 0 else "") if p) or "here"
        if kind == "radius":
            return "yes" if city.distance(at, stop) <= value else "no"
        if kind == "route":
            return "yes" if value in b["routes"] else "no"
        old = city.distance(value, stop)
        new = city.distance(at, stop)
        near, far = ("you", "the other stop") if kind == "compare" else ("warmer", "colder")
        return near if new < old else far if new > old else "equal"

    def ask(self, role, kind, value="", why=""):
        with self.cv:
            self._turn(role)
            if kind not in QUESTIONS:
                raise Illegal(f"kinds: {', '.join(QUESTIONS)}")
            if kind == self.last_question:
                raise Illegal("you cannot ask the same kind twice in a row")
            here = self.at[role]
            if kind == "direction":
                parsed = None
            elif kind == "radius":
                parsed = float(value)
                if not 100 <= parsed <= 20000:
                    raise Illegal("radius must be 100 to 20000 metres")
            elif kind == "route":
                parsed = str(value).strip()
                if not any(parsed in s["routes"] for s in self.city.stops):
                    raise Illegal("no such route in play")
            else:
                parsed = self.city.stop(value)
                if parsed == here:
                    raise Illegal("choose a different stop from where you are")
                if kind == "thermometer" and parsed not in self.visited:
                    raise Illegal("thermometer needs a stop you have already stood at")
            seconds, units = QUESTIONS[kind]
            before, extra = self.now[role], 180*self.effects["interference"]
            if before + seconds + extra > self.deadline:
                return self._over_time(role, "ask", before, why, kind=kind, value=parsed)
            self.effects["interference"] = 0
            self.now[role] += seconds + extra
            self.last_question = kind
            reply = self.answer(kind, here, parsed, self.target)
            self.bank += units*BANK_SECONDS
            self.power = min(POWER_LIMIT, self.power+units)
            for _ in range(units):
                if len(self.hand) < HAND_LIMIT:
                    self.hand.append(DECK[self.drawn % len(DECK)])
                    self.drawn += 1
            self._log(role, "ask", before, why, kind=kind, value=parsed, stop=here, answer=reply,
                      penalty=extra, bank=self.bank)
            event = {"question": kind, "value": value, "asked_from": self.describe(here), "answer": reply,
                     "time": clock(self.now[role])}
            if self.hider_live:
                self.pending = event
                self.cv.notify_all()
                if not self.cv.wait_for(lambda: self.pending is None, self.hider_timeout):
                    self.pending = None
                    self.hider_live = False
                    self._log("hider", "forfeit_cards", self.now[role], "")
            return {"answer": reply, "time": clock(self.now[role]), "hider_banked_minutes": self.bank//60,
                    "penalties_waiting": dict(self.effects)}

    # ---- hider during the hunt ----
    def wait_for_question(self, role, poll=45):
        with self.cv:
            if role != "hider" or self.phase == "hiding":
                raise Illegal("lock in first")
            self.hider_live = True
            self.cv.wait_for(lambda: self.pending or self.phase == "over", poll)
            if self.phase == "over":
                return {"game_over": self.reason, "banked_minutes": self.bank//60}
            if not self.pending:
                return {"nothing_yet": True, "do": "call wait_for_question again"}
            return {**self.pending, "power": self.power, "hand": list(self.hand), "banked_minutes": self.bank//60}

    def respond(self, role, card="none", why=""):
        with self.cv:
            if role != "hider" or not self.pending:
                raise Illegal("no question is waiting")
            card = card or "none"
            if card != "none":
                if card not in self.hand:
                    raise Illegal(f"hand: {self.hand}, or none")
                if CARDS[card] > self.power:
                    raise Illegal(f"{card} costs {CARDS[card]} power; you have {self.power}")
                if card != "supply" and self.effects[card]:
                    raise Illegal("that penalty is already waiting")
                self.hand.remove(card)
                self.power -= CARDS[card]
                if card == "supply":
                    self.power = min(POWER_LIMIT, self.power+2)
                else:
                    self.effects[card] = 2 if card == "congestion" else 1
            t = self.now["seeker"]
            self.events.append(dict(role="hider", type="card", start=t, end=t, card=card, why=str(why)[:600]))
            self.pending = None
            self.cv.notify_all()
            return {"played": card, "power": self.power, "hand": list(self.hand), "do": "call wait_for_question"}

    def result(self):
        hunt = self.now["seeker"] - self.hunt_start
        caught = self.reason == "caught"
        return {"format": "transit-seek-open-v1", "city_sha256": self.city.data["source_sha256"],
                "date": self.city.data["date"], "hub": self.hub, "target": self.target, "reason": self.reason,
                "caught": caught, "hunt_seconds": hunt, "bank_seconds": self.bank,
                "score_seconds": (hunt if caught else self.deadline-self.hunt_start) + self.bank,
                "questions": sum(e["type"] == "ask" and not e.get("incomplete") for e in self.events),
                "rules": {"start": self.start, "hunt_start": self.hunt_start, "deadline": self.deadline},
                "events": self.events}


def replay_move(g, e):
    role, why, kind = e["role"], e["why"], e["type"]
    if kind == "ride": g.ride(role, e["trip"], f"S{e['to']}", why)
    elif kind == "walk": g.walk(role, f"S{e['to']}", why)
    elif kind == "wait": g.wait(role, max(1, min(60, (e["end"]-e["start"])//60)) if not e.get("incomplete") else 60, why)
    elif kind == "lock_in": g.lock_in(role, why)
    else: return False
    return True


def replay(city, result):
    """Re-run every action and check the outcome, answers and clock."""
    r = result["rules"]
    g = OpenGame(city, hide_seconds=r["hunt_start"]-r["start"], hunt_seconds=r["deadline"]-r["hunt_start"], start=r["start"])
    sid = lambda i: f"S{i}"
    for e in result["events"]:
        role, why, kind = e["role"], e["why"], e["type"]
        if replay_move(g, e):
            continue
        if kind == "ask":
            v = e["value"]
            g.ask(role, e["kind"], sid(v) if e["kind"] in ("compare", "thermometer") else v, why)
        elif kind == "card":
            g.pending = {"replay": True}
            g.respond(role, e["card"], why)
        elif kind == "forfeit_cards": g._log(role, kind, e["start"], why)
        # forfeit is logged at the seeker's clock
        if kind == "forfeit_cards": g.events[-1]["end"] = e["end"]
    if g.phase != "over":
        g.abandon(result["reason"])
    if g.result() != result:
        raise ValueError("replay mismatch")
    return g
