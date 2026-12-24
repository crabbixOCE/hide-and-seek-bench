"""City data for unassisted play: named stops and whole vehicle trips from GTFS."""
import argparse, bisect, gzip, json, math
from collections import defaultdict
from datetime import date
from pathlib import Path

from .gtfs import Feed, _inside, _service_day_offsets, _services, _time, load_polygon

FORMAT = "transit-seek-city-v1"


def build(path, day, polygon, source):
    feed = Feed(Path(path))
    try:
        offsets, zone = _service_day_offsets(feed, day)
        # Yesterday's after-midnight trips cannot reach an 08:00-14:00 game.
        services = _services(feed, day)
        lat0 = sum(p[1] for p in polygon) / len(polygon)
        lon0 = sum(p[0] for p in polygon) / len(polygon)
        stops = {}
        for r in feed.rows("stops.txt"):
            if (r.get("location_type") or "0") not in ("", "0") or not r["stop_lat"]:
                continue
            lat, lon = float(r["stop_lat"]), float(r["stop_lon"])
            if _inside(lon, lat, polygon):
                name = r["stop_name"].strip()
                platform = (r.get("platform_code") or "").strip()
                if platform and platform not in name.split():
                    name += f" (platform {platform})"
                stops[r["stop_id"]] = [name, round((lon-lon0)*111320*math.cos(math.radians(lat0))),
                                       round((lat-lat0)*110574), round(lat, 5), round(lon, 5)]
        names = {r["route_id"]: r.get("route_short_name") or r.get("route_long_name") or r["route_id"]
                 for r in feed.rows("routes.txt")}
        trips = {r["trip_id"]: [names.get(r["route_id"], r["route_id"]), (r.get("trip_headsign") or "").strip()]
                 for r in feed.rows("trips.txt") if r["service_id"] in services}
        calls = defaultdict(list)
        for r in feed.rows("stop_times.txt"):
            if r["trip_id"] in trips and r["stop_id"] in stops and r["departure_time"]:
                calls[r["trip_id"]].append((int(r["stop_sequence"]), r["stop_id"], _time(r["arrival_time"]),
                                            _time(r["departure_time"]), int(r.get("pickup_type") or 0) == 0,
                                            int(r.get("drop_off_type") or 0) == 0))
        served, rows = set(), []
        for tid, c in calls.items():
            c.sort()
            if len(c) > 1 and c[-1][3] >= 6*3600 and c[0][3] < 20*3600:
                rows.append((trips[tid][0], trips[tid][1], c))
                served.update(x[1] for x in c)
        rows.sort(key=lambda t: (t[2][0][3], t[0], t[1], t[2][0][1]))
        order = sorted(served, key=lambda s: (stops[s][0], s))
        index = {s: i for i, s in enumerate(order)}
        return {"format": FORMAT, "source": source, "source_sha256": feed.digest(), "date": day.isoformat(),
                "timezone": zone, "stops": [stops[s] for s in order],
                "trips": [[r, h, [[index[s], a, d, int(up), int(off)] for _, s, a, d, up, off in c]]
                          for r, h, c in rows]}
    finally:
        feed.close()


class City:
    def __init__(self, data):
        if data.get("format") != FORMAT:
            raise ValueError("unsupported city data")
        self.data = data
        self.stops = [dict(id=f"S{i}", name=n, x=x, y=y, lat=lat, lon=lon, routes=set())
                      for i, (n, x, y, lat, lon) in enumerate(data["stops"])]
        self.trips = data["trips"]
        self.boards = defaultdict(list)
        for t, (route, _, calls) in enumerate(self.trips):
            for k, (s, _, dep, up, _) in enumerate(calls):
                self.stops[s]["routes"].add(route)
                if up and k < len(calls) - 1:
                    self.boards[s].append((dep, t, k))
        for board in self.boards.values():
            board.sort()
        self.hub = max(range(len(self.stops)), key=lambda s: (len(self.boards[s]), -s))

    @classmethod
    def load(cls, path):
        with gzip.open(path, "rt") as f:
            return cls(json.load(f))

    def stop(self, ref):
        ref = str(ref).strip().upper()
        if not ref.startswith("S") or not ref[1:].isdigit() or int(ref[1:]) >= len(self.stops):
            raise ValueError(f"unknown stop {ref!r}. Use an id such as S12 from find_stops")
        return int(ref[1:])

    def distance(self, a, b):
        a, b = self.stops[a], self.stops[b]
        return math.hypot(a["x"]-b["x"], a["y"]-b["y"])

    def departures(self, stop, now):
        board = self.boards[stop]
        return board[bisect.bisect_left(board, (now, -1, -1)):]


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("feed"); p.add_argument("--date", required=True); p.add_argument("--region", required=True)
    p.add_argument("--source", required=True); p.add_argument("--output", required=True)
    a = p.parse_args()
    data = build(a.feed, date.fromisoformat(a.date), load_polygon(Path(a.region)), a.source)
    raw = json.dumps(data, separators=(",", ":"), ensure_ascii=False).encode()
    Path(a.output).write_bytes(gzip.compress(raw, mtime=0))
    print(len(data["stops"]), "stops", len(data["trips"]), "trips")
