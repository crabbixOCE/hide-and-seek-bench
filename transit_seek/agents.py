"""Reference policies and the persistent JSON-lines subprocess transport."""
from __future__ import annotations

import heapq
import json
import math
import queue
import subprocess
import threading
import time
from collections import Counter

from . import clues


PROTOCOL = "transit-seek-agent-v2"
MAX_RESPONSE_CHARS = 1_000_000
MAX_JSON_DEPTH = 32


class AgentFailure(RuntimeError):
    """An agent could not be started or did not obey the transport protocol."""


def _reject_constant(_value):
    raise ValueError("non-finite JSON number")


def _check_depth(value):
    pending = [(value, 0)]
    while pending:
        item, depth = pending.pop()
        if depth > MAX_JSON_DEPTH:
            raise AgentFailure("agent response is nested too deeply")
        if isinstance(item, dict):
            pending.extend((child, depth + 1) for child in item.values())
        elif isinstance(item, list):
            pending.extend((child, depth + 1) for child in item)


class ProcessAgent:
    """One persistent process per player per episode; this is not a sandbox."""

    def __init__(self, argv, timeout_seconds=5.0):
        if not math.isfinite(timeout_seconds) or timeout_seconds <= 0:
            raise ValueError("agent timeout must be positive and finite")
        self.proc = subprocess.Popen(
            argv, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
            text=True, encoding="utf-8", bufsize=1,
        )
        self.timeout_seconds = timeout_seconds
        # Backpressure bounds memory even if an agent writes unsolicited responses.
        self.lines = queue.Queue(maxsize=2)
        self.stopped = threading.Event()
        self.writer = None
        self.sent_network = False
        self.reader = threading.Thread(target=self._read, daemon=True)
        self.reader.start()

    def _put_line(self, line):
        while not self.stopped.is_set():
            try:
                self.lines.put(line, timeout=0.1)
                return
            except queue.Full:
                pass

    def _read(self):
        try:
            while not self.stopped.is_set():
                line = self.proc.stdout.readline(MAX_RESPONSE_CHARS + 1)
                if not line:
                    break
                self._put_line(line)
                if len(line) > MAX_RESPONSE_CHARS or not line.endswith("\n"):
                    break
        except (OSError, UnicodeError, ValueError):
            pass
        finally:
            self._put_line(None)

    def request(self, message):
        """Send one request and read one response within a single deadline."""
        written = queue.Queue(maxsize=1)
        payload = json.dumps(message, separators=(",", ":"), allow_nan=False) + "\n"

        def send():
            try:
                self.proc.stdin.write(payload)
                self.proc.stdin.flush()
                written.put(None)
            except (BrokenPipeError, OSError, ValueError) as exc:
                written.put(exc)

        deadline = time.monotonic() + self.timeout_seconds
        self.writer = threading.Thread(target=send, daemon=True)
        self.writer.start()
        try:
            write_error = written.get(timeout=self.timeout_seconds)
            if write_error:
                raise AgentFailure("agent closed its input") from write_error
            line = self.lines.get(timeout=max(0, deadline - time.monotonic()))
        except queue.Empty as exc:
            raise AgentFailure("agent did not respond in time") from exc
        if line is None:
            raise AgentFailure("agent exited without a response")
        if len(line) > MAX_RESPONSE_CHARS:
            raise AgentFailure("agent response exceeds size limit")
        if not line.endswith("\n"):
            raise AgentFailure("agent response must end with a newline")
        try:
            value = json.loads(line, parse_constant=_reject_constant)
        except (ValueError, RecursionError) as exc:
            raise AgentFailure("agent returned invalid JSON") from exc
        if not isinstance(value, dict):
            raise AgentFailure("agent response must be a JSON object")
        _check_depth(value)
        return value

    def observe(self, network, observation, *, role, phase, seeker=None):
        request = {"protocol": PROTOCOL, "role": role, "phase": phase, "observation": observation}
        if seeker is not None:
            request["seeker"] = seeker
        if not self.sent_network:
            request["network"] = network.public
        action = self.request(request)
        self.sent_network = True
        return action

    def act(self, network, observation):
        return self.observe(network, observation, role="seeker", phase="turn",
                            seeker=observation.get("active_seeker"))

    def close(self):
        self.stopped.set()
        if self.proc.poll() is None:
            try:
                self.proc.kill()
            except ProcessLookupError:
                pass
        self.proc.wait()
        if self.writer:
            self.writer.join(timeout=1)
        self.reader.join(timeout=1)
        for stream in (self.proc.stdin, self.proc.stdout):
            try:
                stream.close()
            except (BrokenPipeError, OSError, ValueError):
                pass


def _distances_from(network, origins):
    distances = {origin: 0 for origin in origins}
    heap = [(0, origin) for origin in distances]
    heapq.heapify(heap)
    while heap:
        cost, node = heapq.heappop(heap)
        if cost != distances[node]:
            continue
        for other, (seconds, _) in sorted(network.edges.get(node, {}).items()):
            new = cost + seconds
            if new < distances.get(other, math.inf):
                distances[other] = new
                heapq.heappush(heap, (new, other))
    return distances


def baseline_hide(network, observation, *, draw=0):
    """Choose among stops furthest, by travel time, from the nearer start."""
    legal = observation["legal_hiding_stops"]
    if not legal:
        raise ValueError("no legal hiding stop")
    distances = _distances_from(network, observation["positions"])
    ranked = sorted(legal, key=lambda sid: (-distances.get(sid, math.inf), sid))
    # The evaluator's deterministic draw varies built-in opponents across
    # episodes. Standalone examples use the most distant stop by default.
    pool = ranked[:min(len(ranked), max(2, (len(ranked) + 3) // 4))]
    return {"type": "hide", "stop": pool[draw % len(pool)]}


def _shortest_move(network, observation):
    active = observation["active_seeker"]
    origin = observation["positions"][active]
    candidates = set(observation["candidates"]) - {origin}
    legal = observation["legal_actions"]
    moves = {a["to"]: a for a in legal if a.get("type") == "move" and isinstance(a.get("to"), str)}
    # Seed the search with legal first steps. Later steps use the public graph.
    heap = []
    best = {}
    for destination in sorted(moves):
        edge = network.edges.get(origin, {}).get(destination)
        if edge is not None:
            cost = edge[0]
            best[destination] = (cost, destination)
            heapq.heappush(heap, (cost, destination, destination))
    while heap:
        cost, node, first = heapq.heappop(heap)
        if best.get(node) != (cost, first):
            continue
        if node in candidates:
            return dict(moves[first])
        for other, (seconds, _) in sorted(network.edges.get(node, {}).items()):
            choice = (cost + seconds, first)
            if choice < best.get(other, (math.inf, "")):
                best[other] = choice
                heapq.heappush(heap, (choice[0], other, first))
    if moves:
        return dict(moves[min(moves)])
    for action in legal:
        if action.get("type") in ("wait", "pass"):
            return dict(action)
    raise ValueError("no legal move, wait or pass action")


def _question_gain(network, observation, action):
    """Expected information from public candidate partitions, in bits."""
    if action.get("type") not in clues.COSTS:
        return None
    candidates = observation["candidates"]
    positions = observation["positions"]
    if action["type"] == "ask_relative" and len(positions) == 1:
        positions = [positions[0], observation["start"]]
    answers = Counter(clues.answer(network, action, positions,
                                   observation["last_moves"], observation["active_seeker"], sid)
                      for sid in candidates)
    return sum(-(count / len(candidates)) * math.log2(count / len(candidates)) for count in answers.values())


def baseline_action(network, observation, policy="info"):
    """Choose only ready-to-use legal actions, using the active seeker's view."""
    if policy not in ("info", "search"):
        raise ValueError("unknown seeker policy")
    candidates = observation["candidates"]
    if policy == "info" and len(candidates) > 1:
        choices = []
        for index, action in enumerate(observation["legal_actions"]):
            gain = _question_gain(network, observation, action)
            if gain:
                cost = clues.cost(action["type"], observation["question_cost_seconds"])
                effects = observation.get("curses", {}).get("seekers", [])
                if effects and effects[observation["active_seeker"]].get("interference"):
                    cost += 180
                if observation["elapsed_seconds"] + cost <= observation["time_budget_seconds"]:
                    choices.append((-gain / cost, index, action))
        if choices:
            return dict(min(choices, key=lambda choice: (choice[0], choice[1]))[2])
    return _shortest_move(network, observation)


def baseline_hider_action(network, observation):
    """Build resources and apply a useful effect to the next active seeker."""
    legal = observation["legal_actions"]
    following = 1 - observation.get("active_seeker", 0)
    # A newly played curse takes effect after the current action. With several
    # candidates left the next seeker is more likely to ask than to travel.
    attacks = ("interference", "detour") if len(observation.get("candidates", [])) > 1 else ("detour", "interference")
    for card in ("supply", *attacks, "congestion", "ward", "recon"):
        matches = [action for action in legal if action.get("type") == "play" and action.get("card") == card]
        if matches:
            return dict(min(matches, key=lambda action: action.get("seeker", following) != following))
    # Keep the policy usable with other engine-provided legal card actions.
    for action in legal:
        if action.get("type") != "pass":
            return dict(action)
    return {"type": "pass"}


def baseline_hide_transit(network, observation):
    """Choose the next edge toward a far reachable stop, then lock on arrival."""
    from .routing import routes

    here, start = observation["hiding_stop"], observation["start"]
    distances, previous = routes(network, start, 0)
    target = min((s for s, t in distances.items()
                  if s != start and t <= observation["hide_budget_seconds"]),
                 key=lambda s: (-distances[s], s))
    while target in previous and previous[target] != here:
        target = previous[target]
    move = {"type": "hider_move", "to": target}
    if target in previous and move in observation["legal_actions"]:
        return move
    return {"type": "lock_in"}
