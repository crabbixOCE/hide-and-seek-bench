"""Bundle version 4 games into one self-contained replay page (docs/duels.html).

python3 scripts/build_duel_replay.py v4-game-2 v4-game-1
"""
import argparse, base64, gzip, json, math, re, sys
from collections import Counter
from pathlib import Path
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from experiments.open.duel import GAMES, check, world
from transit_seek.open_game3 import CATCH_M, HUNT
from transit_seek.open_game4 import ALWAYS, DAY, DAY_LENGTH, PHOTOS, RADARS, SPOT_M, THERMOMETERS, ZONE_M, ZONE_START_M, ZoneRound


def hider_calls(folder, number):
    """What the hider had looked through each time they answered or took a spot, in order."""
    seen, out = [], []
    for c in map(json.loads, (folder / "calls.jsonl").read_text().splitlines()):
        if c["round"] != number+1 or c["role"] != "hider" or c["error"]:
            continue
        seen += [i for i in c["photos"] if i not in seen]
        if c["tool"] in ("send_photo", "answer", "take_spot"):
            out.append(list(seen))
    return out


def data_uri(path):
    return "data:image/jpeg;base64,"+base64.b64encode(path.read_bytes()).decode()


def base_map():
    return json.loads(gzip.decompress((ROOT / "datasets/auckland_map.json.gz").read_bytes()))


def view(w, folder, game, saved, number, hops):
    s, city, xy = w.streets, w.city, lambda i: [round(v) for v in w.streets.xy[i]]
    r = saved["rounds"][number]
    a, b = saved["players"]["A"], saved["players"]["B"]
    elapsed = lambda t: t//DAY*DAY_LENGTH+t % DAY-HUNT

    def name(spot):
        x, y = s.xy[spot]
        streets = sorted(s.names.get(spot, ()))
        near = min((p for p in w.places if p[1] != "street" and (p[1] == "railway=station" or not p[1].startswith(("railway", "man_made")))), key=lambda p: math.hypot(p[2]-x, p[3]-y))
        return streets[0] if streets else f"near {near[0]}"
    events, thought, last, albums, sent, asked = [], 0, HUNT, hider_calls(folder, number), set(), Counter()
    for i, e in enumerate(r["events"]):
        out = {"n": i, **{k: e[k] for k in ("role", "type", "start", "end", "why", "kind", "value", "size", "answer", "incomplete", "drawn", "keep", "play", "route",
                                 "discard", "hand", "choice", "metres") if e.get(k) is not None}}
        if e["role"] == "seeker":
            thought += max(0, elapsed(e["start"])-elapsed(last))
            last = max(last, e["end"])
        out["thought"] = thought
        if e.get("stop") is not None:
            out["xy"], out["name"] = xy(e["stop"]), name(e["stop"])
        if e["type"] == "lock_in" and e.get("zone") is not None:
            out["name"] = city.stops[e["zone"]]["name"]
        if e["type"] == "ask" and not e.get("incomplete"):
            key = e["kind"], e.get("size", e["value"])
            asked[key] += 1
            out["nth"] = asked[key]
        if e.get("kind") == "thermometer":
            out["mark"], out["then"] = xy(e["value"]), name(e["value"])
        if e["type"] == "ride":
            calls = city.trips[int(e["trip"][1:])][2]
            k = next(k for k, c in enumerate(calls) if c[0] == e["board"] and c[2] == e["depart"] % DAY)
            j = next(j for j in range(k+1, len(calls)) if calls[j][0] == e["alight"] and calls[j][4])
            ids = [c[0] for c in calls[k:j+1]]
            line = [[city.stops[ids[0]]["x"], city.stops[ids[0]]["y"]]]
            for x, y in zip(ids, ids[1:]):
                line += [*hops[f"{x},{y}"], [city.stops[y]["x"], city.stops[y]["y"]]]
            out.update(path=line,
                       **{"from": city.stops[e["board"]]["name"], "name": city.stops[e["alight"]]["name"]})
        if e["type"] == "walk":
            path = s.path(e["origin"], e["to"])
            out.update(path=[xy(p) for p, _ in path[::3]]+[xy(e["to"])], name=name(e["to"]))
        if e["type"] in ("reply", "take_spot") and not e.get("auto") and albums:
            seen = albums.pop(0)
            question = next((q for q in reversed(events) if q["type"] == "ask"), {})
            if e["type"] == "reply" and question.get("kind") == "photo":
                out["album"] = [p for p in seen if p not in sent and (folder / f"photos/album/{p}.jpg").exists()]
        photo = folder / "photos" / f"{number+1}-{i}.jpg"
        if photo.exists():
            out["photo"], out["sent"] = data_uri(photo), e["photo"]
        events.append(out)
        if e["type"] == "reply" and e.get("choice") == "send":
            sent.add(question["sent"])
    i = next((i for i, e in enumerate(events) if e["type"] == "take_spot"), None)
    if i is not None:
        # The engine records the spot before the walk or ride that prompted it. A walk is cut in two where it enters
        # the zone, and also kept whole for the seeker's view, because the seeker was never told.
        take, move = events[i], events[i+1]
        take["thought"] = move["thought"]
        if move["type"] == "walk" and not move.get("incomplete") and move["start"] < take["start"] < move["end"]:
            zone = w.streets.xy[r["zone"]]
            cut = next(k for k, p in enumerate(move["path"]) if math.dist(p, zone) <= ZONE_M+30)
            share = (take["start"]-move["start"])/(move["end"]-move["start"])
            gone = round(move["metres"]*share)
            first = {**move, "path": move["path"][:cut+1], "end": take["start"], "metres": gone, "part": 1}
            rest = {**move, "path": move["path"][cut:], "start": take["start"], "metres": move["metres"]-gone, "part": 2, "why": ""}
            events[i:i+2] = [{**move, "part": 0}, first, take, rest]
        else:
            events[i:i+2] = [move, take]
    thumbs = {p: data_uri(folder / f"photos/album/{p}.jpg") for e in events for p in e.get("album", ())}
    return {"game": game, "round": number+1, "hider": (a, b)[number % 2], "seeker": (b, a)[number % 2], "hunt_start": HUNT, "thumbs": thumbs,
            "start": xy(w.stop_spot[r["rules"]["start_stop"]]), "zone": xy(r["zone"]), **{k: r[k] for k in ("reason", "hunt_seconds", "score_seconds")}, "events": events}


def map_for(w, base, rounds=None):
    """The base map, less the way services run. Given rounds, small roads are kept only where people walked, to save space."""
    xs, ys = zip(*((s["x"], s["y"]) for s in w.city.stops))
    out = {k: v for k, v in base.items() if k != "hops"}
    if rounds:
        ends = [e["path"][-1] for r in rounds for e in r["events"] if e["type"] == "walk"]
        out["roads"] = [r for r in base["roads"] if r[0] > 2 or any(math.dist(p, e) < 1500 for p in (r[2][0], r[2][-1]) for e in ends)]
    return {"base": out, "box": [min(xs), min(ys), max(xs), max(ys)]}


MENU = {"photo": PHOTOS, "radar": RADARS, "thermometer": THERMOMETERS, "always": ALWAYS, "zone_m": ZONE_M,
        "spot_m": SPOT_M, "start_m": ZONE_START_M, "catch_m": CATCH_M, "hand": ZoneRound.hand_limit,
        "draws": {k: v[1] for k, v in ZoneRound.kinds.items()}}


def bundle(template, data):
    raw = json.dumps(data, separators=(",", ":"), ensure_ascii=False).replace("</", "<\\/")
    page = (ROOT / "scripts" / template).read_text()
    for name in ("ruled_out", "basemap"):
        page = page.replace(f"/*{name.upper()}*/", (ROOT / f"scripts/{name}.js").read_text().strip())
    return page.replace("/*DATA*/null", raw)


def main():
    p = argparse.ArgumentParser()
    p.add_argument("names", nargs="+")
    w, rounds, base = world(), [], base_map()
    for name in p.parse_args().names:
        game = re.sub(r"^v4-(game-)?|-r\d+$", "", name)
        check(w, GAMES / name)
        saved = json.loads((GAMES / name / "game.json").read_text())
        rounds += [view(w, GAMES / name, game, saved, n, base["hops"]) for n in range(len(saved["rounds"]))]
    out = ROOT / "docs/duels.html"
    out.write_text(bundle("duel_replay.html", {"rounds": rounds, "menu": MENU, **map_for(w, base, rounds)}))
    print(len(rounds), "rounds,", out.stat().st_size, "bytes")


if __name__ == "__main__":
    main()
