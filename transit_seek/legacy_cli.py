from __future__ import annotations

import argparse
import json
import math
import shlex
import sys
from datetime import date
from pathlib import Path

from .game import Network, Rules
from .gtfs import build_graph, load_polygon
from .runner import run_benchmark, verify_replay


def _parser():
    parser = argparse.ArgumentParser(prog="transit-seek", description="Clean-room transit search benchmark prototype")
    commands = parser.add_subparsers(dest="command", required=True)
    importer = commands.add_parser("import-gtfs", help="derive a scheduled graph from a GTFS ZIP or directory")
    importer.add_argument("feed", type=Path)
    importer.add_argument("--date", required=True, type=date.fromisoformat, help="service date, YYYY-MM-DD")
    importer.add_argument("--region", type=Path, help="optional GeoJSON Polygon")
    importer.add_argument("--walk-radius-m", type=int, default=200)
    importer.add_argument("--id-salt", default="public", help="salt for reproducible pseudonymous stop IDs")
    importer.add_argument("--source", default="GTFS Schedule feed", help="attribution for the evaluator's graph file")
    importer.add_argument("--output", required=True, type=Path)
    run = commands.add_parser("run", help="run episodes and print a score summary")
    run.add_argument("--graph", required=True, type=Path)
    run.add_argument("--seeds", default="1,2,3", help="comma-separated integer seeds")
    run.add_argument("--policy", choices=("info", "search"), default="info")
    run.add_argument("--time-budget", type=int, default=10800, help="seconds")
    run.add_argument("--question-cost", type=int, default=300, help="seconds")
    run.add_argument("--max-actions", type=int, default=100)
    run.add_argument("--timeout", type=float, default=5, help="external agent response timeout in seconds")
    run.add_argument("--output", type=Path, help="write full evaluator-only episode traces")
    run.add_argument("--agent", help="command for both seekers (started as two independent processes)")
    run.add_argument("--seeker-0", "--agent-0", dest="seeker_0", help="command for seeker 0")
    run.add_argument("--seeker-1", "--agent-1", dest="seeker_1", help="command for seeker 1")
    run.add_argument("--hider", help="persistent external hider command, quoted as one argument")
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
            graph = build_graph(args.feed, args.date, polygon=polygon, walk_radius_m=args.walk_radius_m,
                                id_salt=args.id_salt, source=args.source)
            args.output.parent.mkdir(parents=True, exist_ok=True)
            args.output.write_text(json.dumps(graph, sort_keys=True, separators=(",", ":")) + "\n", encoding="utf-8")
            print(json.dumps(graph["metadata"], indent=2, sort_keys=True))
        elif args.command == "replay":
            graph = Network(json.loads(args.graph.read_text(encoding="utf-8")))
            report = json.loads(args.results.read_text(encoding="utf-8"))
            print(json.dumps(verify_replay(graph, report), indent=2, sort_keys=True))
        else:
            if args.agent is not None and (args.seeker_0 is not None or args.seeker_1 is not None):
                parser.error("--agent cannot be combined with --seeker-0 or --seeker-1")
            agent_argv = shlex.split(args.agent) if args.agent is not None else None
            seeker_argvs = ([shlex.split(command) if command is not None else None
                             for command in (args.seeker_0, args.seeker_1)]
                            if args.seeker_0 is not None or args.seeker_1 is not None else None)
            hider_argv = shlex.split(args.hider) if args.hider is not None else None
            if agent_argv == [] or hider_argv == [] or (seeker_argvs is not None and [] in seeker_argvs):
                parser.error("agent commands must not be empty")
            if not math.isfinite(args.timeout) or args.timeout <= 0:
                parser.error("--timeout must be positive")
            seeds = [int(seed.strip()) for seed in args.seeds.split(",")]
            graph = Network(json.loads(args.graph.read_text(encoding="utf-8")))
            rules = Rules(args.time_budget, args.question_cost, args.max_actions)
            result = run_benchmark(graph, seeds, rules, policy=args.policy, agent_argv=agent_argv, seeker_argvs=seeker_argvs,
                                   hider_argv=hider_argv, agent_timeout=args.timeout)
            if args.output:
                args.output.parent.mkdir(parents=True, exist_ok=True)
                args.output.write_text(json.dumps(result, sort_keys=True, indent=2) + "\n", encoding="utf-8")
            print(json.dumps({"graph_sha256": result["graph_sha256"], "policy": result["policy"], "seekers": result["seekers"], "hider": result["hider"], "rules": result["rules"],
                              "summary": result["summary"]}, indent=2, sort_keys=True))
            if result["summary"]["agent_errors"] or result["summary"]["hider_errors"]:
                return 1
    except (ValueError, OSError, KeyError) as exc:
        print(f"transit-seek: {exc}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())

if __name__ == "__main__":
    sys.exit(main())
