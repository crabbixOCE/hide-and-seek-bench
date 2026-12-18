"""Deterministic reference policies and a JSONL subprocess adapter."""
from __future__ import annotations

import heapq
import json
import queue
import subprocess
import threading
import time


def _shortest_move(network, observation):
    candidates = set(observation["candidates"])
    choices = []
    for seeker, origin in enumerate(observation["positions"]):
        heap = [(0, origin, None)]
        best = {origin: 0}
        first_step = {origin: None}
        while heap:
            cost, node, _ = heapq.heappop(heap)
            if cost != best[node]:
                continue
            if node in candidates and node != origin:
                choices.append((cost, node, seeker, first_step[node]))
                break
            for other, (seconds, _) in sorted(network.edges[node].items()):
                new = cost + seconds
                step = other if node == origin else first_step[node]
                if other not in best or (new, step) < (best[other], first_step[other]):
                    best[other], first_step[other] = new, step
                    heapq.heappush(heap, (new, other, step))
    if not choices:
        raise ValueError("no candidate is reachable from either seeker")
    _, _, seeker, destination = min(choices)
    return {"type": "move", "seeker": seeker, "to": destination}


def baseline_action(network, observation, policy="info"):
    candidates = observation["candidates"]
    if policy == "info" and len(candidates) > 1 and observation["elapsed_seconds"] + observation["question_cost_seconds"] <= observation["time_budget_seconds"]:
        choices = []
        for axis in ("x", "y"):
            values = sorted(network.nodes[sid][axis + "_m"] for sid in candidates)
            for i in range(1, len(values)):
                if values[i - 1] != values[i]:
                    choices.append((abs(2 * i - len(values)), axis, values[i - 1]))
        if choices:
            _, axis, threshold = min(choices)
            return {"type": "ask_axis", "axis": axis, "threshold_m": threshold}
    return _shortest_move(network, observation)


class AgentFailure(RuntimeError):
    pass


class ProcessAgent:
    """One long-lived process per episode. This protocol is not a security sandbox."""
    def __init__(self, argv, timeout_seconds=5.0):
        self.proc = subprocess.Popen(argv, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                                     text=True, encoding="utf-8", bufsize=1)
        self.timeout_seconds = timeout_seconds
        self.lines = queue.Queue()
        self.writer = None
        self.reader = threading.Thread(target=self._read, daemon=True)
        self.reader.start()

    def _read(self):
        try:
            while True:
                line = self.proc.stdout.readline(1_000_001)
                if not line:
                    break
                self.lines.put(line)
                if len(line) > 1_000_000 or not line.endswith("\n"):
                    break
        finally:
            self.lines.put(None)

    def request(self, message):
        written = queue.Queue(maxsize=1)

        def send():
            try:
                self.proc.stdin.write(json.dumps(message, separators=(",", ":")) + "\n")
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
            raise AgentFailure("agent did not respond in time or exited") from exc
        if line is None:
            raise AgentFailure("agent exited without a response")
        if len(line) > 1_000_000:
            raise AgentFailure("agent response exceeds size limit")
        if not line.endswith("\n"):
            raise AgentFailure("agent response must end with a newline")
        try:
            value = json.loads(line)
        except json.JSONDecodeError as exc:
            raise AgentFailure("agent returned invalid JSON") from exc
        if not isinstance(value, dict):
            raise AgentFailure("agent response must be a JSON object")
        return value

    def act(self, network, observation):
        return self.request({"protocol": "transit-seek-agent-v1", "network": network.public, "observation": observation})

    def close(self):
        self.proc.kill()
        self.proc.wait()
        if self.writer:
            self.writer.join(timeout=1)
        self.reader.join(timeout=1)
        for stream in (self.proc.stdin, self.proc.stdout):
            try:
                stream.close()
            except (BrokenPipeError, OSError):
                pass
