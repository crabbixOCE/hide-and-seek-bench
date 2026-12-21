"""Deduction and routing measures for replay-verified v2 and v3 games."""

from collections import Counter
from .game import Game, Rules
from .solo import Solo
from .routing import routes
from .timetable import travel_option


def measure(net, result, rules=None):
    solo = result.get("format") == "transit-seek-solo-v3"
    if solo:
        rules = Rules(**result["rules"])
        g = Solo(
            net, result["seed"], rules, target=result["target"], prior=result["prior"]
        )
    else:
        g = Game(net, result["seed"], rules or Rules(), target=result["target"])
    initial = len(g.candidates)
    qtime = 0
    eliminated = 0
    identified = None
    breakdown = Counter()
    path = []
    target = result["target"]
    for e in result["events"]:
        if solo:
            g.play(e["action"])
        else:
            g.step(e["action"], e["hider_action"])
        if e != g.last_event:
            raise ValueError("event mismatch")
        if "answer" in e:
            qtime += e["seconds"]
            eliminated += e["candidates_before"] - e["candidates_after"]
        if identified is not None and not e.get("denied"):
            path.append(e)
        if identified is None and len(g.candidates) == 1 and not g.done:
            identified = g.elapsed
            positions = g.positions.copy()
    if g.result() != result:
        raise ValueError("trace mismatch")

    def ratio(a, b):
        return round(a / b, 4) if b else None

    stats = dict(
        initial=initial,
        remaining=len(g.candidates),
        questions=g.questions,
        question_seconds=qtime,
        question_eliminations=eliminated,
        question_bits=round(g.information_bits, 4),
        bits_per_question=ratio(g.information_bits, g.questions),
        bits_per_question_minute=ratio(60 * g.information_bits, qtime),
        identified_s=identified,
        captured=result["captured"],
        elapsed_s=g.elapsed,
    )
    if solo:
        stats.update(banked_s=g.bonus, survival_s=result["survival_seconds"])
    if identified is None:
        return stats
    # FIFO earliest arrival: may wait, board later express, or walk.
    best = [routes(net, s, identified)[0].get(target) for s in positions]
    oracle = min((t for t in best if t is not None), default=None)
    elapsed = g.elapsed - identified
    winner = path[-1]["seeker"] if result["captured"] else None
    stats.update(
        oracle_by_seeker_s=best,
        oracle_s=oracle,
        post_id_s=elapsed,
        excess_s=elapsed - oracle
        if winner is not None and oracle is not None
        else None,
        efficiency=ratio(oracle, elapsed) if winner is not None else None,
    )
    edges = {(e["from"], e["to"]): e for e in net.data["edges"]}
    now = identified
    for e in path:
        cost = e["seconds"]
        extra = sum(m["seconds"] for m in e.get("modifiers", []))
        breakdown["penalty"] += extra
        if e["type"] == "move" and e["mode"] == "transit" and net.data.get("schedule"):
            clock = now + net.data["schedule"]["start_time_seconds"]
            arr, dep = min(
                (a, d) for d, a in edges[e["from"], e["to"]]["departures"] if d >= clock
            )
            breakdown["wait"] += dep - clock
            breakdown["ride"] += arr - dep
        else:
            breakdown[e.get("mode", e["type"])] += cost - extra
        now += cost
    if sum(breakdown.values()) != elapsed:
        raise ValueError("unaccounted clock time")
    stats["breakdown_s"] = dict(breakdown)
    if winner is not None:
        stats["winner"] = winner
        stats["other_turns_s"] = sum(
            e["seconds"] for e in path if e["seeker"] != winner
        )
        # Same sequence of destinations, omitting all non-moves and attacks.
        clock = identified
        for e in path:
            if e["seeker"] == winner and e["type"] == "move":
                step = travel_option(net, e["from"], e["to"], clock)
                if step is None:
                    clock = None
                    break
                clock += step[0]
        stats["same_path_alone_s"] = None if clock is None else clock - identified
    return stats
