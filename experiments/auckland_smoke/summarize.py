"""Build the public smoke summary from three private, replayable traces."""
import argparse
import json
from collections import Counter
from pathlib import Path

from transit_seek.game import Network
from transit_seek.runner import verify_replay
from transit_seek.timetable import travel_option


def summarize_trace(network, report):
    replay = verify_replay(network, report)
    if replay["unverified_process_failures"]:
        raise ValueError("cannot summarize an unverified process failure")
    edges = {(edge["from"], edge["to"]): edge for edge in network.data["edges"]}
    start = network.data["schedule"]["start_time_seconds"]
    cards = Counter()
    moves = transit_moves = waits = wait_seconds = 0
    fields = ("seed", "reason", "captured", "actions", "questions", "elapsed_seconds",
              "travel_seconds", "information_bits", "hider_cards_played", "remaining_candidates")
    for episode in report["episodes"]:
        elapsed = 0
        for event in episode["events"]:
            hider = event["hider_action"]
            if hider["type"] == "play":
                cards[hider["card"]] += 1
            if event.get("denied"):
                continue
            if event["type"] == "move":
                moves += 1
                option = travel_option(network, event["from"], event["to"], elapsed)
                modifiers = sum(item["seconds"] for item in event.get("modifiers", []))
                if option != (event["seconds"] - modifiers, event["mode"]):
                    raise ValueError("recorded move does not match the scheduled option")
                if event["mode"] == "transit":
                    transit_moves += 1
                    now = start + elapsed
                    connections = [(departure, arrival) for departure, arrival in
                                   edges[event["from"], event["to"]]["departures"] if departure >= now]
                    arrival = min(arrival for departure, arrival in connections)
                    departure = min(departure for departure, end in connections if end == arrival)
                    waiting = departure - now
                    if waiting:
                        waits += 1
                        wait_seconds += waiting
            elapsed += event["seconds"]
        if elapsed != episode["elapsed_seconds"]:
            raise ValueError("recorded clock does not match events")
    return {
        "policy": report["policy"], "seekers": report["seekers"], "hider": report["hider"],
        "summary": report["summary"], "replay": replay, "card_plays": dict(sorted(cards.items())),
        "executed_moves": moves, "transit_moves": transit_moves, "transit_moves_with_wait": waits,
        "transit_wait_seconds": wait_seconds,
        "episodes": [{field: episode[field] for field in fields} for episode in report["episodes"]],
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--graph", type=Path, default=Path("datasets/auckland_isthmus_2026-12-18.json"))
    for name in ("info", "search", "external"):
        parser.add_argument(f"--{name}", type=Path, required=True, help="private full episode trace")
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    network = Network(json.loads(args.graph.read_text(encoding="utf-8")))
    reports = {name: json.loads(path.read_text(encoding="utf-8")) for name, path in
               (("info", args.info), ("search", args.search), ("external_examples", args.external))}
    expected_roles = {"info": (["info", "info"], "builtin"),
                      "search": (["search", "search"], "builtin"),
                      "external_examples": (["external", "external"], "external")}
    rules = reports["info"]["rules"]
    for name, report in reports.items():
        if (report["rules"] != rules or (report["seekers"], report["hider"]) != expected_roles[name]):
            raise ValueError(f"{name} trace has unexpected rules or player roles")
    seeds = [episode["seed"] for episode in reports["info"]["episodes"]]
    if seeds != [episode["seed"] for episode in reports["search"]["episodes"]]:
        raise ValueError("built-in traces must use the same seeds")
    schedule = network.data["schedule"]
    output = {
        "format": "transit-seek-smoke-summary-v2",
        "description": "Public deterministic harness checks, not model evaluations or robust performance estimates.",
        "graph": str(args.graph), "graph_sha256": network.fingerprint,
        "graph_fingerprint_method": "SHA-256 of the complete graph as canonical JSON (sorted keys, compact separators, UTF-8).",
        "service_date": schedule["service_date"],
        "game_start_seconds": schedule["start_time_seconds"], "timezone": schedule["timezone"],
        "builtin_seeds": seeds,
        "external_example_seeds": [episode["seed"] for episode in reports["external_examples"]["episodes"]],
        "rules": rules,
        "method": ("Commands are in README.md. Built-in hiders select a seeded target and play cards; "
                   "the external hider uses the example policy. Card totals include any card played on "
                   "a denied final turn. Transit waiting uses the earliest departure among connections "
                   "tied for earliest arrival and excludes card penalties."),
        "results": {name: summarize_trace(network, report) for name, report in reports.items()},
    }
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(output, indent=2, sort_keys=True) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
