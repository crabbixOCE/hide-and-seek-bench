"""Rules version 3: hide anywhere, photos as evidence, and a clock that never waits for thinking.

A game is two rounds, or any even number. Each player hides in half of them. Whoever stays
hidden longer in total wins. Nothing here is prepared per place: spots come from the street
map, vehicles from the timetable and photos from a live service.
"""
import math
import random
import time
import zlib
from types import SimpleNamespace

from .open_game import Illegal, WALK_MPS, clock
from .open_game2 import BONUS, CLOSED_SECONDS, DECK, HAND_LIMIT, MOVE_ALONG_M, VETO, CardGame
from .photos import RADIUS_MAX, Unavailable, picture

FORMAT = "transit-seek-open-v3"
START, HUNT, DAY_END = 8*3600, 9*3600, 20*3600
CATCH_M = 25
STOP_M = 40                 # a stop's vehicles can be boarded from this close
LOOK_M = 40                 # what the seeker can see around them
PHOTO_M = 200               # how far from the hiding spot the hider's photos may be taken
PHOTOS_MIN = 5              # and how many there must be. With fewer, every request gets the same dull picture
START_M = 500               # the hider must get at least this far from the start
PLACES_M = 500              # businesses are listed only this close to a point
CITYWIDE = ("street", "leisure=park", "natural", "railway")   # else one shop sign gives the answer away
CROP_MIN = 50               # percent each way. Smaller frames let the hider send plain sky
CANNOT = "cannot"           # no photo was sent. Players cannot choose this: it would answer yes or no
COMPASS = ("N", "NE", "E", "SE", "S", "SW", "W", "NW")


class World:
    """One city, shared by every round. Read only apart from the photo cache."""

    def __init__(self, city, streets, photos):
        self.city, self.streets, self.photos = city, streets, photos
        self.stop_spot = [streets.nearest(s["x"], s["y"]) for s in city.stops]
        spots = {}
        for i, names in streets.names.items():
            for n in names:
                spots.setdefault(n, []).append(i)
        self.places = [tuple(p) for p in streets.data["places"]]
        for name in sorted(spots):
            xs, ys = zip(*(streets.xy[i] for i in spots[name]))
            cx, cy = sorted(xs)[len(xs)//2], sorted(ys)[len(ys)//2]
            mid = min(spots[name], key=lambda i: math.dist(streets.xy[i], (cx, cy)))
            self.places.append((name, "street", *map(round, streets.xy[mid])))

    def photos_near(self, xy, metres):
        out = []
        for p in self.photos.near(*self.streets.latlon(*xy), metres):
            away = math.dist(xy, self.streets.project(p["lat"], p["lon"]))
            if away <= metres:
                out.append({**p, "metres": round(away)})
        return sorted(out, key=lambda p: (p["metres"], p["id"]))


class StreetRound(CardGame):
    """One round. at holds street spots rather than stops."""
    # kind: (seconds, cards drawn). radar and thermometer share one rising price.
    kinds = {"radar": (300, 2), "thermometer": (300, 2), "photo": (300, 1)}
    format = FORMAT

    def __init__(self, world, *, deck_seed=0, must_last=None, rate=1.0, bonus_capped=True, start_stop=None, hider_timeout=600, timer=time.monotonic):
        day = DAY_END-HUNT
        super().__init__(world.city, deck_seed=deck_seed, questions=SimpleNamespace(), start=START, hide_seconds=HUNT-START,
                         hunt_seconds=day if must_last is None else min(day, max(1, must_last)), hider_timeout=hider_timeout)
        self.world, self.streets, self.must_last = world, world.streets, must_last
        if start_stop is not None:
            self.hub, self.visited = start_stop, [start_stop]
        self.hub_spot = world.stop_spot[self.hub]
        self.at = {"hider": self.hub_spot, "seeker": self.hub_spot}
        self.rate, self.timer = rate, timer
        self.bonus_capped = bonus_capped        # else a seeker whose rival lasted all day wins by asking nothing
        self.now = {"hider": float(START), "seeker": float(HUNT)}
        self.busy = dict(self.now)      # when the current journey ends
        self.since = {"hider": None, "seeker": None}
        self.sent = {}                  # photo id: record, for the hider's own photos

    @staticmethod
    def setup(world, seed, pair):
        """Later rules set up each pair of rounds differently."""
        return {}

    # ---- the clock: real seconds between a player's calls are game seconds ----
    def enter(self, role):
        if self.since[role] is not None and self.phase == ("hiding" if role == "hider" else "hunt"):
            self.now[role] += max(0, self.timer()-self.since[role])*self.rate
            self._expire(role)

    def leave(self, role):
        self.since[role] = self.timer()

    def _expire(self, role):
        with self.cv:
            now = max(self.now[role], self.busy[role])
            if role == "hider" and self.phase == "hiding" and now >= self.hunt_start:
                spot = self._nearest_hide(self.at["hider"])
                moved = spot != self.at["hider"]
                self.at["hider"] = spot
                self._hide("Out of time, so moved to the nearest place that allows hiding." if moved else "Out of time, so hidden here.",
                           self.hunt_start, **({"moved": True} if moved else {}))
            elif role == "seeker" and self.phase == "hunt" and now >= self.deadline:
                self.now[role] = self.busy[role] = self.deadline
                self._finish(self._timeout())

    def _timeout(self):
        return "outlasted" if self.deadline < DAY_END else "day ended"

    def _begin(self, role):
        self._turn(role)
        self.now[role] = self.busy[role] = math.ceil(max(self.now[role], self.busy[role]))
        self._expire(role)
        self._turn(role)
        return self.now[role]

    def _limit(self, role):
        return self.hunt_start if role == "hider" else self.deadline

    # ---- places ----
    def spot(self, i):
        x, y = self.streets.xy[i]
        return {"x": round(x), "y": round(y), "streets": sorted(self.streets.names.get(i, ()))[:4],
                "stops": [f"S{s}" for s in self.stops_at(i)][:8]}

    def stops_at(self, i):
        x, y = self.streets.xy[i]
        return sorted((s for s, v in enumerate(self.city.stops) if math.hypot(v["x"]-x, v["y"]-y) <= STOP_M or self.world.stop_spot[s] == i),
                      key=lambda s: math.hypot(self.city.stops[s]["x"]-x, self.city.stops[s]["y"]-y))

    def locate(self, role, ref):
        """x, y of a stop (S12), a place (P34), x,y in metres, or here."""
        ref = str(ref or "here").strip().strip("()")
        if ref.lower() in ("here", "me"):
            return self.streets.xy[self.at[role]]
        if ref[:1].upper() == "S" and ref[1:].isdigit():
            s = self.city.stops[self.city.stop(ref)]
            return s["x"], s["y"]
        if ref[:1].upper() == "P" and ref[1:].isdigit() and int(ref[1:]) < len(self.world.places):
            return self.world.places[int(ref[1:])][2:]
        try:
            x, y = map(float, ref.split(","))
        except ValueError:
            raise Illegal(f"unknown location {ref!r}. Use a stop such as S12, a place such as P34, x,y in metres, or here") from None
        return x, y

    # ---- looking things up: free apart from the real time it takes ----
    def find_stops(self, role, name="", near="", within_m=500, route="", limit=20):
        if not (name or near or route):
            raise Illegal("give a name, a location to search near, or a route")
        origin = self.locate(role, near) if near else None
        out = []
        for i, s in enumerate(self.city.stops):
            if all(w in s["name"].lower() for w in str(name).lower().split()) and (not route or str(route) in s["routes"]):
                d = 0 if origin is None else math.hypot(s["x"]-origin[0], s["y"]-origin[1])
                if d <= within_m or origin is None:
                    out.append((d, i, {**self.describe(i), **({} if origin is None else {"metres": round(d)})}))
        out.sort(key=lambda r: r[:2])
        return {"matches": len(out), "stops": [r[2] for r in out[:max(1, min(int(limit), 60))]]}

    def find_places(self, role, name="", near="", within_m=PLACES_M, kind="", limit=20):
        if not (name or near or kind):
            raise Illegal("give a name, a kind or a location to search near")
        origin = self.locate(role, near) if near else None
        out = []
        for i, (n, k, x, y) in enumerate(self.world.places):
            if all(w in n.lower() for w in str(name).lower().split()) and str(kind).lower() in k:
                d = 0 if origin is None else math.hypot(x-origin[0], y-origin[1])
                if k.startswith(CITYWIDE) and (d <= within_m or origin is None) or origin is not None and d <= min(within_m, PLACES_M):
                    out.append((d, i, {"id": f"P{i}", "name": n, "kind": k, "x": x, "y": y, **({} if origin is None else {"metres": round(d)})}))
        out.sort(key=lambda r: r[:2])
        return {"matches": len(out), "places": [r[2] for r in out[:max(1, min(int(limit), 60))]]}

    def departures(self, role, stop="", after="", route="", limit=15):
        if not stop:
            here = self.stops_at(self.at[role])
            if not here:
                raise Illegal("you are not at a stop, so name one")
            stop = f"S{here[0]}"
        return super().departures(role, stop, after or clock(max(self.now[role], self.busy[role]) % 86400), route, limit)

    def map(self, role, centre="", width_m=1000):
        from .street_map import draw
        x, y = self.locate(role, centre)
        width = max(200, min(int(width_m), 20000))
        return {"centre": [round(x), round(y)], "width_m": width, "images": [draw(self.world, x, y, width, self.streets.xy[self.at[role]])]}

    def look(self, role, facing="", skip=0):
        """Street photos taken around you. The hider sees everything they could send from there."""
        hidden = role == "hider" and self.phase != "hiding"
        if role == "seeker" and self.phase == "hiding":
            raise Illegal("the hunt has not started")
        if self.busy[role] > self.now[role] and not hidden:      # look out of the window only once you arrive
            self.now[role] = self.busy[role]
            self._expire(role)
        found = self.world.photos_near(self.streets.xy[self.at[role]], PHOTO_M if role == "hider" else LOOK_M)
        if facing:
            if str(facing).upper() not in COMPASS:
                raise Illegal(f"facing: {', '.join(COMPASS)}")
            want = COMPASS.index(str(facing).upper())*45
            found = [p for p in found if p["faces"] is not None and abs((p["faces"]-want+180) % 360-180) <= 45]
        order, rest = [], list(found)
        while rest:                                   # nearest first, but vary the direction
            seen = [p["faces"] for p in order[-2:] if p["faces"] is not None]
            pick = next((p for p in rest if p["faces"] is None or all(abs((p["faces"]-s+180) % 360-180) > 45 for s in seen)), rest[0])
            order.append(pick); rest.remove(pick)
        shown = order[max(0, int(skip)):][:3]
        if hidden:
            self.sent.update({p["id"]: p for p in found})
        label = lambda p: {"photo": p["id"], "metres": p["metres"], "camera_faces": None if p["faces"] is None else COMPASS[round(p["faces"]/45) % 8],
                           "taken": p["taken"]}
        images, failed = [], []
        for p in shown:                               # one lost picture should not hide the others
            try:
                images.append(picture(self.world.photos.image(p), 640))
            except Unavailable:
                failed.append(p["id"])
        return {"photos_here": len(found), "shown": [label(p) for p in shown if p["id"] not in failed],
                **({"could_not_load": failed} if failed else {}), "images": images}

    # ---- moving ----
    def _check_today(self, end):
        """Later rules pause the clock at night, so an action has to finish by the evening."""

    def _approach(self, path, before):
        """Later rules let the hider move until the seeker is close. path is [(spot, seconds from now)]."""

    def _travelled(self, role, spot, start, end):
        self.at[role], self.busy[role] = spot, end
        out = {"arrive": clock(end), "at": self.spot(spot)}
        if role == "seeker":
            self.visited.append(spot)
        return out

    def _caught(self, spot):
        return math.dist(self.streets.xy[spot], self.streets.xy[self.target]) <= CATCH_M

    def _over_time(self, role, action, before, why, **data):
        if role == "hider":
            raise Illegal(f"you would not arrive by {clock(self.hunt_start)}")
        self.now[role] = self.busy[role] = self.deadline
        self._log(role, action, before, why, incomplete=True, **data)
        self._finish(self._timeout())
        return {"result": f"Time ran out before that finished ({self.reason})."}

    def _log(self, role, action, before, why, **data):
        self.events.append(dict(role=role, type=action, start=before, end=self.busy[role], why=str(why)[:600], **data))

    def ride(self, role, trip, to_stop, why=""):
        with self.cv:
            before = self._begin(role)
            t, dest = self._trip(trip), self.city.stop(to_stop)
            route, head, calls = self.city.trips[t]
            here, day = set(self.stops_at(self.at[role])), before//86400*86400
            k = next((i for i, c in enumerate(calls) if c[0] in here and c[3] and c[2]+day >= before), None)
            if k is None:
                raise Illegal(f"that trip does not leave from where you are at or after {clock(before)}")
            self._check_board(role, route, calls[k][2]+day)
            j = next((i for i in range(k+1, len(calls)) if calls[i][0] == dest and calls[i][4]), None)
            if j is None:
                raise Illegal("that trip does not let you off there after this stop")
            data = dict(trip=f"T{t}", route=route, towards=head, origin=self.at[role], board=calls[k][0], alight=dest,
                        to=self.world.stop_spot[dest], depart=calls[k][2]+day)
            end = calls[j][1]+day
            self._check_today(end)
            if end > self._limit(role):
                return self._over_time(role, "ride", before, why, **data)
            if role == "seeker":
                self._approach([(data["to"], end-before)], before)
            out = self._travelled(role, data["to"], before, end)
            self._log(role, "ride", before, why, **data)
            if role == "seeker" and self._caught(data["to"]):
                self._finish("caught")
                out["result"] = "You caught the hider!"
            return out

    def walk(self, role, to, why=""):
        with self.cv:
            before = self._begin(role)
            here, dest = self.at[role], self.streets.nearest(*self.locate(role, to))
            if dest == here:
                raise Illegal("you are already there")
            path = self.streets.path(here, dest, (self._limit(role)-before)*WALK_MPS+1000)
            if path is None:
                return self._over_time(role, "walk", before, why, origin=here, to=dest)
            self._check_today(before+math.ceil(path[-1][1]/WALK_MPS))
            if role == "seeker":
                self._approach([(s, metres/WALK_MPS) for s, metres in path], before)
            caught = role == "seeker" and next((k for k, (s, _) in enumerate(path) if self._caught(s)), None)
            if caught not in (None, False):
                path = path[:caught+1]
                dest = path[-1][0]
            end = before+max(1, math.ceil(path[-1][1]/WALK_MPS))
            data = dict(origin=here, to=dest, metres=round(path[-1][1]))
            if end > self._limit(role):
                return self._over_time(role, "walk", before, why, **data)
            out = self._travelled(role, dest, before, end)
            out["metres"] = data["metres"]
            self._log(role, "walk", before, why, **data)
            if caught not in (None, False):
                self._finish("caught")
                out["result"] = "You caught the hider!"
            return out

    def wait(self, role, until, why=""):
        with self.cv:
            before = self._begin(role)
            try:
                h, m = map(int, str(until).split(":")[:2])
            except ValueError:
                raise Illegal("until is a clock time such as 10:35") from None
            end = before//86400*86400+h*3600+m*60
            if end <= before:
                raise Illegal(f"it is already {clock(before)}")
            self._check_today(end)
            if end > self._limit(role):
                return self._over_time(role, "wait", before, why)
            self.busy[role] = end
            self._log(role, "wait", before, why)
            return {"time": clock(end)}

    def _sendable(self, spot):
        """How many photos can really be sent from here, counting no further than a hiding place needs."""
        count = 0
        for p in self.world.photos_near(self.streets.xy[spot], PHOTO_M):
            try:
                self.world.photos.image(p)
                count += 1
            except Unavailable:
                pass
            if count == PHOTOS_MIN:
                break
        return count

    def _can_hide(self, spot):
        here = self.streets.xy[spot]
        return math.dist(here, self.streets.xy[self.hub_spot]) >= START_M and self._sendable(spot) >= PHOTOS_MIN

    def _nearest_hide(self, spot):
        """For a hider who runs out of time somewhere the rules do not allow."""
        try:
            if self._can_hide(spot):
                return spot
            here, hub, photos = self.streets.xy[spot], self.streets.xy[self.hub_spot], {}
            for ring in range(12):                    # overlapping circles, working outwards
                for n in range(6*ring or 1):
                    turn = math.tau*n/(6*ring or 1)
                    centre = here[0]+ring*700*math.cos(turn), here[1]+ring*700*math.sin(turn)
                    photos.update({p["id"]: self.streets.project(p["lat"], p["lon"]) for p in self.world.photos_near(centre, RADIUS_MAX)})
                near = {self.streets.nearest(*xy) for xy in photos.values()}
                for s in sorted(near, key=lambda s: (math.dist(here, self.streets.xy[s]), s)):
                    enough = sum(math.dist(self.streets.xy[s], xy) <= PHOTO_M for xy in photos.values()) >= PHOTOS_MIN
                    if enough and math.dist(self.streets.xy[s], hub) >= START_M and self._can_hide(s):
                        return s
        except Unavailable:
            pass
        return spot

    def _hide(self, why, at, **data):
        self.target = self.at["hider"]
        self.now["hider"] = self.busy["hider"] = at
        self._log("hider", "lock_in", at, why, stop=self.target, **data)
        self.phase, self.hider_live = "hunt", True

    def lock_in(self, role, why=""):
        with self.cv:
            before = self._begin(role)
            here = self.streets.xy[self.at[role]]
            if math.dist(here, self.streets.xy[self.hub_spot]) < START_M:
                raise Illegal(f"hide at least {START_M} m from the start")
            found = self._sendable(self.at[role])
            if found < PHOTOS_MIN:
                raise Illegal(f"you need {PHOTOS_MIN} street photos within {PHOTO_M} m to hide here, and there are {found}")
            self._hide(why, before)
            return {"hidden_at": self.spot(self.target), "hunt_starts": clock(self.hunt_start), "do": "call wait_for_turn"}

    # ---- questions ----
    def price(self, kind, value=None):
        return self.kinds[kind][0]*(1 if kind == "photo" else self.uses["radar"]+self.uses["thermometer"]+1)

    def _limits(self):
        now = max(self.now["seeker"], self.busy["seeker"])
        return {"closed_routes": {r: clock(t) for r, t in self.closed.items() if t > now},
                "next_question_must_be_1km_from": None if self.away_from is None else self.spot(self.away_from)}

    def start_thermometer(self, role, why=""):
        with self.cv:
            before = self._begin(role)
            self.mark = self.at[role]
            self._log(role, "start_thermometer", before, why, stop=self.mark)
            return {"thermometer_started_at": self.spot(self.mark)}

    def _away(self, spot):
        return math.dist(self.streets.xy[spot], self.streets.xy[self.target])

    def _parse(self, kind, value, here):
        """The question's value, its true answer and anything else worth recording."""
        if kind == "radar":
            try:
                metres = int(float(value))
            except ValueError:
                raise Illegal("radar needs a distance in metres") from None
            if metres < 1:
                raise Illegal("radar needs a distance in metres")
            return metres, "yes" if self._away(here) <= metres else "no", {}
        if kind == "thermometer":
            if self.mark is None or self.mark == here:
                raise Illegal("call start_thermometer, travel, then ask")
            new, old = self._away(here), self._away(self.mark)
            return self.mark, "warmer" if new < old else "colder" if new > old else "same", {}
        wanted = str(value or "").strip()[:300]
        if not wanted:
            raise Illegal("say what you want a photo of")
        return wanted, None, {}

    def ask(self, role, kind, value="", why=""):
        with self.cv:
            before = self._begin(role)
            if kind not in self.kinds:
                raise Illegal(f"kinds: {', '.join(self.kinds)}")
            here, xy = self.at[role], self.streets.xy
            parsed, truth, extra = self._parse(kind, value, here)
            if self.away_from is not None and math.dist(xy[here], xy[self.away_from]) < MOVE_ALONG_M:
                raise Illegal(f"move_along: your next question must be asked at least {MOVE_ALONG_M} m from where it was played")
            data, seconds = dict(kind=kind, value=parsed, stop=here, **extra), self.price(kind, extra.get("size", parsed))
            self._check_today(before+seconds)
            if before+seconds > self.deadline:
                return self._over_time(role, "ask", before, why, **data)
            self.uses[kind] += 1
            self.away_from = None
            self.now[role] = self.busy[role] = before+seconds
            self._log(role, "ask", before, why, **data, answer=None)
            event = self.events[-1]
            self.pending = {"stage": "answer", "event": event, "key": (kind, len(self.events)), "truth": truth, "due": []}
            if kind != "photo" and VETO not in self.hand:
                self._settle("answer")
            self._hear_hider()
            out = {"time": clock(self.now[role]), "hider_cards_held": len(self.hand), **self._limits()}
            if event["answer"] == VETO:
                return {"answer": "The hider vetoed this question.", **out}
            if event["answer"] == CANNOT:
                return {"answer": "No photo came back.", **out}
            if event.get("photo"):
                return {"answer": "photo", **out, "images": [self.shot(event)]}
            return {"answer": event["answer"], **out}

    def shot(self, event):
        return picture(self.world.photos.image(self.sent[event["photo"]]), 768, event["crop"])

    def _default(self):
        """No hider is answering. Unanswered photo requests come back empty."""
        while self.pending:
            if self.pending["stage"] == "answer":
                self._settle(CANNOT if self.pending["event"]["kind"] == "photo" else "answer", auto=True)
            else:
                self._deal("none", "none", None, "none", "", auto=True)

    # ---- hider's replies ----
    def _settle(self, choice, why="", auto=False, photo=None, crop=None):
        event = self.pending["event"]
        if event["kind"] != "photo" or choice == VETO:
            return super()._settle(choice, why, auto)
        self.pending["truth"] = "photo" if choice == "send" else CANNOT
        event.update(photo=photo, crop=crop)
        super()._settle("answer", why or ("No reply in time." if auto else "No reason given."), auto)
        self.events[-1]["choice"] = choice
        if choice != "send":                          # no photo, no cards
            self.spent += self.pending["drawn"]
            self.pending = None

    def _need(self, stage, photo=False):
        if not self.pending or self.pending["stage"] != stage:
            raise Illegal("no question is waiting for that")
        if photo and self.pending["event"]["kind"] != "photo":
            raise Illegal("this question does not ask for a photo; call answer")

    def _next(self):
        return self._view() if self.pending else {"hand": list(self.hand), "do": "call wait_for_turn"}

    def send_photo(self, role, photo, left=0, top=0, right=100, bottom=100, why=""):
        with self.cv:
            self._need("answer", photo=True)
            if photo not in self.sent:
                raise Illegal("send a photo that look has listed since you hid")
            used = {e.get("photo") for e in self.events}
            if photo in used and not used.issuperset(p["id"] for p in self.world.photos_near(self.streets.xy[self.target], PHOTO_M)):
                raise Illegal("you have sent that photo already, and there are others you have not sent")
            crop = [max(0, min(100, float(v))) for v in (left, top, right, bottom)]
            if crop[2]-crop[0] < CROP_MIN or crop[3]-crop[1] < CROP_MIN:
                raise Illegal(f"the frame must cover at least {CROP_MIN} percent each way")
            self.world.photos.image(self.sent[photo])
            self._settle("send", why, photo=photo, crop=crop)
            return self._next()

    def answer(self, role, choice, why=""):
        with self.cv:
            self._need("answer")
            choice = str(choice).strip().lower()
            if self.pending["event"]["kind"] == "photo" and choice != VETO:
                raise Illegal("call send_photo, or answer with veto")
            self._settle(choice, why)
            return self._next()

    def cards(self, role, keep="none", play="none", route="", discard="none", why=""):
        with self.cv:
            self._need("cards")
            self._deal(keep or "none", play or "none", str(route or "").strip(), discard or "none", why)
            return {"hand": list(self.hand), "bonus_minutes_held": self.bonus()//60, **self._limits(), "do": "call wait_for_turn"}

    def _view(self):
        p, e = self.pending, self.pending["event"]
        out = {"stage": p["stage"], "question": e["kind"], "value": self.spot(e["value"]) if e["kind"] == "thermometer" else e["value"],
               "asked_from": self.spot(e["stop"]), "time": clock(e["end"]), "hand": list(self.hand),
               "bonus_minutes_held": self.bonus()//60, **self._limits()}
        if p["stage"] == "cards":
            return {**out, "answer_given": e["answer"], "drawn": p["drawn"], "do": "call cards"}
        if e["kind"] == "photo":
            return {**out, "do": "use look to see what you could send, then call send_photo. Or call answer with veto"}
        return {**out, "truthful_answer": p["truth"], "do": "call answer"}

    # ---- state ----
    def _prices(self):
        return {"question_minutes_now": {k: self.price(k)/60 for k in self.kinds}}

    def status(self, role):
        with self.cv:
            now = self.now[role]
            out = {"you_are": role, "phase": self.phase, "time": clock(now), "at": self.spot(self.at[role])}
            if self.busy[role] > now:
                out["travelling_until"] = clock(self.busy[role])
            out.update(self._prices())
            out.update(self._limits())
            if role == "hider":
                out.update(hide_by=clock(self.hunt_start), hand=list(self.hand), bonus_minutes_held=self.bonus()//60)
            else:
                out.update(hider_cards_held=len(self.hand), thermometer_started_at=None if self.mark is None else self.spot(self.mark),
                           questions_answered=[self._asked(e) for e in self.events if e["type"] == "ask" and e.get("answer")])
            out["round_ends_at"] = clock(self.deadline)
            return out

    def _asked(self, e):
        return {"kind": e["kind"], "value": self.spot(e["value"]) if e["kind"] == "thermometer" else e["value"],
                "from": self.spot(e["stop"]), "answer": e["answer"]}

    def result(self):
        hunt = self.elapsed(self.now["seeker"])
        return {"target": self.target, "target_xy": None if self.target is None else [round(v) for v in self.streets.xy[self.target]],
                "reason": self.reason, "hunt_seconds": hunt, "bonus_seconds": self.bonus(), "score_seconds": min(hunt+self.bonus(), DAY_END-HUNT) if self.bonus_capped else hunt+self.bonus(),
                "questions": sum(e["type"] == "ask" and not e.get("incomplete") for e in self.events),
                "rules": {"deck_seed": self.deck_seed, "must_last": self.must_last, "rate": self.rate,
                          **({"bonus_capped": True} if self.bonus_capped else {})}, "events": self.events}

    # Seconds of hunting so far, and back again. Later rules leave out the nights.
    def elapsed(self, t):
        return t-self.hunt_start

    def at_elapsed(self, seconds):
        return self.hunt_start+seconds

    def _finish(self, reason):
        self.now["seeker"] = math.ceil(max(self.now["seeker"], self.busy["seeker"]))
        super()._finish(reason)


class Duel:
    """Rounds between players A and B. They swap roles each round, and the longer total hide wins."""

    def __init__(self, world, *, rounds=2, seed="game", game=StreetRound, **options):
        if rounds < 2 or rounds % 2:
            raise ValueError("a game has an even number of rounds")
        self.game = game
        self.world, self.count, self.seed, self.options = world, rounds, seed, options
        self.rounds, self.told = [], {"A": -1, "B": -1}
        self._start()

    def _start(self):
        n, must = len(self.rounds), None
        if n == self.count-1:                         # the last hider can stop once they have won
            mine, theirs = self.total(self.hider(n)), self.total(self.seeker(n))
            must = max(1, theirs-mine+1)
        self.rounds.append(self.game(self.world, deck_seed=zlib.crc32(f"{self.seed}/{n//2}".encode()), must_last=must,
                                     **self.game.setup(self.world, self.seed, n//2), **self.options))

    hider = staticmethod(lambda n: "AB"[n % 2])
    seeker = staticmethod(lambda n: "BA"[n % 2])

    def total(self, player):
        return sum(r.result()["score_seconds"] for n, r in enumerate(self.rounds) if r.phase == "over" and self.hider(n) == player)

    @property
    def over(self):
        return len(self.rounds) == self.count and self.rounds[-1].phase == "over"

    def advance(self):
        if self.rounds[-1].phase == "over" and len(self.rounds) < self.count:
            self._start()

    def role(self, player):
        n = len(self.rounds)-1
        return "hider" if self.hider(n) == player else "seeker"

    def standing(self, player):
        n = len(self.rounds)-1
        return {"round": n+1, "of": self.count, "your_minutes_hidden": round(self.total(player)/60, 1),
                "their_minutes_hidden": round(self.total("B" if player == "A" else "A")/60, 1)}

    def summary(self, n):
        r = self.rounds[n].result()
        return {"round": n+1, "ended": r["reason"], "minutes_hidden": round(r["hunt_seconds"]/60, 1),
                "bonus_minutes": r["bonus_seconds"]//60, "hiding_spot": self.rounds[n].spot(r["target"]) if r["target"] is not None else None}

    def winner(self):
        a, b = self.total("A"), self.total("B")
        return "A" if a > b else "B" if b > a else None

    def result(self):
        city = self.world.city
        return {"format": self.game.format, "city_sha256": city.data["source_sha256"], "date": city.data["date"], "seed": self.seed, "rounds_planned": self.count,
                "winner": self.winner() if self.over else None, "seconds_hidden": {p: self.total(p) for p in "AB"},
                "rounds": [r.result() for r in self.rounds]}


def replay(world, result, game=StreetRound):
    """Re-run every action and check positions, clocks, answers and scores. Photos are not fetched."""
    rules = result["rounds"][0]["rules"]
    duel = Duel(world, rounds=result["rounds_planned"], seed=result["seed"], rate=rules["rate"], game=game,
                **({"bonus_capped": rules.get("bonus_capped", False)} if game is StreetRound else {}))
    for n, saved in enumerate(result["rounds"]):
        g, events = duel.rounds[n], iter(saved["events"])
        g.world = SimpleNamespace(**{**vars(world), "photos_near": lambda *_: [True]*PHOTOS_MIN})
        g.shot = lambda e: b""

        def driver(game):
            asked = game.pending["event"]
            e = next(events)
            if e["type"] == "reply":
                game._settle(e["choice"], e["why"], e["auto"], *((want[id(asked)]) if e["choice"] == "send" else ()))
            elif game.pending["stage"] == "answer":
                game._settle("answer")
                game._deal(e["keep"], e["play"], e["route"], e["discard"], e["why"], e["auto"])
            else:
                game._deal(e["keep"], e["play"], e["route"], e["discard"], e["why"], e["auto"])
        g.driver, want = driver, {}
        for e in events:
            role, why, kind = e["role"], e["why"], e["type"]
            g.now[role] = max(g.now[role], e["start"])
            if kind == "ride": g.ride(role, e["trip"], f"S{e['alight']}", why)
            elif kind == "walk": g.walk(role, ",".join(map(repr, g.streets.xy[e["to"]])), why)
            elif kind == "wait": g.wait(role, "23:59" if e.get("incomplete") else clock(e["end"] % 86400), why)
            elif kind == "start_thermometer": g.start_thermometer(role, why)
            elif kind == "lock_in":
                if e.get("moved") or "zone" in e:
                    g.at["hider"] = e["stop"]
                g._hide(why, e["start"], **{k: e[k] for k in ("moved", "zone") if k in e})
            elif kind == "take_spot":
                g.recorded_spot = e["stop"], why, e["auto"]
            elif kind == "ask":
                want = _Any((e.get("photo"), e.get("crop")))
                g.ask(role, e["kind"], str(e.get("size", e["value"])), why)
        if g.phase != "over":
            g.now["seeker"] = g.busy["seeker"] = max(g.busy["seeker"], g.at_elapsed(saved["hunt_seconds"]))
            g.abandon(saved["reason"])
        if g.result() != saved:
            raise ValueError(f"replay mismatch in round {n+1}")
        duel.advance()
    if duel.result() != result:
        raise ValueError("replay mismatch")
    return duel


class _Any:
    """The recorded photo, whichever question object asks for it."""

    def __init__(self, value):
        self.value = value

    def __getitem__(self, _):
        return self.value
