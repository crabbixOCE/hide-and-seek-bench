"""Export a silent MP4, a poster or a single frame from an offline trace."""

import argparse
import json
import shutil
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from transit_seek.video import FPS, Replay, read


def encode(renderer, path):
    from transit_seek.video_render import HEIGHT, WIDTH

    ffmpeg = shutil.which("ffmpeg")
    if not ffmpeg:
        from imageio_ffmpeg import get_ffmpeg_exe

        ffmpeg = get_ffmpeg_exe()
    command = [
        ffmpeg,
        "-hide_banner",
        "-loglevel",
        "error",
        "-y",
        "-f",
        "rawvideo",
        "-pix_fmt",
        "rgb24",
        "-s",
        f"{WIDTH}x{HEIGHT}",
        "-r",
        str(FPS),
        "-i",
        "pipe:0",
        "-an",
        "-c:v",
        "libx264",
        "-crf",
        "19",
        "-preset",
        "medium",
        "-pix_fmt",
        "yuv420p",
        "-movflags",
        "+faststart",
        str(path),
    ]
    path.parent.mkdir(parents=True, exist_ok=True)
    with subprocess.Popen(command, stdin=subprocess.PIPE) as process:
        for number in range(renderer.r.frames):
            process.stdin.write(renderer.frame(number).tobytes())
    if process.returncode:
        raise subprocess.CalledProcessError(process.returncode, command)


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--graph", type=Path)
    p.add_argument("--trace", type=Path)
    p.add_argument("--episode", type=int, default=0, help="zero-based index in a series")
    p.add_argument("--config", type=Path, help="optional presentation JSON")
    p.add_argument("--output", type=Path, help="silent H.264 MP4")
    p.add_argument("--poster", type=Path, help="linked thumbnail PNG")
    p.add_argument("--frame", type=int, help="zero-based frame number to export to --png")
    p.add_argument("--png", type=Path)
    p.add_argument("--dry-run", action="store_true", help="verify replay and print timeline only")
    args = p.parse_args()
    if (args.frame is None) != (args.png is None):
        p.error("use --frame and --png together")
    if not (args.dry_run or args.output or args.poster or args.png):
        p.error("choose --dry-run, --output, --poster or --frame with --png")
    config = read(args.config) if args.config else {}
    root = Path(__file__).resolve().parents[1]
    graph = args.graph or (root / config["graph"] if "graph" in config else None)
    trace = args.trace or (root / config["trace"] if "trace" in config else None)
    if not graph or not trace:
        p.error("provide --graph and --trace or specify both in the config")
    replay = Replay(graph, trace, config, args.episode)
    print(
        json.dumps(
            {
                "city": replay.city,
                "graph_sha256": replay.net.fingerprint,
                "fps": FPS,
                "frames": replay.frames,
                "hide_cuts": replay.hide_cuts if replay.hiding else [],
                "cuts": replay.cuts,
                "stats": replay.stats,
            },
            indent=2,
        ),
        flush=True,
    )
    if args.dry_run:
        return
    from transit_seek.video_render import Renderer

    renderer = Renderer(replay)
    if args.png:
        args.png.parent.mkdir(parents=True, exist_ok=True)
        renderer.frame(args.frame).save(args.png)
    if args.poster:
        args.poster.parent.mkdir(parents=True, exist_ok=True)
        renderer.poster().save(args.poster)
    if args.output:
        encode(renderer, args.output)


if __name__ == "__main__":
    main()
