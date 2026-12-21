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
