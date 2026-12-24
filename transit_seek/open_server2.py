"""Tools and briefing for rules version 2. Players get the rules and nothing about how to use them well."""
from .open_game import CATCH_M, clock
from .open_game2 import CLOSED_SECONDS, DECK, HAND_LIMIT, MOVE_ALONG_M, QUESTIONS, RADARS, STATION_M, THERMOMETER_M, WINDOW
from .open_server import COMMON, MOVES, S, WHY, signature, tool

TOOLS = {
    "seeker": COMMON + MOVES + [
        tool("start_thermometer", "Mark where you stand as the start of a thermometer. Free. Starting again moves the mark.", {"why": WHY}, ["why"]),
        tool("ask", "Ask the hider a question from where you now stand. value is a distance for radar, a station for reach, and unused otherwise.",
             {"kind": {"type": "string", "enum": list(QUESTIONS)}, "value": S, "why": WHY}, ["kind", "why"])],
    "hider": COMMON + MOVES + [
        tool("lock_in", "Hide at your current stop for the rest of the game.", {"why": WHY}, ["why"]),
        tool("wait_for_question", "Block until you have something to decide or the game ends."),
        tool("answer", "Decide what happens to a question. choice is 'answer' to give the truthful answer, 'veto' to spend a veto, "
             "or, for a clue, the id of the trip whose departure minute you reveal.", {"choice": S, "why": WHY}, ["choice", "why"]),
        tool("cards", "After a question is answered, keep one of the drawn cards or none, and play one card or none. "
             "route is needed for close_route. discard names a held card to throw away if you would be over the limit.",
             {"keep": {"type": "string", "enum": ["none", *DECK]}, "play": {"type": "string", "enum": ["none", "close_route", "move_along"]},
              "route": S, "discard": {"type": "string", "enum": ["none", *DECK]}, "why": WHY}, ["keep", "play", "why"])],
}

cost = lambda k: f"{QUESTIONS[k][0]//60} min, hider draws {QUESTIONS[k][1]}"


def rules(stations):
    return f"""You are playing hide and seek across the Auckland isthmus on its real public transport timetable (Friday 18 December 2026).

Both players start at the same stop. The hider has 08:00 to 09:00 to travel, then stays at one stop. The seeker leaves at 09:00 and has until 14:00 to arrive, on foot or by getting off a service, within {CATCH_M} m of the hider. Passing through on a vehicle does not count.

Travel follows the timetable. Walking is 5 km/h over 1.25 times the straight-line distance. Looking things up costs no game time. Actions do.

The seeker's questions:
- radar ({cost('radar')}): are you within {', '.join(map(str, RADARS[:-1]))} or {RADARS[-1]} m of me? Each distance can be answered once per game.
- thermometer ({cost('thermometer')}): am I closer to you than where I started this thermometer? Call start_thermometer first, then ask from a stop at least {THERMOMETER_M} m away from there in a straight line.
- station ({cost('station')}): of the train stations within {STATION_M//1000} km of me, which is nearest to you? The answer is "out of range" if you are more than {STATION_M//1000} km from me. Once from each stop.
- reach ({cost('reach')}): if you left now, could you be at this train station within {WINDOW//60} minutes by any mix of services and walking? Each station can be answered once per game.
- clue ({cost('clue')}): the hider picks one service leaving their stop in the next {WINDOW//60} minutes and reveals only its departure minute, such as 10:17. Answered once per game.
Each time a kind is used again its time goes up by the first price: a 5 minute question costs 5, then 10, then 15. "Now" is when the answer arrives, after that time has passed. Distances are straight lines. Answers are always truthful.

The hider's cards: after each answered question the hider draws the number shown, adds one of them at most to their hand and throws the rest away, then may play one card from their hand. The hand limit is {HAND_LIMIT}. The deck is shuffled and holds {', '.join(f'{n} {c}' for c, n in DECK.items())}.
- bonus5, bonus10, bonus15: add that many minutes to the hider's score if still held when the game ends.
- veto: refuse a question as it arrives. The seeker loses the time and gets no answer, and the hider draws nothing. The seeker may ask it again at the next price.
- close_route: name a route. The seeker cannot board it for {CLOSED_SECONDS//60} minutes.
- move_along: the seeker's next question must be asked at least {MOVE_ALONG_M} m from where they are now.
The seeker is told about vetoes, closed routes and move_along, and how many cards the hider holds, but not which.

Final score is the seeker's hunting time, or the full five hours if they fail, plus the bonus minutes the hider still holds. The hider wants it high and the seeker wants it low.

Train stations: {', '.join(stations)}.

Only the game tools are allowed. Keep playing until the game is over. Do not stop to ask for input."""


def manual(role):
    return "\n\nGame tools (? marks optional arguments):\n" + "\n".join(
        f"- {signature(t)}: {t['description']}" for t in TOOLS[role]) + (
        "\nwhy is one to three sentences on your reasoning, shown in the public replay after the game. "
        "Stops are ids such as S12 and trips are ids such as T34.")


def brief(role, game):
    text = rules(sorted(game.q.stations)) + manual(role)
    if role == "seeker":
        return text + f"\n\nYou are the SEEKER. It is {clock(game.hunt_start)[:5]}. The hider is hidden."
    loop = "call wait_for_question and then answer or cards as it tells you, over and over, until told the game is over."
    if game.target is None:
        return text + f"\n\nYou are the HIDER. It is {clock(game.start)[:5]}. Travel, call lock_in before {clock(game.hunt_start)[:5]}, then {loop}"
    return text + (f"\n\nYou are the HIDER. You have already travelled and locked in at {game.city.stops[game.target]['name']} "
                   f"(S{game.target}). Now {loop}")
