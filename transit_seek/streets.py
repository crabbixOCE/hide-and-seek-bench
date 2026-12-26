"""Streets, paths and named places for any city, from an OpenStreetMap extract.

python3 -m transit_seek.streets extract.osm.pbf --region area.geojson --output datasets/city_streets.json.gz

Building needs the osmium package. Playing does not. There is no per-stop setup: the
same command works for any place with an extract, and players may stand anywhere on the result.
"""
import argparse, gzip, heapq, json, math
from collections import Counter, defaultdict
from pathlib import Path

FORMAT = "transit-seek-streets-v1"
STEP_M = 25                 # places to stand are at most this far apart
NO_WALKING = {"motorway", "motorway_link", "construction", "proposed", "raceway", "corridor", "bus_guideway", "platform", "elevator"}
PLACE_KEYS = ("amenity", "shop", "tourism", "leisure", "historic", "railway", "natural", "office", "building", "man_made")


def frame(polygon):
    """The projection City uses, so stops and streets share coordinates."""
    return sum(p[1] for p in polygon)/len(polygon), sum(p[0] for p in polygon)/len(polygon)


def build(path, polygon):
    import osmium
    from .gtfs import _inside
    lat0, lon0 = frame(polygon)
    kx, ky = 111320*math.cos(math.radians(lat0)), 110574
    xy = lambda lat, lon: (round((lon-lon0)*kx), round((lat-lat0)*ky))
    where, ways, places = {}, [], []

    def place(tags, lat, lon):
        kind = next((f"{k}={tags[k]}" for k in PLACE_KEYS if k in tags), None)
        if kind and "name" in tags and _inside(lon, lat, polygon):
            places.append([tags["name"], kind.replace("building=yes", "building"), *xy(lat, lon)])

    for o in osmium.FileProcessor(str(path)).with_locations():
        tags = o.tags
        if o.is_node():
            if "name" in tags:
                place(tags, o.location.lat, o.location.lon)
        elif o.is_way():
            road = tags.get("highway")
            line = [(n.ref, n.location.lat, n.location.lon) for n in o.nodes if n.location.valid()]
            if road and road not in NO_WALKING and tags.get("foot") != "no" and tags.get("area") != "yes" and (
                    tags.get("access") not in ("no", "private") or tags.get("foot") in ("yes", "designated")):
                run = []
                for ref, lat, lon in line + [(None, 0, 0)]:
                    if ref is not None and _inside(lon, lat, polygon):
                        where[ref] = xy(lat, lon)
                        run.append(ref)
                    else:
                        if len(run) > 1:
                            ways.append([tags.get("name", ""), road, run])
                        run = []
            elif "name" in tags and line:
                place(tags, sum(p[1] for p in line)/len(line), sum(p[2] for p in line)/len(line))
    # Keep the largest connected piece, so every place to stand can be reached on foot.
    near = defaultdict(set)
    for _, _, refs in ways:
        for a, b in zip(refs, refs[1:]):
            near[a].add(b); near[b].add(a)
    seen, best = set(), set()
    for s in near:
        if s not in seen:
            piece, todo = {s}, [s]
            while todo:
                for n in near[todo.pop()]:
                    if n not in piece:
                        piece.add(n); todo.append(n)
            seen |= piece
            best = max(best, piece, key=len)
    ways = [w for w in ways if w[2][0] in best]
    index = {r: i for i, r in enumerate(dict.fromkeys(r for w in ways for r in w[2]))}
    return {"format": FORMAT, "origin": [lat0, lon0], "attribution": "© OpenStreetMap contributors, ODbL 1.0",
            "nodes": [where[r] for r in index], "ways": [[n, k, [index[r] for r in refs]] for n, k, refs in ways],
            "places": sorted(places)}


class Streets:
    """Every spot a player can stand on. Spots are numbered; long blocks get extra spots."""

    def __init__(self, data):
        if data.get("format") != FORMAT:
            raise ValueError("unsupported street data")
        self.data, (self.lat0, self.lon0) = data, data["origin"]
        self.kx, self.ky = 111320*math.cos(math.radians(self.lat0)), 110574
        self.xy = [tuple(p) for p in data["nodes"]]
        self.links, self.names = defaultdict(dict), defaultdict(set)
        for name, _, refs in data["ways"]:
            for a, b in zip(refs, refs[1:]):
                (ax, ay), (bx, by) = self.xy[a], self.xy[b]
                pieces = max(1, math.ceil(math.hypot(ax-bx, ay-by)/STEP_M))
                last = a
                for i in range(1, pieces+1):
                    if i < pieces:
                        self.xy.append((ax+(bx-ax)*i/pieces, ay+(by-ay)*i/pieces))
                    spot = b if i == pieces else len(self.xy)-1
                    metres = math.dist(self.xy[last], self.xy[spot])
                    self.links[last][spot] = self.links[spot][last] = min(metres, self.links[last].get(spot, math.inf))
                    if name:
                        self.names[last].add(name); self.names[spot].add(name)
                    last = spot
        self.cells = defaultdict(list)
        for i, (x, y) in enumerate(self.xy):
            self.cells[int(x//200), int(y//200)].append(i)

    @classmethod
    def load(cls, path):
        with gzip.open(path, "rt") as f:
            return cls(json.load(f))

    def project(self, lat, lon):
        return (lon-self.lon0)*self.kx, (lat-self.lat0)*self.ky

    def latlon(self, x, y):
        return self.lat0+y/self.ky, self.lon0+x/self.kx

    def within(self, x, y, metres):
        c = int(metres//200)+1
        return [i for a in range(int(x//200)-c, int(x//200)+c+1) for b in range(int(y//200)-c, int(y//200)+c+1)
                for i in self.cells.get((a, b), ()) if math.hypot(self.xy[i][0]-x, self.xy[i][1]-y) <= metres]

    def nearest(self, x, y):
        for metres in (100, 400, 1600, 50000):
            found = self.within(x, y, metres)
            if found:
                return min(found, key=lambda i: math.hypot(self.xy[i][0]-x, self.xy[i][1]-y))
        raise ValueError("no streets")

    def path(self, a, b, limit=math.inf):
        """Shortest walk as [(spot, metres so far)], or None if it is longer than the limit."""
        goal = self.xy[b]
        best, back, heap = {a: 0}, {}, [(math.dist(self.xy[a], goal), a)]
        while heap:
            rank, s = heapq.heappop(heap)
            if s == b:
                out = [b]
                while out[-1] != a:
                    out.append(back[out[-1]])
                return [(i, best[i]) for i in reversed(out)]
            if rank > best[s]+math.dist(self.xy[s], goal)+1e-6:
                continue
            for n, metres in self.links[s].items():
                d = best[s]+metres
                if d < best.get(n, math.inf) and d+math.dist(self.xy[n], goal) <= limit:
                    best[n], back[n] = d, s
                    heapq.heappush(heap, (d+math.dist(self.xy[n], goal), n))
        return None


if __name__ == "__main__":
    from .gtfs import load_polygon
    p = argparse.ArgumentParser()
    p.add_argument("extract"); p.add_argument("--region", required=True); p.add_argument("--output", required=True)
    a = p.parse_args()
    data = build(a.extract, load_polygon(Path(a.region)))
    raw = json.dumps(data, separators=(",", ":"), ensure_ascii=False).encode()
    Path(a.output).write_bytes(gzip.compress(raw, 9, mtime=0))
    print(len(data["nodes"]), "nodes", len(data["ways"]), "ways", len(data["places"]), "places",
          Counter(p[1].split("=")[0] for p in data["places"]).most_common(6))
