# Transit Seek Bench

Transit Seek Bench is a clean-room prototype for evaluating search on a transit network. A hider chooses a stop and plays cards against two seekers. The seekers alternate actions on a shared clock, travel between stops, and ask truthful questions to narrow the candidates. Scoring and replay use deterministic game rules rather than a model as judge. The rules and cards are original to this benchmark.

The committed Auckland graph contains scheduled services and approximate walking connections. Travel on a scheduled edge includes the wait for a departure; older graphs without a timetable use static edge times. This is a benchmark, not a live journey planner.

## Quickstart

Python 3.10 or later is required; there are no runtime dependencies. From the repository root:

```sh
python3 -m unittest discover -s tests -v

python3 -m transit_seek run \
  --graph datasets/auckland_isthmus_2026-12-18.json \
  --seeds 1,2,3,4,5 --policy info --output runs/auckland-info.json
python3 -m transit_seek replay \
  --graph datasets/auckland_isthmus_2026-12-18.json \
  --results runs/auckland-info.json

python3 -m transit_seek run \
  --graph datasets/auckland_isthmus_2026-12-18.json \
  --seeds 1,2,3,4,5 --policy search --output runs/auckland-search.json
python3 -m transit_seek replay \
  --graph datasets/auckland_isthmus_2026-12-18.json \
  --results runs/auckland-search.json
```

`info` chooses questions by expected information gain and then searches; `search` is a no-question control. Both use two built-in seekers and an active built-in hider that chooses a stop and plays cards. The reference search plans using static edge estimates, while the game enforces the actual timetable. In the measured [five-seed smoke results](experiments/auckland_smoke/results.json), both policies captured 0/5; `info` averaged 14 questions and 6.2293 information bits, while `search` asked none. The hiders played 76 and 10 cards respectively, and 38 and 50 transit moves included a wait. These public seeds are a small harness check, not a model evaluation or a reliable performance estimate.

The result files contain hidden targets, seeds, player actions and full traces. Keep them private during evaluations. Replay checks transitions, outcomes and the graph fingerprint; an external process failure cannot itself be reproduced by replay and is reported separately.

## External players

Run two independent example seeker processes and one persistent example hider process:

```sh
python3 -m transit_seek run \
  --graph datasets/auckland_isthmus_2026-12-18.json --seeds 1 \
  --seeker-0 'python3 -u -m examples.baseline_agent' \
  --seeker-1 'python3 -u -m examples.baseline_agent' \
  --hider 'python3 -u -m examples.hider_agent' \
  --output runs/auckland-external.json
python3 -m transit_seek replay \
  --graph datasets/auckland_isthmus_2026-12-18.json \
  --results runs/auckland-external.json
```

To regenerate the committed summary from those three full traces, run:

```sh
python3 -m experiments.auckland_smoke.summarize \
  --info runs/auckland-info.json --search runs/auckland-search.json \
  --external runs/auckland-external.json --output experiments/auckland_smoke/results.json
```

Each command is parsed into arguments without a shell. `--agent 'COMMAND'` is a shorthand for two independent copies of one seeker command; omit a player command to use its built-in policy. Processes exchange newline-delimited JSON and receive the public graph once per episode. See the [v2 protocol](docs/protocol.md) and [example agents](examples/) for the request and action formats.

The subprocess interface is **not a security sandbox**. A process running as the evaluator's user can read local files, inspect other processes or use the network. Use external isolation for untrusted players and hidden evaluator data. Pseudonymous stop IDs do not prevent identification from the graph or public feeds.

## Rules and scores

The seekers start at different stops, have separate positions and last moves, and share observations, candidates, effects and a clock. A move to the hidden stop captures it; a non-capturing visit eliminates that stop. Questions use the active seeker's position, both positions, or that seeker's previous move. The hider can play a held, affordable card before each seeker action; cards can grant resources or impose effects that the seekers may clear or accept. See the complete [v2 rules](docs/rules.md).

The defaults are 10,800 simulation seconds, 100 completed actions and a 300-second base question cost. Questions have different costs and cooldowns. An action that would exceed the time budget does not execute. The hider wins when either limit is reached. The summary reports capture and survival rates, action and question counts, information gained from questions, and agent errors; invalid hider episodes are excluded from rates and means. Information gain is measured in bits under a uniform prior over current candidates.

## Import a graph

An offline synthetic fixture exercises the importer:

```sh
python3 -m transit_seek import-gtfs tests/fixtures/tiny_gtfs \
  --date 2026-12-18 --region tests/fixtures/tiny_region.geojson \
  --walk-radius-m 0 --source 'Synthetic test fixture' --output runs/tiny.json
python3 -m transit_seek run --graph runs/tiny.json --seeds 1,2,3 \
  --output runs/tiny-results.json
python3 -m transit_seek replay --graph runs/tiny.json --results runs/tiny-results.json
```

To import another GTFS Schedule ZIP or directory, supply its path, service date, source attribution and optionally a GeoJSON polygon, walking radius and ID salt. Preserve the exact feed and salt to regenerate a graph. See [transit schedules and stop context](docs/transit.md) for the Auckland rebuild command, timetable format and detailed limitations. Graph and timetable formats retain their `v1` identifiers; the player protocol and result traces use `v2`.

## Auckland data and limitations

The [Auckland snapshot](datasets/auckland_isthmus_2026-12-18.json) derives from the [Auckland Transport GTFS feed](https://gtfs.at.govt.nz/gtfs.zip), published by [Auckland Transport](https://at.govt.nz/about-us/at-data-sources/general-transit-feed-specification/) under [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/). The feed was clipped to a hand-drawn study area, projected, pseudonymised and converted into a graph. The snapshot covers service on 18 December 2026, starts games at 08:00 Pacific/Auckland, and contains 1,762 playable stops and 5,996 directed edges. The source ZIP SHA-256 was `dd39950150275419893e422f3db3f2506fd7e1893cc9c02b6e238f337d5302a5`; the raw feed is not committed. The public download changes over time, so a later feed may not reproduce this snapshot.

The schedule includes selected adjacent service days, but static graph connectivity does not guarantee a route at every time. Walking is estimated from straight-line distance and does not account for actual paths, accessibility, or transfer restrictions. The game has no vehicle or onboard state and omits real-time disruptions, fares and other journey-planning details. The study area's grid labels are not official neighbourhood boundaries. See [transit limitations](docs/transit.md#scope-and-limitations) for the full scope.
