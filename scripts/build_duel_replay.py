"""Bundle version 3 games into one self-contained replay page (docs/duels.html).

python3 scripts/build_duel_replay.py v3-game-2 v3-game-1
"""
import argparse, base64, json, math, re, sys
from pathlib import Path
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from experiments.open.duel import GAMES, check, world
from transit_seek.open_game3 import HUNT
from transit_seek.street_map import WIDE


def view(w, folder, game, saved, number):
    s, city, xy = w.streets, w.city, lambda i: [round(v) for v in w.streets.xy[i]]
    r = saved["rounds"][number]
    a, b = saved["players"]["A"], saved["players"]["B"]

    def name(spot):
        x, y = s.xy[spot]
        streets = sorted(s.names.get(spot, ()))
        near = min((p for p in w.places if p[1] != "street"), key=lambda p: math.hypot(p[2]-x, p[3]-y))
        return streets[0] if streets else f"near {near[0]}"
    events, thought, last = [], 0, HUNT
    for i, e in enumerate(r["events"]):
        out = {k: e[k] for k in ("role", "type", "start", "end", "why", "kind", "value", "answer", "incomplete", "drawn", "keep", "play", "route",
                                 "discard", "hand", "choice", "metres") if e.get(k) is not None}
        if e["role"] == "seeker":
            thought += max(0, e["start"]-last)
            last = max(last, e["end"])
        out["thought"] = thought
        if e.get("stop") is not None:
            out["xy"], out["name"] = xy(e["stop"]), name(e["stop"])
        if e.get("kind") == "thermometer":
            out["mark"], out["name"] = xy(e["value"]), name(e["value"])
        if e["type"] == "ride":
            calls = city.trips[int(e["trip"][1:])][2]
            k = next(k for k, c in enumerate(calls) if c[0] == e["board"] and c[2] == e["depart"])
            j = next(j for j in range(k+1, len(calls)) if calls[j][0] == e["alight"] and calls[j][4])
            out.update(path=[[city.stops[c[0]]["x"], city.stops[c[0]]["y"]] for c in calls[k:j+1]],
                       **{"from": city.stops[e["board"]]["name"], "name": city.stops[e["alight"]]["name"]})
        if e["type"] == "walk":
            path = s.path(e["origin"], e["to"])
            out.update(path=[xy(p) for p, _ in path[::3]]+[xy(e["to"])], name=name(e["to"]))
        photo = folder / "photos" / f"{number+1}-{i}.jpg"
        if photo.exists():
            out["photo"] = "data:image/jpeg;base64,"+base64.b64encode(photo.read_bytes()).decode()
        events.append(out)
    return {"game": game, "round": number+1, "hider": (a, b)[number % 2], "seeker": (b, a)[number % 2], "hunt_start": HUNT,
            "start": xy(w.stop_spot[city.hub]), **{k: r[k] for k in ("reason", "hunt_seconds", "score_seconds")}, "events": events}


def streets_for(w, rounds):
    """Main roads everywhere, small ones only where people walked."""
    ends = [e["path"][-1] for r in rounds for e in r["events"] if e["type"] == "walk"]
    nodes, roads = w.streets.data["nodes"], []
    for _, kind, refs in w.streets.data["ways"]:
        size = WIDE.get(kind.replace("_link", ""), 1)
        pts = [nodes[i] for i in refs]
        if size > 2 or any(math.dist(pts[0], e) < 900 for e in ends):
            roads.append([size, pts[::2]+[pts[-1]] if size > 1 else [pts[0], *pts[1:-1:3], pts[-1]]])
    xs, ys = zip(*((s["x"], s["y"]) for s in w.city.stops))
    return {"roads": roads, "box": [min(xs), min(ys), max(xs), max(ys)]}


def bundle(template, data):
    raw = json.dumps(data, separators=(",", ":"), ensure_ascii=False).replace("</", "<\\/")
    return (ROOT / "scripts" / template).read_text().replace("/*DATA*/null", raw)


def main():
    p = argparse.ArgumentParser()
    p.add_argument("names", nargs="+")
    w, rounds = world(), []
    for name in p.parse_args().names:
        game = re.sub(r"^v3-(game-)?|-r\d+$", "", name)
        check(w, GAMES / name)
        saved = json.loads((GAMES / name / "game.json").read_text())
        rounds += [view(w, GAMES / name, game, saved, n) for n in range(len(saved["rounds"]))]
    out = ROOT / "docs/duels.html"
    out.write_text(bundle("duel_replay.html", {"rounds": rounds, **streets_for(w, rounds)}))
    print(len(rounds), "rounds,", out.stat().st_size, "bytes")


if __name__ == "__main__":
    main()
