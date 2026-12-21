# Transit Seek Bench

Can a model find a hidden stop **and get there in time**? Transit Seek Bench measures deduction and route planning separately on real public transport timetables.

**[▶ Open Interactive Replay & Playable Demo](https://crabbixoce.github.io/hide-and-seek-bench/)** · [Watch the Auckland MP4](assets/auckland-gameplay.mp4) · [Pilot results](docs/pilot.md)

[![Watch the Auckland replay. Sol escapes by transit and Astra searches 1,681 reachable stops.](assets/auckland-gameplay-poster.png)](assets/auckland-gameplay.mp4)

<!-- For native inline GitHub playback, replace the linked poster above with the uploaded MP4's bare https://github.com/user-attachments/assets/... URL on its own line. -->

In the [featured Auckland match](experiments/solo/auckland_llm/), **GPT-6.2 Sol** walks and rides Auckland transit from **08:00–08:52** using the GTFS timetable. **GPT-6.3 Astra** hunts solo from **09:00–13:24**, using five clues to find Sol among 1,681 reachable stops. Those clues give Sol 30 minutes of permanent survival credit.

## Play a round

- **Hide.** In Try Seeker, the automated hider gets an hour from 08:00. The demo randomly selects a reachable stop outside the starting hub. The hider stays there during the search.
- **Deduce.** Ask any available clue. Truthful answers eliminate stops, but questions cost time and give the hider cards, resources and permanent survival credit.
- **Catch.** Walk or board a scheduled service. Only arrival counts. You have three hours and 100 actions. Minimise search time plus survival credit.

[Full solo rules](docs/solo.md) · [Timed Auckland model match](experiments/solo/auckland_llm/) · [Earlier two-seeker rules](docs/rules.md) · [Helsinki reference video](assets/helsinki-gameplay.mp4)

## Benchmark evidence

The deterministic evaluator replays every attempted action. It measures information gained per question and compares travel after identification with an earliest-arrival oracle. The [pilot](docs/pilot.md) covers small samples and different rule sets. It does not establish a model ranking.

The [Harbor control](harbor/README.md) grades a conditional plan across four synthetic placements. The recorded [oracle](harbor/evidence/oracle.json) scored **1.0** and the [no-op](harbor/evidence/nop.json) scored **0.0**. Run `bash harbor/check.sh` with Docker and Harbor to repeat both checks. This control is separate from the city games.

## Reproduce locally

From the repository root with Python 3.10+ and system time zone data, run these offline checks without model calls.

```sh
python3 -m unittest discover -s tests
python3 -m experiments.nine_hour.verify
python3 -m experiments.solo.auckland_llm.run
python3 -m transit_seek replay --graph datasets/second_city.json --results experiments/solo/helsinki/smoke.json
```

Serve the committed browser app with `python3 -m http.server 8000 --directory docs` and open [localhost:8000](http://localhost:8000/). GitHub Pages can serve the same `docs/` folder directly. Run `python3 scripts/build_pages_demo.py` to regenerate the bundles. Node enables additional browser-engine parity tests.

<details>
<summary>Rebuild the Auckland video and poster</summary>

```sh
python3 -m pip install '.[video]'
python3 scripts/render_gameplay_video.py --graph datasets/auckland_isthmus_2026-12-18.json \
  --trace experiments/solo/auckland_llm/astra_vs_sol.json --config configs/video_auckland.json \
  --output assets/auckland-gameplay.mp4 --poster assets/auckland-gameplay-poster.png
```

[Rendering options](docs/video.md)

</details>

## Two cities, one evaluator

The same importer and evaluator run on [Auckland Transport GTFS](https://at.govt.nz/about-us/at-data-sources/general-transit-feed-specification/) (1,762 stops) and [Helsinki Region Transport GTFS](https://www.hsl.fi/en/hsl/open-data) (© HSL 2026, 413 stops). Both feeds are licensed under [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/). We clipped, projected and pseudonymised stops, derived features and added estimated walking links. Walks use straight-line distances. The simulation omits vehicle continuity and transfer restrictions. See [provenance and rebuilds](docs/provenance.md).
