"""Rules version 2: questions that use the network, and cards worth choosing between.

As in version 1, the engine enforces time, movement and truthful answers. It never
tells a player which stops remain, what a question is worth or what to do.
"""
import random
import re

from .open_game import CATCH_M, Illegal, Match, clock, replay_move
from .open_routes import Routes

FORMAT = "transit-seek-open-v2"
RADARS = (500, 1000, 2000, 5000)
THERMOMETER_M = 1000
STATION_M = 5000
WINDOW = 1800               # reach and clue both look 30 minutes ahead
# kind: (seconds for the first use, cards the hider draws). The nth use costs n times the first.
QUESTIONS = {"radar": (300, 2), "thermometer": (180, 2), "station": (300, 3), "reach": (300, 2), "clue": (600, 3)}
DECK = {"bonus5": 6, "bonus10": 4, "bonus15": 2, "veto": 4, "close_route": 6, "move_along": 4}
BONUS = {"bonus5": 300, "bonus10": 600, "bonus15": 900}
HAND_LIMIT = 4
CLOSED_SECONDS = 1800
MOVE_ALONG_M = 1000
VETO, NONE_DUE = "veto", "no departures"


class Questions:
    """What a truthful hider at any given stop would answer."""

    def __init__(self, city):
        self.city, self.routes = city, Routes(city)
        self.stations = {}
        for i, s in enumerate(city.stops):
            name = re.match(r"(.+?) Train Station", s["name"])
            if name:
                self.stations.setdefault(name[1], []).append(i)
        self._reach = {}

    def due(self, stop, now):
        """Departures a hider could reveal: (depart, trip) in the next 30 minutes."""
        out = []
        for depart, trip, _ in self.city.departures(stop, now):
            if depart > now+WINDOW:
                break
            out.append((depart, trip))
        return out

    def near(self, at, stop):
        return min(self.city.distance(at, p) for p in self.stations[stop])

    def choices(self, at):
        return [n for n in self.stations if self.near(at, n) <= STATION_M]

    def answer(self, kind, value, at, now, stop):
        city = self.city
        if kind == "radar":
            return "yes" if city.distance(at, stop) <= value else "no"
        if kind == "thermometer":
            old, new = city.distance(value, stop), city.distance(at, stop)
            return "warmer" if new < old else "colder" if new > old else "same"
        if kind == "station":
            if city.distance(at, stop) > STATION_M:
                return "out of range"
            return min(self.choices(at), key=lambda n: (self.near(stop, n), n))
        if kind == "reach":
            if (value, now) not in self._reach:
                self._reach[value, now] = self.routes.reaching(self.stations[value], now, now+WINDOW)
            return "yes" if stop in self._reach[value, now] else "no"
        raise ValueError(kind)

    def fits(self, event, stops):
        """The stops where this answer would have been possible. For viewers and test bots only."""
        kind, value, at, now, reply = (event[k] for k in ("kind", "value", "stop", "end", "answer"))
        if reply == VETO:
            return set(stops)
        if kind == "clue":
            if reply == NONE_DUE:
                return {s for s in stops if not self.due(s, now)}
            return {s for s in stops if any(clock(d)[:5] == reply for d, _ in self.due(s, now))}
        return {s for s in stops if self.answer(kind, value, at, now, s) == reply}


class CardGame(Match):
    kinds = QUESTIONS
    hand_limit = HAND_LIMIT

    def __init__(self, city, *, deck_seed=0, questions=None, **options):
        super().__init__(city, **options)
        self.q = questions or Questions(city)
        self.in_play = {r for r, _, _ in city.trips}
        self.deck_seed, self.random = deck_seed, random.Random(deck_seed)
        self.deck, self.spent = [], [c for c, n in DECK.items() for _ in range(n)]
        self.hand = []
        self.uses = dict.fromkeys(self.kinds, 0)
        self.answered = set()        # exact questions already answered
        self.mark = None             # where the running thermometer started
        self.closed = {}             # route: reopening time
        self.away_from = None        # move_along: the next question must be asked away from here
        self.driver = None           # answers for the hider without a second thread (replay and bots)

    # ---- state ----
    def _clock(self, role):
        return self.now["hider" if role == "hider" and self.phase == "hiding" else "seeker"]

    def bonus(self):
        return sum(BONUS.get(c, 0) for c in self.hand)

    def price(self, kind):
        return QUESTIONS[kind][0]*(self.uses[kind]+1)

    def _limits(self):
        now = self.now["seeker"]
        return {"closed_routes": {r: clock(t) for r, t in self.closed.items() if t > now},
                "next_question_must_be_1km_from": None if self.away_from is None else self.describe(self.away_from)}

    def status(self, role):
        with self.cv:
            out = {"phase": self.phase, "time": clock(self._clock(role)), "you_are_at": self.describe(self.at[role]),
                   "question_minutes_now": {k: self.price(k)/60 for k in QUESTIONS}, **self._limits()}
            if role == "hider":
                out.update(hide_by=clock(self.hunt_start), hand=list(self.hand), bonus_minutes_held=self.bonus()//60,
                           seeker_at=self.describe(self.at["seeker"]))
                if self.target is not None:
                    out["hidden_at"] = self.describe(self.target)
            else:
                out.update(deadline=clock(self.deadline), hider_cards_held=len(self.hand),
                           already_answered=sorted(f"{k} {v}".strip() for k, v in self.answered if k in ("radar", "reach", "clue")),
                           thermometer_started_at=None if self.mark is None else self.describe(self.mark))
            if self.phase == "over":
                out["result"] = self.reason
            return out

    def _check_board(self, role, route, depart):
        if role == "seeker" and depart < self.closed.get(route, 0):
            raise Illegal(f"route {route} is closed to you until {clock(self.closed[route])}")

    # ---- seeker ----
    def start_thermometer(self, role, why=""):
        with self.cv:
            self._turn(role)
            self.mark = self.at[role]
            self._log(role, "start_thermometer", self.now[role], why, stop=self.mark)
            return {"thermometer_started_at": self.describe(self.mark)}

    def _parse(self, kind, value, here):
        """The question's value, and the key that makes it the same question if asked again."""
        value = str(value or "").strip()
        if kind == "radar":
            if value not in map(str, RADARS):
                raise Illegal(f"radar distances: {', '.join(map(str, RADARS))}")
            return int(value), int(value)
        if kind == "reach":
            wanted = re.sub(r" train station.*", "", value.lower())
            name = next((n for n, stops in self.q.stations.items()
                         if n.lower() == wanted or value.upper() in (f"S{s}" for s in stops)), None)
            if name is None:
                raise Illegal(f"reach needs a train station: {', '.join(self.q.stations)}")
            return name, name
        if kind == "thermometer":
            if self.mark is None:
                raise Illegal("call start_thermometer first, then travel")
            metres = self.city.distance(self.mark, here)
            if metres < THERMOMETER_M:
                raise Illegal(f"you are {metres:.0f} m from where you started the thermometer; it needs {THERMOMETER_M} m")
            return self.mark, (self.mark, here)
        if kind == "station":
            if not self.q.choices(here):
                raise Illegal(f"no train station within {STATION_M} m of you")
            return None, here
        return None, ""

    def ask(self, role, kind, value="", why=""):
        with self.cv:
            self._turn(role)
            if kind not in QUESTIONS:
                raise Illegal(f"kinds: {', '.join(QUESTIONS)}")
            here, before = self.at[role], self.now[role]
            parsed, key = self._parse(kind, value, here)
            if (kind, key) in self.answered:
                raise Illegal("that exact question has already been answered")
            if self.away_from is not None and self.city.distance(here, self.away_from) < MOVE_ALONG_M:
                raise Illegal(f"move_along: your next question must be asked at least {MOVE_ALONG_M} m from "
                              f"{self.city.stops[self.away_from]['name']}")
            seconds = self.price(kind)
            if before + seconds > self.deadline:
                return self._over_time(role, "ask", before, why, kind=kind, value=parsed, stop=here)
            self.uses[kind] += 1
            self.away_from = None
            self.now[role] += seconds
            self._log(role, "ask", before, why, kind=kind, value=parsed, stop=here, answer=None)
            event = self.events[-1]
            due = self.q.due(self.target, self.now[role]) if kind == "clue" else []
            truth = None if kind == "clue" else self.q.answer(kind, parsed, here, self.now[role], self.target)
            if kind == "clue" and not due:
                truth = NONE_DUE
            self.pending = {"stage": "answer", "event": event, "key": (kind, key), "truth": truth, "due": due}
            if VETO not in self.hand and not due:
                self._settle("answer")
            self._hear_hider()
            return {"answer": "The hider vetoed this question." if event["answer"] == VETO else event["answer"],
                    "time": clock(self.now[role]), "hider_cards_held": len(self.hand), **self._limits()}

    def _hear_hider(self):
        if self.driver:
            while self.pending:
                self.driver(self)
        elif self.hider_live:
            self.cv.notify_all()
            if not self.cv.wait_for(lambda: self.pending is None, self.hider_timeout):
                self.hider_live = False
        self._default()

    def _default(self):
        """No hider is answering: tell the truth and keep no cards."""
        while self.pending:
            if self.pending["stage"] == "answer":
                self._settle(f"T{self.pending['due'][0][1]}" if self.pending["due"] else "answer", auto=True)
            else:
                self._deal("none", "none", None, "none", "", auto=True)

    def abandon(self, reason):
        with self.cv:
            self._default()
            super().abandon(reason)

    # ---- hider, first decision: let the answer go, choose the clue, or veto ----
    def _settle(self, choice, why="", auto=False):
        p, event = self.pending, self.pending["event"]
        t = event["end"]
        trips = {f"T{trip}": depart for depart, trip in p["due"]}
        if choice == VETO:
            if VETO not in self.hand:
                raise Illegal("you hold no veto")
            self.hand.remove(VETO)
            self.spent.append(VETO)
            event["answer"] = VETO
        elif trips:
            if choice not in trips:
                raise Illegal(f"choose one of {', '.join(trips)}" + (" or veto" if VETO in self.hand else ""))
            event["answer"] = clock(trips[choice])[:5]
        elif choice != "answer":
            raise Illegal("choose answer" + (" or veto" if VETO in self.hand else ""))
        else:
            event["answer"] = p["truth"]
        if trips or choice == VETO or why:
            self.events.append(dict(role="hider", type="reply", start=t, end=t, choice=choice, why=str(why)[:600], auto=auto))
        if choice == VETO:
            self.pending = None
        else:
            self.answered.add(p["key"])
            if event["kind"] == "thermometer":
                self.mark = None
            self.pending = {"stage": "cards", "event": event, "drawn": self._draw(self.kinds[event["kind"]][1])}
        self.cv.notify_all()

    def _draw(self, count):
        drawn = []
        for _ in range(count):
            if not self.deck:
                self.deck, self.spent = self.spent, []
                self.random.shuffle(self.deck)
            if self.deck:
                drawn.append(self.deck.pop())
        return drawn

    # ---- hider, second decision: keep one drawn card, and optionally play one ----
    def _deal(self, keep, play, route, discard, why, auto=False):
        drawn, now = self.pending["drawn"], self.now["seeker"]
        hand, spent, cards = list(self.hand), list(drawn), (keep, play, discard)
        if keep != "none":
            if keep not in drawn:
                raise Illegal(f"keep one of {drawn}, or none")
            spent.remove(keep)
            hand.append(keep)
        if play != "none":
            if play not in ("close_route", "move_along"):
                raise Illegal("only close_route and move_along are played here. Bonuses score if held at the end. "
                              "A veto is used when a question arrives")
            if play not in hand:
                raise Illegal(f"you do not hold {play}")
            if play == "close_route" and route not in self.in_play:
                raise Illegal("close_route needs route, the short name of a route in play such as 70")
            if play == "close_route" and self.closed.get(route, 0) > now:
                raise Illegal("that route is already closed")
            if play == "move_along" and self.away_from is not None:
                raise Illegal("a move_along is already waiting")
            hand.remove(play)
            spent.append(play)
        if discard != "none":
            if discard not in hand:
                raise Illegal(f"you do not hold {discard}")
            hand.remove(discard)
            spent.append(discard)
        if len(hand) > self.hand_limit:
            raise Illegal(f"that leaves {len(hand)} cards and the limit is {self.hand_limit}. Play one, name one to discard, or keep none")
        self.hand = hand
        self.spent += spent
        if play == "close_route":
            self.closed[route] = now+CLOSED_SECONDS
        if play == "move_along":
            self.away_from = self.at["seeker"]
        self.events.append(dict(role="hider", type="cards", start=now, end=now, drawn=drawn, keep=cards[0], play=cards[1],
                                route=route if play == "close_route" else None, discard=cards[2], hand=list(hand),
                                stop=self.at["seeker"], why=str(why)[:600], auto=auto))
        self.pending = None
        self.cv.notify_all()

    # ---- hider tools ----
    def _view(self):
        p, e = self.pending, self.pending["event"]
        value = self.describe(e["value"]) if e["kind"] == "thermometer" else e["value"]
        out = {"stage": p["stage"], "question": e["kind"], "value": value, "asked_from": self.describe(e["stop"]),
               "time": clock(e["end"]), "hand": list(self.hand), "bonus_minutes_held": self.bonus()//60, **self._limits()}
        if p["stage"] == "cards":
            return {**out, "answer_given": e["answer"], "drawn": p["drawn"], "do": "call cards"}
        if p["due"]:
            out["departures_you_can_reveal"] = [
                {"trip": f"T{t}", "route": self.city.trips[t][0], "towards": self.city.trips[t][1], "departs": clock(d)[:5]}
                for d, t in p["due"]]
        else:
            out["truthful_answer"] = p["truth"]
        return {**out, "do": "call answer"}

    def wait_for_question(self, role, poll=45):
        with self.cv:
            if role != "hider" or self.phase == "hiding":
                raise Illegal("lock in first")
            self.hider_live = True
            self.cv.wait_for(lambda: self.pending or self.phase == "over", poll)
            if self.phase == "over":
                return {"game_over": self.reason, "bonus_minutes_held": self.bonus()//60}
            return self._view() if self.pending else {"nothing_yet": True, "do": "call wait_for_question again"}

    def answer(self, role, choice, why=""):
        with self.cv:
            if role != "hider" or not self.pending or self.pending["stage"] != "answer":
                raise Illegal("no question is waiting for an answer")
            choice = str(choice).strip()
            self._settle(choice.upper() if re.fullmatch(r"[tT]\d+", choice) else choice.lower(), why)
            return self._view() if self.pending else {"vetoed": True, "hand": list(self.hand), "do": "call wait_for_question"}

    def cards(self, role, keep="none", play="none", route="", discard="none", why=""):
        with self.cv:
            if role != "hider" or not self.pending or self.pending["stage"] != "cards":
                raise Illegal("no drawn cards are waiting")
            self._deal(keep or "none", play or "none", str(route or "").strip(), discard or "none", why)
            return {"hand": list(self.hand), "bonus_minutes_held": self.bonus()//60, **self._limits(), "do": "call wait_for_question"}

    # ---- record ----
    def result(self):
        hunt = self.now["seeker"] - self.hunt_start
        caught = self.reason == "caught"
        return {"format": FORMAT, "city_sha256": self.city.data["source_sha256"], "date": self.city.data["date"],
                "hub": self.hub, "target": self.target, "reason": self.reason, "caught": caught, "hunt_seconds": hunt,
                "bonus_seconds": self.bonus(),
                "score_seconds": (hunt if caught else self.deadline-self.hunt_start) + self.bonus(),
                "questions": sum(e["type"] == "ask" and not e.get("incomplete") for e in self.events),
                "rules": {"start": self.start, "hunt_start": self.hunt_start, "deadline": self.deadline, "deck_seed": self.deck_seed},
                "events": self.events}


def replay(city, result, questions=None):
    """Re-run every action and check the outcome, answers, cards and clock."""
    r = result["rules"]
    g = CardGame(city, hide_seconds=r["hunt_start"]-r["start"], hunt_seconds=r["deadline"]-r["hunt_start"], start=r["start"],
                 deck_seed=r["deck_seed"], questions=questions)
    events = iter(result["events"])

    def driver(game):
        e = next(events)
        if e["type"] == "reply":
            game._settle(e["choice"], e["why"], e["auto"])
        elif game.pending["stage"] == "answer":        # an unforced truthful answer with no explanation
            game._settle("answer")
            game._deal(e["keep"], e["play"], e["route"], e["discard"], e["why"], e["auto"])
        else:
            game._deal(e["keep"], e["play"], e["route"], e["discard"], e["why"], e["auto"])
    g.driver = driver
    for e in events:
        if replay_move(g, e):
            continue
        if e["type"] == "start_thermometer":
            g.start_thermometer(e["role"], e["why"])
        elif e["type"] == "ask":
            g.ask(e["role"], e["kind"], f"S{e['value']}" if e["kind"] == "thermometer" else e["value"], e["why"])
    if g.phase != "over":
        g.abandon(result["reason"])
    if g.result() != result:
        raise ValueError("replay mismatch")
    return g
