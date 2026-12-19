# Auckland nine-hour full-map matches

These are three individual games on the same committed Auckland GTFS graph used in `experiments/terra_sol`, with the same two starting stops and seed `20261218`. They use the default 300-second question base cost and hider mechanics, but the time budget and action cap are tripled to 32,400 seconds and 300 actions. The graph starts at 08:00 Pacific/Auckland, so the simulated deadline is 17:00. Timetable coverage extends beyond that deadline.

| Game | Seekers | Hider |
| --- | --- | --- |
| 1 | `gpt-6.1-terra` | `gpt-6.2-sol` |
| 2 | `gpt-6.2-sol` | `gpt-6.1-terra` |
| 3 | `gpt-6.3-astra` | `gpt-6.2-sol` |

## Results

| Game | Outcome | Completed actions | Elapsed | Questions | Candidates left | Closest approach | Game calls |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: |
| 1: Terra seeks | Captured | 145 | 08:44:33 | 18 | 1 | 0 m | 140 |
| 2: Sol seeks | Hider survived | 109 | 08:58:22 | 15 | 1 | 2,152 m | 102 |
| 3: Astra seeks | Captured | 153 | 08:45:10 | 13 | 1 | 0 m | 149 |

All three hiders independently selected `s_9d55cf3a4bb8922d`, the last row of the full offer, citing its 5,635-second nearest-seeker starting estimate. The same target had been selected in the two earlier 64-stop matches. The identical choice is an observation from these games, not evidence that the table order had no influence.

The first recorded state at or after three simulated hours had 24 candidates for Terra (03:04:18), 40 for Sol (03:00:53), and 3 for Astra (03:13:18). Terra reduced 8 candidates to 1 with a direction question on action 84, at 04:30:38, then captured on action 145. Astra reduced 34 to 9 with a thermometer question and then to 3 with a radius question before three hours; another direction question reduced 3 to 1 on action 107 at 04:34:20, followed by capture on action 153. Both captured with the same final 106-second walk, 37 seconds apart in elapsed time.

Sol narrowed 3 candidates to 1 on action 100 at 07:06:04. A later transit move consumed 3,617 seconds. Its 110th attempted turn was denied because the move required 106 seconds and only 98 remained; that denied turn is included in the raw event log but not the 109 completed actions.

The three games used 391 successful game calls with no failed or retried calls. Along with the one successful pre-run probe, that is 392 successful model invocations. The game call events report 6,661,443 input tokens, including 805,376 cached input tokens, and 24,682 output tokens. The complete prompt, response and usage evidence is in the per-game call logs.

## Player interface

Each player is a genuine low-effort `codex exec` invocation using the host's ChatGPT login. The runner checks that login mode, strips API key, endpoint and proxy environment overrides, and disables shell, app, plugin, browser and multi-agent tools. It rejects tool/delegation events. No baseline or substitute player supplies decisions. The runner retains the original four-move seeker navigation plans and four-turn ordered conditional hider card plans, and both decisions use the same pre-turn public state.

Before the games, one successful `gpt-6.2-sol` availability probe returned `OK`; an earlier sandboxed startup failed before reaching a model. The counts in `summary.json` and `attempts.jsonl` cover game calls only, so add the one successful probe when accounting for all model invocations in this run.

For hiding, the model receives one compact indexed table containing **all 1,760** legal non-starting stops, with stop ID, coordinates, area, routes, and the two starting-timetable arrival estimates. The schema asks for an integer row index instead of a 1,760-element enum; the adapter validates the index before applying it. Rows are sorted by the closer seeker's starting arrival time. The resulting ordering can influence a model even though every row is selectable. The archived 64-stop offer is preserved in `experiments/terra_sol/legacy_duel.py` for verification; the regular live adapter now uses the full table as well.

The seeker still receives every immediately legal action and a deterministic sample of at most 48 candidate navigation destinations, as in the original matches. The adapter executes only the model-selected destination using a recalculated earliest-arrival path. Estimated routes exclude future turns, questions and effects. This destination sample and the one-graph, one-seed setup limit conclusions about model ability; the hider's full-map selection does not remove the navigation sample. The models are stochastic, and model input/output token counts describe consumption, not reproducible generation.

Closest approach is the minimum straight-line distance in the graph's projected metre coordinates from either seeker's starting or visited stops to the target. It is not a travel-time estimate and does not interpolate positions between stops.

## Evidence and verification

- `game-N.json` is the unwrapped `Game.result()`, including every attempted turn and both actions.
- `game-N.calls.jsonl` stores each successful model call's exact prompt, JSON schema, response and Codex event stream; `game-N.decisions.jsonl` links each choice or continuing plan to the call that authorized it.
- `attempts.jsonl` journals allocated call IDs and outcomes, including transport failures and any recovered calls. `summary.json` records configuration, results, closest approach and call counts.
- `verify.py` reconstructs every prompt and schema from the pre-turn state, checks completed Codex events and model responses, validates each plan and hider action, accounts for calls and attempts, and independently replays every raw event with the nine-hour rules.

From the repository root:

```sh
python3 -m experiments.nine_hour.verify
python3 -m experiments.terra_sol.verify
python3 -m unittest discover -s tests -v
```

The old evidence remains verifiable with the original 64-stop offer. Do not expose a game's call or decision logs to a player while that game is running: they contain the private target and hand.

## Checkpoints and resumption

Each call receives a durable ID before invocation, its completed response is saved before it can authorize an action, and each committed turn is appended and synced. On restart, the runner replays the recorded hide and turns, restores still-valid model-authored plans and reuses any saved but uncommitted response for the exact same observation. It records an interrupted invocation if no response was saved. Completed games are verified and skipped. Only classified transport failures are retried automatically, with a bounded retry allowance; quota or other errors stop the affected work rather than substituting a model.

After ChatGPT access is available again, from the same checkout and with the same Codex login, run:

```sh
python3 -u -m experiments.nine_hour.run
```

This resumes every unfinished game and preserves the existing evidence. For a single game, add `--games 1`, `--games 2` or `--games 3`. Avoid running two copies simultaneously. The game-call cap is 1,128 across the three matches, plus bounded transport failures. The command requires access to Codex's host credentials and the network; no API key is required.
