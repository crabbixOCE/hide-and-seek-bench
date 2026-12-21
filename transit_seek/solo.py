"""Single-seeker rules v3. V2 remains frozen for archival replays."""

from dataclasses import asdict
from .game import Game, Rules
from .agents import baseline_hider_action
from .routing import routes
import random


def placement(net, seed, strategy):
    origin = net.starts()[0]
    candidates = sorted(set(net.nodes) - {origin})
    if strategy == "deep":
        times = routes(net, origin, 0)[0]
        ranked = sorted((times[s], s) for s in candidates if s in times)
        if not ranked:
            raise ValueError("no reachable destinations")
        candidates = [s for _, s in reversed(ranked[-((len(ranked) + 3) // 4) :])]
    elif strategy != "uniform":
        raise ValueError("unknown hider")
    return random.Random(seed).choice(candidates)


class Solo(Game):
    seeker_count = 1

    def __init__(self, *args, prior=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.bonus = 0
        if prior is not None:
            if not set(prior) <= self.candidates or self._target not in prior:
                raise ValueError("invalid prior")
            self.candidates = set(prior)
        self.prior = sorted(self.candidates) if prior is not None else None

    def payout(self, kind):
        return {"ask_direction": 3, "ask_match": 2, "ask_radius": 2}.get(kind, 1)

    def legal_actions(self):
        return [a for a in super().legal_actions() if a["type"] != "ask_relative"]

    def observation(self):
        return {**super().observation(), "banked_seconds": self.bonus}

    def step(self, action, hider_action=None):
        super().step(action, hider_action)
        if "answer" in self.last_event:
            # Automatic reserve cards survive a full hand and cannot be cleared.
            seconds = self.payout(action["type"]) * 180
            self.bonus += seconds
            self.last_event["reserve_seconds"] = seconds

    def play(self, action):
        self.step(action, baseline_hider_action(self.network, self.hider_observation()))

    def result(self):
        return {
            **super().result(),
            "format": "transit-seek-solo-v3",
            "prior": self.prior,
            "rules": asdict(self.rules),
            "graph": self.network.fingerprint,
            "banked_seconds": self.bonus,
            "survival_seconds": (
                self.elapsed
                if self.reason == "capture"
                else self.rules.time_budget_seconds
            )
            + self.bonus,
        }


def replay(network, result):
    game = Solo(
        network,
        result["seed"],
        Rules(**result["rules"]),
        target=result["target"],
        prior=result["prior"],
    )
    for event in result["events"]:
        game.play(event["action"])
    if game.result() != result:
        raise ValueError("solo replay mismatch")
    return game
