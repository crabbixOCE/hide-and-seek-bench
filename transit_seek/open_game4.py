"""Rules version 4: hide in a zone, answer from a set menu, and hunt until the hider is found.

The hider picks a stop and may be anywhere within 500 m of it, so any photo in that zone can
answer a request. They fix an exact spot only when the seeker arrives in the zone. Questions
come from a menu and each is answered once, so where to ask it matters. They take no time and
cost the seeker the cards the hider draws. There is no end of the day to hide behind: the
clock stops at night and the hunt goes on in the morning. Every game starts somewhere new.
"""
import math
import random
import zlib
from collections import Counter
from concurrent.futures import ThreadPoolExecutor

from .open_game import Illegal, clock
from .open_game2 import VETO, CardGame
from .open_game3 import COMPASS, DAY_END, HUNT, StreetRound, replay as replay_rounds
from .photos import Unavailable, picture, sheet

FORMAT = "transit-seek-open-v4"
DAY = 86400
DAY_LENGTH = DAY_END-HUNT
DAYS = 3                    # a stop on cost, not a rule to play for. No bonus counts if it is reached
ZONE_M = 500
ZONE_START_M = 1500         # the zone must be this far from the start
ZONE_PHOTOS = 20            # different photos a zone needs
SPOT_M = 100                # once the spot is fixed, photos come from this close to it
SPOT_PHOTOS = 3
CROP_MIN = 75               # percent each way. At 50 a hider asked for the widest road sent plain asphalt
SHEET = 12
NONE = "none"
RADARS = (500, 1000, 2500, 5000, 10000)
THERMOMETERS = (1000, 3000)
PHOTOS = {
    "tallest": "the tallest building or structure",
    "road": "the widest road",
    "steepest": "the steepest street",
    "tree": "the biggest tree",
    "view": "the view that reaches furthest",
    "home": "a typical home for the area",
    "water": "the sea, a creek, a pond or any other water",
    "shops": "a row of shops",
    "rail": "railway tracks or a station",
    "green": "a park, field or sports ground",
    "worship": "a place of worship",
    "industry": "a factory, a warehouse or a building site",
}
ALWAYS = ("tallest", "road", "steepest", "tree", "view", "home")     # every zone has one of these, so none is an answer only from a fixed spot
# The photo service gives one photo per drive for each search, so a zone takes many small searches.
CIRCLES = [(x, y) for a in range(-5, 6) for b in range(-5, 6) for x, y in [(150*(a+b/2), 150*b*3**.5/2)] if math.hypot(x, y) <= 470]
CIRCLE_M = 90


def gallery(world, spot):
    """Every clearly different photo within a zone's reach of a street spot."""
    cache = world.__dict__.setdefault("galleries", {})
    if spot not in cache:
        streets, (cx, cy) = world.streets, world.streets.xy[spot]
        with ThreadPoolExecutor(8) as pool:
            found = {p["id"]: p for ps in pool.map(lambda c: world.photos.near(*streets.latlon(cx+c[0], cy+c[1]), CIRCLE_M), CIRCLES) for p in ps}
        kept = []
        for p in sorted(found.values(), key=lambda p: (zlib.crc32(p["id"].encode()), p["id"])):
            x, y = streets.project(p["lat"], p["lon"])
            turned = lambda k: None not in (p["faces"], k["faces"]) and abs((p["faces"]-k["faces"]+180) % 360-180) > 60
            if math.hypot(x-cx, y-cy) <= ZONE_M and all(math.hypot(x-k["x"], y-k["y"]) > 40 or turned(k) for k in kept):
                kept.append({**p, "x": round(x), "y": round(y)})
        cache[spot] = kept
    return cache[spot]


class ZoneRound(StreetRound):
    """One round. target is the middle of the zone until the hider takes an exact spot."""
    format = FORMAT
    kinds = {"radar": (0, 2), "thermometer": (0, 2), "photo": (0, 1)}        # seconds, cards drawn
    hand_limit = 6

    def __init__(self, world, *, must_last=None, **options):
        super().__init__(world, must_last=must_last, bonus_capped=False, **options)
        self.deadline = self.at_elapsed(min(must_last or math.inf, DAYS*DAY_LENGTH))
        self.zone = None                # the street spot at the zone's stop
        self.fixed = False              # whether the hider has taken an exact spot
        self.recorded_spot = None       # the choice to repeat in a replay
        self.viewed = set()             # photos the hider has been shown
        self.asked = Counter()          # (kind, choice): times asked, vetoed or not

    @staticmethod
    def setup(world, seed, pair):
        """Both rounds of a pair start from the same stop, drawn from the whole city."""
        return {"start_stop": random.Random(f"{seed}/{pair}/start").randrange(len(world.city.stops))}

    # ---- the clock stops at night ----
    def elapsed(self, t):
        return t//DAY*DAY_LENGTH + t % DAY-HUNT

    def at_elapsed(self, seconds):
        days = max(0, math.ceil(seconds/DAY_LENGTH)-1)
        return days*DAY+HUNT+seconds-days*DAY_LENGTH

    def _expire(self, role):
        if role == "seeker" and self.phase == "hunt":
            for times in (self.now, self.busy):
                while times[role] % DAY >= DAY_END and times[role] < self.deadline:
                    times[role] += DAY-DAY_LENGTH
        super()._expire(role)

    def _check_today(self, end):
        tonight = max(self.now["seeker"], self.busy["seeker"])//DAY*DAY+DAY_END
        if self.phase == "hunt" and end > tonight and self.deadline > tonight:
            raise Illegal(f"that would finish at {clock(end)}, after the day stops at {clock(DAY_END)[:5]}. "
                          f"Wait until {clock(DAY_END)[:5]} and it is {clock(HUNT)[:5]} the next morning")

    def _timeout(self):
        return "stopped" if self.deadline >= self.at_elapsed(DAYS*DAY_LENGTH) else "outlasted"

    # ---- the zone ----
    def _in_zone(self, spot):
        return math.dist(self.streets.xy[spot], self.streets.xy[self.zone]) <= ZONE_M

    def _can_zone(self, spot):
        return math.dist(self.streets.xy[spot], self.streets.xy[self.hub_spot]) >= ZONE_START_M and len(gallery(self.world, spot)) >= ZONE_PHOTOS and bool(self._spots(spot))

    def _spots(self, zone):
        """Street spots next to a zone's photos where the hider could settle."""
        xy, found = self.streets.xy, gallery(self.world, zone)
        near = {self.streets.nearest(p["x"], p["y"]) for p in found}
        return [s for s in sorted(near) if math.dist(xy[s], xy[zone]) <= ZONE_M
                and sum(math.hypot(p["x"]-xy[s][0], p["y"]-xy[s][1]) <= SPOT_M for p in found) >= SPOT_PHOTOS]

    def _nearest_hide(self, spot):
        x, y = self.streets.xy[spot]
        for s in sorted(range(len(self.city.stops)), key=lambda s: math.hypot(self.city.stops[s]["x"]-x, self.city.stops[s]["y"]-y)):
            try:
                if self._can_zone(self.world.stop_spot[s]):
                    return self.world.stop_spot[s]
            except Unavailable:
                pass
        return spot

    def _hide(self, why, at, **data):
        self.zone = self.at["hider"]
        data.setdefault("zone", (self.stops_at(self.zone) or [None])[0])
        super()._hide(why, at, **data)

    def lock_in(self, role, why=""):
        with self.cv:
            before = self._begin(role)
            stops = self.stops_at(self.at[role])
            if not stops:
                raise Illegal("stand at the stop you want in the middle of your zone")
            spot = self.world.stop_spot[stops[0]]
            if math.dist(self.streets.xy[spot], self.streets.xy[self.hub_spot]) < ZONE_START_M:
                raise Illegal(f"the zone must be centred at least {ZONE_START_M} m from the start")
            if not self._can_zone(spot):
                raise Illegal(f"a zone needs {ZONE_PHOTOS} different street photos, {SPOT_PHOTOS} of them within {SPOT_M} m of one place. "
                              f"This one has {len(gallery(self.world, spot))} in all")
            self.at[role] = spot
            self._hide(why, before, zone=stops[0])
            return {"zone_centre": self.spot(spot), "zone_metres": ZONE_M, "hunt_starts": clock(self.hunt_start), "do": "call wait_for_turn"}

    def _caught(self, spot):
        return self.fixed and super()._caught(spot)

    def _approach(self, path, before):
        """The seeker is about to be on foot inside the zone, so the hider has to settle."""
        inside = None if self.fixed else next((t for s, t in path if self._in_zone(s)), None)
        if inside is None or before+inside > self.deadline:
            return
        when = before+math.ceil(inside)
        if self.recorded_spot:
            spot, why, auto = self.recorded_spot
        else:
            self.choice = None
            self.pending = {"stage": "spot", "time": when}
            self._hear_hider()
            spot, why, auto = self.choice
        self.target = self.at["hider"] = spot
        self.fixed = True
        self.events.append(dict(role="hider", type="take_spot", start=when, end=when, stop=spot, why=why, auto=auto))

    def _photos_from(self, spot):
        x, y = self.streets.xy[spot]
        return [p for p in gallery(self.world, self.zone) if math.hypot(p["x"]-x, p["y"]-y) <= SPOT_M]

    def _loadable(self, spot):
        """How many of a spot's photos really arrive, counting no further than needed."""
        count = 0
        for p in self._photos_from(spot):
            try:
                self.world.photos.image(p)
                count += 1
            except Unavailable:
                pass
            if count == SPOT_PHOTOS:
                break
        return count

    def take_spot(self, role, to, why=""):
        with self.cv:
            if not self.pending or self.pending["stage"] != "spot":
                raise Illegal("you take a spot when the seeker enters your zone")
            spot = self.streets.nearest(*self.locate(role, to))
            if not self._in_zone(spot):
                raise Illegal(f"that is more than {ZONE_M} m from the middle of your zone")
            found = self._loadable(spot)
            if found < SPOT_PHOTOS:
                raise Illegal(f"a spot needs {SPOT_PHOTOS} of your photos within {SPOT_M} m, and there are {found}")
            self.choice, self.pending = (spot, str(why)[:600], False), None
            self.cv.notify_all()
            return {"hidden_at": self.spot(spot), "do": "call wait_for_turn"}

    def _default(self):
        if self.pending and self.pending["stage"] == "spot":
            xy = self.streets.xy
            spots = sorted(self._spots(self.zone), key=lambda s: -math.dist(xy[s], xy[self.zone]))
            self.choice, self.pending = (spots[0] if spots else self.zone, "No reply in time.", True), None
        super()._default()

    # ---- photos ----
    def _sendable_now(self):
        used = {e.get("photo") for e in self.events} | getattr(self.world.photos, "dead", set())
        return {p["id"]: p for p in (self._photos_from(self.target) if self.fixed else gallery(self.world, self.zone)) if p["id"] not in used}

    def look(self, role, near="", within_m=ZONE_M, facing="", skip=0, photo=""):
        """The seeker sees what is around them. The hider sees a sheet of small photos from the zone, or one of them large."""
        if role == "seeker":
            if near or photo:
                raise Illegal("near and photo are for the hider")
            return super().look(role, facing, skip)
        if self.phase == "hiding":
            if self.busy[role] > self.now[role]:        # look around only once you arrive
                self.now[role] = self.busy[role]
                self._expire(role)
            found = gallery(self.world, self.at[role])
        else:
            found = list(self._sendable_now().values())
        if photo:
            p = next((p for p in found if p["id"] == photo), None)
            if p is None:
                raise Illegal("that photo is not one you can use")
            self.viewed.add(photo)
            return {"shown": [self._label(p)], "images": [picture(self.world.photos.image(p), 900)]}
        x, y = self.locate(role, near) if near else self.streets.xy[self.at[role]]
        found = [p for p in found if math.hypot(p["x"]-x, p["y"]-y) <= within_m]
        if facing:
            if str(facing).upper() not in COMPASS:
                raise Illegal(f"facing: {', '.join(COMPASS)}")
            want = COMPASS.index(str(facing).upper())*45
            found = [p for p in found if p["faces"] is not None and abs((p["faces"]-want+180) % 360-180) <= 45]
        page = found[max(0, int(skip)):][:SHEET]

        def load(p):
            try:
                return self.world.photos.image(p)
            except Unavailable:
                return None
        with ThreadPoolExecutor(6) as pool:
            raws = list(pool.map(load, page))
        ok = [(p, raw) for p, raw in zip(page, raws) if raw]
        self.viewed.update(p["id"] for p, _ in ok)
        return {"photos_here": len(found), "shown": [self._label(p) for p, _ in ok], "next_skip": int(skip)+len(page) if int(skip)+len(page) < len(found) else None,
                "images": [sheet([raw for _, raw in ok], [p["id"] for p, _ in ok])] if ok else []}

    def _label(self, p):
        return {"photo": p["id"], "x": p["x"], "y": p["y"], "camera_faces": None if p["faces"] is None else COMPASS[round(p["faces"]/45) % 8], "taken": p["taken"]}

    def send_photo(self, role, photo, left=0, top=0, right=100, bottom=100, why=""):
        with self.cv:
            self._need("answer", photo=True)
            able = self._sendable_now()
            if photo not in able:
                raise Illegal("send a photo that look lists now. Each can be sent once")
            crop = [max(0, min(100, float(v))) for v in (left, top, right, bottom)]
            if crop[2]-crop[0] < CROP_MIN or crop[3]-crop[1] < CROP_MIN:
                raise Illegal(f"the frame must cover at least {CROP_MIN} percent each way")
            self.world.photos.image(able[photo])
            self.sent[photo] = able[photo]
            self._settle("send", why, photo=photo, crop=crop)
            return self._next()

    # ---- questions ----
    def price(self, kind, value=None):
        return self.kinds[kind][0]

    def _menu(self):
        return {"photo": PHOTOS, "radar": RADARS, "thermometer": THERMOMETERS}

    def _prices(self):
        return {"questions_left_and_cards_hider_draws": {
            kind: {str(v): self.kinds[kind][1]*(self.asked[kind, v]+1) for v in values if (kind, v) not in self.done} for kind, values in self._menu().items()}}

    @property
    def done(self):
        """Questions that have had an answer. A vetoed one can be asked again."""
        return {(e["kind"], e.get("size", e["value"])) for e in self.events if e["type"] == "ask" and e.get("answer") not in (None, VETO)}

    def _open(self, kind, value):
        if (kind, value) in self.done:
            raise Illegal("that question has been answered, and each is answered once a round")

    def _parse(self, kind, value, here):
        if kind == "photo":
            value = str(value or "").strip().lower()
            if value not in PHOTOS:
                raise Illegal(f"photo value: {', '.join(PHOTOS)}")
            self._open(kind, value)
            return value, None, {}
        values = self._menu()[kind]
        if str(value).strip() not in map(str, values):
            raise Illegal(f"{kind} value: {', '.join(map(str, values))}")
        value = int(value)
        self._open(kind, value)
        if kind == "radar":
            return super()._parse(kind, value, here)
        mark, truth, _ = super()._parse(kind, value, here)
        moved = math.dist(self.streets.xy[here], self.streets.xy[mark])
        if moved < value:
            raise Illegal(f"you are {moved:.0f} m from where you started the thermometer, and this one needs {value} m")
        return mark, truth, {"size": value}

    def ask(self, role, kind, value="", why=""):
        with self.cv:
            out = super().ask(role, kind, value, why)
            if out.get("answer") == NONE:
                out["answer"] = "The hider has no photo of that to send."
            return out

    def _log(self, role, action, before, why, **data):
        super()._log(role, action, before, why, **data)
        if action == "ask" and not data.get("incomplete"):      # a veto counts too, so asking again pays the hider more
            self.asked[data["kind"], data.get("size", data["value"])] += 1

    def _nth(self, event):
        return self.asked[event["kind"], event.get("size", event["value"])]

    # ---- hider's replies ----
    def _settle(self, choice, why="", auto=False, photo=None, crop=None):
        event = self.pending["event"]
        if event["kind"] == "photo" and choice == NONE:
            self.pending["truth"] = NONE
            CardGame._settle(self, "answer", why or "No reason given.", auto)
            self.events[-1]["choice"] = NONE
        else:
            super()._settle(choice, why, auto, photo, crop)
        if self.pending:
            self.pending["left"] = self._nth(event)-1           # the nth time of asking pays the hider n times

    def _deal(self, keep, play, route, discard, why, auto=False):
        event, left = self.pending["event"], self.pending["left"]
        super()._deal(keep, play, route, discard, why, auto)
        if left:
            self.pending = {"stage": "cards", "event": event, "drawn": self._draw(self.kinds[event["kind"]][1]), "left": left-1}

    def _must_send(self, event):
        return event["value"] in ALWAYS and not self.fixed

    def _next(self):
        return self._view() if self.pending else {"hand": list(self.hand), "bonus_minutes_held": self.bonus()//60, **self._limits(), "do": "call wait_for_turn"}

    def answer(self, role, choice, why=""):
        with self.cv:
            self._need("answer")
            choice, event = str(choice).strip().lower(), self.pending["event"]
            if event["kind"] == "photo" and choice != VETO:
                if choice != NONE:
                    raise Illegal("call send_photo, or answer with none or veto")
                if self._must_send(event):
                    raise Illegal(f"every zone has {PHOTOS[event['value']]}, so send a photo")
                unseen = len(set(self._sendable_now())-self.viewed)
                if unseen:
                    raise Illegal(f"there are {unseen} photos you could send and have not looked at yet")
            self._settle(choice, why)
            return self._next()

    def cards(self, role, keep="none", play="none", route="", discard="none", why=""):
        with self.cv:
            self._need("cards")
            self._deal(keep or "none", play or "none", str(route or "").strip(), discard or "none", why)
            return self._next()

    def _view(self):
        p = self.pending
        if p["stage"] == "spot":
            return {"stage": "spot", "time": clock(p["time"]), "zone_centre": self.spot(self.zone), "hand": list(self.hand),
                    "do": "the seeker is in your zone. Call take_spot"}
        out = super()._view()
        if p["event"]["kind"] == "photo":
            out["value"] = PHOTOS[p["event"]["value"]]
            if p["stage"] == "answer":
                out["do"] = "use look to see what you could send, then call send_photo. Or call answer with " + (
                    "veto" if self._must_send(p["event"]) else "none or veto")
        out["times_asked"] = self._nth(p["event"])
        if p["stage"] == "cards":
            out["draws_after_this"] = p["left"]
        return out

    # ---- state ----
    def status(self, role):
        with self.cv:
            out = super().status(role)
            out.pop("round_ends_at")
            if self.must_last:
                out["hider_wins_the_game_at"] = clock(self.deadline)
            if role == "hider" and self.zone is not None:
                out.update(zone_centre=self.spot(self.zone), spot_taken=self.spot(self.target) if self.fixed else None)
            return out

    def result(self):
        hunt, bonus = self.elapsed(self.now["seeker"]), self.bonus()
        return {"target": self.target, "target_xy": None if self.target is None else [round(v) for v in self.streets.xy[self.target]], "zone": self.zone,
                "reason": self.reason, "hunt_seconds": hunt, "bonus_seconds": bonus, "score_seconds": hunt+(0 if self.reason == "stopped" else bonus),
                "questions": sum(e["type"] == "ask" and not e.get("incomplete") for e in self.events),
                "rules": {"start_stop": self.hub, "deck_seed": self.deck_seed, "must_last": self.must_last, "rate": self.rate}, "events": self.events}


def replay(world, result):
    return replay_rounds(world, result, ZoneRound)
