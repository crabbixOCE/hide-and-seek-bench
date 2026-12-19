# Auckland v2: Terra and Sol live matches

Two live, role-swapped games use the committed Auckland graph, the engine's default starting stops and rules (10,800 seconds, 300-second base question cost, 100 actions), and seed `20261218` in both games. The seed is recorded for replay; the hider selects the target. Game 1 has `gpt-6.1-terra` controlling both seekers against `gpt-6.2-sol` as hider. Game 2 reverses the roles. These are two individual games, not a statistical comparison of the models.

## Results

| Game | Seekers | Hider | Result | Completed actions | Questions | Candidates left |
| --- | --- | --- | --- | ---: | ---: | ---: |
| 1 | Terra | Sol | Hider survives the clock | 74 | 13 | 21 |
| 2 | Sol | Terra | Hider survives the clock | 60 | 8 | 40 |

The hiders independently chose the same stop from the identical 64-stop offer. Game 1 has 75 attempted turns: the final move exceeded the remaining budget and was denied. Its 74 completed actions consumed 10,798 seconds. Game 2 reached 10,800 seconds after 60 actions.

## Player interface

Every model invocation is a separate low-effort `codex exec --ephemeral --ignore-user-config -s read-only` call to the specified model, using the host's ChatGPT login. Shell, app, plugin, browser, and multi-agent features are disabled. API key and endpoint environment overrides are removed. The adapter rejects Codex tool or delegation events and does not use a baseline or substitute model. `codex login status` reported `Logged in using ChatGPT` before the run. The default cap is 148 game calls plus two availability probes (150 total). At 61 actions in game 1, the coordinating assistant raised its own estimate by up to 50 calls under the user’s request to use Codex. The resumed run used an explicit cap of 198 game calls plus the two probes. The two games ultimately used 164 game calls, including the discarded call, plus the two probes.

Both players receive the same derived **public** board: positions, clock, action limits, active effects, recent public events, each legal seeker action with its current cost, question answer-count splits and uniform-prior expected information, candidate-area counts, and scheduled earliest-arrival estimates from both seekers to a candidate sample. The target, hider hand and deck state are never supplied in seeker observations. The hider also receives its own target, hand and currently legal card plays. Routing estimates omit future actions and effects; they are not forecasts of the actual clock.

The hider chooses one of 64 legal stops sampled at evenly spaced ranks by the closer starting seeker's earliest-arrival time. Both hiders receive the same options, so this is a restricted hiding choice rather than a choice over all 1,760 legal stops. When more than 48 candidates remain, navigation targets are a deterministic sample emphasizing proximity to both seekers and spatial coverage. Every immediately legal seeker action remains available; the candidate sample only restricts navigation goals. Both model roles see the same sample and question calculations.

At each seeker decision, the model can select any currently legal action or select a sampled candidate and authorize up to four moves toward it by that seeker. The adapter recalculates the earliest-arrival path, terminates the plan if the target is eliminated or no legal route exists, and honors the model's choice about continuing under penalties. It does not choose the destination or switch to a new one. Each hider model chooses an ordered conditional list of card plays with an explicit pass fallback. The adapter applies the first legal entry at each pre-turn state and requests a fresh policy at most four turns later. Both sides' actions on a turn are chosen using the same pre-turn state, without either seeing the other's selection.

## Files and verification

- `game-1.json` and `game-2.json` are the unwrapped, raw `Game.result()` objects, also written to `/tmp/akl-duel-1.json` and `/tmp/akl-duel-2.json`. They contain target, seed, and all attempted turns.
- `game-N.calls.jsonl` records each full authorized observation, JSON schema, model response, and Codex JSON events. `game-N.decisions.jsonl` maps every executed choice to its model call or authorized plan.
- `summary.json` records graph fingerprint, defaults, roles, outcomes, call count, and replay status.
- `duel.py` runs matches and deterministically replays raw results. `verify.py` independently reconstructs each observation and links every action to the recorded Codex response or the model's still-valid plan, as well as checking the engine replay.

From the repository root:

```sh
python3 -m experiments.terra_sol.duel replay experiments/terra_sol/game-1.json experiments/terra_sol/game-2.json
python3 -m experiments.terra_sol.verify
python3 -m unittest discover -s tests -v
```

To run new matches, move the existing `game-*` evidence files and `summary.json` aside, ensure the CLI is authenticated with ChatGPT and both named models are available, then run `python3 -u -m experiments.terra_sol.duel run`. The live adapter now offers **all** legal hiding stops in an indexed table; the 64-stop description above documents only these archived games. `legacy_duel.py` preserves their original prompts and selection for verification. New inference is stochastic and may produce different choices; deterministic replay applies to the recorded actions, not to generating the same model responses again. The adapter refuses to overwrite existing per-game evidence. Recorded target and hand information must not be supplied to a player while a game is in progress.

## Interrupted call and recovery

Game 1 paused after 31 completed actions when call 75 produced a Codex diagnostic, `Falling back from WebSockets to HTTPS transport. stream disconnected before completion: invalid peer certificate: UnknownIssuer`. The CLI returned an output, but the adapter incorrectly classified the diagnostic's `item.type = error` as a tool operation and discarded that call before selecting an action. Game 2 continued and finished. The adapter was corrected to permit diagnostic error items while still requiring a completed turn and rejecting tool or agent operations. `resume.py` rebuilt game 1 from the recorded hide and action pairs, restored each still-active model-authored navigation/card plan, and requested the next choice from the same public pre-turn state. Call 75 is included in the total call count but has no accepted action or call record. No game was restarted and no model was substituted.

The historical `resume.py` is retained for this 64-stop evidence format. The nine-hour full-map matches have their own checkpoint and resume procedure in `experiments/nine_hour/README.md`. The archived game-1 continuation used the equivalent 198-call cap after the coordinating assistant raised its estimate.
