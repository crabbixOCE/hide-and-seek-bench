"""Build a portable, date-specific stop graph from a GTFS Schedule feed."""
from __future__ import annotations

import csv
import hashlib
import io
import json
import math
import sqlite3
import tempfile
import zipfile
from collections import defaultdict
from datetime import date, datetime, time, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

EARTH_RADIUS_M = 6_371_000
DAY_SECONDS = 86_400
DEFAULT_START_SECONDS = 8 * 3_600
AREA_GRID_M = 2_000


class Feed:
    def __init__(self, path: Path):
        self.path = Path(path)
        self.zip = zipfile.ZipFile(path) if self.path.is_file() else None
        if self.zip:
            names = [n for n in self.zip.namelist() if not n.endswith("/")]
        elif self.path.is_dir():
            names = [p.name for p in self.path.iterdir() if p.is_file()]
        else:
            raise ValueError(f"feed not found: {path}")
        self.names = {}
        for name in names:
            base = Path(name).name.lower()
            if base in self.names:
                raise ValueError(f"duplicate feed file: {base}")
            self.names[base] = name

    def close(self):
        if self.zip:
            self.zip.close()

    def rows(self, name: str, required: bool = True):
        name = name.lower()
        if name not in self.names:
            if required:
                raise ValueError(f"missing required GTFS file: {name}")
            return
        if self.zip:
            raw = self.zip.open(self.names[name])
        else:
            raw = (self.path / self.names[name]).open("rb")
        with raw, io.TextIOWrapper(raw, encoding="utf-8-sig", newline="") as stream:
            yield from csv.DictReader(stream)

    def digest(self):
        h = hashlib.sha256()
        if self.zip:
            with self.path.open("rb") as f:
                for block in iter(lambda: f.read(1024 * 1024), b""):
                    h.update(block)
        else:
            for name in sorted(self.names):
                h.update(name.encode() + b"\0")
                with (self.path / self.names[name]).open("rb") as f:
                    for block in iter(lambda: f.read(1024 * 1024), b""):
                        h.update(block)
                h.update(b"\0")
        return h.hexdigest()


def _time(value: str | None) -> int | None:
    if not value:
        return None
    try:
        h, m, s = (int(part) for part in value.split(":"))
        if h < 0 or not 0 <= m < 60 or not 0 <= s < 60:
            return None
        return h * 3600 + m * 60 + s
    except (ValueError, TypeError):
        return None


def _services(feed: Feed, day: date) -> set[str]:
    if "calendar.txt" not in feed.names and "calendar_dates.txt" not in feed.names:
        raise ValueError("feed needs calendar.txt or calendar_dates.txt")
    ymd = day.strftime("%Y%m%d")
    weekday = ("monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday")[day.weekday()]
    active = set()
    for row in feed.rows("calendar.txt", required=False):
        if row.get("start_date", "") <= ymd <= row.get("end_date", "") and row.get(weekday) == "1":
            active.add(row["service_id"])
    for row in feed.rows("calendar_dates.txt", required=False):
        if row.get("date") == ymd:
            if row.get("exception_type") == "1":
                active.add(row["service_id"])
            elif row.get("exception_type") == "2":
                active.discard(row["service_id"])
    return active


def _service_day_offsets(feed: Feed, day: date) -> tuple[dict[int, int], str | None]:
    """Offsets from the selected GTFS service-day anchor, accounting for DST."""
    zones = {row.get("agency_timezone") for row in feed.rows("agency.txt", required=False)
             if row.get("agency_timezone")}
    if len(zones) > 1:
        raise ValueError("GTFS agencies must use the same time zone")
    if not zones:
        return {offset: offset * DAY_SECONDS for offset in (-1, 0, 1, 2)}, None
    name = zones.pop()
    try:
        zone = ZoneInfo(name)
    except (ZoneInfoNotFoundError, ValueError) as exc:
        raise ValueError(f"unknown agency time zone: {name}") from exc
    # GTFS defines time zero as local noon minus twelve elapsed hours.
    anchors = {offset: datetime.combine(day + timedelta(days=offset), time(12), zone).astimezone(timezone.utc)
               - timedelta(hours=12) for offset in (-1, 0, 1, 2)}
    return {offset: int((anchor - anchors[0]).total_seconds()) for offset, anchor in anchors.items()}, name


def _inside(lon: float, lat: float, ring: list[list[float]]) -> bool:
    # Standard even/odd point-in-polygon; boundary is included.
    inside = False
    for (x1, y1), (x2, y2) in zip(ring, ring[1:] + ring[:1]):
        cross = (lon - x1) * (y2 - y1) - (lat - y1) * (x2 - x1)
        if abs(cross) < 1e-12 and min(x1, x2) <= lon <= max(x1, x2) and min(y1, y2) <= lat <= max(y1, y2):
            return True
        if (y1 > lat) != (y2 > lat) and lon < (x2 - x1) * (lat - y1) / (y2 - y1) + x1:
            inside = not inside
    return inside


def _largest_scc(nodes: set[str], edges: dict[tuple[str, str], tuple[int, str]]) -> set[str]:
    outgoing = {node: [] for node in nodes}
    incoming = {node: [] for node in nodes}
    for a, b in edges:
        outgoing[a].append(b)
        incoming[b].append(a)
    for graph in (outgoing, incoming):
        for neighbors in graph.values():
            neighbors.sort()
    seen = set()
    order = []
    for start in sorted(nodes):
        if start in seen:
            continue
        seen.add(start)
        stack = [(start, iter(outgoing[start]))]
        while stack:
            node, it = stack[-1]
            neighbor = next(it, None)
            if neighbor is None:
                order.append(node)
                stack.pop()
            elif neighbor not in seen:
                seen.add(neighbor)
                stack.append((neighbor, iter(outgoing[neighbor])))
    seen.clear()
    components = []
    for start in reversed(order):
        if start in seen:
            continue
        component = set([start])
        seen.add(start)
        stack = [start]
        while stack:
            for neighbor in incoming[stack.pop()]:
                if neighbor not in seen:
                    seen.add(neighbor)
                    component.add(neighbor)
                    stack.append(neighbor)
        components.append(component)
    return min(components, key=lambda c: (-len(c), min(c))) if components else set()


def build_graph(path: Path, day: date, *, polygon: list[list[float]] | None = None,
                walk_radius_m: int = 200, id_salt: str = "public", source: str = "GTFS",
                start_time_seconds: int = DEFAULT_START_SECONDS) -> dict:
    """Return a canonical graph with directed scheduled and walking connections.

    GTFS rows need not be ordered, so active stop times are sorted in a temporary
    SQLite database. We retain out-of-region rows there to avoid bridging gaps.
    Adjacent service dates supply overnight service and the next calendar day.
    """
    if walk_radius_m < 0 or walk_radius_m > 2000:
        raise ValueError("walking radius must be between 0 and 2000 metres")
    if (not isinstance(start_time_seconds, int) or isinstance(start_time_seconds, bool)
            or start_time_seconds < 0):
        raise ValueError("start time must be a nonnegative integer number of seconds")
    feed = Feed(path)
    try:
        day_offsets, agency_timezone = _service_day_offsets(feed, day)
        coverage_end = day_offsets[2]
        if start_time_seconds >= coverage_end:
            raise ValueError("start time must be within the timetable coverage")
        services_by_offset = {offset: _services(feed, day + timedelta(days=offset)) for offset in (-1, 0, 1)}
        route_names = {}
        for row in feed.rows("routes.txt", required=False):
            route_id = row.get("route_id", "")
            if route_id:
                route_names[route_id] = (row.get("route_short_name") or row.get("route_long_name") or route_id).strip() or route_id
        trips = {}
        for row in feed.rows("trips.txt"):
            offsets = tuple(offset for offset, services in services_by_offset.items() if row.get("service_id") in services)
            if offsets:
                route_id = row.get("route_id", "")
                trips[row["trip_id"]] = (offsets, route_names.get(route_id, route_id))
        if not any(0 in offsets for offsets, _ in trips.values()):
            raise ValueError(f"no active trips for {day}")
        # stop_times for frequency trips are templates, not departures. Do not
        # silently turn them into fictional one-off scheduled journeys.
        for row in feed.rows("frequencies.txt", required=False):
            if row.get("trip_id") in trips:
                raise ValueError("active frequency-based trips are not supported")
        stops = {}
        for row in feed.rows("stops.txt"):
            try:
                lat, lon = float(row["stop_lat"]), float(row["stop_lon"])
                if not math.isfinite(lat) or not math.isfinite(lon) or not (-90 <= lat <= 90 and -180 <= lon <= 180):
                    continue
                if polygon is None or _inside(lon, lat, polygon):
                    stops[row["stop_id"]] = (lat, lon, row)
            except (KeyError, TypeError, ValueError):
                continue
        if len(stops) < 3:
            raise ValueError("fewer than three stops in the selected region")
        # Coordinate origin is removed from the playable graph; this is not anonymisation proof.
        lat0 = sum(lat for lat, _, _ in stops.values()) / len(stops)
        lon0 = sum(lon for _, lon, _ in stops.values()) / len(stops)
        coords = {sid: (round(EARTH_RADIUS_M * math.radians(lon - lon0) * math.cos(math.radians(lat0))),
                        round(EARTH_RADIUS_M * math.radians(lat - lat0)))
                  for sid, (lat, lon, _) in stops.items()}
        served_stops = set()
        stop_routes: dict[str, set[str]] = defaultdict(set)
        departures: dict[tuple[str, str], set[tuple[int, int]]] = defaultdict(set)
        with tempfile.TemporaryDirectory(prefix="transit-gtfs-") as tmp:
            db = sqlite3.connect(str(Path(tmp) / "times.sqlite"))
            try:
                db.execute("PRAGMA journal_mode=OFF")
                db.execute("PRAGMA synchronous=OFF")
                db.execute("CREATE TABLE times (trip TEXT, seq INTEGER, stop TEXT, arrival TEXT, departure TEXT, pickup TEXT, dropoff TEXT)")
                batch = []
                for row in feed.rows("stop_times.txt"):
                    if row.get("trip_id") not in trips:
                        continue
                    try:
                        seq = int(row["stop_sequence"])
                        if seq < 0:
                            continue
                        offsets, route = trips[row["trip_id"]]
                        if row["stop_id"] in coords and 0 in offsets:
                            served_stops.add(row["stop_id"])
                        when = _time(row.get("departure_time"))
                        if when is None:
                            when = _time(row.get("arrival_time"))
                        if (row["stop_id"] in coords and route and when is not None
                                and any(0 <= when + day_offsets[offset] < coverage_end for offset in offsets)):
                            stop_routes[row["stop_id"]].add(route)
                        batch.append((row["trip_id"], seq, row["stop_id"], row.get("arrival_time", ""),
                                      row.get("departure_time", ""), row.get("pickup_type", ""), row.get("drop_off_type", "")))
                    except (KeyError, ValueError):
                        continue
                    if len(batch) >= 10000:
                        db.executemany("INSERT INTO times VALUES (?,?,?,?,?,?,?)", batch)
                        batch.clear()
                if batch:
                    db.executemany("INSERT INTO times VALUES (?,?,?,?,?,?,?)", batch)
                db.commit()
                coords = {sid: coords[sid] for sid in served_stops}
                previous = None
                query = "SELECT trip,seq,stop,arrival,departure,pickup,dropoff FROM times ORDER BY trip,seq,stop,arrival,departure,pickup,dropoff"
                for trip, seq, stop, arr, dep, pickup, dropoff in db.execute(query):
                    if previous and previous[0] == trip and previous[1] < seq:
                        _, _, before, _, before_dep, before_pickup, _ = previous
                        start, end = _time(before_dep), _time(arr)
                        if (before in coords and stop in coords and before != stop and start is not None
                                and end is not None and end >= start and before_pickup in ("", "0")
                                and dropoff in ("", "0")):
                            for offset in trips[trip][0]:
                                departure = start + day_offsets[offset]
                                arrival = end + day_offsets[offset]
                                if 0 <= departure < coverage_end:
                                    departures[before, stop].add((departure, arrival))
                    previous = (trip, seq, stop, arr, dep, pickup, dropoff)
            finally:
                db.close()
        edges: dict[tuple[str, str], tuple[int, str]] = {}
        for pair, connections in departures.items():
            values = [max(1, arrival - departure) for departure, arrival in connections]
            values.sort()
            n = len(values)
            median = values[n // 2] if n % 2 else (values[n // 2 - 1] + values[n // 2]) // 2
            edges[pair] = (max(1, median), "transit")
        walks = {}
        # Neighbouring GTFS platforms are often distinct stops. A spatial grid
        # creates explicit bidirectional walking transfers without an O(n^2) scan.
        if walk_radius_m:
            cells = defaultdict(list)
            for sid, (x, y) in coords.items():
                cells[x // walk_radius_m, y // walk_radius_m].append(sid)
            for sid in sorted(coords):
                x, y = coords[sid]
                cell_x, cell_y = x // walk_radius_m, y // walk_radius_m
                for cx in range(cell_x - 1, cell_x + 2):
                    for cy in range(cell_y - 1, cell_y + 2):
                        for other in cells[cx, cy]:
                            if sid >= other:
                                continue
                            x2, y2 = coords[other]
                            distance = math.hypot(x - x2, y - y2)
                            if distance <= walk_radius_m:
                                seconds = max(1, math.ceil(distance * 3600 / 5000))
                                for pair in ((sid, other), (other, sid)):
                                    walks[pair] = seconds
                                    if pair not in edges or seconds < edges[pair][0]:
                                        edges[pair] = (seconds, "walk")
        component = _largest_scc(set(coords), edges)
        if len(component) < 3:
            raise ValueError("selected region has no strongly connected component of at least three stops")
        ids = {sid: "s_" + hashlib.sha256((id_salt + "\0" + sid).encode()).hexdigest()[:16] for sid in component}
        if len(set(ids.values())) != len(ids):
            raise ValueError("pseudonymous stop ID collision")
        nodes = []
        walking_stops = {a for a, b in walks if a in component and b in component}
        for sid in component:
            x, y = coords[sid]
            row = stops[sid][2]
            routes = sorted(stop_routes[sid])
            amenities = []
            if row.get("parent_station"):
                amenities.append("part of a station")
            if row.get("platform_code"):
                amenities.append("platform code provided")
            if row.get("wheelchair_boarding") == "1":
                amenities.append("wheelchair boarding accessible")
            elif row.get("wheelchair_boarding") == "2":
                amenities.append("wheelchair boarding inaccessible")
            if len(routes) > 1:
                amenities.append("multiple routes")
            if sid in walking_stops:
                amenities.append("nearby stop within walking radius")
            nodes.append({"id": ids[sid], "x_m": x, "y_m": y, "routes": routes,
                          "area": f"2 km grid x={x // AREA_GRID_M}, y={y // AREA_GRID_M}",
                          "amenities": sorted(amenities)})
        nodes.sort(key=lambda n: n["id"])
        links = []
        for (a, b), (seconds, mode) in edges.items():
            if a not in component or b not in component:
                continue
            link = {"from": ids[a], "to": ids[b], "seconds": seconds, "mode": mode}
            if (a, b) in walks:
                link["walk_seconds"] = walks[a, b]
            if (a, b) in departures:
                link["departures"] = [list(connection) for connection in sorted(departures[a, b])]
            links.append(link)
        links.sort(key=lambda e: (e["from"], e["to"]))
        return {"format": "transit-seek-graph-v1", "metadata": {"source": source, "source_sha256": feed.digest(),
                "service_date": day.isoformat(), "walk_radius_m": walk_radius_m,
                "selected_stops": len(stops), "served_stops": len(served_stops), "playable_stops": len(nodes), "edges": len(links)},
                "schedule": {"format": "transit-seek-timetable-v1", "service_date": day.isoformat(),
                             "start_time_seconds": start_time_seconds, "coverage_start_seconds": 0,
                             "coverage_end_seconds": coverage_end, "timezone": agency_timezone},
                "nodes": nodes, "edges": links}
    finally:
        feed.close()


def load_polygon(path: Path) -> list[list[float]]:
    value = json.loads(path.read_text(encoding="utf-8"))
    if value.get("type") == "Feature":
        value = value.get("geometry", {})
    if value.get("type") != "Polygon" or len(value.get("coordinates", [])) != 1:
        raise ValueError("region must be a GeoJSON Polygon with one exterior ring and no holes")
    ring = value["coordinates"][0]
    if len(ring) < 4 or ring[0] != ring[-1] or any(len(p) != 2 for p in ring):
        raise ValueError("polygon ring must be closed and contain at least four coordinate pairs")
    return ring
