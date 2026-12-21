"""Earliest arrival on the public FIFO scheduled graph."""

import heapq
import math
from .timetable import travel_option


def routes(network, origin, elapsed):
    """Earliest arrivals on the public timetable; ties break by stop ID."""
    distances = {origin: 0}
    previous = {}
    queue = [(0, origin)]
    while queue:
        seconds, here = heapq.heappop(queue)
        if seconds != distances[here]:
            continue
        for dest in sorted(network.edges.get(here, {})):
            option = travel_option(network, here, dest, elapsed + seconds)
            if option is None:
                continue
            arrival = seconds + option[0]
            if arrival < distances.get(dest, math.inf):
                distances[dest] = arrival
                previous[dest] = here
                heapq.heappush(queue, (arrival, dest))
    return distances, previous


def first_hop(origin, target, previous):
    if target == origin:
        return None
    node = target
    while node in previous and previous[node] != origin:
        node = previous[node]
    return node if previous.get(node) == origin else None
