"""Tools and briefing for rules version 4. The server itself is the version 3 one."""
from .open_game import clock
from .open_game2 import CLOSED_SECONDS, DECK, MOVE_ALONG_M
from .open_game3 import CATCH_M, DAY_END, HUNT, LOOK_M, STOP_M
from .open_game4 import (ALWAYS, CROP_MIN, DAY_LENGTH, DAYS, PHOTOS, RADARS, SPOT_M, SPOT_PHOTOS, THERMOMETERS, ZONE_M, ZONE_PHOTOS, ZONE_START_M, ZoneRound)
from .open_server import I, S, WHY, signature, tool
from .open_server3 import N, PLACE, TOOLS as TOOLS3, DuelServer

CHANGED = {
    "look": tool("look", f"See real street photos. Seeker: up to three taken within {LOOK_M} m of you. Hider: a sheet of up to 12 small ones from your zone, or from "
                 f"around where you stand while travelling, with where each was taken. near and within_m narrow the sheet to part of the zone, photo shows one of them "
                 f"large, facing keeps cameras pointing N, NE, E and so on, and skip passes over ones already shown.",
                 {"near": PLACE, "within_m": I, "facing": S, "skip": I, "photo": S}),
    "lock_in": tool("lock_in", "Hider: make the stop where you stand the middle of your zone for the rest of the round.", {"why": WHY}, ["why"]),
    "ask": tool("ask", "Seeker: ask a question from the menu. value is the photo subject or the distance.",
                {"kind": {"type": "string", "enum": list(ZoneRound.kinds)}, "value": S, "why": WHY}, ["kind", "value", "why"]),
    "send_photo": tool("send_photo", f"Hider: answer a photo request with a photo look has listed. left, top, right and bottom frame it, in percent of the "
                       f"picture, and default to all of it. The frame must be at least {CROP_MIN} percent each way.",
                       {"photo": S, "left": N, "top": N, "right": N, "bottom": N, "why": WHY}, ["photo", "why"]),
    "answer": tool("answer", "Hider: answer lets the truthful radar or thermometer answer go. none says you have no photo of what was asked for. veto spends a veto.",
                   {"choice": {"type": "string", "enum": ["answer", "none", "veto"]}, "why": WHY}, ["choice", "why"]),
}
TOOLS = [CHANGED.get(t["name"], t) for t in TOOLS3]
TOOLS.insert(next(i for i, t in enumerate(TOOLS) if t["name"] == "lock_in")+1,
             tool("take_spot", "Hider: when the seeker enters your zone, choose the exact place you hide.", {"to": PLACE, "why": WHY}, ["to", "why"]))


def brief(duel):
    w, k = duel.world, ZoneRound.kinds
    rate = duel.rounds[0].rate
    speed = "One real second is one game second." if rate == 1 else f"One real second is {rate:g} game seconds."
    morning, evening = clock(HUNT)[:5], clock(DAY_END)[:5]
    metres = lambda values: ", ".join(f"{v} m" for v in values)
    return f"""You are playing hide and seek against one other player, anywhere in a real city, on its real streets and public transport timetable ({w.city.data['date']}).

The game has {duel.count} rounds and you swap roles each round. Each round scores the time the hider stays hidden, plus any bonus minutes they still hold when found. Whoever has the longer total when all rounds are done wins.

A round: both players start at the same stop, drawn at random for the game. The hider has from 08:00 to {morning} to travel to a stop and lock it in as the middle of their zone, which reaches {ZONE_M} m in every direction. The seeker leaves at {morning}. Until the seeker arrives, the hider counts as being anywhere in the zone. The moment the seeker is on foot in the zone, by walking in or getting off there, the hider chooses one exact spot in it and stays there for the rest of the round. The seeker is not told that this has happened. The hider is caught when the seeker then walks within {CATCH_M} m of that spot or gets off a service that close. Riding through the zone does not count.

A round goes on until the hider is caught. The clock stops at {evening} and carries on at {morning} the next morning with everyone where they were, on the same timetable. Nothing can be started that would finish after {evening}. The last round also ends once the hider has been hidden long enough to win the game without counting bonus cards. To limit cost, any round stops after {DAYS} days of {DAY_LENGTH//3600} hours, and then bonus cards do not count.

The clock never stops for thinking. It runs in real time while you think and look things up. {speed} Travel happens on the timetable: a ride, walk or wait returns at once and tells you when it ends, and the clock keeps running while you travel, so you can think on the way. Acting before you arrive skips the clock ahead to your arrival. You can only board a service that leaves after your clock time, within {STOP_M} m of where you are. Walking is 5 km/h along streets and paths.

The zone's stop must be at least {ZONE_START_M} m from the start, and the zone must hold at least {ZONE_PHOTOS} clearly different street photos. Most do. A hider who has not locked in by {morning} gets the nearest stop that qualifies. The exact spot can be on any street or path in the zone with {SPOT_PHOTOS} of those photos within {SPOT_M} m.

The seeker's questions. They take no time on the clock:
- photo (hider draws {k['photo'][1]} card): a real street photo of one subject from this list.
""" + "\n".join(f"    {name}: {text}" for name, text in PHOTOS.items()) + f"""
  The hider picks which photo to send, from anywhere in the zone, or from within {SPOT_M} m of their exact spot once they have taken one. It must honestly show the subject as asked, but it need not be a helpful picture of it, and the hider frames it. Each photo can be sent once per round. For {', '.join(ALWAYS)}, the hider must send the one that fits best in their judgement until they have taken an exact spot. For the other subjects, and for every subject once they have taken a spot, a hider with no such photo left to send answers none. That must be true, and they must have looked at every photo they could send first. The seeker sees the picture and nothing else.
- radar (hider draws {k['radar'][1]} cards): are you within this distance of me? {metres(RADARS)}.
- thermometer (hider draws {k['thermometer'][1]} cards): am I closer to you than where I called start_thermometer? Choose {metres(THERMOMETERS)}, and be at least that far from where it started.
Radar and thermometer answers are always true. They measure straight lines to the middle of the zone, or to the exact spot once the hider has taken one.
Every subject and every distance is its own question, and each is answered once a round. A vetoed question can be asked again: the second time the hider makes the draw above twice, the third time three times, and so on. The clock waits while the hider replies.

The hider's cards: for each draw, the hider sees the number of cards shown above, may add one of them to their hand and throws the rest away, then may play one card from their hand. The hand limit is {ZoneRound.hand_limit}. The shuffled deck holds {', '.join(f'{n} {c}' for c, n in DECK.items())}.
- bonus5, bonus10, bonus15: add that many minutes to the hider's time if still held when they are found.
- veto: refuse a question as it arrives. The seeker gets no answer. The hider draws nothing for it.
- close_route: name any route. The seeker cannot board it for {CLOSED_SECONDS//60} minutes.
- move_along: the seeker's next question must be asked at least {MOVE_ALONG_M} m from where they are now.
The seeker is told about vetoes, closed routes and move_along, and how many cards the hider holds, but not which.

Game tools (? marks optional arguments):
""" + "\n".join(f"- {signature(t)}: {t['description']}" for t in TOOLS) + """
why is one to three sentences on your reasoning, shown in the public replay after the game.

Only the game tools are allowed. Keep playing until you are told the game is over. Do not stop to ask for input. Whenever you have nothing to do, call wait_for_turn. Call it now to begin."""


def serve(duel, **options):
    return DuelServer(duel, tools=TOOLS, **options)
