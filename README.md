# Transit Seek Bench

A small clean-room prototype for evaluating search over a transit network. A hider chooses a stop; two seeker tokens share a map, move along directed transit or walking edges, and spend time asking truthful spatial questions. The evaluator scores capture and information gained without a model-as-judge. Rules, question text and implementation were written for this prototype.

The committed Auckland isthmus graph is derived from Auckland Transport's public GTFS. There is also a synthetic offline fixture. The game uses a static approximation of a transit network; it is not a journey planner or a live timetable.

## Run it

Python 3.10+ is enough; there are no runtime dependencies. From the repository root:

```sh
python3 -m unittest discover -s tests -v

python3 -m transit_seek run \
  --graph datasets/auckland_isthmus_2026-12-18.json \
  --seeds 1,2,3,4,5 --output runs/auckland-info.json

python3 -m transit_seek replay \
  --graph datasets/auckland_isthmus_2026-12-18.json \
  --results runs/auckland-info.json
```

`run` prints a summary. The optional result file includes the hidden targets, seeds and every event, so keep it private during an evaluation. `replay` recomputes the game transitions, answers and scores against the graph fingerprint. It reports agent process failures separately because it cannot reproduce or verify an external process crash from a trace.

Compare the no-question control with `--policy search`. The public five-seed [smoke results](experiments/auckland_smoke/results.json) captured 5/5 targets for the information-seeking reference and 0/5 for the search-only control; the latter exhausted the 100-action limit in each episode. These are checks of the harness, not claims about models or robust estimates of performance.

An external seeker and an external hider can play through the JSON-lines interface:

```sh
python3 -m transit_seek run \
  --graph datasets/auckland_isthmus_2026-12-18.json --seeds 1 \
  --agent 'python3 -u -m examples.baseline_agent' \
  --hider 'python3 -u -m examples.hider_agent' \
  --output runs/roles.json
```

If `--hider` is omitted, the evaluator selects a hiding stop reproducibly from the seed. If `--agent` is omitted, it uses the chosen built-in seeker policy. The reference hider is deliberately simple and deterministic.

The entirely synthetic fixture can be imported and played without the Auckland snapshot or a network connection:

```sh
python3 -m transit_seek import-gtfs tests/fixtures/tiny_gtfs \
  --date 2026-12-18 --region tests/fixtures/tiny_region.geojson \
  --walk-radius-m 0 --source 'Synthetic test fixture' --output runs/tiny.json
python3 -m transit_seek run --graph runs/tiny.json --seeds 1,2,3
```

## Rules and scoring

The evaluator picks two distinct starting stops: the stop with the most outgoing edges, with ties broken by ID, and the stop furthest from it in map distance, again breaking ties by ID. A hider selects one other playable stop and stays there for the episode. A single seeker controller controls both tokens; this is a centralised two-token prototype, not two independently communicating agents. Each action consumes a shared clock, so the two tokens do not move simultaneously.

* `move`: `{"type":"move","seeker":0,"to":"STOP_ID"}` traverses one outgoing edge, taking its recorded seconds. Reaching the hidden stop captures the hider; reaching another stop removes it from the candidates.
* `ask_axis`: `{"type":"ask_axis","axis":"x","threshold_m":100}` asks whether the hidden stop's `x_m` is at most the threshold. `axis` may be `x` or `y`.
* `ask_radius`: `{"type":"ask_radius","center":"STOP_ID","radius_m":500}` asks whether the hidden stop is within that inclusive Euclidean distance of a stop on the map.

The default budget is 10,800 seconds, each question costs 300 seconds, and at most 100 actions may execute. Options on `run` change these values. An action that would exceed the time budget does not execute; the episode ends. Invalid seeker actions or a failed/timed-out seeker process end the episode as a seeker failure. An invalid or failed hider selection invalidates the episode rather than awarding the hider a win.

For a question, realized information gain is `log2(candidates_before / candidates_after)` bits under a uniform prior over the currently possible stops. Summed information gain counts questions only, not stops ruled out by movement. The summary reports capture rate, hider survival rate, action and question counts, information gain, and errors. Capture and survival rates and means exclude invalid hider episodes; a seeker error counts as a non-capture. Mean capture actions is over captures only. Per-episode traces also report elapsed and travel seconds. These metrics describe this ruleset, not optimal play or independent model ability.

## Agent protocol

Each role is a separate subprocess. Commands are parsed as argument vectors, without a shell; quote each complete command as shown above. The evaluator sends one JSON object per line on stdin, and expects exactly one JSON action per line on stdout. Flush each response. Agent stderr is discarded. `--timeout` bounds each request, including sending a large map. A nonzero CLI exit status indicates agent errors or an invalid invocation.

For each seeker action, the request is:

```json
{"protocol":"transit-seek-agent-v1","network":{"format":"transit-seek-graph-v1","nodes":[],"edges":[]},"observation":{"positions":["...","..."],"candidates":["..."],"elapsed_seconds":0,"time_budget_seconds":10800,"question_cost_seconds":300,"actions":0,"max_actions":100,"last_event":null}}
```

The abbreviated `network` above is populated on every request. Nodes contain pseudonymous `id`, integer `x_m` and `y_m`; edges contain `from`, `to`, `seconds` and `mode`. `last_event` carries the previous move or truthful question answer. The evaluator does not put the target, seed or source metadata in a seeker's request.

The hider receives one `transit-seek-hider-v1` request with the same public network and an observation containing `positions`, `legal_hiding_stops` and `seed`. It returns `{"type":"hide","stop":"STOP_ID"}`. Its process ends before the seeker starts. The seed is visible to the hider but omitted from the seeker protocol. See [the seeker example](examples/baseline_agent.py) and [the hider example](examples/hider_agent.py).

**This subprocess boundary is not a security sandbox.** An agent running as the same user can read local files, inspect processes or use the network. The result file, evaluator memory, hider process and source feed must be isolated from an untrusted seeker by an external privileged harness before using this for real hidden-state evaluation. The graph deliberately omits stop names and absolute coordinates and uses salted IDs, but map shape, edges, timings and public feeds can still identify the city. A new city, private seeds and a private ID salt reduce direct memorisation; they do not prove absence of training contamination. Use held-out feeds/regions and isolation, keep evaluator artifacts private, and report those controls explicitly.

The core is a standalone stateful Python harness rather than a Harbor task. A future Harbor wrapper could host the agent side, but must keep the evaluator and hidden data outside the agent's access; no Harbor or Docker isolation is provided here.

## Import another city

The importer accepts a GTFS Schedule ZIP or a directory of GTFS text files. For a smaller playable region, pass a GeoJSON `Polygon` with one exterior ring and no holes; omit it to use the whole feed. For example, after obtaining a feed:

```sh
python3 -m transit_seek import-gtfs /path/to/feed.zip --date 2026-12-18 \
  --region /path/to/region.geojson --walk-radius-m 200 \
  --id-salt 'change-for-your-held-out-run' --source 'Agency and attribution' \
  --output runs/city.json
```

Keep the salt and the exact source feed if you need to regenerate the same graph. The salt is not stored in the graph. ZIP provenance is the SHA-256 of the downloaded ZIP; directory provenance hashes the names and contents of its files. `--source` is evaluator-side attribution, not part of the map sent over the protocol.

The importer applies `calendar.txt` and `calendar_dates.txt` for the chosen service date, sorts stop times by trip and stop sequence, and uses the median scheduled travel seconds for each consecutive directed pair. It does not connect two retained stops across an excluded intermediate stop. Stops served that day can also be joined by bidirectional walking edges within the specified radius, at 5 km/h. It keeps the faster edge when walking and transit overlap and retains the largest strongly connected component, so both seekers can reach every hiding stop. Nodes are stop-level, not merged stations. Coordinates are locally projected, rounded to metres and shifted away from their geographic origin.

This static graph aggregates all service throughout the chosen day. It ignores departure waiting, headways, real-time changes, boarding/alighting restrictions, transfer rules and fares; walking edges use straight-line distance. It does not model trips that span multiple service dates. Consequently a game route may not be a feasible real-world itinerary. A feed or region with too few connected stops fails rather than silently producing an unusable game.

## Auckland data and attribution

The snapshot [`datasets/auckland_isthmus_2026-12-18.json`](datasets/auckland_isthmus_2026-12-18.json) was generated from the [Auckland Transport GTFS](https://gtfs.at.govt.nz/gtfs.zip), published by [Auckland Transport under CC BY 4.0](https://at.govt.nz/about-us/at-data-sources/general-transit-feed-specification/). The data was clipped, projected, pseudonymised and converted into a weighted graph. The feed ZIP's SHA-256 was `dd39950150275419893e422f3db3f2506fd7e1893cc9c02b6e238f337d5302a5`; its service date was 2026-12-18. The raw feed is not committed.

The hand-drawn [region polygon](configs/auckland_isthmus.geojson) is an approximate isthmus study area, not an official boundary. It selected 2,101 geographic stops, of which 1,772 had service on that date; the retained component has 1,762 stops and 6,002 directed edges. To rebuild the snapshot from that exact feed ZIP:

```sh
python3 -m transit_seek import-gtfs /path/to/at-gtfs.zip --date 2026-12-18 \
  --region configs/auckland_isthmus.geojson \
  --source 'Auckland Transport GTFS, CC BY 4.0, https://gtfs.at.govt.nz/gtfs.zip' \
  --output runs/auckland-rebuilt.json
```

The public URL serves an updated feed over time, so a later download will generally have a different checksum and graph. No copyrighted game rulebook or cards are included.
