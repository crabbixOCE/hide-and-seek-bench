"""Journeys under the game's own movement rules.

The engine uses this to answer one question truthfully. The replay and the test
bots use it too. Players never see it.
"""
import bisect
import heapq
import math
from collections import defaultdict

from .open_game import WALK_DETOUR, WALK_LIMIT_M, WALK_MPS


class Routes:
    def __init__(self, city):
        self.city, self.near, self.calls = city, {}, defaultdict(list)
        for t, (_, _, calls) in enumerate(city.trips):
            for k, (s, arrive, _, _, off) in enumerate(calls):
                if off and k:
                    self.calls[s].append((arrive, t, k))
        for calls in self.calls.values():
            calls.sort()

    def walks(self, stop):
        if stop not in self.near:
            pairs = ((j, self.city.distance(stop, j)) for j in range(len(self.city.stops)) if j != stop)
            self.near[stop] = [(j, max(1, math.ceil(d*WALK_DETOUR/WALK_MPS))) for j, d in pairs if d <= WALK_LIMIT_M]
        return self.near[stop]

    def reaching(self, dests, start, by):
        """Every stop from which someone leaving at start can be at one of dests by the deadline."""
        late, heap, scanned = {}, [], {}

        def offer(stop, t):
            if t >= start and t > late.get(stop, -1):
                late[stop] = t
                heapq.heappush(heap, (-t, stop))
        for d in dests:
            offer(d, by)
        while heap:
            t, stop = heapq.heappop(heap)
            t = -t
            if t < late[stop]:
                continue
            for j, seconds in self.walks(stop):
                offer(j, t-seconds)
            calls = self.calls[stop]
            for arrive, trip, k in calls[bisect.bisect_left(calls, (start,)):bisect.bisect_right(calls, (t, math.inf))]:
                for i in range(k-1, scanned.get(trip, 0)-1, -1):
                    s, _, depart, up, _ = self.city.trips[trip][2][i]
                    if depart < start:
                        break
                    if up:
                        offer(s, depart)
                scanned[trip] = max(k, scanned.get(trip, 0))
        return set(late)

    def arrivals(self, origin, start, until, closed=None, to=None):
        """Earliest arrival at each stop, and the leg used. closed maps a route to its reopening time."""
        closed, best, leg, heap, aboard = closed or {}, {origin: start}, {}, [(start, origin)], {}

        def offer(stop, t, how):
            if t <= until and t < best.get(stop, until+1):
                best[stop], leg[stop] = t, how
                heapq.heappush(heap, (t, stop))
        while heap:
            t, stop = heapq.heappop(heap)
            if t > best[stop]:
                continue
            if stop == to:
                break
            for j, seconds in self.walks(stop):
                offer(j, t+seconds, ("walk", stop, j))
            for depart, trip, k in self.city.departures(stop, t):
                if depart > until:
                    break
                route, _, calls = self.city.trips[trip]
                last = aboard.get(trip, len(calls)-1)
                if k >= last or depart < closed.get(route, 0):
                    continue
                for s, arrive, _, _, off in calls[k+1:last+1]:
                    if off:
                        offer(s, arrive, ("ride", stop, s, trip, depart))
                aboard[trip] = k
        return best, leg

    @staticmethod
    def path(leg, stop):
        out = []
        while stop in leg:
            out.append(leg[stop])
            stop = leg[stop][1]
        return out[::-1]
