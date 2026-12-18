"""Find the earliest available arrival on one directed graph edge."""
from __future__ import annotations

from bisect import bisect_left


def _nonnegative_integer(value):
    return isinstance(value, int) and not isinstance(value, bool) and value >= 0


def _index(network, data):
    """Build suffix minima once; later departures can arrive earlier."""
    cached = getattr(network, "_transit_seek_timetable_index", None)
    if cached is not None and cached[0] is data:
        return cached[1]
    result = {}
    for edge in data.get("edges", []):
        connections = edge.get("departures", [])
        walk_seconds = edge.get("walk_seconds")
        if walk_seconds is not None and (not _nonnegative_integer(walk_seconds) or walk_seconds == 0):
            raise ValueError("invalid walking time")
        if not isinstance(connections, (list, tuple)):
            raise ValueError("invalid scheduled departures")
        for pair in connections:
            if (not isinstance(pair, (list, tuple)) or len(pair) != 2
                    or not all(_nonnegative_integer(t) for t in pair) or pair[1] < pair[0]):
                raise ValueError("invalid scheduled departure or arrival")
        if connections:
            pairs = sorted((departure, arrival) for departure, arrival in connections)
            starts = [departure for departure, _ in pairs]
            best_arrivals = [0] * len(pairs)
            best = None
            for i in range(len(pairs) - 1, -1, -1):
                arrival = pairs[i][1]
                best = arrival if best is None else min(best, arrival)
                best_arrivals[i] = best
        else:
            starts, best_arrivals = [], []
        result[edge["from"], edge["to"]] = (starts, best_arrivals, walk_seconds)
    try:
        network._transit_seek_timetable_index = (data, result)
    except (AttributeError, TypeError):
        # A caller may supply an immutable or slotted network object.
        pass
    return result


def travel_option(network, origin: str, destination: str, elapsed: int) -> tuple[int, str] | None:
    """Return (seconds including wait, mode), or None if the edge is unavailable.

    Elapsed time is measured from the graph's local scheduled start. A walk is
    always available when present; transit selects the earliest arrival among
    all departures at or after the current time. Legacy graphs use static costs.
    """
    if not _nonnegative_integer(elapsed):
        raise ValueError("elapsed must be a nonnegative integer number of seconds")
    edge = network.edges.get(origin, {}).get(destination)
    if edge is None:
        return None
    data = getattr(network, "data", None)
    schedule = data.get("schedule") if isinstance(data, dict) else None
    if schedule is None:
        return edge
    if not isinstance(schedule, dict) or schedule.get("format") != "transit-seek-timetable-v1":
        raise ValueError("unsupported timetable format")
    start = schedule.get("start_time_seconds")
    if not _nonnegative_integer(start):
        raise ValueError("invalid timetable start time")
    now = start + elapsed
    starts, arrivals, walk_seconds = _index(network, data).get((origin, destination), ([], [], None))
    choices = []
    if walk_seconds is not None:
        choices.append((walk_seconds, "walk"))
    position = bisect_left(starts, now)
    if position < len(starts):
        choices.append((arrivals[position] - now, "transit"))
    return min(choices, key=lambda option: (option[0], option[1] != "walk")) if choices else None


def travel_seconds(network, origin: str, destination: str, elapsed: int) -> int | None:
    """Return the quickest available travel time including wait, or None."""
    option = travel_option(network, origin, destination, elapsed)
    return option[0] if option is not None else None
