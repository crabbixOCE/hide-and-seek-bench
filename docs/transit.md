# Transit schedules and stop context

The Auckland graph is built from the public [Auckland Transport GTFS feed](https://gtfs.at.govt.nz/gtfs.zip), published by [Auckland Transport under CC BY 4.0](https://at.govt.nz/about-us/at-data-sources/general-transit-feed-specification/). The committed file represents service on 18 December 2026, using feed ZIP SHA-256 `dd39950150275419893e422f3db3f2506fd7e1893cc9c02b6e238f337d5302a5`. It has 1,762 playable stops and 5,996 directed edges. The [hand-drawn region](../configs/auckland_isthmus.geojson) is a study area, not an official boundary.

The feed's route names, service calendars and stop times are incorporated into the graph; the raw feed is not committed. Rebuild from the exact feed ZIP with:

```sh
python3 -m transit_seek import-gtfs /path/to/at-gtfs.zip --date 2026-12-18 \
  --region configs/auckland_isthmus.geojson \
  --source 'Auckland Transport GTFS, CC BY 4.0, https://gtfs.at.govt.nz/gtfs.zip' \
  --output datasets/auckland_isthmus_2026-12-18.json
```

The public URL changes as the agency updates its feed, so another download may not reproduce the committed checksum. Directory inputs are also supported. Service selection uses `calendar.txt` and `calendar_dates.txt` for the chosen date and the preceding and following service dates. The playable stop cohort is restricted to stops served by a trip on the selected service date and then to the largest strongly connected component. Connections between retained stops can include the previous day's after-midnight trips and the next day's trips where they fall within the coverage; stops served only on an adjacent service date and their connections are omitted. GTFS times greater than 24:00 remain on their original service day. The [GTFS Schedule reference](https://gtfs.org/documentation/schedule/reference/) defines these service-day and calendar conventions.

## Public graph fields

`format` remains `transit-seek-graph-v1`. In addition to the existing node IDs and local projected coordinates, each new node contains:

- `routes`: sorted distinct GTFS route short names, falling back to long names and then route IDs. The list represents service at the stop within the schedule coverage, including service from adjacent dates.
- `area`: a **2 km grid** label derived from the shifted local coordinates. It is not a suburb or official neighbourhood. The grid is relative to this particular graph's projected origin.
- `amenities`: factual flags supported by the feed or graph, such as wheelchair boarding status when specified, a station or platform relationship, multiple routes, or another selected stop within the walking radius. Missing wheelchair information produces no wheelchair flag; it does not mean accessible or inaccessible. The walking proximity flag is based on straight-line distance, not a verified pedestrian path.

`schedule` is public and has this shape:

```json
{
  "format": "transit-seek-timetable-v1",
  "service_date": "2026-12-18",
  "timezone": "Pacific/Auckland",
  "start_time_seconds": 28800,
  "coverage_start_seconds": 0,
  "coverage_end_seconds": 172800
}
```

All timetable values are integer elapsed seconds relative to the selected GTFS service-day anchor. The default game start is 08:00 in the agency's local service-day time; a Python caller can set `start_time_seconds` when calling `build_graph`, including to a value after 24 hours. GTFS defines the anchor as local noon minus 12 elapsed hours. When an agency time zone is present, adjacent-day offsets account for daylight-saving changes. A feed without `agency.txt` has `timezone: null` and uses 86,400-second day offsets. `coverage_end_seconds` is exclusive for departures; arrivals may extend past it.

An edge keeps its legacy `from`, `to`, `seconds`, and `mode` fields. It may additionally have:

```json
{
  "from": "s_origin",
  "to": "s_destination",
  "seconds": 120,
  "mode": "transit",
  "walk_seconds": 240,
  "departures": [[28800, 28920], [29400, 29490]]
}
```

Each sorted `[departure, arrival]` pair is one scheduled connection in that direction. Identical time pairs are deduplicated; the times may be estimated by the feed rather than exact. `walk_seconds`, when present, is a separately available directed walking option. An edge can have both fields, even if its legacy `mode` selects only one. The old `seconds` and `mode` describe a static approximation and must not be used to decide which scheduled option is fastest at a given time.

## Using the timetable

`transit_seek.timetable.travel_seconds(network, origin, destination, elapsed)` returns the minimum seconds to reach an **outgoing neighbour**, including waiting, or `None` if no connection is available. `elapsed` is a nonnegative integer relative to `schedule.start_time_seconds`. The function considers every later departure, including a later service that arrives earlier, and compares it with walking when available. `travel_option` returns the same cost and the chosen `"transit"` or `"walk"` mode. A zero-second transit connection can return zero. For legacy graphs with no `schedule`, both functions use the static `network.edges` cost and mode.

The network passed to these functions must expose the unmodified graph as `network.data` and a directed `network.edges[origin][destination] = (seconds, mode)` mapping. Treat the raw graph as immutable after the first lookup: the timetable index is cached on the network. An engine exposing the graph to agents needs to preserve the schedule, edge timetable fields and node context in the public graph and its fingerprint. Consumers can plan across multiple edges by advancing `elapsed` by the returned cost after each move.

## Scope and limitations

The importer retains consecutive stop pairs without bridging stops outside the selected region. It excludes connections where pickup at the origin or drop-off at the destination is forbidden or requires an arrangement, and it rejects feeds containing active `frequencies.txt` trips rather than treating their template stop times as scheduled departures. The retained component is strongly connected in the static topology; that does not guarantee a time-dependent path at every hour.

Walking uses a 5 km/h straight-line estimate between stops within the configured radius. It does not consult the road network, wheelchair paths or GTFS transfer restrictions and minimum transfer times. The model has no vehicle identity or on-board state: it represents movement between adjacent stops, so remaining on a vehicle through a stop where boarding or alighting is prohibited cannot be expressed. It also ignores real-time disruptions, fares, and service outside the stated coverage. This is a game schedule, not a journey planner.
