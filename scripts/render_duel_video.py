"""Render one round of a version 3 game as a silent 1280x720 film.

python3 scripts/render_duel_video.py v3-pilot-5 --round 1 --output assets/hide-and-seek.mp4

Needs Node 22, ffmpeg and Chromium. Fonts fall back to the system one if Lato is missing.
"""
import argparse, json, shutil, subprocess, sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
from build_duel_replay import GAMES, ROOT, bundle, check, streets_for, view, world


def chromium():
    for name in ("chromium", "chromium-browser", "google-chrome"):
        if shutil.which(name):
            return shutil.which(name)
    found = sorted(Path.home().glob(".cache/ms-playwright/chromium_headless_shell-*/*/chrome-headless-shell"))
    if not found:
        raise SystemExit("Chromium not found. Pass its path with --chrome")
    return str(found[-1])


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("name"); p.add_argument("--round", type=int, default=1); p.add_argument("--output", type=Path)
    p.add_argument("--script-minutes", type=float, help="what duel_bot needed for the same spot, for the closing card")
    p.add_argument("--poster", type=Path); p.add_argument("--poster-at", type=float, default=2); p.add_argument("--chrome")
    a = p.parse_args()
    w = world()
    check(w, GAMES / a.name)
    saved = json.loads((GAMES / a.name / "game.json").read_text())
    shown = view(w, GAMES / a.name, 1, saved, a.round-1)
    page = ROOT / "runs" / f"film-{a.name}-{a.round}.html"
    page.parent.mkdir(exist_ok=True)
    page.write_text(bundle("duel_film.html", {"round": shown, "script": a.script_minutes, **streets_for(w, [shown])}))
    print("page", page)
    if a.output:
        poster = [str(a.poster), str(a.poster_at)] if a.poster else []
        subprocess.run(["node", str(ROOT / "scripts/film_frames.mjs"), str(page), a.chrome or chromium(), str(a.output), *poster], check=True)


if __name__ == "__main__":
    main()
