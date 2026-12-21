"""Deterministic two-seeker game and its public observation interfaces."""
from __future__ import annotations

import copy
import hashlib
import importlib
import json
import math
from collections import defaultdict
from dataclasses import dataclass

from . import clues


def _integer(value):
    return isinstance(value, int) and not isinstance(value, bool)


class InvalidAction(ValueError):
    """The active seeker's action was not available at the start of the turn."""


class InvalidHiderAction(ValueError):
    """The hider's action was not available at the start of the turn."""


class Network:
    def __init__(self, data: dict):
        if not isinstance(data, dict) or data.get("format") not in ("transit-seek-graph-v1", "transit-seek-graph-v2"):
            raise ValueError("unsupported graph format")
        # The timetable implementation needs the original graph, including its schedule.
        self.data = data
        self.nodes = {}
        for node in data.get("nodes", []):
            sid, x, y = node.get("id"), node.get("x_m"), node.get("y_m")
            if not isinstance(sid, str) or not sid or sid in self.nodes or not _integer(x) or not _integer(y):
                raise ValueError("invalid or duplicate graph node")
            public_node = {"id": sid, "x_m": x, "y_m": y}
            for field in ("routes", "amenities"):
                if field in node:
                    value = node[field]
                    if not isinstance(value, list) or any(not isinstance(item, str) or not item for item in value):
                        raise ValueError(f"node {field} must be a list of nonempty strings")
                    public_node[field] = list(value)
            if "area" in node:
                if not isinstance(node["area"], str):
                    raise ValueError("node area must be a string")
                public_node["area"] = node["area"]
            self.nodes[sid] = public_node
        if len(self.nodes) < 3:
            raise ValueError("network needs at least three stops")
        self.edges = defaultdict(dict)
        self.outgoing_modes = defaultdict(set)
        public_edges = []
        for edge in data.get("edges", []):
            a, b, seconds = edge.get("from"), edge.get("to"), edge.get("seconds")
            mode = edge.get("mode")
            if (not isinstance(a, str) or not isinstance(b, str) or a not in self.nodes or b not in self.nodes
                    or a == b or not _integer(seconds)
                    or seconds < 1 or mode not in ("walk", "transit") or b in self.edges[a]):
                raise ValueError("invalid or duplicate graph edge")
            self.edges[a][b] = (seconds, mode)
            if data.get("schedule") is None:
                self.outgoing_modes[a].add(mode)
            else:
                # An edge can offer both options, regardless of its static label.
                if edge.get("departures"):
                    self.outgoing_modes[a].add("transit")
                if edge.get("walk_seconds") is not None:
                    self.outgoing_modes[a].add("walk")
            # Edge fields such as scheduled departures are public game data.
            public_edges.append(copy.deepcopy(edge))
        # Source provenance remains private; schedule fields within metadata are public.
        self.public = {key: copy.deepcopy(value) for key, value in data.items()
                       if key not in ("nodes", "edges", "metadata")}
        self.public["nodes"] = sorted(copy.deepcopy(list(self.nodes.values())), key=lambda n: n["id"])
        self.public["edges"] = sorted(public_edges, key=lambda e: (e["from"], e["to"]))
        metadata = data.get("metadata", {})
        if not isinstance(metadata, dict):
            raise ValueError("graph metadata must be an object")
        schedule_prefixes = ("timetable", "schedule", "service_", "departure", "arrival",
                             "start_", "end_", "time_", "timezone")
        public_metadata = {key: copy.deepcopy(value) for key, value in metadata.items()
                           if isinstance(key, str) and key.startswith(schedule_prefixes)}
        if public_metadata:
            self.public["metadata"] = public_metadata
        try:
            encoded = json.dumps(data, sort_keys=True, separators=(",", ":"),
                                 ensure_ascii=False, allow_nan=False).encode("utf-8")
        except (TypeError, ValueError) as exc:
            raise ValueError("graph must contain JSON data") from exc
        # Unlike the public projection, this includes provenance and every schedule field.
        self.fingerprint = hashlib.sha256(encoded).hexdigest()

    def starts(self):
        first = min(self.nodes, key=lambda sid: (-len(self.edges.get(sid, {})), sid))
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


# The public cycle does not depend on the target or the episode seed. This avoids
# giving away information about either through a played card's identity.
CARD_CYCLE = ("supply", "detour", "interference", "congestion", "ward", "recon",
              "detour", "congestion", "supply", "interference", "ward", "recon")
CARD_COSTS = {"supply": 0, "detour": 2, "interference": 2,
              "congestion": 3, "ward": 1, "recon": 1}
HAND_LIMIT = 4
RESOURCE_LIMIT = 6
MESSAGE_LIMIT = 160


class Game:
    """A stationary hider, alternating independent seekers and a shared clock.

    The game owns hidden state. Neither seeker observation nor public turn events
    include the target, seed, hand, or future cards. Hider choices take effect
    after this turn's already-selected seeker action, except for private economy.
    """
    seeker_count = 2

    def __init__(self, network: Network, seed: int, rules: Rules = Rules(), *, starts=None, target=None):
        if not _integer(seed):
            raise ValueError("seed must be an integer")
        self.network, self.rules = network, rules
        self.positions = list(starts if starts is not None else network.starts()[:self.seeker_count])
        if len(self.positions) != self.seeker_count or len(set(self.positions)) != self.seeker_count or any(p not in network.nodes for p in self.positions):
            raise ValueError("distinct starting stops required for each seeker")
        self.candidates = set(network.nodes) - set(self.positions)
        ordered = sorted(self.candidates)
        if target is None:
            draw = hashlib.sha256(f"transit-seek-v2:{seed}".encode()).digest()
            target = ordered[int.from_bytes(draw, "big") % len(ordered)]
        if target not in self.candidates:
            raise ValueError("target must be a non-starting stop")
        self._target, self.seed = target, seed
        self.elapsed = 0
        self.actions = 0
        self.questions = 0
        self.travel_seconds = 0
        self.information_bits = 0.0
        self.active_seeker = 0
        self.last_moves = [None] * self.seeker_count
        self._ready_at = {kind: 0 for kind in clues.COOLDOWNS}
        self.hider_resources = 0
        self.hider_resources_earned = 0
        self.hider_cards_played = 0
        self._deck_index = 0
        self._hand = []
        self._draw(3)
        self.curses = [{"detour": False, "interference": False, "ward": False} for _ in range(self.seeker_count)]
        self.congestion_moves = 0
        self.last_event = None
        self.denied_action = None
        self.done = False
        self.reason = None
        self.events = []

    @property
    def deadline(self):
        return self.rules.time_budget_seconds

    def _answer(self, action, stop):
        return clues.answer(self.network, action, self.positions, self.last_moves, self.active_seeker, stop)

    def payout(self, kind):
        return 1

    def _draw(self, count):
        for _ in range(count):
            if len(self._hand) >= HAND_LIMIT:
                break
            self._hand.append(CARD_CYCLE[self._deck_index % len(CARD_CYCLE)])
            self._deck_index += 1

    def _cooldowns(self):
        return {kind: max(0, ready - self.actions) for kind, ready in self._ready_at.items()}

    def _travel(self, origin, destination):
        # Keep compatibility with an optional older timetable implementation
        # that supplies travel_seconds but not the selected mode.
        try:
            timetable = importlib.import_module(".timetable", __package__)
        except ModuleNotFoundError as exc:
            if exc.name != f"{__package__}.timetable":
                raise
            return self.network.edges[origin][destination]
        if hasattr(timetable, "travel_option"):
            option = timetable.travel_option(self.network, origin, destination, self.elapsed)
        else:
            seconds = timetable.travel_seconds(self.network, origin, destination, self.elapsed)
            option = None if seconds is None else (seconds, self.network.edges[origin][destination][1])
        if option is not None:
            if (not isinstance(option, (tuple, list)) or len(option) != 2
                    or not _integer(option[0]) or option[0] < 0 or option[1] not in ("walk", "transit")):
                raise ValueError("timetable returned an invalid travel option")
        return option

    def legal_actions(self):
        if self.done:
            return []
        seeker = self.active_seeker
        origin = self.positions[seeker]
        actions = [{"type": "move", "seeker": seeker, "to": destination}
                   for destination in sorted(self.network.edges.get(origin, {}))
                   if self._travel(origin, destination) is not None]
        actions.extend(clues.available(self.network, self.positions, self.last_moves,
                                       seeker, self._cooldowns()))
        for curse in ("detour", "interference"):
            if self.curses[seeker][curse]:
                actions.append({"type": "clear_curse", "curse": curse})
        if self.congestion_moves:
            actions.append({"type": "clear_curse", "curse": "congestion"})
        actions.extend([{"type": "wait", "seconds": 60}, {"type": "wait", "seconds": 300}, {"type": "pass"}])
        return actions

    def _hider_legal_actions(self):
        if self.done:
            return []
        actions = [{"type": "pass"}]
        for card in dict.fromkeys(self._hand):
            if self.hider_resources < CARD_COSTS[card]:
                continue
            if card in ("detour", "interference"):
                actions.extend({"type": "play", "card": card, "seeker": seeker}
                               for seeker in range(self.seeker_count) if not self.curses[seeker][card])
            elif card == "ward":
                actions.extend({"type": "play", "card": card, "seeker": seeker}
                               for seeker in range(self.seeker_count)
                               if not self.curses[seeker]["ward"] and
                               (self.curses[seeker]["detour"] or self.curses[seeker]["interference"]))
            elif card != "congestion" or not self.congestion_moves:
                actions.append({"type": "play", "card": card})
        return actions

    def observation(self):
        return {"positions": list(self.positions), "active_seeker": self.active_seeker,
                "candidates": sorted(self.candidates), "elapsed_seconds": self.elapsed,
                "time_budget_seconds": self.deadline,
                "question_cost_seconds": self.rules.question_cost_seconds, "actions": self.actions,
                "max_actions": self.rules.max_actions, "last_moves": copy.deepcopy(self.last_moves),
                "cooldowns": self._cooldowns(), "hider_resources": self.hider_resources,
                "curses": {"seekers": copy.deepcopy(self.curses), "congestion_moves": self.congestion_moves},
                "last_event": copy.deepcopy(self.last_event), "legal_actions": self.legal_actions()}

    def hider_observation(self):
        public = self.observation()
        public["seeker_legal_actions"] = public.pop("legal_actions")
        public.update({"target": self._target, "hand": list(self._hand),
                       "legal_actions": self._hider_legal_actions()})
        return public

    @staticmethod
    def _validate(action, legal, error):
        if not isinstance(action, dict):
            raise error("action must be a JSON object")
        message = action.get("message")
        if "message" in action and (not isinstance(message, str) or len(message) > MESSAGE_LIMIT):
            raise error(f"message must be a string of at most {MESSAGE_LIMIT} characters")
        # bool compares equal to integers in Python; never accept it as a seeker ID.
        if "seeker" in action and (not _integer(action["seeker"]) or action["seeker"] not in (0, 1)):
            raise error("seeker must be 0 or 1")
        bare = {key: value for key, value in action.items() if key != "message"}
        if bare not in legal:
            raise error("action is not legal at the start of this turn")
        return copy.deepcopy(action)

    def _play_hider(self, action):
        if action["type"] == "pass":
            return None
        card = action["card"]
        self._hand.remove(card)
        self.hider_resources -= CARD_COSTS[card]
        self.hider_cards_played += 1
        if card == "supply":
            self.hider_resources = min(RESOURCE_LIMIT, self.hider_resources + 2)
        elif card == "recon":
            self._draw(2)
        else:
            return (card, action.get("seeker"))
        return None

    def _arm_hider_effect(self, pending):
        if pending is None:
            return None
        card, seeker = pending
        if card == "congestion":
            self.congestion_moves = 2
        elif card == "ward" and not (self.curses[seeker]["detour"] or self.curses[seeker]["interference"]):
            return "fizzled"
        else:
            self.curses[seeker][card] = True
        return "armed"

    def _cost(self, action):
        kind = action["type"]
        seeker = self.active_seeker
        modifiers = []
        mode = None
        if kind == "move":
            option = self._travel(self.positions[seeker], action["to"])
            # A legal move was just checked at the same clock; schedules are pure.
            if option is None:
                raise ValueError("timetable changed during a turn")
            cost, mode = option
            if self.curses[seeker]["detour"]:
                modifiers.append(("detour", 180))
            if self.congestion_moves:
                modifiers.append(("congestion", 90))
        elif kind in clues.COSTS:
            cost = clues.cost(kind, self.rules.question_cost_seconds)
            if self.curses[seeker]["interference"]:
                modifiers.append(("interference", 180))
        elif kind == "clear_curse":
            cost = 90
        elif kind == "wait":
            cost = action["seconds"]
        else:
            cost = min(60, self.deadline - self.elapsed)
        return cost + sum(seconds for _, seconds in modifiers), modifiers, mode

    def _finish(self, reason):
        self.done, self.reason = True, reason

    def step(self, action: dict, hider_action=None):
        if self.done:
            raise InvalidAction("episode has ended")
        # Both choices are checked against the same pre-turn state. Invalid input
        # changes nothing, and a hider play cannot revoke the submitted action.
        action = self._validate(action, self.legal_actions(), InvalidAction)
        hider_action = self._validate({"type": "pass"} if hider_action is None else hider_action,
                                      self._hider_legal_actions(), InvalidHiderAction)
        cost, modifiers, mode = self._cost(action)
        seeker, kind = self.active_seeker, action["type"]
        pending = self._play_hider(hider_action)
        event = {"type": kind, "seeker": seeker, "action": action, "hider_action": hider_action}
        if self.elapsed + cost > self.deadline:
            self.denied_action = copy.deepcopy(action)
            event.update({"denied": True, "seconds": 0, "required_seconds": cost})
            status = self._arm_hider_effect(pending)
            if status:
                event["hider_effect"] = status
            self._finish("time_budget")
            self.last_event = event
            self.events.append(event)
            return
        self.elapsed += cost
        self.actions += 1
        event["seconds"] = cost
        if modifiers:
            event["modifiers"] = [{"type": name, "seconds": seconds} for name, seconds in modifiers]
        if kind == "move":
            origin, destination = self.positions[seeker], action["to"]
            self.positions[seeker] = destination
            self.last_moves[seeker] = [origin, destination]
            self.travel_seconds += cost
            if self.curses[seeker]["detour"]:
                self.curses[seeker]["detour"] = False
            if self.congestion_moves:
                self.congestion_moves -= 1
            self._remove_orphan_ward(seeker)
            found = destination == self._target
            event.update({"from": origin, "to": destination, "mode": mode, "captured": found})
            if found:
                self.candidates = {destination}
                self._finish("capture")
            else:
                self.candidates.discard(destination)
        elif kind in clues.COSTS:
            self.questions += 1
            answer = self._answer(action, self._target)
            before = len(self.candidates)
            self.candidates = {sid for sid in self.candidates if
                               self._answer(action, sid) == answer}
            gain = math.log2(before / len(self.candidates))
            self.information_bits += gain
            self._ready_at[kind] = self.actions + clues.COOLDOWNS[kind]
            if self.curses[seeker]["interference"]:
                self.curses[seeker]["interference"] = False
                self._remove_orphan_ward(seeker)
            payout = self.payout(kind)
            earned = min(payout, RESOURCE_LIMIT - self.hider_resources)
            self.hider_resources += earned
            self.hider_resources_earned += earned
            self._draw(payout)
            event.update({"answer": answer, "candidates_before": before, "candidates_after": len(self.candidates),
                          "information_bits": round(gain, 9), "hider_resources_earned": earned})
        elif kind == "clear_curse":
            curse = action["curse"]
            if curse == "congestion":
                self.congestion_moves = 0
                cleared = curse
            elif self.curses[seeker]["ward"]:
                self.curses[seeker]["ward"] = False
                cleared = "ward"
            else:
                self.curses[seeker][curse] = False
                cleared = curse
            self._remove_orphan_ward(seeker)
            event["cleared"] = cleared
        status = self._arm_hider_effect(pending)
        if status:
            event["hider_effect"] = status
        self.last_event = event
        self.events.append(event)
        self.active_seeker = (seeker + 1) % self.seeker_count
        if not self.done and self.actions >= self.rules.max_actions:
            self._finish("action_limit")
        elif not self.done and self.elapsed >= self.deadline:
            self._finish("time_budget")

    def _remove_orphan_ward(self, seeker):
        effects = self.curses[seeker]
        if not effects["detour"] and not effects["interference"]:
            effects["ward"] = False

    def result(self):
        if not self.done:
            raise ValueError("episode is still running")
        result = {"seed": self.seed, "target": self._target, "captured": self.reason == "capture", "reason": self.reason,
                  "actions": self.actions, "questions": self.questions, "elapsed_seconds": self.elapsed,
                  "travel_seconds": self.travel_seconds, "information_bits": round(self.information_bits, 9),
                  "remaining_candidates": len(self.candidates), "hider_resources_earned": self.hider_resources_earned,
                  "hider_cards_played": self.hider_cards_played, "events": copy.deepcopy(self.events)}
        if self.denied_action is not None:
            result["terminal_action"] = copy.deepcopy(self.denied_action)
        return result
