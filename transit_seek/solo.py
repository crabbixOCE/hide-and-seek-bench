"""Single-seeker rules v3. V2 remains frozen for archival replays."""

from dataclasses import asdict
from . import clues
from .game import Game, InvalidAction, InvalidHiderAction, Rules, _integer
from .timetable import travel_option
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

    def __init__(self, *args, prior=None, hide_budget_seconds=0, **kwargs):
        if not _integer(hide_budget_seconds) or hide_budget_seconds < 0:
            raise ValueError("hide_budget_seconds must be a nonnegative integer")
        if hide_budget_seconds and (prior is not None or kwargs.get("target") is not None):
            raise ValueError("timed hiding determines the target and prior")
        super().__init__(*args, **kwargs)
        self.bonus = 0
        self.start = self.positions[0]
        self.hide_budget_seconds = hide_budget_seconds
        self.hide_elapsed = 0
        self.hiding_stop = self.start
        self.hiding_events = []
        self.phase = "hiding" if hide_budget_seconds else "seeking"
        if hide_budget_seconds:
            self._target = None
            times, _ = routes(self.network, self.start, 0)
            self.candidates = {s for s, t in times.items()
                               if s != self.start and t <= hide_budget_seconds}
            if not self.candidates:
                raise ValueError("no reachable hiding stops within budget")
        if prior is not None:
            if not set(prior) <= self.candidates or self._target not in prior:
                raise ValueError("invalid prior")
            self.candidates = set(prior)
        self.prior = sorted(self.candidates) if prior is not None else None

    @property
    def deadline(self):
        return self.hide_budget_seconds + self.rules.time_budget_seconds

    def _hide_options(self, here, elapsed):
        for dest in sorted(self.network.edges.get(here, {})):
            option = travel_option(self.network, here, dest, elapsed)
            if option is None or elapsed + option[0] > self.hide_budget_seconds:
                continue
            # A terminal return to the hub would leave no legal hiding stop.
            if dest == self.start and not any(self._hide_options(dest, elapsed + option[0])):
                continue
            yield dest, option

    def _hider_legal_actions(self):
        if self.phase == "seeking":
            return super()._hider_legal_actions()
        actions = [{"type": "hider_move", "to": stop}
                   for stop, _ in self._hide_options(self.hiding_stop, self.hide_elapsed)]
        if self.hiding_stop != self.start:
            actions.append({"type": "lock_in"})
        return actions

    def hider_observation(self):
        if self.phase == "seeking":
            return super().hider_observation()
        return {"phase": self.phase, "start": self.start, "hiding_stop": self.hiding_stop,
                "hide_elapsed": self.hide_elapsed, "hide_budget_seconds": self.hide_budget_seconds,
                "legal_actions": self._hider_legal_actions()}

    def hide_step(self, action):
        if self.phase != "hiding":
            raise InvalidHiderAction("hiding has ended")
        action = self._validate(action, self._hider_legal_actions(), InvalidHiderAction)
        if action["type"] == "hider_move":
            origin, before = self.hiding_stop, self.hide_elapsed
            dest = action["to"]
            seconds, mode = travel_option(self.network, origin, dest, before)
            self.hiding_stop = dest
            self.hide_elapsed += seconds
            self.hiding_events.append({"type": "hider_move", "from": origin, "to": dest,
                                       "mode": mode, "seconds": seconds, "depart_elapsed": before,
                                       "arrive_elapsed": self.hide_elapsed})
            if any(self._hide_options(dest, self.hide_elapsed)):
                return
        if self.hiding_stop not in self.candidates:
            raise RuntimeError("locked stop is outside the public reachable set")
        self._target = self.hiding_stop
        self.hiding_events.append({"type": "lock_in", "stop": self._target,
                                   "hide_elapsed": self.hide_elapsed})
        self.elapsed = self.hide_budget_seconds
        self.phase = "seeking"

    def _answer(self, action, stop):
        if action["type"] == "ask_relative":
            return clues.answer(self.network, action, [self.positions[0], self.start],
                                self.last_moves, 0, stop)
        return super()._answer(action, stop)

    def payout(self, kind):
        return {"ask_direction": 3, "ask_match": 2, "ask_radius": 2}.get(kind, 1)

    def legal_actions(self):
        if self.phase == "hiding":
            return []
        return [a for a in super().legal_actions()
                if a["type"] != "ask_relative" or self.hide_budget_seconds]

    def observation(self):
        obs = {**super().observation(), "banked_seconds": self.bonus}
        if self.hide_budget_seconds:
            obs.update(phase=self.phase, hide_budget_seconds=self.hide_budget_seconds, start=self.start)
        return obs

    def step(self, action, hider_action=None):
        if self.phase == "hiding":
            raise InvalidAction("use hide_step during hiding")
        super().step(action, hider_action)
        if "answer" in self.last_event:
            # Automatic reserve cards survive a full hand and cannot be cleared.
            seconds = self.payout(action["type"]) * 180
            self.bonus += seconds
            self.last_event["reserve_seconds"] = seconds

    def play(self, action):
        self.step(action, baseline_hider_action(self.network, self.hider_observation()))

    def result(self):
        result = super().result()
        if self.hide_budget_seconds:
            result.update(hide_budget_seconds=self.hide_budget_seconds,
                          hiding_events=[dict(e) for e in self.hiding_events],
                          hiding_stop=self.hiding_stop, start=self.start)
        return {
            **result,
            "format": "transit-seek-solo-v3",
            "prior": self.prior,
            "rules": asdict(self.rules),
            "graph": self.network.fingerprint,
            "banked_seconds": self.bonus,
            "survival_seconds": (
                self.elapsed - self.hide_budget_seconds
                if self.reason == "capture"
                else self.rules.time_budget_seconds
            )
            + self.bonus,
        }


def replay_start(network, result):
    """Reconstruct the public hunt start, including the private prelude if present."""
    budget = result.get("hide_budget_seconds", 0)
    game = Solo(
        network, result["seed"], Rules(**result["rules"]),
        target=None if budget else result["target"], prior=result["prior"],
        starts=[result["start"]] if budget else None, hide_budget_seconds=budget,
    )
    if budget:
        for event in result["hiding_events"]:
            # The last move may already have triggered automatic lock-in.
            if game.phase == "seeking":
                break
            action = {"type": event["type"]}
            if event["type"] == "hider_move":
                action["to"] = event["to"]
            game.hide_step(action)
        if (game.phase != "seeking" or game.hiding_events != result["hiding_events"]
                or game.hiding_stop != result["hiding_stop"] or game.hiding_stop != result["target"]):
            raise ValueError("solo hiding replay mismatch")
    return game


def replay(network, result):
    game = replay_start(network, result)
    for event in result["events"]:
        if game.hide_budget_seconds:
            game.step(event["action"], event["hider_action"])
        else:
            game.play(event["action"])
    if game.result() != result:
        raise ValueError("solo replay mismatch")
    return game
