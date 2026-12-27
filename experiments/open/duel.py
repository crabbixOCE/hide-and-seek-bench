"""Live version 4 games between two CLI agents. Each keeps one session for the whole game.

python3 -m experiments.open.duel --a gpt-6.3-astra --b claude-opus-5-5 --name demo
python3 -m experiments.open.duel --replay
"""
import argparse, json, os, re, subprocess, tempfile, threading, time
from pathlib import Path

from transit_seek.city import City
from transit_seek import open_game3, open_game4
from transit_seek.open_game3 import Duel, World
from transit_seek.open_game4 import ZoneRound, gallery
from transit_seek.open_server4 import brief, serve
from transit_seek.photos import CREDIT, KartaView, Unavailable, picture
from transit_seek.streets import Streets
from .results import HERE
from .run import KEYS, command, foreign_tools

ROOT = HERE.parents[1]
GAMES = HERE / "duels"


def world(city="auckland"):
    data = ROOT / "datasets"
    return World(City.load(data / f"{city}_city.json.gz"), Streets.load(data / f"{city}_streets.json.gz"), KartaView(ROOT / "runs/photos"))


def session(player, model, effort, server, logs, wall, codes):
    env = {k: v for k, v in os.environ.items() if k not in KEYS}
    env["MCP_TOOL_TIMEOUT"] = "900000"
    duel = server.duel
    with tempfile.TemporaryDirectory() as folder, open(logs / f"{player}.jsonl", "w") as out, open(logs / f"{player}.err", "w") as err:
        cmd = command(model, effort, server.url(player), folder, brief(duel))
        proc = subprocess.Popen(cmd, cwd=folder, env=env, stdin=subprocess.DEVNULL, stdout=out, stderr=err)
        stop, over_at = time.time()+wall, None
        while proc.poll() is None:
            if duel.over:
                over_at = over_at or time.time()
            if time.time() > stop or (over_at and time.time() > over_at+60):
                proc.kill()
                break
            time.sleep(1)
        proc.wait()
    codes[player] = proc.returncode


def album(w, calls, rounds, folder):
    """Small copies of every photo a hider looked through while answering, for the replay."""
    folder.mkdir(parents=True)
    for n, r in enumerate(rounds, 1):
        if r.zone is None:
            continue
        zone = {p["id"]: p for p in gallery(w, r.zone)}
        for i in sorted({i for c in calls if c["round"] == n and c["role"] == "hider" for i in c["photos"]} & set(zone)):
            try:
                (folder / f"{i}.jpg").write_bytes(picture(w.photos.image(zone[i]), 200))
            except Unavailable:
                pass


def play(name, a, b, effort="medium", rounds=2, rate=1.0, wall=14400, seed=None):
    folder, logs = GAMES / name, HERE / "logs" / name
    if folder.exists():
        raise FileExistsError(folder)
    logs.mkdir(parents=True)
    models, codes, began = {"A": a, "B": b}, {}, time.time()
    duel = Duel(world(), rounds=rounds, seed=seed or name, rate=rate, game=ZoneRound)
    server = serve(duel)
    try:
        threads = [threading.Thread(target=session, args=(p, m, effort, server, logs, wall, codes)) for p, m in models.items()]
        for t in threads:
            t.start()
        while any(t.is_alive() for t in threads):
            if codes and not duel.over:               # someone left early
                duel.rounds[-1].abandon("a player stopped")
                break
            time.sleep(1)
        for t in threads:
            t.join(90)
    finally:
        server.close()
    result = duel.result()
    result.update(players=models, effort=effort)
    folder.mkdir(parents=True)
    (folder / "calls.jsonl").write_text("".join(json.dumps(c, ensure_ascii=False)+"\n" for c in server.calls))
    (folder / "photos").mkdir()
    for n, r in enumerate(duel.rounds):
        for i, e in enumerate(r.events):
            if e.get("photo"):
                e = result["rounds"][n]["events"][i]
                (folder / "photos" / f"{n+1}-{i}.jpg").write_bytes(r.shot(e))
    album(duel.world, server.calls, duel.rounds, folder / "photos/album")
    (folder / "game.json").write_text(json.dumps(result, ensure_ascii=False, indent=1)+"\n")
    thinking = {p: round(sum(c["thought"] or 0 for c in server.calls if c["player"] == p)) for p in models}
    summary = {"players": models, "effort": effort, "rate": rate, "winner": result["winner"],
               "minutes_hidden": {p: round(s/60, 1) for p, s in result["seconds_hidden"].items()},
               "rounds": [duel.summary(n) for n in range(len(duel.rounds))],
               "tool_calls": {p: sum(c["player"] == p for c in server.calls) for p in models},
               "rejected": {p: sum(c["player"] == p and bool(c["error"]) for c in server.calls) for p in models},
               "thinking_seconds": thinking,
               "missed_decisions": sum(bool(e.get("auto")) for r in result["rounds"] for e in r["events"]),
               "foreign_tools": {p: foreign_tools(m, (logs / f"{p}.jsonl").read_text()) for p, m in models.items()},
               "exit_codes": codes, "wall_seconds": round(time.time()-began), "photo_credit": CREDIT}
    summary["void"] = not duel.over or bool(summary["missed_decisions"]) or any(summary["foreign_tools"].values()) or any(
        r["ended"] in ("tool call limit", "a player stopped") for r in summary["rounds"])
    (folder / "summary.json").write_text(json.dumps(summary, ensure_ascii=False, indent=1)+"\n")
    print(json.dumps(summary, ensure_ascii=False))
    check(duel.world, folder)
    return summary


def check(w, folder):
    saved = json.loads((folder / "game.json").read_text())
    rules = open_game4 if saved["format"] == open_game4.FORMAT else open_game3
    rules.replay(w, {k: v for k, v in saved.items() if k not in ("players", "effort", "fast")})
    print("verified", folder.name)


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--a"); p.add_argument("--b"); p.add_argument("--name"); p.add_argument("--effort", default="medium")
    p.add_argument("--rounds", type=int, default=2); p.add_argument("--rate", type=float, default=1, help="game seconds per real second of thinking")
    p.add_argument("--seed", help="shuffles the decks; defaults to the name"); p.add_argument("--wall", type=int, default=14400)
    p.add_argument("--replay", action="store_true")
    a = p.parse_args()
    if a.replay:
        w = world()
        for f in sorted(GAMES.glob("*/game.json")):
            check(w, f.parent)
        return
    play(a.name, a.a, a.b, a.effort, a.rounds, a.rate, a.wall, a.seed)


if __name__ == "__main__":
    main()
