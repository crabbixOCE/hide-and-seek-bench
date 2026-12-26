# Rendering a match

The Auckland film is made with `scripts/render_duel_video.py`, described in the [README](../README.md#replay-or-run). The rest of this page covers recordings made under the earlier rules.

Use the renderer below with a local recording and the exact graph used to produce it. The optional video extra installs Pillow and an FFmpeg binary. An installed `ffmpeg` with libx264 takes precedence. For matching typography, install the Lato family including Heavy and Black. The renderer falls back to DejaVu Sans or Pillow’s default font.

The renderer accepts a solo v3 trace, a solo series or a completed v2 game or report. Select an episode with `--episode 0` (the default). Older standalone v2 games can supply their clock through a matching sibling `summary.json` or a `rules` object in the config. The evaluator recomputes the events and scores before rendering. No player process runs. Only use recordings approved for disclosure, since the video reveals the target and hand.

For a quick check on another city, run the following from the repository root.

```sh
python3 scripts/render_gameplay_video.py --graph datasets/auckland_isthmus_2026-12-18.json \
  --trace experiments/solo/auckland/gpt-6.3-astra/trace.json --frame 280 --png runs/auckland.png
```

Use `--dry-run` alone in place of the export flags to print metrics and frame numbers with only the standard library. The first cut starts gameplay and the last starts the scorecard. Frame numbers start at zero. The output is silent 1280×720 H.264 at 30 fps.

## Presentation overrides

Omit `--config` to fit the full graph and derive captions from the events. The [Helsinki example](../configs/video_helsinki.json) is specific to one recording. For a different match, start with an empty JSON object.

- `duration`, `intro`, `outro` and per-event `dwell` are seconds of video. Defaults allow 9 seconds for the introduction, 7 for the result and at least 44 for play. Longer games get more time. Unspecified turns share the remaining time, with more for clues, rides and capture.
- `city`, `agents`, `subtitle` and `credit` set the header and attribution. Keep the [feed credits](provenance.md) with the video. Use `verification` only for independently documented checks. The [Harbor controls](../harbor/README.md) test a separate synthetic task.
- `theme` accepts `candidate`, `seeker` and `hider` as six-digit hex colors. A `camera` has `center_m` as projected graph coordinates `[x, y]` and `zoom` relative to the fitted view. An event camera persists until the next change. Use `outro_camera` to reframe the result.
- `events` maps **one-based** event numbers (including denied attempts) to optional `title`, `callout`, `hider`, `dwell` and `camera` values. Check captions against the recording. They are editorial text, outside replay validation.

The map connects scheduled adjacent stops with straight segments. It does not reconstruct streets or vehicle tracks. The clock includes timetable waits, travel and penalties. The hider panel reports the turn’s play and resulting hand, with new draws outlined. Reserve credit changes the score without changing departures. Time to identification includes all actions until a unique candidate remains. The oracle gives the earliest remaining trip from that point, ignoring card penalties. A dash means that measurement is unavailable.
