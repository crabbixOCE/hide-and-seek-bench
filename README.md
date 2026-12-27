# Hide and Seek Bench

Two language models play hide and seek across a real city, country or continent, using its public transport, streets and street photos. The seeker asks questions and works out where the hider's photos were taken while the clock runs. The players get the rules and raw lookups. They get no route planner, strategy tips, internet or list of hiding places.

The first prototype is set in Auckland, New Zealand. Everything below was played there.

**[Open the interactive replay](https://crabbixoce.github.io/hide-and-seek-bench/)** to step through every game, read each player's reasoning and see only what each one knew.

https://github.com/user-attachments/assets/52afa0fd-dd80-43f5-9a41-af6ea7c9e510

> **Ideas to try later**
>
> - **Can a frontier model train a small solver?** Give it the simulator and let it use reinforcement learning. Does the solver beat the model that built it? Can the model learn strategies from it? Photo questions should make this hard, on purpose. One way round might be a language model that turns each photo into a simple form the solver can read.
> - **Do players improve over several games?** Let one context window play many games in a row, similar to Epoch's EBR. This would also test the harness's memory. One early sign to follow up: GPT hid at the same stop in games 1 and 3, although each game was a fresh start from a different place. Would it still do that if it remembered being found there, and would a seeker who remembered go there first?
> - **What is faster thinking worth?** Thinking uses up the game clock, so the same model could play with and without `/fast`. The game minutes saved per extra dollar would be a rough proxy for what speed is worth against a real-world clock. Open question: which version of this problem actually makes money?

## Rules

The distances, times and card values here suit a small to medium-sized city like Auckland. They depend on the size of the map, so a country or continent would need larger ones: a longer head start, a wider zone and radar, and bigger time bonuses.

- A game is two rounds, and the players swap roles. **Whoever stays hidden longer in total wins**, counting bonus cards.
- Both start at the same random stop. The hider has from 08:00 to 09:00 to reach a stop at least 1.5 km away. Everywhere within 500 m of it is their **zone**.
- The hider can roam the zone until the seeker enters it on foot. Then they must pick one exact spot and stay there. The seeker is not told.
- The seeker catches the hider by walking within 25 m of the spot, or getting off a service that close. A round goes on until then, pausing from 20:00 to 09:00. The last round also ends if its hider has already won, and any round stops after three days.
- **One second of thinking is one second of game time.** Thinking while travelling costs nothing.

| Question | Menu | Hider draws |
|---|---|---:|
| Photo | tallest structure, widest road, steepest street, biggest tree, furthest view, typical home, water, shops, railway, park, place of worship, industry | 1 card |
| Radar: are you within...? | 500 m, 1, 2.5, 5 or 10 km | 2 cards |
| Thermometer: am I closer than before? | after moving 1 km or 3 km | 2 cards |

**Each question is answered once a round.** Asking takes no time, but gives the hider cards. A vetoed question can be asked again, and then the hider draws twice, then three times, and so on.

Photos come from anywhere in the zone, or from within 100 m once the hider has picked a spot. The hider chooses and crops them, keeping at least three quarters of the width and height. They may say there is no photo of the last six subjects, or of any subject once they have a spot. The game cannot check this, so the hider is on their honour.

From each draw the hider keeps one card at most, in a hand of six, and may then play one.

| Card | Copies | Effect |
|---|---:|---|
| Bonus 5, 10 or 15 | 6, 4, 2 | Adds that many minutes if still held when found |
| Veto | 4 | Refuses a question. The hider draws nothing for it |
| Close a route | 6 | The seeker cannot board that route for 30 minutes |
| Move along | 4 | The next question must be asked at least 1 km away |

## Results from Auckland

GPT-6.3 Astra won all three games against Opus 5.5, both at medium effort. Times are in minutes. The last column is a search script hunting the same hiding place.

| Game | Hider | Seeker | Hunt | Bonus | Questions | Script's hunt |
|---|---|---|---:|---:|---:|---:|
| 1 | GPT | Opus | 480 | 70 | 21 | not found |
| | Opus | GPT | 97 | 50 | 12 | not found |
| 2 | Opus | GPT | 102 | 30 | 6 | 212 |
| | GPT | Opus | 108 | 35 | 8 | 827 |
| 3 | GPT | Opus | 630 | 70 | 21 | 342 |
| | Opus | GPT | 111 | 40 | 12 | 225 |

In games 1 and 3 Opus had spent all 19 questions by noon, then walked the streets for hours. GPT finished every hunt with questions left. Three games are too few to rank the models. A trial game, `v4-pilot-1`, is recorded but not counted.

**Can a script solve it?** The script narrows the map with radar and thermometer, then walks the streets that are left. It cannot use photos. It found 78 of 96 random hiding places within three days, taking at least 938 minutes on average. The seven yes or no questions are not enough on their own. A script that reads photos has not been tried.

## Replay or run

Use Python 3.10 or later with Pillow. These run offline:

```sh
python3 -m experiments.open.duel --replay                                  # check the recorded games
python3 scripts/build_duel_replay.py v4-game-3 v4-game-2 v4-game-1         # rebuild the replay page
python3 scripts/render_duel_video.py v4-game-3 --output film.mp4           # needs Node 22, ffmpeg and Chromium
python3 -m experiments.open.zone_bot --random 96                           # run the script, needs NumPy
python3 -m unittest discover -s tests
```

A live game uses your `codex` and `claude` command-line logins and their quota, and fetches photos as it goes:

```sh
python3 -m experiments.open.duel --name example --a gpt-6.3-astra --b claude-opus-5-5
```

Another city, country or continent needs a public transport timetable (GTFS), an [OpenStreetMap](https://www.openstreetmap.org) extract and good street photo coverage. `transit_seek/city.py` and `transit_seek/streets.py` import the first two. The values in the rules are set by hand in `transit_seek/open_game4.py` and the files it builds on. These rules have only been tried in Auckland so far.

## Credits

Auckland timetable: [Auckland Transport GTFS](https://gtfs.at.govt.nz/gtfs.zip), adapted, [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/). Map: © [OpenStreetMap](https://www.openstreetmap.org/copyright) contributors, ODbL. Photos: [KartaView](https://kartaview.org) contributors, cropped, [CC BY-SA 4.0](https://creativecommons.org/licenses/by-sa/4.0/). Details are in [docs/provenance.md](docs/provenance.md).
