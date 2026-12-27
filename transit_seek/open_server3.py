"""Tools and briefing for rules version 3. Both players get the same tools and swap roles."""
import base64, json, re, threading, time

from .open_game import Illegal, clock
from .open_game2 import CLOSED_SECONDS, DECK, HAND_LIMIT, MOVE_ALONG_M
from .open_game3 import CATCH_M, CROP_MIN, DAY_END, HUNT, LOOK_M, PHOTO_M, PHOTOS_MIN, PLACES_M, START_M, STOP_M, StreetRound
from .open_server import COMMON, I, MatchServer, S, WHY, signature, tool

N = {"type": "number"}
PLACE = {**S, "description": "a stop such as S12, a place such as P34, x,y in metres, or here"}
TOOLS = [
    tool("status", "Your role, clock, position, prices and what has been answered."),
    tool("wait_for_turn", "Block until it is your turn to do something: the hunt starts, a question arrives, or a round ends."),
    tool("find_stops", "Search stops by name, by route, or near a location. x and y are metres east and north.",
         {"name": S, "near": PLACE, "within_m": I, "route": S, "limit": I}),
    tool("find_places", f"Search the street map for named places and streets. Shops, schools and other buildings are only listed within {PLACES_M} m of near. Streets, parks, railways and natural features can be searched for across the city. kind matches words such as cafe, park, school or street.",
         {"name": S, "near": PLACE, "within_m": I, "kind": S, "limit": I}),
    tool("map", "A street map picture centred on a location (default here), 200 to 20000 metres wide. Blue squares are stops.",
         {"centre": PLACE, "width_m": I}),
    # The shared lookups say they are free. Here every lookup takes real time.
    *({**t, "description": t["description"].replace(" Free.", "")} for t in COMMON[2:4]),
    tool("look", f"See up to three real street photos taken around where you stand. The seeker sees those within {LOOK_M} m. The hider sees those within {PHOTO_M} m, which are the ones they could send from there. facing narrows it to cameras pointing N, NE, E and so on. "
         f"skip passes over ones already shown.",
         {"facing": S, "skip": I}),
    tool("walk", "Walk the streets to any location.", {"to": PLACE, "why": WHY}, ["to", "why"]),
    tool("ride", "Wait for and board a trip where you are, and get off at a later stop.", {"trip": S, "to_stop": S, "why": WHY}, ["trip", "to_stop", "why"]),
    tool("wait", "Stay put until a clock time such as 10:35.", {"until": S, "why": WHY}, ["until", "why"]),
    tool("lock_in", "Hider: hide exactly where you stand for the rest of the round.", {"why": WHY}, ["why"]),
    tool("start_thermometer", "Seeker: mark where you stand as the start of a thermometer.", {"why": WHY}, ["why"]),
    tool("ask", "Seeker: ask a question. value is any distance in metres for radar, your request in your own words for photo, and unused for thermometer.",
         {"kind": {"type": "string", "enum": list(StreetRound.kinds)}, "value": S, "why": WHY}, ["kind", "why"]),
    tool("send_photo", f"Hider: answer a photo request with one photo that look has shown or listed. left, top, right and bottom frame it, in percent of the "
         f"picture, and default to all of it. The frame must be at least {CROP_MIN} percent each way.",
         {"photo": S, "left": N, "top": N, "right": N, "bottom": N, "why": WHY}, ["photo", "why"]),
    tool("answer", "Hider: choice is answer to let the truthful radar or thermometer answer go, or veto to spend a veto.",
         {"choice": {"type": "string", "enum": ["answer", "veto"]}, "why": WHY}, ["choice", "why"]),
    tool("cards", "Hider: after a question is answered, keep one of the drawn cards or none, and play one card or none. route is needed for close_route. "
         "discard names a held card to throw away if you would be over the limit.",
         {"keep": {"type": "string", "enum": ["none", *DECK]}, "play": {"type": "string", "enum": ["none", "close_route", "move_along"]},
          "route": S, "discard": {"type": "string", "enum": ["none", *DECK]}, "why": WHY}, ["keep", "why"]),
]
NAMES = {t["name"] for t in TOOLS}


def brief(duel):
    w, k = duel.world, StreetRound.kinds
    rate = duel.rounds[0].rate
    speed = "One real second is one game second." if rate == 1 else f"One real second is {rate:g} game seconds."
    return f"""You are playing hide and seek against one other player, anywhere in a real city, on its real streets and public transport timetable ({w.city.data['date']}).

The game has {duel.count} rounds and you swap roles each round. Each round scores the time the hider stays hidden, plus any bonus minutes they still hold. Whoever has the longer total when all rounds are done wins.

A round: both players start at the same stop. The hider has from 08:00 to 09:00 to go anywhere and lock in, and then stays exactly there. The seeker leaves at 09:00. The hider is caught when the seeker walks within {CATCH_M} m of them or gets off a service that close. Riding past does not count. The round ends when the hider is caught, at {clock(DAY_END)[:5]}, or in the last round once the hider is ahead without counting bonus cards. A round's time with bonuses cannot be more than the {(DAY_END-HUNT)//3600} hours from 09:00 to {clock(DAY_END)[:5]}.

The clock never stops for you. It runs in real time while you think and look things up. {speed} Travel happens on the timetable: a ride, walk or wait returns at once and tells you when it ends, and the clock keeps running while you travel, so you can think on the way. Acting before you arrive skips the clock ahead to your arrival. You can only board a service that leaves after your clock time, within {STOP_M} m of where you are. Walking is 5 km/h along streets and paths.

The hider can hide on any street or path with at least {PHOTOS_MIN} street photos within {PHOTO_M} m, at least {START_M} m from the start. A hider who has not locked in by 09:00 is moved to the nearest place that allows it.

The seeker's questions:
- photo ({k['photo'][0]//60} min, hider draws {k['photo'][1]}): ask in your own words for a photo of something. The hider always sends back a real street photo taken within {PHOTO_M} m of them, framed how they like. If any they could send fits the request, they must send one that fits. If not, they send any other. Each photo can be sent once per round, until all of them have been used, and a photo already sent does not count as one that fits. The seeker sees the picture and nothing else, and is not told whether it fits. A request may only describe what is in the picture. The hider ignores any part of it about where the photo was taken or about signs and writing, and may always frame writing out.
- radar ({k['radar'][0]//60} min, hider draws {k['radar'][1]}): are you within this many metres of me? You choose the distance.
- thermometer ({k['thermometer'][0]//60} min, hider draws {k['thermometer'][1]}): am I closer to you than where I called start_thermometer?
Radar and thermometer share a price that goes up by 5 minutes each time either is used: 5, then 10, then 15. Photo always costs the same. The answer reaches the seeker when the question's time is up. A slow reply from the hider costs the seeker nothing extra. Distances are straight lines, and radar and thermometer answers are always true.

The hider's cards: after each answered question the hider draws the number shown, adds one of them at most to their hand and throws the rest away, then may play one card. The hand limit is {HAND_LIMIT}. The shuffled deck holds {', '.join(f'{n} {c}' for c, n in DECK.items())}.
- bonus5, bonus10, bonus15: add that many minutes to the hider's time if still held when the round ends.
- veto: refuse a question as it arrives. The seeker loses the time and gets no answer, and the hider draws nothing.
- close_route: name any route. The seeker cannot board it for {CLOSED_SECONDS//60} minutes.
- move_along: the seeker's next question must be asked at least {MOVE_ALONG_M} m from where they are now.
The seeker is told about vetoes, closed routes and move_along, and how many cards the hider holds, but not which.

Game tools (? marks optional arguments):
""" + "\n".join(f"- {signature(t)}: {t['description']}" for t in TOOLS) + """
why is one to three sentences on your reasoning, shown in the public replay after the game.

Only the game tools are allowed. Keep playing until you are told the game is over. Do not stop to ask for input. Whenever you have nothing to do, call wait_for_turn. Call it now to begin."""


class DuelServer(MatchServer):
    def __init__(self, duel, max_calls=500, poll=45, tools=TOOLS):
        super().__init__(duel, max_calls, {"A": tools, "B": tools})
        self.duel, self.poll = duel, poll
        self.turn = {"A": threading.Lock(), "B": threading.Lock()}
        self.left = {}

    def _news(self, player):
        """Anything about rounds that have ended since this player last heard."""
        d = self.duel
        with self.lock:
            d.advance()
            done = len(d.rounds)-(0 if d.rounds[-1].phase == "over" else 1)
            new = [d.summary(n) for n in range(d.told[player]+1, done)]
            d.told[player] = done-1
        if not new:
            return {}
        out = {"rounds_ended": new, **d.standing(player)}
        if d.over:
            won = d.winner()
            return {**out, "game_over": "you won" if won == player else "a draw" if won is None else "you lost"}
        return {**out, "your_role_now": d.role(player), "do": "call wait_for_turn"}

    def _wait(self, player):
        until = time.time()+self.poll
        while True:
            r, role = self.duel.rounds[-1], self.duel.role(player)
            with r.cv:
                if role == "hider" and r.phase == "hunt":
                    r.hider_live = True
                    if r.pending:
                        return {"you_are": role, **r._view()}
                elif r.phase == "hiding" and role == "hider":
                    return {"you_are": role, "do": "travel and call lock_in before 09:00", **r.status(role), **self.duel.standing(player)}
                elif r.phase == "hunt" and role == "seeker":
                    return {"you_are": role, "do": "find the hider", **r.status(role), **self.duel.standing(player)}
            if r.phase == "over":
                return {}
            if time.time() > until:
                return {"nothing_yet": True, "you_are": role, "do": "call wait_for_turn again"}
            time.sleep(.05)

    def call(self, player, name, args):
        began, error, images = time.time(), False, []
        with self.turn[player]:
            thought = round(began-self.left[player], 2) if player in self.left else None
            r, role = self.duel.rounds[-1], self.duel.role(player)
            with r.cv:
                r.enter(role)
            try:
                spec = next((t for t in self.tools[player] if t["name"] == name), None)
                if spec is None:
                    raise Illegal("unknown tool")
                schema, only = spec["inputSchema"], re.match(r"(Hider|Seeker):", spec["description"])
                if only and only[1].lower() != role:
                    raise Illegal(f"{name} is for the {only[1].lower()}, and you are the {role} this round")
                if set(args)-set(schema["properties"]) or any(args.get(k) in (None, "") for k in schema["required"]):
                    raise Illegal(f"arguments must match {signature(spec)}; ? marks optional")
                with self.lock:
                    used = sum(c["player"] == player and c["round"] == len(self.duel.rounds) and c["tool"] != "wait_for_turn" for c in self.calls)
                if used >= self.max_calls and name != "wait_for_turn":
                    r.abandon("tool call limit")
                    raise Illegal("tool call limit reached")
                out = self._wait(player) if name == "wait_for_turn" else dict(getattr(r, name)(role, **args))
                images = out.pop("images", [])
            except (ValueError, TypeError) as exc:
                error, out = True, {"error": str(exc)}
            if r.phase != "over" and (role == "seeker") == (r.phase == "hunt"):
                out.setdefault("clock", clock(r.now[role]))
            number = self.duel.rounds.index(r)+1
            out.update(self._news(player))
            shown = [p["photo"] for p in out.get("shown", [])] if isinstance(out.get("shown"), list) else []
            with self.lock:
                self.calls.append({"player": player, "role": role, "round": number, "tool": name, "args": args,
                                   "error": out["error"] if error else None, "clock": out.get("clock"), "thought": thought,
                                   "seconds": round(time.time()-began, 2), "photos": shown})
            with r.cv:
                r.leave(role)
            new = self.duel.rounds[-1]
            if new is not r:
                new.leave(self.duel.role(player))
            self.left[player] = time.time()
        text = json.dumps(out, ensure_ascii=False, separators=(",", ":"))
        return {"content": [{"type": "text", "text": text}]
                + [{"type": "image", "data": base64.b64encode(i).decode(), "mimeType": "image/jpeg"} for i in images], "isError": error}
