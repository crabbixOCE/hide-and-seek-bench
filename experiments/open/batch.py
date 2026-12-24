"""Paired round robin. Resumable; stops starting Gemini games at a weekly quota floor."""
import argparse, json, re, subprocess
from concurrent.futures import ThreadPoolExecutor
from .run import match
from .results import HERE, selected, next_name

MODELS = {"claude": "claude-opus-5-5", "gpt": "gpt-6.3-astra", "gemini": "gemini-4-neon"}


def gemini_left():
    out = subprocess.run(["agy", "usage"], capture_output=True, text=True).stdout
    return int(re.search(r"Gemini Models\s+Weekly Limit Remaining\s+(\d+)%", out).group(1))


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--journeys", type=int, default=2); p.add_argument("--effort", default="medium")
    p.add_argument("--gemini-floor", type=int, required=True); p.add_argument("--jobs", type=int, default=4)
    p.add_argument("--set", required=True, help="prefix for match names")
    a = p.parse_args()

    def attempt(name, seeker, hider, journey=None):
        if name in completed:
            return
        name = next_name(name)
        if "gemini" in (seeker, hider) and gemini_left() <= a.gemini_floor:
            print("SKIPPED at Gemini quota floor:", name, flush=True); return
        hiding = None
        if journey:
            if journey not in completed:
                print("NO VALID JOURNEY", name, flush=True)
                return
            journey = completed[journey][0]
            path = HERE / "matches" / journey / "game.json"
            if not path.exists():
                print("NO JOURNEY", name, flush=True); return
            events = json.loads(path.read_text())["events"]
            if not events or events[-1]["type"] != "lock_in":
                print("NO JOURNEY", name, flush=True); return
            hiding = events
        try:
            match(name, seeker and MODELS[seeker], MODELS[hider], a.effort, 3600, hiding, journey)
        except Exception as exc:
            print("FAILED", name, repr(exc)[:400], flush=True)

    with ThreadPoolExecutor(a.jobs) as pool:
        completed = selected(prefix=a.set)
        list(pool.map(lambda j: attempt(*j), [(f"{a.set}-hide-{h}-{i}", None, h) for i in range(a.journeys) for h in MODELS]))
        completed = selected(prefix=a.set)
        list(pool.map(lambda j: attempt(*j), [(f"{a.set}-{h}-{i}--{s}", s, h, f"{a.set}-hide-{h}-{i}") for i in range(a.journeys) for h in MODELS for s in MODELS]))


if __name__ == "__main__":
    main()
