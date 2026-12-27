# Feed provenance and originality review

Both agencies publish their GTFS schedules under [Creative Commons Attribution 4.0 International](https://creativecommons.org/licenses/by/4.0/). This permits redistribution and adaptation, including commercial use, subject to attribution, license notice and indication of modifications. No agency endorsement is implied. Preserve these credits with derived graphs and results.

- [Auckland Transport GTFS](https://at.govt.nz/about-us/at-data-sources/general-transit-feed-specification/), service 18 December 2026. [Source ZIP](https://gtfs.at.govt.nz/gtfs.zip). See [pinned digest and import procedure](transit.md).
- © HSL 2026, Helsinki Region Transport, feed version 19 December 2026 07:16:00, obtained 21 December 2026. [HSL open data and terms](https://www.hsl.fi/en/hsl/open-data), [GTFS ZIP](https://infopalvelut.storage.hsldev.com/gtfs/hsl.zip). SHA-256 `451d9c7c172cbe544191b55e1fecb1ae29bacdd6394cae5373cef4feeadbe18f`. Uses the timetable feed only. No map tiles, routing API or geocoder data.

Both feeds were clipped to project-defined polygons, filtered for service, projected to metres, pseudonymised and converted to directed schedules with inferred walking links, locality grids and stop features. Raw archives are excluded. Replay names in Auckland come from the same agency feed. Neither polygon is an official boundary.

```sh
python3 -m transit_seek import-gtfs /path/to/hsl.zip --date 2026-12-21 \
  --region configs/helsinki.geojson --source '© HSL 2026, 2026-12-19 07:16:00, CC BY 4.0 https://www.hsl.fi/en/hsl/open-data' \
  --output datasets/second_city.json
python3 -m transit_seek replay --graph datasets/second_city.json --results experiments/solo/helsinki/smoke.json
```

The Helsinki graph contains 413 stops and 3,387 directed links. The same importer and evaluator worked without city-specific branching. A subsequent download may change. Archive each permitted source privately with its hash, service date, time zone, polygon and salt. For a holdout, freeze the model and collection procedure first, keep new graphs and episodes private, separate evaluator storage from player processes and retire exposed instances. Public transit data and recognizable geography prevent any guarantee against training overlap. Feed availability and licensing constrain future refreshes.

## Streets and photos

`datasets/auckland_streets.json.gz` is adapted from [OpenStreetMap](https://www.openstreetmap.org/copyright), © OpenStreetMap contributors, and is available under the [ODbL](https://opendatacommons.org/licenses/odbl/). It was cut from the BBBike Auckland extract to the polygon in `configs/auckland_isthmus.geojson`.

`datasets/auckland_map.json.gz` is the map drawn in the replay page and the film. Its coast, water, parks, railway, roads and suburb names are adapted from a newer copy of the same extract, downloaded on 27 December 2026, under the ODbL. The lines that services follow are adapted from the shapes in the Auckland Transport feed listed above, under CC BY 4.0.

The street photos in `experiments/open/duels`, `docs/duels.html`, `docs/duels-v3.html` and the Auckland film come from [KartaView](https://kartaview.org) contributors under [CC BY-SA 4.0](https://creativecommons.org/licenses/by-sa/4.0/). They were cropped by the players and resized. Only photos that KartaView had already blurred for faces and number plates are used. `game.json` records each photo's KartaView number.

## Scope of review

This review dates from 21 December 2026 and predates rules versions 3 and 4. The mechanics of version 4 follow the Hide + Seek format of Jet Lag: The Game, described in this project's own wording. The project is not affiliated with or endorsed by its makers.

Reviewed the project rules, card descriptions, model prompt templates, README files, replay code and task text, and searched for third-party game branding. The project uses its own rules text, action definitions, scoring, schematic network rendering and synthetic Harbor geometry. No third-party game artwork, game photographs, logos, rulebook passages or card text were identified. Generic mechanics and common nouns may occur elsewhere. No exhaustive comparison to external works, trademark clearance or legal opinion was performed. Third-party CLI output, agency data and model responses have separate provenance. Review raw provider logs and terms before external distribution. No code redistribution license is granted by the feed licenses.
