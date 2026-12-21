from __future__ import annotations

import argparse
import json
import shlex
import sys
from datetime import date
from pathlib import Path

from .game import Network, Rules
from .gtfs import build_graph, load_polygon
from .runner import verify_replay
from .solo import Solo, replay, placement
from .agents import baseline_action, ProcessAgent, AgentFailure
from .metrics import measure


def _parser():
    parser = argparse.ArgumentParser(
        prog="transit-seek", description="Clean-room transit search benchmark prototype"
    )
    commands = parser.add_subparsers(dest="command", required=True)
    importer = commands.add_parser(
        "import-gtfs", help="derive a scheduled graph from a GTFS ZIP or directory"
    )
    importer.add_argument("feed", type=Path)
    importer.add_argument(
        "--date",
        required=True,
        type=date.fromisoformat,
        help="service date, YYYY-MM-DD",
    )
    importer.add_argument("--region", type=Path, help="optional GeoJSON Polygon")
    importer.add_argument("--walk-radius-m", type=int, default=200)
    importer.add_argument(
        "--id-salt",
        default="public",
        help="salt for reproducible pseudonymous stop IDs",
    )
    importer.add_argument(
        "--source",
        default="GTFS Schedule feed",
        help="attribution for the evaluator's graph file",
    )
    importer.add_argument("--output", required=True, type=Path)
    run = commands.add_parser("run", help="run episodes and print a score summary")
    run.add_argument("--graph", required=True, type=Path)
    run.add_argument("--seeds", default="1,2,3", help="comma-separated integer seeds")
    run.add_argument("--policy", choices=("info", "search"), default="info")
    run.add_argument("--time-budget", type=int, default=10800, help="seconds")
    run.add_argument("--question-cost", type=int, default=300, help="seconds")
    run.add_argument("--max-actions", type=int, default=100)
    run.add_argument(
        "--timeout",
        type=float,
        default=5,
        help="external agent response timeout in seconds",
    )
    run.add_argument(
        "--output", type=Path, help="write full evaluator-only episode traces"
    )
    run.add_argument("--placement", choices=("uniform", "deep"), default="uniform")
    run.add_argument("--agent", help="single seeker command")
    replay = commands.add_parser("replay", help="verify a saved evaluator-only trace")
    replay.add_argument("--graph", required=True, type=Path)
    replay.add_argument("--results", required=True, type=Path)
    return parser


def main(argv=None):
    parser = _parser()
    args = parser.parse_args(argv)
    try:
        if args.command == "import-gtfs":
            polygon = load_polygon(args.region) if args.region else None
            graph = build_graph(
                args.feed,
                args.date,
                polygon=polygon,
                walk_radius_m=args.walk_radius_m,
                id_salt=args.id_salt,
                source=args.source,
            )
            args.output.parent.mkdir(parents=True, exist_ok=True)
            args.output.write_text(
                json.dumps(graph, sort_keys=True, separators=(",", ":")) + "\n",
                encoding="utf-8",
            )
            print(json.dumps(graph["metadata"], indent=2, sort_keys=True))
        elif args.command == "replay":
            graph = Network(json.loads(args.graph.read_text(encoding="utf-8")))
            report = json.loads(args.results.read_text(encoding="utf-8"))
            if report["format"] == "solo-series-v3":
                if not report["episodes"] or graph.fingerprint != report["graph"]:
                    raise ValueError("missing episodes or graph mismatch")
                for episode in report["episodes"]:
                    replay(graph, episode)
                print(json.dumps({"verified": len(report["episodes"])}))
            else:
                print(
                    json.dumps(verify_replay(graph, report), indent=2, sort_keys=True)
                )
        else:
            graph = Network(json.loads(args.graph.read_text()))
            rules = Rules(args.time_budget, args.question_cost, args.max_actions)
            episodes = []
            for seed in map(int, args.seeds.split(",")):
                game = Solo(
                    graph, seed, rules, target=placement(graph, seed, args.placement)
                )
                agent = (
                    ProcessAgent(shlex.split(args.agent), args.timeout)
                    if args.agent
                    else None
                )
                try:
                    while not game.done:
                        obs = game.observation()
                        if agent:
                            request = {
                                "protocol": "transit-seek-solo-v3",
                                "observation": obs,
                            }
                            if not game.actions:
                                request["network"] = graph.public
                            action = agent.request(request)
                        else:
                            action = baseline_action(graph, obs, args.policy)
                        game.play(action)
                finally:
                    if agent:
                        agent.close()
                episodes.append(game.result())
            stats = [measure(graph, r) for r in episodes]
            if args.output:
                args.output.parent.mkdir(parents=True, exist_ok=True)
                args.output.write_text(
                    json.dumps(
                        dict(
                            format="solo-series-v3",
                            graph=graph.fingerprint,
                            episodes=episodes,
                        ),
                        indent=2,
                    )
                    + "\n"
                )
            print(json.dumps(stats, indent=2))
    except (ValueError, OSError, KeyError, AgentFailure, TypeError, IndexError) as exc:
        print(f"transit-seek: {exc}", file=sys.stderr)
        return 1
    return 0
