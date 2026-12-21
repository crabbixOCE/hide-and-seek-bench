# Transit Seek Bench

One seeker searches a scheduled transit network for a stationary hider. Questions narrow the search but give the hider resources and permanent survival credit. Capture requires arriving at the right stop. A deterministic evaluator replays every action.

[Application pilot and limitations](docs/pilot.md) · [Rules](docs/solo.md) · [Data and provenance](docs/provenance.md) · [Harbor](harbor/README.md)

## Helsinki in one minute

[![Watch the silent Helsinki replay. A reference seeker searches a network of 413 stops.](assets/helsinki-gameplay-poster.png)](assets/helsinki-gameplay.mp4)

[Watch or download the silent MP4](assets/helsinki-gameplay.mp4) · [Recorded match](experiments/solo/helsinki/smoke.json) · [Rendering options](docs/video.md)

The reference seeker starts with 412 possible hiding places on the HSL timetable. The red marker reveals the secret stop to the viewer. Each answer narrows the search and gives the automated hider cards and permanent survival credit. Even after identifying the stop, the seeker still has to get there. This full-map demonstration is separate from the [six-stop model pilot](docs/pilot.md).

Rebuild the video and poster from the recorded actions in a virtual environment with Python 3.10+ and the optional video dependencies. The renderer runs offline.

```sh
python3 -m pip install '.[video]'
python3 scripts/render_gameplay_video.py --graph datasets/second_city.json \
  --trace experiments/solo/helsinki/smoke.json --config configs/video_helsinki.json \
  --output assets/helsinki-gameplay.mp4 --poster assets/helsinki-gameplay-poster.png
```

## Run locally

Python 3.10+ and system time zone data suffice. No model calls are needed for these commands.

```sh
python3 -m unittest discover -s tests
python3 -m transit_seek run --graph datasets/second_city.json --seeds 1 --output runs/helsinki.json
python3 -m transit_seek replay --graph datasets/second_city.json --results runs/helsinki.json
python3 -m transit_seek run --graph datasets/auckland_isthmus_2026-12-18.json --placement deep --seeds 1
python3 -m experiments.solo.run
python3 -m experiments.solo.report
```

Use `--placement uniform` for a random non-start stop or `--placement deep` for a random stop in the most time-consuming reachable quartile at departure. The reference seeker uses expected information per second and a static routing heuristic. The evaluator enforces scheduled travel. The `search` policy omits questions.

The earlier [three-hour](experiments/terra_sol/README.md) and [nine-hour](experiments/nine_hour/README.md) experiments used [two-seeker rules](docs/rules.md). The archived CLI lives at `python3 -m transit_seek.legacy_cli`. Historical experiment commands may use paid inference. The active CLI runs one seeker and can verify v2 reports.

## Data

The derived graphs use [Auckland Transport](https://at.govt.nz/about-us/at-data-sources/general-transit-feed-specification/) and [Helsinki Region Transport](https://www.hsl.fi/en/hsl/open-data) (© HSL 2026) schedules under [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/). Both were clipped, projected, pseudonymised and converted to scheduled graphs. See [source credits, changes and rebuilds](docs/provenance.md). These are research scenarios. A straight-line walking link may be impractical, and the timetable omits vehicle continuity and transfer restrictions.
