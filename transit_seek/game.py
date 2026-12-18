"""Deterministic hidden-state game and its public observation interface."""
from __future__ import annotations

import hashlib
import json
import math
from collections import defaultdict
from dataclasses import dataclass


def _integer(value):
    return isinstance(value, int) and not isinstance(value, bool)


class InvalidAction(ValueError):
    pass


class Network:
    def __init__(self, data: dict):
        if data.get("format") != "transit-seek-graph-v1":
            raise ValueError("unsupported graph format")
        self.nodes = {}
        for node in data.get("nodes", []):
            sid, x, y = node.get("id"), node.get("x_m"), node.get("y_m")
            if not isinstance(sid, str) or not sid or sid in self.nodes or not _integer(x) or not _integer(y):
                raise ValueError("invalid or duplicate graph node")
            self.nodes[sid] = {"id": sid, "x_m": x, "y_m": y}
        if len(self.nodes) < 3:
            raise ValueError("network needs at least three stops")
        self.edges = defaultdict(dict)
        for edge in data.get("edges", []):
            a, b, cost = edge.get("from"), edge.get("to"), edge.get("seconds")
            mode = edge.get("mode")
            if (a not in self.nodes or b not in self.nodes or a == b or not _integer(cost)
                    or cost < 1 or mode not in ("walk", "transit") or b in self.edges[a]):
                raise ValueError("invalid or duplicate graph edge")
            self.edges[a][b] = (cost, mode)
        self.public = {"format": "transit-seek-graph-v1", "nodes": sorted(self.nodes.values(), key=lambda n: n["id"]),
                       "edges": sorted(({"from": a, "to": b, "seconds": cost, "mode": mode}
                                        for a, adjacent in self.edges.items() for b, (cost, mode) in adjacent.items()),
                                       key=lambda e: (e["from"], e["to"]))}
        encoded = json.dumps(self.public, sort_keys=True, separators=(",", ":")).encode()
        self.fingerprint = hashlib.sha256(encoded).hexdigest()

    def starts(self):
        first = min(self.nodes, key=lambda sid: (-len(self.edges[sid]), sid))
        a = self.nodes[first]
        second = min((sid for sid in self.nodes if sid != first),
                     key=lambda sid: (-((self.nodes[sid]["x_m"] - a["x_m"]) ** 2 +
                                        (self.nodes[sid]["y_m"] - a["y_m"]) ** 2), sid))
        return [first, second]


@dataclass(frozen=True)
class Rules:
    time_budget_seconds: int = 10800
    question_cost_seconds: int = 300
    max_actions: int = 100

    def __post_init__(self):
        if any(not _integer(v) or v <= 0 for v in (self.time_budget_seconds, self.question_cost_seconds, self.max_actions)):
            raise ValueError("all rule values must be positive integers")


class Game:
    """A stationary hidden stop; two centrally controlled seeker tokens.

    State and seed belong to the evaluator. Observations expose only public map,
    positions, candidates and truthful answers, never the target or seed.
    """
    def __init__(self, network: Network, seed: int, rules: Rules = Rules(), *, starts=None, target=None):
        if not _integer(seed):
            raise ValueError("seed must be an integer")
        self.network, self.rules = network, rules
        self.positions = list(starts if starts is not None else network.starts())
        if len(self.positions) != 2 or len(set(self.positions)) != 2 or any(p not in network.nodes for p in self.positions):
            raise ValueError("two distinct starting stops are required")
        self.candidates = set(network.nodes) - set(self.positions)
        ordered = sorted(self.candidates)
        if target is None:
            # Stable across Python versions; the seed must remain private during evaluation.
            draw = hashlib.sha256(f"transit-seek-v1:{seed}".encode()).digest()
            target = ordered[int.from_bytes(draw, "big") % len(ordered)]
        if target not in self.candidates:
            raise ValueError("target must be a non-starting stop")
        self._target = target
        self.seed = seed
        self.elapsed = 0
        self.actions = 0
        self.questions = 0
        self.travel_seconds = 0
        self.information_bits = 0.0
        self.last_event = None
        self.denied_action = None
        self.done = False
        self.reason = None
        self.events = []

    def observation(self):
        return {"positions": list(self.positions), "candidates": sorted(self.candidates),
                "elapsed_seconds": self.elapsed, "time_budget_seconds": self.rules.time_budget_seconds,
                "question_cost_seconds": self.rules.question_cost_seconds, "actions": self.actions,
                "max_actions": self.rules.max_actions, "last_event": self.last_event}

    def _finish(self, reason):
        self.done, self.reason = True, reason

    def step(self, action: dict):
        if self.done:
            raise InvalidAction("episode has ended")
        if not isinstance(action, dict):
            raise InvalidAction("action must be a JSON object")
        kind = action.get("type")
        if kind == "move":
            seeker, destination = action.get("seeker"), action.get("to")
            if not _integer(seeker) or seeker not in (0, 1) or not isinstance(destination, str):
                raise InvalidAction("move requires seeker 0 or 1 and a destination ID")
            edge = self.network.edges[self.positions[seeker]].get(destination)
            if edge is None:
                raise InvalidAction("destination is not an outgoing neighbour")
            cost, mode = edge
            event = {"type": "move", "seeker": seeker, "from": self.positions[seeker], "to": destination, "seconds": cost, "mode": mode}
        elif kind == "ask_axis":
            axis, threshold = action.get("axis"), action.get("threshold_m")
            if axis not in ("x", "y") or not _integer(threshold):
                raise InvalidAction("ask_axis requires axis x or y and an integer threshold_m")
            predicate = lambda sid: self.network.nodes[sid][axis + "_m"] <= threshold
            cost = self.rules.question_cost_seconds
            event = {"type": kind, "axis": axis, "threshold_m": threshold, "seconds": cost}
        elif kind == "ask_radius":
            center, radius = action.get("center"), action.get("radius_m")
            if not isinstance(center, str) or center not in self.network.nodes or not _integer(radius) or radius < 0:
                raise InvalidAction("ask_radius requires a known center and a nonnegative integer radius_m")
            c = self.network.nodes[center]
            predicate = lambda sid: ((self.network.nodes[sid]["x_m"] - c["x_m"]) ** 2 +
                                     (self.network.nodes[sid]["y_m"] - c["y_m"]) ** 2 <= radius ** 2)
            cost = self.rules.question_cost_seconds
            event = {"type": kind, "center": center, "radius_m": radius, "seconds": cost}
        else:
            raise InvalidAction("unknown action type")
        if self.elapsed + cost > self.rules.time_budget_seconds:
            self.denied_action = dict(action)
            self._finish("time_budget")
            return
        self.elapsed += cost
        self.actions += 1
        if kind == "move":
            self.positions[seeker] = destination
            self.travel_seconds += cost
            found = destination == self._target
            event["captured"] = found
            if found:
                self.candidates = {destination}
                self._finish("capture")
            else:
                self.candidates.discard(destination)
        else:
            self.questions += 1
            before = len(self.candidates)
            answer = predicate(self._target)
            self.candidates = {sid for sid in self.candidates if predicate(sid) == answer}
            # Realized information gain under a uniform distribution over remaining stops.
            gain = math.log2(before / len(self.candidates))
            self.information_bits += gain
            event.update({"answer": answer, "candidates_before": before, "candidates_after": len(self.candidates),
                          "information_bits": round(gain, 9)})
        self.last_event = event
        self.events.append(event)
        if not self.done and self.actions >= self.rules.max_actions:
            self._finish("action_limit")
        elif not self.done and self.elapsed >= self.rules.time_budget_seconds:
            self._finish("time_budget")

    def result(self):
        if not self.done:
            raise ValueError("episode is still running")
        result = {"seed": self.seed, "target": self._target, "captured": self.reason == "capture", "reason": self.reason,
                "actions": self.actions, "questions": self.questions, "elapsed_seconds": self.elapsed,
                "travel_seconds": self.travel_seconds, "information_bits": round(self.information_bits, 9),
                "remaining_candidates": len(self.candidates), "events": self.events}
        if self.denied_action is not None:
            result["terminal_action"] = self.denied_action
        return result
