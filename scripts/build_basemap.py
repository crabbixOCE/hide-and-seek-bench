"""The map behind the film and the replay page: coast, parks, railway, roads, suburb names and the line each service takes.

python3 scripts/build_basemap.py gtfs.zip extract.osm.pbf --output datasets/auckland_map.json.gz

Players never see any of this. It needs the osmium and shapely packages. The timetable must be the one the city was
built from, so that every trip follows its own shape. Drawing the result needs neither package.
"""
import argparse, gzip, json, math, sys
from collections import defaultdict
from pathlib import Path
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from transit_seek.gtfs import Feed

MARGIN = 5000               # metres of map kept beyond the outermost stops
ROADS = {"motorway": 6, "trunk": 5, "primary": 5, "secondary": 4, "tertiary": 3, "residential": 2, "unclassified": 2, "living_street": 2,
         "motorway_link": 3, "trunk_link": 3, "primary_link": 3, "secondary_link": 3, "tertiary_link": 2}
PARKS = {"leisure": {"park", "golf_course", "nature_reserve", "garden", "pitch", "recreation_ground"},
         "landuse": {"recreation_ground", "cemetery", "forest", "grass", "village_green"}, "natural": {"wood", "scrub"}}


def hops(feed, city, xy):
    """The line between each pair of stops that some trip visits one after the other."""
    where = {(n, lat, lon): i for i, (n, _, _, lat, lon) in enumerate(city["stops"])}
    stops = {}
    for r in feed.rows("stops.txt"):
        if r["stop_lat"]:
            name, platform = r["stop_name"].strip(), (r.get("platform_code") or "").strip()
            if platform and platform not in name.split():
                name += f" (platform {platform})"
            i = where.get((name, round(float(r["stop_lat"]), 5), round(float(r["stop_lon"]), 5)))
            if i is not None:
                stops[r["stop_id"]] = i
    wanted = {(a[0], b[0]) for _, _, calls in city["trips"] for a, b in zip(calls, calls[1:])}
    shape = {r["trip_id"]: r["shape_id"] for r in feed.rows("trips.txt") if r.get("shape_id")}
    calls = defaultdict(list)
    for r in feed.rows("stop_times.txt"):
        if r["stop_id"] in stops and r["trip_id"] in shape and r.get("shape_dist_traveled"):
            calls[r["trip_id"]].append((int(r["stop_sequence"]), stops[r["stop_id"]], float(r["shape_dist_traveled"])))
    cut = {}
    for trip, c in calls.items():
        c.sort()
        for (_, a, d), (_, b, e) in zip(c, c[1:]):
            if (a, b) in wanted and e > d:
                cut.setdefault((a, b), (shape[trip], d, e))
    lines, used = defaultdict(list), {s for s, _, _ in cut.values()}
    for r in feed.rows("shapes.txt"):
        if r["shape_id"] in used:
            lines[r["shape_id"]].append((float(r["shape_dist_traveled"] or 0), int(r["shape_pt_sequence"]), *xy(float(r["shape_pt_lat"]), float(r["shape_pt_lon"]))))
    for line in lines.values():
        line.sort(key=lambda p: p[1])
    print(len(wanted), "hops wanted,", len(cut), "found")
    return {f"{a},{b}": [p[2:] for p in lines[s] if d < p[0] < e] for (a, b), (s, d, e) in cut.items()}


def build(gtfs, osm, city, origin):
    import osmium
    from shapely import wkb
    from shapely.geometry import LineString, Point, box
    from shapely.ops import linemerge, polygonize, transform, unary_union
    lat0, lon0 = origin
    kx, ky = 111320*math.cos(math.radians(lat0)), 110574
    xy = lambda lat, lon: ((lon-lon0)*kx, (lat-lat0)*ky)
    flat = lambda g: transform(lambda x, y: ((x-lon0)*kx, (y-lat0)*ky), g)
    xs, ys = [s[1] for s in city["stops"]], [s[2] for s in city["stops"]]
    frame = box(min(xs)-MARGIN, min(ys)-MARGIN, max(xs)+MARGIN, max(ys)+MARGIN)
    wkbs, coast, rail, roads, parks, water, suburbs = osmium.geom.WKBFactory(), [], [], [], [], [], []
    for o in osmium.FileProcessor(str(osm)).with_locations().with_areas():
        t = o.tags
        if o.is_node():
            if t.get("place") in ("suburb", "town", "city") and "name" in t:
                p = xy(o.location.lat, o.location.lon)
                if frame.contains(Point(p)):
                    suburbs.append([t["name"], round(p[0]), round(p[1]), t["place"]])
        elif o.is_way():
            is_coast, is_rail = t.get("natural") == "coastline", t.get("railway") == "rail" and t.get("service") is None
            if not (is_coast or is_rail or t.get("highway") in ROADS):
                continue
            pts = [xy(n.location.lat, n.location.lon) for n in o.nodes if n.location.valid()]
            if len(pts) < 2:
                continue
            line = LineString(pts)
            if is_coast:
                coast.append(line)
            elif line.intersects(frame):
                if is_rail:
                    rail.append(line)
                else:
                    roads.append((ROADS[t["highway"]], t.get("name", ""), line))
        elif o.is_area():
            pond = t.get("natural") == "water"
            if pond or any(t.get(k) in v for k, v in PARKS.items()):
                try:
                    g = flat(wkb.loads(wkbs.create_multipolygon(o), hex=True)).buffer(0)
                except RuntimeError:
                    continue
                if g.area > 4000 and g.intersects(frame):
                    (water if pond else parks).append(g.intersection(frame))
    # Coastlines are drawn with land on the left. Cut the frame along them, and call a piece sea if it lies on the right.
    lines = linemerge(coast)
    lines = list(getattr(lines, "geoms", [lines]))
    pieces = list(polygonize(unary_union([frame.exterior, *[g.intersection(frame) for g in lines]])))
    sea = []
    for piece in pieces:
        votes = 0
        for g in lines:
            if not g.intersects(piece.exterior):
                continue
            c = list(g.coords)
            for (ax, ay), (bx, by) in zip(c, c[1:]):
                n = math.hypot(bx-ax, by-ay)
                if n > 2 and piece.exterior.distance(Point((ax+bx)/2, (ay+by)/2)) < .01:
                    right = Point((ax+bx)/2+(by-ay)/n*.5, (ay+by)/2-(bx-ax)/n*.5)
                    votes += 1 if piece.contains(right) else -1
        if votes > 0:
            sea.append(piece)
    print(len(pieces), "pieces of land and sea,", len(sea), "sea")

    def rings(shapes, tolerance):
        g = unary_union(shapes).simplify(tolerance)
        return [[[[round(x), round(y)] for x, y in r.coords] for r in (p.exterior, *p.interiors)]
                for p in getattr(g, "geoms", [g]) if p.geom_type == "Polygon" and p.area > 3000]

    def tidy(line, tolerance=4):
        return [[round(x), round(y)] for x, y in line.simplify(tolerance).coords]
    merged = defaultdict(list)
    for size, name, line in roads:
        merged[size, name].append(line)
    out = []
    for (size, name), group in sorted(merged.items()):
        g = linemerge(group) if len(group) > 1 else group[0]
        out += [[size, name, tidy(p)] for p in getattr(g, "geoms", [g])]
    g = linemerge(rail)
    feed = Feed(gtfs)
    try:
        if feed.digest() != city["source_sha256"]:
            raise SystemExit("this is not the timetable the city was built from")
        shapes = {}
        for k, pts in hops(feed, city, xy).items():
            a, b = (city["stops"][int(i)][1:3] for i in k.split(","))
            shapes[k] = tidy(LineString([a, *pts, b]))[1:-1]
    finally:
        feed.close()
    return {"attribution": "© OpenStreetMap contributors, ODbL 1.0. Service lines: Auckland Transport GTFS, CC BY 4.0, adapted",
            "water": rings(sea+water, 8), "parks": rings(parks, 8), "rail": [tidy(p) for p in getattr(g, "geoms", [g])],
            "roads": out, "suburbs": sorted(suburbs), "hops": shapes}


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("gtfs", type=Path); p.add_argument("osm", type=Path)
    p.add_argument("--city", type=Path, default=ROOT / "datasets/auckland_city.json.gz")
    p.add_argument("--streets", type=Path, default=ROOT / "datasets/auckland_streets.json.gz")
    p.add_argument("--output", type=Path, required=True)
    a = p.parse_args()
    load = lambda path: json.loads(gzip.decompress(path.read_bytes()))
    data = build(a.gtfs, a.osm, load(a.city), load(a.streets)["origin"])
    raw = json.dumps(data, separators=(",", ":"), ensure_ascii=False).encode()
    a.output.write_bytes(gzip.compress(raw, mtime=0))
    print({k: len(v) for k, v in data.items()}, len(raw), "bytes,", a.output.stat().st_size, "compressed")
