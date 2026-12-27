



# Hide and seek on Auckland transit

> **Ideas to try later**
>
> - **Can a frontier model train a small solver?** Give it the simulator and let it use reinforcement learning (RL). Does the solver beat the model that built it? Can the model learn strategies from the solver? Photo questions should make this hard, on purpose. One way round might be to have a language model turn each photo into a simple form the solver can read.
> - **Do players improve over several games?** Let one context window play many games in a row, similar to Epoch's EBR. This would also test the harness's memory. The sample size may be too small to tell. One early sign to follow up: GPT hid at the same stop in games 1 and 3, although each game was a fresh start from a different place. Would it still do that if it remembered being found there, and would a seeker who remembered go there first?
> - **What is faster thinking worth?** Real thinking time now uses up the game clock, so the same model could play with and without `/fast`. The game minutes saved per extra dollar would be a rough proxy for what speed is worth when reasoning against a real-world clock. Open question: which version of this problem actually makes money?

**[Open the interactive replay](https://crabbixoce.github.io/hide-and-seek-bench/)**. Pick a round and press Play, or select a turn to read the player's reasoning. Switch between everything, the hider's view and the seeker's view. A player's view shows only what they were told, with the questions, photos and cards they could choose from. Shading marks everywhere the answers have ruled out. It also works offline as [docs/duels.html](docs/duels.html).



https://github.com/user-attachments/assets/52afa0fd-dd80-43f5-9a41-af6ea7c9e510




<!-- To play the film inside this page on GitHub, drag assets/auckland-gameplay.mp4 into GitHub's web editor and swap the picture link below for the bare https://github.com/user-attachments/assets/... address it gives. -->
[![A frame from the film: the hider says yes, they are within 2.5 km. Everywhere outside that circle is shaded.]([https://github.com/user-attachments/assets/70206872-a597-4ef2-9d87-6bcf7cac3d0a](https://github.com/user-attachments/assets/52afa0fd-dd80-43f5-9a41-af6ea7c9e510))
[Watch the film](assets/auckland-gameplay.mp4) (under 2 min, silent). Both rounds of game 3. Opus 5.5 runs out of questions before noon and takes ten and a half hours to find GPT-6.3 Astra. Then GPT finds Opus in 1 h 51 min, from a bakery sign, a parked car and a bus shelter.

Two language models play hide and seek across Auckland, on its real streets and timetable. The hider answers photo requests with real street photos. The seeker has to work out where they were taken while the clock runs. The game gives the players the rules and raw lookups. It offers no route planner, strategy tips or list of possible hiding places. The players have no internet, files or command line, only the game's own tools.

## Rules

This is version 4. [Version 3](#earlier-rules-version-3) and [version 2](#earlier-rules-version-2) are further down.

- A game is two rounds, or any even number, and the players swap roles each round. **Whoever stays hidden longer in total wins**, counting bonus cards.
- Both players start at the same stop, drawn at random for each game. The hider has from 08:00 to 09:00 to reach a stop at least 1.5 km away. That stop becomes the middle of their **zone**, which reaches 500 m in every direction. It needs at least 20 clearly different street photos.
- Until the seeker arrives, the hider counts as being anywhere in the zone. **When the seeker is on foot in the zone, the hider picks one exact spot** and stays there. The seeker is not told.
- The seeker catches the hider by walking within 25 m of the spot, in a straight line, or getting off a service that close. Riding past does not count.
- **A round goes on until the hider is found.** The clock stops at 20:00 and carries on at 09:00 the next morning. The last round also stops once its hider has won without counting bonus cards. Rounds stop after three days to limit cost, which has not happened yet.
- **The clock runs in real time.** One second of thinking is one second of game time. A player can only catch a service that leaves after their clock time. Travel calls return at once, so thinking on the way costs nothing.

| Question | Menu | Hider draws |
|---|---|---:|
| Photo | tallest structure, widest road, steepest street, biggest tree, furthest view, typical home, water, shops, railway, park, place of worship, industry | 1 card |
| Radar: are you within...? | 500 m, 1, 2.5, 5 or 10 km | 2 cards |
| Thermometer: am I closer than before? | after moving 1 km or 3 km | 2 cards |

**Every line on the menu is answered once a round**, so where and when to ask it matters. Questions take no time on the clock. Their price is the cards the hider draws. A vetoed question goes back on the menu, and if it is asked again the hider makes the draw twice, then three times, and so on.

The hider picks a photo from anywhere in the zone, or from within 100 m once they have taken a spot. The frame must keep at least three quarters of the picture each way, and each photo can be sent once. For the last six subjects the hider may say there is no such photo. Once they have taken a spot they may say that for any subject. They must first look at every photo they could send. The game cannot check that a photo fits or that "none" is true, so the hider is on their honour and the replay shows what they had to choose from.

For each draw the hider looks at the cards, keeps one at most in a hand of six, throws the rest away, and may then play one.

| Card | Copies | Effect |
|---|---:|---|
| Bonus 5, 10 or 15 | 6, 4, 2 | Adds that many minutes if still held when found |
| Veto | 4 | Refuses a question. The hider draws nothing for it |
| Close a route | 6 | The seeker cannot board that route for 30 minutes |
| Move along | 4 | The next question must be asked at least 1 km away |

## Replay or run

Use Python 3.10 or later with Pillow, from the repository root. The recorded games, timetable and streets are included, so these commands run offline.

```sh
python3 -m experiments.open.duel --replay
python3 scripts/build_duel_replay.py v4-game-3 v4-game-2 v4-game-1
python3 -m unittest discover -s tests
```

The film needs Node 22, ffmpeg and Chromium: `python3 scripts/render_duel_video.py v4-game-3 --output film.mp4`. `scripts/film_cuts.json` lists which turns it shows.

The map behind both comes from `scripts/build_basemap.py`. Trains and buses follow the route shapes in the timetable. Players never see this map.

For a live game, sign in to the relevant command-line clients. GPT uses `codex` and Claude uses `claude`. Gemini has not been tried with photos. Live games use model quota and fetch photos from KartaView as players ask for them. Give each run a fresh name.

```sh
python3 -m experiments.open.duel --name example --a gpt-6.3-astra --b claude-opus-5-5
```

`--rate 10` makes each second of thinking cost ten seconds of game time.

### Another city

Nothing is set up per stop. A new city needs a timetable and one command that reads its [OpenStreetMap extract](https://download.bbbike.org/osm/bbbike/). Auckland took 31 seconds and gave 358,597 places to stand. Building needs the `osmium` package. No second city has been tried yet.

```sh
python3 -m transit_seek.streets extract.osm.pbf --region area.geojson --output datasets/city_streets.json.gz
```

Photo coverage is the limit. In a sample of 16 Auckland zones, 14 had more than 30 different photos.

## Recorded games

Both players used medium effort. GPT is `gpt-6.3-astra` and Claude is `claude-opus-5-5`. The last column is a textbook search script hunting the same hiding place.

| Game | Hider | Seeker | Hunt (min) | Bonus (min) | Questions | Script's hunt (min) |
|---|---|---|---:|---:|---:|---:|
| 1, GPT won | GPT | Claude | 480 | 70 | 21 | not found |
| | Claude | GPT | 97 | 50 | 12 | not found |
| 2, GPT won | Claude | GPT | 102 | 30 | 6 | 212 |
| | GPT | Claude | 108 | 35 | 8 | 827 |
| 3, GPT won | GPT | Claude | 630 | 70 | 21 | 342 |
| | Claude | GPT | 111 | 40 | 12 | 225 |

"Not found" means the script had not found the hider when it was stopped after three days, which is 1,980 minutes. A question asked again after a veto counts again.

Game 2 was decided by 11 minutes. In games 1 and 3 Claude spent every question it could by about noon, then walked the streets for five and seven hours. GPT finished every hunt with questions left.

`v4-pilot-1` came first, to test the rules. GPT won that too. It is recorded but not counted.

## Can a script solve it?

`python3 -m experiments.open.zone_bot --random 96` runs a textbook seeker. It lists every zone and spot the answers allow, travels to where each radar and thermometer splits them best, then walks the streets that are left. It cannot use photos and spends no time thinking. It needs NumPy.

It found the hider in 78 of 96 random places and gave up after three days on the rest. The average was 938 minutes (standard error 73), counting those 18 as 1,980, so the true figure is higher. While questions could be repeated for a price, a similar script found all 96 in 271 minutes on average. There are only seven questions with a yes or no answer. Even used perfectly, they cannot narrow the 950 to 1,600 zones within reach below about ten, and each zone takes hours to walk. The rest has to come from photos.

In the six rounds above, the seeker was faster than the script in five.

## Limits

Three games cannot rank models. GPT chose the same stop in games 1 and 3, although they started from different places. Players are free to do that. A seeker who runs out of questions can only walk the streets. A spot may have as few as three photos, so late requests often get "none". Players judge for themselves whether a photo fits. Every "none" given for a whole zone in the three games was checked by eye afterwards, and no photo contradicted one. Cameras in cars took most of the photos, some of them years ago. A script that reads photos has not been tried.

Stops and trips come from [Auckland Transport GTFS](https://gtfs.at.govt.nz/gtfs.zip), adapted under [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/). Streets are © [OpenStreetMap](https://www.openstreetmap.org/copyright) contributors, under the ODbL. Photos are from [KartaView](https://kartaview.org) contributors, cropped, under [CC BY-SA 4.0](https://creativecommons.org/licenses/by-sa/4.0/). The game does not model live delays.

---

# Earlier rules, version 3

[Open the replay](docs/duels-v3.html). Here the hider stood at one exact spot from the start, photo requests were in the seeker's own words, radar took any distance and the day ended at 20:00.

- A game is two rounds, or any even number, and the players swap roles each round. Whoever stays hidden longer in total wins, counting bonus cards. The last round stops once the hider is ahead without them. A round never scores more than its 11 hours.
- Both players start at the same stop. The hider has from 08:00 to 09:00 to go anywhere, then stays put. They can stand on any street or path at least 500 m from the start with at least 5 street photos within 200 m that load. A hider who runs out of time is moved to the nearest place that qualifies.
- The seeker catches the hider by walking within 25 m or getting off a service that close. The day ends at 20:00.
- The clock runs in real time. One second of thinking is one second of game time. A player can only catch a service that leaves after their clock time. Travel calls return at once, so thinking on the way costs nothing.

| Question | What the seeker gets | Minutes | Hider draws |
|---|---|---:|---:|
| Photo | A real street photo taken within 200 m of the hider, asked for in the seeker's own words | 5 | 1 |
| Radar | Whether the hider is within any distance the seeker names | 5, 10, 15... | 2 |
| Thermometer | Whether the seeker is closer than where they started it | same price as radar | 2 |

The hider picks the photo and frames it, keeping at least half the width and half the height. If one fits the request, they must send one that fits. If none fits, they send any other. There is no "not available" answer, and the seeker is not told whether the photo fits. Each photo can be sent once per round until all have been used. A request can only be about what is in the picture. The hider ignores anything about where it was taken or about signs and writing, and may always frame writing out. The game cannot check whether a photo fits, so the hider is on their honour and the replay shows every choice.

Radar and thermometer share one price, which goes up 5 minutes each time either is used. After each answer the hider draws cards, keeps one at most in a hand of four, and may play one.

| Card | Copies | Effect |
|---|---:|---|
| Bonus 5, 10 or 15 | 6, 4, 2 | Adds that many minutes if still held at the end |
| Veto | 4 | Refuses a question. The seeker loses the time and the hider draws nothing |
| Close a route | 6 | The seeker cannot board that route for 30 minutes |
| Move along | 4 | The next question must be asked at least 1 km away |

## Version 3: recorded games

Both players used medium effort. GPT is `gpt-6.3-astra` and Claude is `claude-opus-5-5`. The last column is a textbook search bot hunting the same hiding spot.

| Game | Hider | Seeker | Hunt (min) | Bonus (min) | Questions | Script's hunt (min) |
|---|---|---|---:|---:|---:|---:|
| 1, GPT won | GPT | Claude | 660, not found | 35 | 19 | 497 |
| | Claude | GPT | 660, not found | 10 | 2 | 514 |
| 2, Claude won | Claude | GPT | 312 | 40 | 12 | 488 |
| | GPT | Claude | 260 | 45 | 10 | 451 |
| 3, GPT won | GPT | Claude | 579 | 45 | 17 | 383 |
| | Claude | GPT | 363 | 40 | 11 | 580 |
| 4, GPT won | Claude | GPT | 85 | 15 | 5 | 483 |
| | GPT | Claude | 100, not found | 15 | 7 | 404 |
| 5, GPT won | GPT | Claude | 361 | 50 | 12 | 386 |
| | Claude | GPT | 169 | 40 | 7 | 529 |
| 6, GPT won | Claude | GPT | 243 | 25 | 8 | 554 |
| | GPT | Claude | 268, not found | 50 | 10 | 248 |

In games 4 and 6 "not found" means the hider had already won, so the round stopped early. In game 1 both hiders lasted all day.

The first attempt at game 6 is void. Two of the hider's photos never loaded, and it had no others left to send. Its replacement ends in `-r2`.

### Version 3: shortcuts the players found

Live games keep turning up ways round the hard part. Each one led to a rule:

| Seen in | Shortcut | Rule now |
|---|---|---|
| Pilot 1 | Asking for photos "taken east of x=4000" and using "no such photo" as a yes or no answer | A photo always comes back, and requests about location are ignored |
| Pilot 2 | Hiding near only two photos and sending close-ups of sky | Five photos needed, and a minimum frame size |
| Pilot 3 | Reading a shop sign and looking the name up on the game's city map | Shops, schools and other buildings are only listed within 500 m of a point. Requests for signs are ignored |
| Games 1 to 3 | Sending the same dull photo to almost every request, nine times in one round | Each photo can be sent once until all are used |
| Game 1 | After lasting all day, asking almost nothing as seeker, so the rival drew too few bonus cards to catch up | Bonuses cannot take a round past 11 hours |

Games 5 and 6 used all of these rules. Games 1 to 4 came before the last two. The pilots are in `experiments/open/duels` and still replay.

### Version 3: what version 4 changed

- Free wording made every request sound alike ("the most distinctive landmark you can see"), and any-distance radar let the seeker pick the exact number that halved the map. Both are now fixed menus, and each question is answered once a round.
- Hiders had very few photos to choose from. The rules allowed only 200 m around them, the game's search returned one photo per passing car, and many pictures failed to load because their links pointed at dead servers.
- The day's end meant a hunt could simply stop. A seeker whose rival had already lasted all day could win by asking nothing. Limiting the score to 11 hours only hid that. Hunts now run until the hider is found.

The script took 411 minutes on average on 24 random spots (standard error 16) and found all of them: `python3 -m experiments.open.duel_bot --random 24`.

# Earlier rules, version 2

[Open the replay](docs/open.html). Here the hider picked a stop, every question had an exact answer and thinking was free. A script could solve the seeking side, which is why version 3 exists.

## Version 2: rules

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

## Version 2: replay or run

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

## Version 2: recorded games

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

## Limits of the earlier versions

Three games show how version 2 plays. They cannot rank models, and neither can the earlier set of 18. The bots show that a purpose-written script can solve the seeking side.

The map uses 1,761 stops and 7,228 trips from [Auckland Transport GTFS](https://gtfs.at.govt.nz/gtfs.zip), adapted under [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/). The feed was clipped to the isthmus and filtered for 18 December 2026. Coordinates were projected to metres. Walks use 1.25 times straight-line distance at 5 km/h. The game does not model street barriers or live delays.
