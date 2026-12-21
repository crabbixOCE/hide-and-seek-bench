# Astra vs Sol in Auckland

**GPT-6.3 Astra caught GPT-6.2 Sol at 13:24** on the 18 December 2026 Auckland Isthmus timetable. This was a single match using local Codex with low reasoning effort. Sol made nine decisions and Astra made fourteen. The hunt took 80 of 120 actions and 4 h 24 min of five hours. Sol earned 30 minutes in permanent reserves for an effective survival score of 4 h 54 min.

## Sol's journey

Sol left the hub at 08:00, arrived at 08:52 and locked in. Times include scheduled waits. The route labels below are the common routes listed at each transit leg's endpoints. The graph records stop pairs and departures without vehicle identities.

| Arrival | Leg | Stop |
| --- | --- | --- |
| 08:00:00 | Start | `s_ced2bf6bead3ff37` |
| 08:01:49 | Walk | `s_41a8fae6ec0028a9` |
| 08:16:00 | E-W | `s_2da93b3171fafd82` |
| 08:19:00 | E-W | `s_8839caf6ad8d02b3` |
| 08:19:27 | Walk | `s_09363246ea0f2d32` |
| 08:28:00 | 782 | `s_08e0690b8136d87c` |
| 08:51:00 | 782 | `s_d9c25daeedaabd21` |
| 08:51:10 | Walk | `s_5ae878cd7c4d74ca` |
| 08:52:00 | 782 | `s_f6e3661a91237443` |

## The hunt

Astra started at 09:00 with 1,681 reachable stops. Each unsuccessful visit also removed a possibility. Sol played Supply, Detour, Congestion, Interference, Detour, Supply, Congestion and Interference in that order.

| Action | Clue | Answer | Candidates before → after |
| ---: | --- | --- | ---: |
| 7 | Direction | North-east | 1,675 → 300 |
| 36 | Direction | South-west | 285 → 59 |
| 37 | Closer to Astra or the hub? | Astra | 59 → 34 |
| 48 | Warmer or colder? | Colder | 29 → 14 |
| 49 | Same 2 km grid cell? | Yes | 14 → 7 |

After ruling out six of the last seven stops by visiting them, Astra needed another 57 minutes to reach Sol.

## Decisions and replay

Sol picked one multi-hop journey with lock-in from a geographic shortlist of 45–60 minute journeys with at least five transit edges. Each 1.5 km grid cell contributed its longest eligible earliest-arrival journey. Astra saw the full public candidate distribution through clue counts and a menu of nearby and central candidate destinations, with all reachable candidates offered once 22 or fewer remained. Each destination choice triggered individual legal steps with routes recalculated after each step. Sol chose from playable cards and pass at each decision point. Forced passes and continuing a pass while the card state, question count and single-candidate status remain unchanged require no call.

Run these commands from the repository root. Both are offline.

```sh
python3 -m transit_seek replay --graph datasets/auckland_isthmus_2026-12-18.json --results experiments/solo/auckland_llm/astra_vs_sol.json
python3 -m experiments.solo.auckland_llm.run
```

The first command replays the complete [episode](astra_vs_sol.json). The second rebuilds the menus, checks each prompt digest against [the decision log](decisions.jsonl), applies the choices and compares the resulting episode and [summary](summary.json). The log stores model names, zero-based hunt turn indices, prompt hashes and choices. The runner's explicit `--live` mode requests missing choices from Codex and resumes saved decisions without overwriting a finished match.

Adapted from Auckland Transport GTFS, CC BY 4.0. See the repository's dataset attribution and [solo rules](../../../docs/solo.md).
