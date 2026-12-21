# Solo rules v3

One seeker starts at the stop with most outgoing links, breaking ties by stop ID. Every other stop is eligible. Each turn the seeker takes one available action. Landing on the hider captures them. An unsuccessful visit removes that stop from the possible set. Moves follow an outgoing link and cost the earliest scheduled journey including waiting or the estimated walk, whichever arrives first. Pass costs up to 60 seconds and wait costs 60 or 300. The default limits are 100 completed actions and 10,800 seconds. An unaffordable action ends play without executing.

All answers are truthful. The engine automatically removes incompatible stops. Cooldown counts other completed actions before the family is available again.

| Question at current stop | Default seconds | Cooldown | Payout units |
| --- | ---: | ---: | ---: |
| Compass direction from coordinate signs | 600 | 2 | 3 |
| Within 500, 1,000 or 2,000 metres | 300 | 2 | 2 |
| Same route or same 2 km grid cell | 300 | 1 | 2 |
| Warmer, colder or unchanged from the last move | 150 | 1 | 1 |
| Shared observed network or stop feature | 150 | 1 | 1 |

The hider starts at zero resources with Supply, Detour and Interference. Each answered question gives one resource and one draw attempt per payout unit, up to six resources and four held cards. **Each unit also immediately banks a three-minute Reserve card** outside the hand, including for a redundant question. Clearing a curse cannot remove this credit. Strength is a fixed price per family, independent of the private answer.

The automated hider uses the first affordable legal card in priority order. Supply gives two resources. With multiple candidates it prefers Interference to Detour, reversing that order with one remaining. Each costs two resources and adds three minutes to the next question or move respectively. Congestion costs three and adds 90 seconds to each of two moves. Ward costs one and absorbs one personal clear. Recon costs one and draws up to two cards. The public draw cycle is Supply, Detour, Interference, Congestion, Ward, Recon, Detour, Congestion, Supply, Interference, Ward, Recon. A clear takes 90 seconds. Both sides select from the pre-turn state. Effects arm after the current action. If no card can be used the hider passes.

Report capture and effective survival separately. Seekers minimize effective survival, equal to elapsed seconds on capture or the full budget on failure, plus banked seconds. The bank does not change departures or extend the play clock. Compare equal budgets only.

## Single-process interface

Supply `--agent 'command args'`. Each line on stdin contains JSON with protocol `transit-seek-solo-v3`, observation and, on the first request, network. Positions and last moves contain one entry, index zero. Return one listed legal action as a JSON line and flush stdout. A failed process or invalid action fails the run. The local subprocess shares the user's permissions. Isolate untrusted agents from private targets, traces, seeds and evaluator files before evaluating them.

## Optional timed hiding

Pass `hide_budget_seconds` to `Solo`. The default of zero keeps the stationary start, five solo clue families and the original v3 trace. A positive budget replaces placement and any supplied prior. The hider starts at the same hub as the seeker, at timetable second zero.

```python
from transit_seek.agents import baseline_action, baseline_hide_transit
from transit_seek.game import Rules
from transit_seek.solo import Solo, replay

game = Solo(network, 913, Rules(18000, 300, 120), hide_budget_seconds=3600)
while game.phase == "hiding":
    game.hide_step(baseline_hide_transit(network, game.hider_observation()))
while not game.done:
    game.play(baseline_action(network, game.observation()))
replay(network, game.result())
```

During hiding, only the hider receives movement choices. Each `{"type":"hider_move","to":"…"}` follows one scheduled edge, including waiting time, or walks if that arrives sooner. A move must finish within budget. The hider may choose `{"type":"lock_in"}` anywhere except the starting hub. Running out of onward moves locks automatically. A return to the hub requires an affordable onward move, since ending there would violate the hiding rule. A budget with no reachable non-hub stop is invalid.

The seeker sees every non-hub stop reachable within the full allowance by earliest arrival, regardless of when or where the hider stopped. The private route, stop and actual hiding duration stay out of both the public observation and the public turn history. Each hunt turn accepts `game.step(seeker_action, hider_action)` for independent players or `game.play(seeker_action)` for the automated defender. Timed games add a sixth clue, `ask_relative`, comparing straight-line distance from the target to the seeker and to the starting hub. The answers are `seeker_0` for the seeker, `seeker_1` for the hub, or `equal`. It costs 300 seconds by default, with cooldown 2 and payout 1.

The schedule always advances by the full hiding allowance. With an 08:00 start, an hour to hide and five hours to seek, the hunt runs from 09:00 to 14:00. Observation fields `elapsed_seconds` and `time_budget_seconds` are measured from 08:00, so their difference gives time remaining. Rules specify the hunt duration separately. Only hunt actions count toward the action limit. Effective survival counts hunt time plus reserves.

Timed traces add `start`, `hide_budget_seconds`, `hiding_stop` and `hiding_events`. Each move records endpoints, mode, seconds and departure and arrival offsets. The final record gives the locked stop and offset. Keep these evaluator records private during play. `transit_seek.solo.replay_start` reconstructs the game at the start of the hunt. `replay` also checks every recorded action pair, answer, effect and final score. See the [Auckland match](../experiments/solo/auckland_llm/) for a complete example.
