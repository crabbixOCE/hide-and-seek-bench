"""Bundle version 2 matches into one self-contained replay page (docs/open.html).

The first set of games used version 1 of the rules. Their page is kept as docs/open-v1.html.
"""
import argparse, json, sys
from pathlib import Path
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from experiments.open.results import games as selected_games, HERE
from experiments.open.run import replay
from transit_seek.city import City
from transit_seek.open_game import CATCH_M
from transit_seek.open_game2 import BONUS, CLOSED_SECONDS, FORMAT, MOVE_ALONG_M, STATION_M, Questions


def ride_path(city, e):
    """The stops a ride passed through."""
    calls = city.trips[int(e["trip"][1:])][2]
    i = next(i for i, c in enumerate(calls) if c[0] == e["origin"] and c[2] == e["depart"])
    j = next((j for j in range(i+1, len(calls)) if calls[j][0] == e["to"] and calls[j][4]), i)
    return [c[0] for c in calls[i:j+1]]


def closure_cost(q, g, k):
    """Minutes the closure in event k added to the quickest trip from the seeker to the hider."""
    e, shut = g["events"][k], {}
    for old in g["events"][:k]:
        if old["type"] == "cards" and old["route"]:
            shut[old["route"]] = old["start"]+CLOSED_SECONDS
    best = lambda closed: q.routes.arrivals(e["stop"], e["start"], g["rules"]["deadline"], closed, g["target"])[0].get(g["target"])
    before, after = best(shut), best({**shut, e["route"]: e["start"]+CLOSED_SECONDS})
    return None if before is None or after is None else round((after-before)/60)


def annotate(q, g):
    """Add what viewers see and players did not: stops ruled out, and what each card did."""
    city, events = q.city, g["events"]
    left = {s for s in range(len(city.stops)) if city.distance(s, g["hub"]) > CATCH_M}
    for k, e in enumerate(events):
        before = left
        if e["type"] == "ask" and not e.get("incomplete"):
            left = q.fits(e, left)
        elif e["role"] == "seeker" and e.get("to") is not None and not e.get("incomplete"):
            caught = g["caught"] and k == len(events)-1
            left = {s for s in left if (city.distance(s, e["to"]) <= CATCH_M) == caught}
        if g["target"] not in left:
            raise ValueError("the true stop was ruled out")
        if before != left:
            e["cut"] = sorted(before-left)
        if e["type"] == "ride":
            e["path"] = ride_path(city, e)
        if e["type"] == "reply" and e["choice"].startswith("T"):
            e["shown"] = city.trips[int(e["choice"][1:])][:2]
        if e["type"] == "cards" and e["play"] == "close_route":
            e["cost"] = closure_cost(q, g, k)
            e["line"] = [c[0] for c in max((t[2] for t in city.trips if t[0] == e["route"]), key=len)]
        if e["type"] == "cards" and e["play"] == "move_along":
            later = next((n for n in events[k+1:] if n["type"] == "ask"), None)
            if later:
                e["next"] = [round((later["start"]-e["start"])/60), round(city.distance(later["stop"], e["stop"])/1000, 1)]
    return g


if __name__ == "__main__":
    p = argparse.ArgumentParser(); p.add_argument("--set", required=True); a = p.parse_args()
    q = Questions(City.load(ROOT / "datasets/auckland_city.json.gz"))
    games = []
    for name, _ in selected_games(a.set):
        g = json.loads((HERE / "matches" / name / "game.json").read_text())
        if g["format"] != FORMAT:
            p.error(f"{name} was not played under version 2 of the rules")
        replay(q.city, g, q)
        annotate(q, g)
        games.append({"name": name, **{k: g[k] for k in ("seeker", "hider", "reason", "caught", "hunt_seconds", "bonus_seconds",
                      "score_seconds", "questions", "target", "hub", "rules", "events")}})
    if not games:
        p.error("no valid matches for this set")
    data = {"catch_m": CATCH_M, "station_m": STATION_M, "away_m": MOVE_ALONG_M, "bonus": BONUS,
            "stops": [[s["name"], s["x"], s["y"]] for s in q.city.stops], "games": games}
    html = (ROOT / "scripts/open_replay.html").read_text()
    raw = json.dumps(data, separators=(",", ":"), ensure_ascii=False).replace("</", "<\\/")
    (ROOT / "docs/open.html").write_text(html.replace("/*DATA*/null", raw))
    print(len(games), "matches,", (ROOT / "docs/open.html").stat().st_size, "bytes")
