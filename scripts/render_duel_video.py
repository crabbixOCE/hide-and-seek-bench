"""Render a version 4 game as a silent 1280x720 film.

python3 scripts/render_duel_video.py v4-game-3 --output film.mp4

scripts/film_cuts.json lists the turns to show from each round. A game without a cut shows every big turn.

Needs Node 22, ffmpeg and Chromium. Fonts fall back to the system one if Lato is missing.
"""
import argparse, json, shutil, subprocess, sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
from build_duel_replay import GAMES, MENU, ROOT, base_map, bundle, check, map_for, view, world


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
    p.add_argument("name"); p.add_argument("--output", type=Path)
    p.add_argument("--poster", type=Path); p.add_argument("--poster-at", type=float, default=2); p.add_argument("--chrome")
    a = p.parse_args()
    w = world()
    check(w, GAMES / a.name)
    saved = json.loads((GAMES / a.name / "game.json").read_text())
    base = base_map()
    rounds = [view(w, GAMES / a.name, 1, saved, n, base["hops"]) for n in range(len(saved["rounds"]))]
    cuts = json.loads((ROOT / "scripts/film_cuts.json").read_text()).get(a.name)
    page = ROOT / "runs" / f"film-{a.name}.html"
    page.parent.mkdir(exist_ok=True)
    page.write_text(bundle("duel_film.html", {"rounds": rounds, "cuts": cuts, "menu": MENU, **map_for(w, base)}))
    print("page", page)
    if a.output:
        poster = [str(a.poster), str(a.poster_at)] if a.poster else []
        subprocess.run(["node", str(ROOT / "scripts/film_frames.mjs"), str(page), a.chrome or chromium(), str(a.output), *poster], check=True)


if __name__ == "__main__":
    main()
