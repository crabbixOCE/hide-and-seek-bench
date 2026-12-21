"""Offline, frame-addressable timeline for recorded Transit Seek matches."""

import json
from bisect import bisect_right
from dataclasses import dataclass, replace
from pathlib import Path

from .game import Game, Network, Rules
from .metrics import measure
from .runner import RESULTS_FORMAT, verify_replay
from .solo import replay_start

FPS = 30


@dataclass(frozen=True)
class State:
    seconds: int
    positions: tuple
    candidates: frozenset
    hand: tuple
    resources: int
    bonus: int
    questions: int
    cooldowns: frozenset
    curses: tuple
    congestion: int

    @classmethod
    def snapshot(cls, game):
        view = game.hider_observation()
        return cls(
            game.elapsed,
            tuple(game.positions),
            frozenset(game.candidates),
            tuple(view["hand"]),
            game.hider_resources,
            getattr(game, "bonus", 0),
            game.questions,
            frozenset(k for k, remaining in view["cooldowns"].items() if remaining),
            tuple(tuple(k for k, active in row.items() if active) for row in view["curses"]["seekers"]),
            view["curses"]["congestion_moves"],
        )


@dataclass(frozen=True)
class Turn:
    event: dict
    before: State
    after: State
    draws: tuple
    wait: int
    options: dict

    @property
    def penalty(self):
        return sum(m["seconds"] for m in self.event.get("modifiers", []))

    def progress(self, fraction):
        """Return elapsed game seconds and fraction of the physical hop.

        Compress waiting and post-journey penalties independently. A vehicle
        doesn't leave the stop until its actual departure on the game clock.
        """
        duration = self.after.seconds - self.before.seconds
        if "mode" not in self.event:
            return self.before.seconds + round(duration * smooth(fraction / 0.55)), 0
        start = 0.17 if self.wait else 0.04
        end = 0.68 if self.penalty else 0.84
        travel = duration - self.wait - self.penalty
        if fraction < start:
            return self.before.seconds + round(self.wait * fraction / start), 0
        if fraction < end:
            u = smooth((fraction - start) / (end - start))
            return self.before.seconds + self.wait + round(travel * u), u
        cost = self.penalty * smooth((fraction - end) / 0.2)
        return self.after.seconds - self.penalty + round(cost), 1


def smooth(t):
    t = max(0, min(t, 1))
    return t * t * (3 - 2 * t)


def read(path):
    return json.loads(Path(path).read_text(encoding="utf-8"))


def scheduled_wait(schedule, edges, event, elapsed):
    if event.get("mode") != "transit" or not schedule:
        return 0
    now = schedule["start_time_seconds"] + elapsed
    edge = edges[event["from"], event["to"]]
    _, departure = min((a, d) for d, a in edge["departures"] if d >= now)
    return departure - now


def hiding_turns(game, schedule, edges):
    # replay_start has already checked the private path, including auto-lock.
    # Hold the opening hand fixed until the first hunt action.
    opening = State.snapshot(game)
    before = replace(opening, seconds=0)
    for event in game.hiding_events:
        if event["type"] == "lock_in":
            after = replace(before, seconds=opening.seconds)
        else:
            after = replace(before, seconds=event["arrive_elapsed"], positions=(event["to"],))
        wait = scheduled_wait(schedule, edges, event, before.seconds)
        yield Turn(event, before, after, (), wait, {})
        before = after


def replay_turns(game, result, schedule, edges, overrides):
    before = State.snapshot(game)
    for index, event in enumerate(result["events"], 1):
        game.step(event["action"], event["hider_action"])
        if game.last_event != event:
            raise ValueError("event mismatch")
        after = State.snapshot(game)
        # The engine removes the played card before appending successful draws.
        held = len(before.hand) - int(event["hider_action"]["type"] == "play")
        wait = scheduled_wait(schedule, edges, event, before.seconds)
        yield Turn(event, before, after, after.hand[held:], wait, overrides.get(str(index), {}))
        before = after


class Replay:
    def __init__(self, graph, trace, config=None, episode=0):
        self.config = config or {}
        # Never apply the showcase's captions or player names to a different match.
        if "trace" in self.config:
            expected = Path(__file__).resolve().parents[1] / self.config["trace"]
            if Path(trace).resolve() != expected.resolve():
                self.config = {
                    k: v
                    for k, v in self.config.items()
                    if k
                    in (
                        "graph_sha256",
                        "city",
                        "landmarks",
                        "stops",
                        "credit",
                        "theme",
                        "duration",
                        "intro",
                        "outro",
                    )
                }
        self.net = Network(read(graph))
        if self.config.get("graph_sha256", self.net.fingerprint) != self.net.fingerprint:
            raise ValueError("presentation graph mismatch")
        report = read(trace)
        if report.get("format") == RESULTS_FORMAT:
            verify_replay(self.net, report)
        if report.get("format") == "solo-series-v3" and report["graph"] != self.net.fingerprint:
            raise ValueError("series graph mismatch")
        episodes = report.get("episodes", [report])
        if not 0 <= episode < len(episodes):
            raise ValueError("episode index outside report")
        result = episodes[episode]
        self.solo = result.get("format") == "transit-seek-solo-v3"
        if not self.solo:
            # A legacy report includes extra process metadata outside Game.result.
            result = {k: v for k, v in result.items() if k not in ("turns", "hide_action")}
        rules = result.get("rules", report.get("rules", self.config.get("rules")))
        summary = Path(trace).with_name("summary.json")
        if rules is None and summary.is_file():
            # The archived v2 games store their nondefault clocks alongside the traces.
            data = read(summary)
            if data.get("graph_sha256") == self.net.fingerprint and data.get("seed") == result["seed"]:
                rules = data.get("rules")
        self.rules = Rules(**(rules or {}))
        self.target = result["target"]
        self.reason = result["reason"]
        self.hide_budget = result.get("hide_budget_seconds", 0)
        self.schedule = self.net.data.get("schedule", {})
        edges = {(e["from"], e["to"]): e for e in self.net.data["edges"]}
        game = (
            replay_start(self.net, result)
            if self.solo
            else Game(self.net, result["seed"], self.rules, target=self.target)
        )
        self.hiding = list(hiding_turns(game, self.schedule, edges)) if self.hide_budget else []
        self.turns = list(replay_turns(game, result, self.schedule, edges, self.config.get("events", {})))
        if self.hiding:
            # The legacy evaluator assumes a fixed target and a baseline hider.
            # Validate the full two-player recording with its actual card choices.
            if game.result() != result:
                raise ValueError("timed solo replay mismatch")
            self.stats = {
                "initial": len(self.turns[0].before.candidates),
                "remaining": len(game.candidates),
                "captured": result["captured"],
                "questions": game.questions,
                "elapsed_s": game.elapsed,
                "hide_s": game.hide_elapsed,
                "seek_s": game.elapsed - self.hide_budget,
                "banked_s": game.bonus,
                "survival_s": result["survival_seconds"],
                "cards_played": result["hider_cards_played"],
            }
        else:
            self.stats = measure(self.net, result, self.rules)
        zone = (self.schedule.get("timezone") or "").split("/")[-1].replace("_", " ")
        self.city = self.config.get("city", zone or Path(graph).stem.replace("_", " ").title())
        default_duration = max(60, 16 + 1.5 * len(self.turns) + len(self.hiding))
        self.frames = round(self.config.get("duration", default_duration) * FPS)
        self.intro = round(self.config.get("intro", 9) * FPS)
        self.outro = round(self.config.get("outro", 7) * FPS)
        self.hide_cuts = [self.intro]
        if self.hiding:
            # Give short transfers a readable minimum and hold on lock-in.
            weights = [
                2 if t.event["type"] == "lock_in" else 1.35 if t.event["mode"] == "transit" else 1
                for t in self.hiding
            ]
            frames = round(FPS * self.config.get("escape", max(11, len(weights))))
            spare = frames - len(weights)
            if spare < 0:
                raise ValueError("increase escape duration to fit hiding events")
            total = sum(weights)
            used = 0
            for j, weight in enumerate(weights, 1):
                used += weight
                self.hide_cuts.append(self.intro + j + round(spare * used / total))
        self.scenes = []
        while len(self.scenes) < len(self.turns):
            first = len(self.scenes)
            end = self.turns[first].options.get("through", first + 1)
            if not first < end <= len(self.turns) or any(t.options for t in self.turns[first + 1 : end]):
                raise ValueError("invalid or overlapping scene range")
            self.scenes.extend([(first, end)] * (end - first))
        self.cuts = self._cuts()

    def scene(self, frame, index):
        """One caption and camera transition can span many actual moves."""
        first, end = self.scenes[index]
        start = self.cuts[first]
        return self.turns[first].options, (frame - start) / max(1, self.cuts[end] - start - 1)

    def _cuts(self):
        """Keep explicit dwells fixed and distribute the remaining frames."""
        weights = []
        fixed = {}
        for i, turn in enumerate(self.turns):
            e = turn.event
            first, end = self.scenes[i]
            if first == i and "dwell" in turn.options:
                # Keep even one-second platform changes in order. Give most
                # screen time to rides, questions and defensive card plays.
                group = self.turns[first:end]
                spare = round(turn.options["dwell"] * FPS) - len(group)
                costs = [max(1, min(t.event["seconds"], 300)) ** 0.5 for t in group]
                total = sum(costs)
                used = 0
                for j, cost in enumerate(costs, first):
                    fixed[j] = 1 + round(spare * (used + cost) / total) - round(spare * used / total)
                    used += cost
            if e.get("captured"):
                weights.append(3)
            elif "answer" in e or e.get("mode") == "transit":
                weights.append(2.5)
            elif "mode" in e:
                weights.append(1.5)
            else:
                weights.append(0.7)
        free = self.frames - self.hide_cuts[-1] - self.outro - sum(fixed.values())
        total = sum(w for i, w in enumerate(weights) if i not in fixed)
        if min(self.intro, self.outro, free) < 0 or (not total and free):
            raise ValueError("intro, outro and event dwell times do not fit duration")
        cuts = [self.hide_cuts[-1]]
        used = 0
        for i, weight in enumerate(weights):
            if i in fixed:
                frames = fixed[i]
            else:
                frames = round(free * (used + weight) / total) - round(free * used / total)
                used += weight
            if frames < 1:
                raise ValueError("increase duration to allow at least one frame per event")
            cuts.append(cuts[-1] + frames)
        return cuts

    def locate(self, frame):
        """Hunt indices stay zero-based. The escape occupies -len(hiding)..-1."""

        if not 0 <= frame < self.frames:
            raise ValueError("frame outside replay")
        if frame < self.intro:
            index, start, end = -len(self.hiding) - 1, 0, self.intro
        elif frame < self.cuts[0]:
            j = bisect_right(self.hide_cuts, frame) - 1
            index, start, end = j - len(self.hiding), self.hide_cuts[j], self.hide_cuts[j + 1]
        else:
            index = bisect_right(self.cuts, frame) - 1
            start = self.cuts[index]
            end = self.cuts[index + 1] if index < len(self.turns) else self.frames
        return index, (frame - start) / (end - start - 1) if end - start > 1 else 1


def clock(seconds):
    return f"{seconds // 3600:02}:{seconds // 60 % 60:02}:{seconds % 60:02}"


def span(seconds):
    if seconds is None:
        return "—"
    minutes, seconds = divmod(seconds, 60)
    if not minutes:
        return f"{seconds}s"
    return f"{minutes}m {seconds:02}s" if seconds else f"{minutes} min"


def describe(turn):
    """Question and answer or travel facts. Never infer a player's thoughts."""
    e = turn.event
    action = e["action"]
    kind = action["type"]
    if e.get("denied"):
        return "Time limit", f"Needs {span(e['required_seconds'])} to finish"
    if "answer" in e:
        if kind == "ask_radius":
            title = f"Within {action['radius_m']:,} m?"
        elif kind == "ask_environment":
            title = {
                "interchange": "Do multiple routes serve the stop?",
                "transit": "Can you catch transit there?",
                "walk": "Can you walk to another stop?",
            }.get(action["feature"], action.get("amenity", "").capitalize() + "?")
        elif kind == "ask_match":
            title = "Any shared route?" if action["attribute"] == "route" else "Same grid cell?"
        else:
            title = {
                "ask_direction": "Which direction?",
                "ask_thermometer": "Did the last move bring us closer?",
                "ask_relative": "Which seeker is closer?",
            }[kind]
        answer = e["answer"]
        if isinstance(answer, bool):
            answer = "Yes" if answer else "No"
        if kind == "ask_relative":
            answer = {"seeker_0": "Seeker 1", "seeker_1": "Seeker 2", "equal": "Equal"}[answer]
        answer = {"warmer": "Yes, closer", "colder": "No, farther away"}.get(answer, answer)
        return title, answer.capitalize()
    if "mode" in e:
        duration = e["seconds"] - turn.wait - turn.penalty
        if e["mode"] == "transit":
            return "Ride transit", f"Wait {span(turn.wait)}  ·  Ride {span(duration)}"
        return "Walk to the next stop", f"On foot for {span(duration)}"
    if kind == "clear_curse":
        return f"Cleared {e['cleared'].capitalize()}", f"Spent {e['seconds']}s removing the curse"
    return kind.capitalize(), span(e["seconds"])
