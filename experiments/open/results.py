"""Select the first clean attempt per game, independent of the outcome."""
import argparse
import json
import re
from pathlib import Path
from statistics import mean

HERE = Path(__file__).resolve().parent


def valid(summary):
    roles = {"hider", "seeker"} if summary["seeker"] else {"hider"}
    codes = summary.get("exit_codes", {})
    foreign = summary.get("foreign_tools", {})
    if summary.get("missed_decisions"):        # the hider never got to make a choice that was theirs
        return False
    if not summary["seeker"] and summary["reason"] != "hiding only":
        return False
    return (set(codes) == roles and all(c == 0 for c in codes.values())
            and set(foreign) == roles and not any(foreign.values()))


def attempt(name):
    base, suffix = re.fullmatch(r"(.+?)(?:-r([1-9]\d*))?", name).groups()
    return base, int(suffix or 1)


def selected(root=HERE, prefix=None):
    chosen = {}
    folders = sorted((root / "matches").glob("*"), key=lambda p: attempt(p.name))
    for folder in folders:
        base, _ = attempt(folder.name)
        if base in {"smoke1", "hide-claude-0", "hide-gemini-0"}:
            continue
        if prefix and not base.startswith(prefix + "-"):
            continue
        if base in chosen or not (folder / "game.json").exists():
            continue
        path = folder / "summary.json"
        if path.exists():
            summary = json.loads(path.read_text())
            if valid(summary):
                chosen[base] = (folder.name, summary)
    return chosen


def games(prefix=None, root=HERE):
    for name, summary in selected(root, prefix).values():
        if summary["seeker"]:
            yield name, summary


def next_name(base, root=HERE):
    used = [n for kind in ("matches", "logs") for path in (root / kind).glob("*")
            for key, n in [attempt(path.name)] if key == base]
    return f"{base}-r{max(used)+1}" if used else base


def table(prefix):
    # Version 1 paid the hider a bank for each question. Version 2 scores bonus cards still held.
    print("| Game | Hunt (min) | Bank or bonus (min) | Questions |")
    print("|---|---:|---:|---:|")
    groups = {}
    for name, s in games(prefix):
        row = s["hunt_seconds"]/60, s.get("bank_seconds", s.get("bonus_seconds", 0))/60, s["questions"]
        print(f"| {name} | {row[0]:.2f} | {row[1]:g} | {row[2]} |")
        groups.setdefault(s["seeker"], []).append(row)
    for model, rows in sorted(groups.items()):
        print(f"| **{model} mean** | " + " | ".join(f"{mean(col):.2f}" for col in zip(*rows)) + " |")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--set", required=True)
    table(parser.parse_args().set)
