# Transit Seek Bench v2 rules and engine contract

These are original rules for this benchmark. The hider selects one stop other than the two starts and remains there. Seeker 0 acts first; the active seeker alternates after every completed action. The seekers have independent positions and last moves but share all public observations, candidates, evidence, effects, and a single simulation clock. Their optional `message` is public to both seekers in the next observation's `last_event`. A message may be attached to any action, is a string of at most 160 characters, and does not consume another action.

The default limits are 10,800 seconds and 100 completed actions. A move to the hidden stop captures immediately. A non-capturing visit rules that stop out. The hider wins when the time or action limit is reached. Costs are simulation seconds, not wall time. An action that would exceed the time budget does not execute; the game ends at the current elapsed time. The attempted action and hider choice are still recorded. A `pass` costs up to 60 seconds, shortened only if fewer than 60 seconds remain. `wait` has fixed options of 60 and 300 seconds. Neither can freeze the clock. Timetabled moves include waiting and riding, and unavailable departures are not legal moves; graphs without a timetable use their static edge times.

## Questions

Questions are about the active seeker's actual position, the two current positions, or that seeker's most recent completed move. There is no arbitrary center, coordinate threshold, radius, or stop selection. Coordinates are projected metres; north is positive y and east is positive x. Every answer is computed from the public graph, and candidates are retained if and only if they give the same answer. Movement also eliminates visited stops. The hidden stop is never removed except by capture ending the game. Information gain for a question is `log2(before / after)` under a uniform prior; visits do not add to that metric.

`base` is `Rules.question_cost_seconds` (default 300). Half costs round up. Cooldowns are shared between seekers and specify the number of **other completed actions** required before that question family can be asked again. Asking any version of a family starts the same cooldown.

| Action | Answer | Cost | Cooldown |
| --- | --- | --- | --- |
| `{"type":"ask_direction"}` | One of north, north-east, east, south-east, south, south-west, west, north-west, or here, from the active seeker | 2 × base | 2 actions |
| `{"type":"ask_radius","radius_m":500}` | Whether the stop is within the selected inclusive radius of the active seeker; fixed choices 500, 1000, 2000 metres | base | 2 actions |
| `{"type":"ask_thermometer"}` | `warmer`, `colder`, or `same`, comparing distances from the endpoints of this seeker's latest move | half base | 1 action |
| `{"type":"ask_match","attribute":"route"}` | Whether the two stops share any route; also available with `"attribute":"area"` for equal nonempty areas | base | 1 action |
| `{"type":"ask_relative"}` | `seeker_0`, `seeker_1`, or `equal`, according to which current seeker position is nearer | base | 2 actions |
| `{"type":"ask_environment","feature":"transit"}` | Whether the hidden stop shares an observable feature of the active stop | half base | 1 action |

Environmental options are outgoing `transit`, outgoing `walk`, `interchange` (at least two distinct routes), and individual amenities, e.g. `{"type":"ask_environment","feature":"amenity","amenity":"shelter"}`. On a scheduled graph, transit means an outgoing edge has at least one departure in the graph's coverage, and walk means an outgoing edge has a walking option. Both can be present on one edge; transit need not be available at the current clock time. On a legacy graph the static edge modes determine these features. Only features present at the active stop are offered. Route and area matches are offered only when the active stop has the corresponding metadata. Amenity questions require only public stop metadata, not images. Legacy graphs without routes, areas or amenities still support their other questions. A thermometer requires that this seeker has already moved; later questions do not replace its last-move endpoints.

## Hider economy and counterplay

The hider begins with zero resources and the first three cards of the public deterministic cycle below. Every answered question grants one resource, up to six, and draws one card if the hand has space (maximum four). A card played at the start of that same turn frees room for the question's draw. Nothing is drawn for movement, passes, or a question that cannot execute. A draw advances through the cycle and wraps; a full hand does not advance the cycle. The deck order is independent of the target and seed. The seeker observation does not include the hider's hand or draw index; because the cycle is public, an attentive player may be able to infer cards. The hider sees its hand in its own observation.

Cycle, repeated: `supply`, `detour`, `interference`, `congestion`, `ward`, `recon`, `detour`, `congestion`, `supply`, `interference`, `ward`, `recon`.

The hider may pass or play one card before each seeker action. It must already hold the card and afford its cost at the beginning of the turn; resources earned by the current question cannot pay for it. Cards are discarded when played. The following costs are resources:

| Card | Cost | Effect and counterplay |
| --- | --- | --- |
| `supply` | 0 | Gain two resources, up to the cap. |
| `detour` | 2 | Choose a seeker; their next move costs 180 extra seconds. |
| `interference` | 2 | Choose a seeker; their next question costs 180 extra seconds. Answers remain truthful. |
| `congestion` | 3 | The next two moves by either seeker each cost 90 extra seconds. |
| `ward` | 1 | Choose a seeker with an existing personal curse. Their next attempt to clear a personal curse removes the ward instead. |
| `recon` | 1 | Draw up to two cards, respecting the hand limit. |

Each personal curse can be present at most once per seeker; congestion cannot be stacked and a seeker can have at most one ward. The active seeker can take `{"type":"clear_curse","curse":"detour"}` or `"interference"` to clear their own corresponding effect for 90 seconds, or use `"congestion"` to clear shared congestion for 90 seconds. Clearing is a complete action. Curses are also consumed when their triggering action completes. A ward disappears when no personal curse remains. The seekers may instead accept an effect, avoid its trigger, or use a cheaper question or movement option.

Both choices are validated against the same state before either is applied. Supply and recon resolve immediately; curses and wards arm **after** the already-selected seeker action, so a hider cannot make that action illegal or increase its cost retroactively. A ward aimed at a curse that is consumed or cleared by the current seeker action fizzles; the card and resources are still spent. Hider passes are represented by `{"type":"pass"}`. Hider actions also accept the optional `message` field; it is public when played.

## Python interface and replay

`Network(data)` retains the raw JSON graph as `network.data`. Its `nodes` and `public.nodes` preserve the public `id`, integer `x_m`, `y_m`, optional `routes` (list of strings), optional `area` (string), and optional `amenities` (list of strings). `network.public` preserves edge and top-level schedule data and public timetable metadata, but excludes private source provenance. The SHA-256 fingerprint covers the **entire input graph**, including source metadata and schedule data, using sorted JSON object keys. `network.edges` continues to map each origin and destination to `(static_seconds, mode)`. `network.starts()` returns two starting IDs. An optional `transit_seek.timetable.travel_seconds(network, origin, destination, elapsed)` returns an integer including waiting, or `None` for an unavailable move. Old graphs use static edge times.

`Game(network, seed, rules, starts=..., target=...)` keeps its existing constructor and attributes including `positions`, `candidates`, `elapsed`, `actions`, `done`, `reason`, and `result()`. `active_seeker` is 0 or 1. `observation()` contains `active_seeker`, `positions`, `last_moves`, `candidates`, `cooldowns`, public effects and resources, `last_event`, and `legal_actions`: ready-to-submit dictionaries, including adjacent available moves, questions, clears, waits, and pass. `hider_observation()` contains the target, hand, public state, `seeker_legal_actions`, and its own `legal_actions` including pass. The move schema remains `{"type":"move","seeker":0,"to":"STOP_ID"}`; only the active seeker may move. `Game.step(action, hider_action=None)` treats `None` as hider pass. Invalid seeker actions raise `InvalidAction`; invalid hider actions raise `InvalidHiderAction`. Either error leaves the whole turn unchanged.

Each entry in `result()["events"]` is a complete attempted turn: it contains `action`, `hider_action`, `type`, active `seeker`, and the resulting public event fields. Replay each entry once with `game.step(event["action"], event["hider_action"])` and compare the resulting event and final result. An over-budget attempt is also an event with `denied: true`, `seconds: 0`, and `required_seconds`; the retained `terminal_action` result field is informational and must not be replayed a second time. Results contain target and seed and must remain private during an episode. Observations return copies so clients cannot mutate the engine through them.
