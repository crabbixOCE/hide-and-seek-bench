# What slowed the search?

**In both successful nine-hour games, waiting consumed over three quarters of the time after the destination became known.** An earliest-arrival calculation on the same timetable shows much faster routes. The old interface also forced two seekers to take alternating steps on a shared clock. An action by the second seeker could make the first miss a departure.

## Archived Auckland games

| Seeker | Bits per question | Minutes after identification | Waiting minutes | Fastest solo minutes | Same winning path alone |
|---|---:|---:|---:|---:|---:|
| Terra | 0.598 | 253.9 | 191.8 | 76.3 | 106.3 |
| Sol | 0.714 | 112.3 observed, timed out | 102.7 | 68.5 | No capture |
| Astra | 0.829 | 250.8 | 200.1 | 72.6 | 220.2 |

The second seeker consumed 44.5 minutes of Terra's clock and 22.7 of Astra's after identification. Removing that turn schedule and retaining the winning seeker's exact sequence of destinations reduced Terra's trip by 147.6 minutes but Astra's by only 30.6. Fares, physical transfers and vehicle continuity are absent. No post-identification curse penalties were charged in these games. Route selection, the short automatic route planner, and the timetable abstraction may all contribute. These counterfactuals cannot isolate model skill. Times overlap and should not be added.

The [three-hour games](../experiments/terra_sol/replay.html) never reached one candidate. The [nine-hour replay](../experiments/nine_hour/replay.html) and [machine-readable metrics](../experiments/solo/metrics.json) report the split. Each historical run used the old two-seeker game. All five had the same target. The [shuffled offer and baseline checks](../experiments/field/README.md) address presentation bias, while destination popularity remains an empirical question.

## Solo pilot

A single active seeker plays against the same automated hider for each city. Each model sees the same legal questions, answer partitions and public travel estimates at a given state. The model chooses an action or a destination for up to three scheduled hops. On its final decision it also supplies a conditional priority order. The scheduler follows that order, skipping eliminated stops. The engine charges all travel, waits, questions and penalties. No prompt recommends a sequence of movement and questions.

The matched Auckland endgame has 12 possible stops, a three-hour limit and three decision calls per completed policy. Helsinki has six stops and two calls. Candidates are sampled without replacement from stops 4–50 minutes away at departure and the hidden stop is selected at the upper quartile by initial journey time. The prompt gives a uniform planning prior. The evaluator deliberately selects a harder fixed target, so the measured captures do not estimate uniform-prior success. This restricted prior keeps prompts small. The standard CLI allows every non-start stop. These are fresh games, not continuations of the earlier pilot.

| City and seeker | Physical result | Stops left | Bits per question | Bank | Effective survival |
|---|---|---:|---:|---:|---:|
| Auckland, Terra 6.1 | Timeout | 3 | 0.500 | 6 min | 186 min |
| Auckland, Astra 6.3 | Timeout | 2 | 0.632 | 12 min | 192 min |
| Helsinki, Terra 6.1 | Capture in 26m32s | 1 | 1.322 | 3 min | 29m32s |
| Helsinki, Astra 6.3 | Capture in 26m32s | 1 | 1.322 | 3 min | 29m32s |

Terra travelled three hops between its Auckland questions. Astra waited one minute and then asked a direction question. Astra eliminated more candidates, while Terra gave up less survival credit. Both timed out. In Helsinki both independently chose the same plan and covered the final leg in the oracle time of 32 seconds. A separate full-map Helsinki reference run captured after 104 minutes. These small samples show different behavior, not reliable model separation.

Claude Code Opus 5.5 and Antigravity Gemini 4 Neon Low chose the same Auckland opening question as both Codex models. Collection stopped at that point because the shared weekly meters had moved by three percentage points per provider since the earlier pilot and further collection was blocked by automatic approval review. Other sessions also used the accounts. Only the first actions are archived for these two providers, with no scores or second-city calls. See the [earlier five-model conditional pilot](../experiments/field/README.md) separately.

## Measurement and reproduction

The evaluator replays events including denied attempts. For each answered question it counts the reduction in possible stops and adds log₂(before/after) bits assuming a uniform prior on remaining stops. It divides by question count and by actual minutes spent on questions, including penalties. Visits are excluded. Identification requires a unique remaining candidate before capture. A capture that first reveals the target does not imply a zero routing time.

The oracle uses time-dependent Dijkstra from each current position at identification, taking the minimum available arrival. The timetable uses earliest arrivals over all possible later departures, so waiting is permitted and arrival functions are FIFO. The oracle ignores penalties and second-seeker turns. Efficiency is oracle time divided by actual time for completed captures only. A timeout is censored at the last executed action. The same-path check departs at identification, removes other actions, and recomputes each edge on the evolving schedule.

```sh
python3 -m experiments.solo.run
python3 -m experiments.solo.report
python3 -m experiments.solo.render
```

The first command validates recorded decisions and traces offline. The second prints the metrics. The third refreshes the two historical viewers from metrics.json. Live collection is opt-in and requires separate usage authorization. The [Harbor task](../harbor/README.md) verifies grading controls independently of these model pilots.
