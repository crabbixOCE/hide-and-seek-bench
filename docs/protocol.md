# Transit Seek agent protocol v2

The evaluator runs two independent seeker processes and one hider process per episode when external commands are supplied. Each process stays alive for its whole role in that episode. The two seekers take alternating turns; they do not share process memory. `--seeker-0` and `--seeker-1` select separate commands, and an omitted command uses the built-in policy for that seeker. `--agent` is a shorthand that starts two independent copies of the same command and cannot be combined with the per-seeker options. `--hider` supplies the hider command; without it the built-in hider selects among the stops furthest from both seekers using an evaluator-owned deterministic draw, then plays available cards. Commands are parsed into argument vectors without a shell.

For example:

```sh
python3 -m transit_seek run --graph runs/tiny.json --seeds 1 \
  --seeker-0 'python3 -u -m examples.baseline_agent' \
  --seeker-1 'python3 -u -m examples.baseline_agent' \
  --hider 'python3 -u -m examples.hider_agent' --output runs/episode.json
python3 -m transit_seek replay --graph runs/tiny.json --results runs/episode.json
```

Each request and response is one JSON object terminated by a newline. Read stdin until EOF, write exactly one action to stdout per request, and flush it. Keep diagnostics off stdout; stderr is discarded. `--timeout` is the maximum time for both sending a request and receiving its response. An agent response is limited to 1,000,000 characters and 32 levels of JSON nesting. Invalid JSON, a non-object response, a closed pipe, an invalid action, or a timeout ends the episode with an error for that role. Hider errors invalidate the episode; seeker errors count as a non-capture. The command returns a nonzero exit status when any episode has an agent error.

Each request contains `protocol: "transit-seek-agent-v2"`, `role`, `phase`, and `observation`. The first request to **each process** also contains `network`, the public graph; later requests omit it. Cache it in the process. Public nodes have an `id`, `x_m` and `y_m`; directed edges have `from`, `to`, `seconds` and `mode`. The map excludes source metadata. No player receives the evaluator's seed.

## Seekers

A turn request has `role: "seeker"`, `phase: "turn"` and `seeker: 0` or `1`. The observation includes `active_seeker`, both seeker positions, the remaining candidates, the clock, public history as supplied by the engine, and `legal_actions`. Return one of those ready-to-use actions. In particular, choose a legal question as supplied: its location is tied to the game state, rather than an arbitrary axis or location chosen by the agent. Use the public graph to plan a path and return the next legal move. Waiting or passing is available when listed.

A seeker may add `"message": "text"` to its action. The text must be a string of at most 160 characters. After a successful turn, the other seeker receives it as `observation.teammate_message` on its next turn. Messages are optional, are not an out-of-band process channel, and should be treated as visible game data. An omitted message does not create a message. Do not assume the other process shares your memory or private files.

## Hider

The first request has `role: "hider"`, `phase: "hide"`, and an observation with `positions` and `legal_hiding_stops`. Return `{"type":"hide","stop":"STOP_ID"}` for one of those stops. The same process then receives `phase: "turn"` requests, one per seeker turn, with the engine's hider observation and `legal_actions`. Return a listed hider action, including `{"type":"pass"}` when desired. The hider sees its own authorized hidden information; seekers receive only their own observations.

The evaluator collects both actions from the same pre-turn game state. The engine resolves the hider choice and seeker action together, so an action that was legal in the supplied seeker observation is not retroactively invalidated by the hider's choice. Responses are recorded exactly in the private trace.

## Replay and isolation

The results file contains private seeds, the initial hide choice, hider choices, seeker actions and scores. Keep it away from players during evaluation. Replay requires the same graph fingerprint and rules, executes each recorded action pair, and compares the resulting episode and summary. It can verify invalid actions, including an invalid hiding selection, but cannot independently reproduce a process exit, timeout or protocol failure; these are reported separately after checking the transitions that preceded the failure.

The subprocess protocol is **not a security sandbox**. A process running as the same user can read evaluator files, inspect other processes, or use the network. Isolate untrusted agents and evaluator secrets outside this harness before using hidden-state evaluations.
