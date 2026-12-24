# Hide and seek on Auckland transit

[Open the replay](docs/open.html) in a browser. Pick a match and press Play, or select a turn to read each player's explanation.

Two language models play on a real Auckland timetable. They can look up stops, departures and trips. They choose where to go, when to transfer and what to ask. The game gives them the rules and raw tools. It offers no route planner, strategy tips or list of possible hiding places. Only the replay computes the remaining stops for viewers.

## Rules

- Both players start at the same stop. The hider travels from 08:00 to 09:00 and locks in at a stop more than 100 m from the start.
- The seeker has until 14:00 to walk or get off a vehicle within 100 m of the hider. Passing through does not count.
- Lookups are free. Travel, waiting and questions take game time. Answers are truthful.
- The score is hunt time plus the bonus minutes the hider still holds. A failed hunt counts as 300 minutes. The hider wants a high score. The seeker wants a low one.

| Question | What the seeker learns | Minutes | Hider draws |
|---|---|---:|---:|
| Radar | Whether the hider is within 500 m, 1, 2 or 5 km. Each distance once | 5 | 2 |
| Thermometer | Whether they are closer than where they started it, at least 1 km away | 3 | 2 |
| Station | Which train station within 5 km of the seeker is nearest to the hider | 5 | 3 |
| Reach | Whether the hider could get to a named station within 30 minutes. Each station once | 5 | 2 |
| Clue | The minute of one coming departure, picked by the hider. Once per game | 10 | 3 |

Using a kind again adds its first price each time, so radar costs 5, then 10, then 15 minutes.

After each answer the hider draws from a shuffled deck, adds at most one card to a hand of four, and may play one.

| Card | Copies | Effect |
|---|---:|---|
| Bonus 5, 10 or 15 | 6, 4, 2 | Scores that many minutes if still held at the end |
| Veto | 4 | Refuses a question. The seeker loses the time and the hider draws nothing |
| Close a route | 6 | The seeker cannot board that route for 30 minutes |
| Move along | 4 | The next question must be asked at least 1 km away |

## Replay or run

Use Python 3.10 or later from the repository root. The recorded games and timetable are included. These commands run offline.

```sh
python3 -m experiments.open.run --replay
python3 -m experiments.open.results --set v2
python3 scripts/build_open_replay.py --set v2
python3 -m unittest discover -s tests
```

For a live game, sign in to the relevant command-line clients. GPT uses `codex`, Claude uses `claude` and Gemini uses `agy`. Live games use model quota. Give each run a fresh name.

```sh
python3 -m experiments.open.run --name example --effort medium --wall 3600 \
  --hider gpt-6.3-astra --seeker claude-opus-5-5
```

To repeat the paired design with new journeys, use `python3 -m experiments.open.batch --set p2 --gemini-floor 74 --jobs 1`. The batch checks weekly Gemini quota before starting each Gemini game. Resume with the same command. It keeps the first clean attempt and gives retries new names. A nonzero player exit, use of outside tools or a hider decision lost to a timeout voids a game. A normal loss or in-game timeout counts.

## Recorded games

These three games show the current rules. Each model hid once and sought once at medium effort. The game name gives the hider, then the seeker.

| Game | Hunt (min) | Bonus (min) | Questions |
|---|---:|---:|---:|
| v2-claude--gpt | 175.15 | 50 | 9 |
| v2-gemini--claude-r2 | 249.65 | 40 | 7 |
| v2-gpt--gemini | 195.82 | 15 | 8 |

The first attempt at `v2-gemini--claude` is void. The seeker's first question arrived before the hider was listening, so the hider lost its first draw. The runner now waits for the hider. The hider escaped in that attempt. The retry used the same journey and deck. After these games, the briefing was reworded to say that a played card must come from the hand.

## Are the cards worth playing?

`python3 -m experiments.open.balance --stops 16 --decks 2` pits one seeker bot against four hider bots. It needs no model and took about 15 minutes on 16 cores.

| Hider bot | Mean score (min) |
|---|---:|
| Plays at random | 133 |
| Keeps bonuses and never plays | 146 |
| Follows rules of thumb | 152 |
| Looks ahead | 176 |

Looking ahead beat random play by 43.5 minutes on average over 32 deals (standard error 7.4). The seeker bot tracks every remaining stop perfectly, and the look-ahead bot knows roughly how it plays. Treat the gap as an estimate of what the cards can do, not of what a model will get from them.

## Games under the first rules

[Open the earlier replay](docs/open-v1.html). Those rules had direction, distance, route and closer-to questions, a fixed deck of delay cards and an automatic bank for the hider. Their scores do not compare with the games above. The first rules live in `transit_seek/open_game.py` so that these games still replay.

Each model hid twice. All three seekers played each journey at medium effort. The hider played cards live each time. The game name gives the hider, journey number and seeker, in that order. Three games were rerun after a Claude usage limit interrupted two seekers and one hider. Their replacements end in `-r2`.

| Game | Hunt (min) | Bank (min) | Questions |
|---|---:|---:|---:|
| p1-claude-0--claude | 183.73 | 69 | 12 |
| p1-claude-0--gemini | 117.50 | 24 | 7 |
| p1-claude-0--gpt | 162.08 | 54 | 10 |
| p1-claude-1--claude | 188.00 | 75 | 11 |
| p1-claude-1--gemini-r2 | 128.70 | 45 | 10 |
| p1-claude-1--gpt | 155.30 | 54 | 10 |
| p1-gemini-0--claude | 214.98 | 81 | 13 |
| p1-gemini-0--gemini | 109.03 | 39 | 9 |
| p1-gemini-0--gpt | 139.98 | 57 | 10 |
| p1-gemini-1--claude-r2 | 190.05 | 78 | 12 |
| p1-gemini-1--gemini | 131.93 | 36 | 8 |
| p1-gemini-1--gpt | 131.13 | 36 | 6 |
| p1-gpt-0--claude | 151.53 | 72 | 10 |
| p1-gpt-0--gemini | 109.92 | 27 | 7 |
| p1-gpt-0--gpt | 141.17 | 45 | 8 |
| p1-gpt-1--claude-r2 | 199.98 | 96 | 14 |
| p1-gpt-1--gemini | 138.52 | 33 | 7 |
| p1-gpt-1--gpt | 126.37 | 45 | 8 |
| **claude-opus-5-5 mean** | 188.05 | 78.50 | 12.00 |
| **gemini-4-neon mean** | 122.60 | 34.00 | 8.00 |
| **gpt-6.3-astra mean** | 142.67 | 48.50 | 8.67 |

## Limits

Three games show how the rules play. They cannot rank models, and neither can the earlier set of 18. The bots show that a purpose-written script can solve the seeking side.

The map uses 1,761 stops and 7,228 trips from [Auckland Transport GTFS](https://gtfs.at.govt.nz/gtfs.zip), adapted under [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/). The feed was clipped to the isthmus and filtered for 18 December 2026. Coordinates were projected to metres. Walks use 1.25 times straight-line distance at 5 km/h. The game does not model street barriers or live delays.
