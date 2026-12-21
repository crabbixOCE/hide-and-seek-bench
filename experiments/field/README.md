# Matched conditional-policy pilot

Each low-effort model gets one identical public prompt per city and chooses one opening question plus a priority order over eight possible hiding stops. The same plan plays against **every** placement. These are eight paired simulations per model per city, with one independent model response per city. The pilot tests a small decision under uncertainty. It does not measure sustained play, unaided navigation, or model ranking.

The engine starts at its normal two stops and uses a restricted eight-stop prior, a two-hour clock and 120 actions. The hider stays put and passes. The sample uses seed 731 over sorted stops reachable by either seeker in under an hour on the initial schedule. After the first answer, a deterministic controller filters the policy order against the evidence and routes both seekers toward the first surviving choice. It recalculates earliest arrivals on each turn. The question index starts at zero. No target is in the prompt. Timetables, alternation, visit elimination and capture are enforced by the game. The model never sees the outcomes before choosing its policy.

Run from the repository root with Python 3.10 or later.

```sh
python3 -m experiments.field.hiders
python3 -m experiments.field.pilot auckland
```

These commands require no inference. The pilot checks saved prompt text and replays every turn against the engine before comparing the summary. Each results row contains outcome, charged seconds, action count and remaining candidates after the question, in A–H order. Policies are normalized JSON from the named CLIs. The single-call helper request.py is for new collections only. It refuses to overwrite an existing policy. CLI subscription meters are rounded and shared with other activity.

## Auckland

All five models chose question 9 and captured D and E only (2/8). The priority lists diverged but produced identical wins. The common controller and clock can dominate this small test. Use the pilot as a reproducibility check, not evidence of parity. The Claude Code weekly meter read 79% used and Antigravity's Gemini meter read 98% remaining both immediately before and after the Auckland calls. Neon used the CLI's gemini-4-neon-low variant.

## Hiding controls

The live full-map adapter shuffles all legal rows with a reproducible permutation keyed by the game number. The presentation changes across games and is fixed on replay. Historical evidence retains the original travel-time order. Shuffle removes an ordering cue, but the table still gives travel times and models may rationally choose the same destination. We did not rerun long model matches to claim convergence is solved.

On Auckland the first row differed in all 12 tested offers. For seeds 0–99, uniform sampling across all 1,760 legal stops produced 95 distinct stops. Sampling uniformly from the hardest reachable quartile by initial time from the nearer seeker produced 87 distinct stops from 440 eligible. These measure algorithmic diversity. They do not establish the optimality of a strategy. Use pool and choose in hiders.py with hide_options from the live adapter and a private seed for new scenarios.
