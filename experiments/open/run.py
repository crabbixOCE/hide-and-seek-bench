"""Live unassisted matches between CLI agents. Replaying never calls a model.

python3 -m experiments.open.run --seeker claude-opus-5-5 --hider gpt-6.2-sol --name demo
python3 -m experiments.open.run --replay
"""
import argparse, json, os, subprocess, tempfile, threading, time, zlib
from pathlib import Path
from .results import HERE, games, valid

from transit_seek.city import City
from transit_seek import open_game, open_game2
from transit_seek.open_game2 import CardGame, Questions
from transit_seek.open_server import MatchServer
from transit_seek.open_server2 import TOOLS, brief

CITY = HERE.parents[1] / "datasets/auckland_city.json.gz"
OFF = ("shell_tool unified_exec multi_agent apps plugins browser_use computer_use image_generation view_image goals "
       "hooks sleep_tool in_app_browser tool_suggest code_mode_host").split()
KEYS = ("ANTHROPIC_API_KEY", "ANTHROPIC_BASE_URL", "OPENAI_API_KEY", "OPENAI_BASE_URL", "CODEX_API_KEY",
        "GEMINI_API_KEY", "GOOGLE_API_KEY")


def direct_catalog(folder):
    """Codex normally wraps tools in a JavaScript sandbox. Give it plain tool calls like the other CLIs."""
    models = json.loads(subprocess.run(["codex", "debug", "models"], capture_output=True, text=True, check=True).stdout)
    for m in models["models"]:
        m.update(tool_mode="direct", experimental_supported_tools=[], supports_search_tool=False, apply_patch_tool_type=None)
        m.pop("multi_agent_version", None)
    path = Path(folder, "catalog.json")
    path.write_text(json.dumps(models))
    return path


def command(model, effort, url, folder, prompt):
    if model.startswith("claude"):
        return ["claude", "-p", "--model", model, "--effort", effort, "--tools", "", "--strict-mcp-config",
                "--mcp-config", json.dumps({"mcpServers": {"game": {"type": "http", "url": url}}}),
                "--allowedTools", "mcp__game", "--setting-sources", "", "--no-session-persistence",
                "--system-prompt", "You are a player in a game. Use the game tools.",
                "--output-format", "stream-json", "--verbose", prompt]
    if model.startswith("gpt"):
        c = ["codex", "exec", "--ephemeral", "--ignore-user-config", "--ignore-rules", "--no-subagents", "-s", "read-only",
             "-m", model, "--skip-git-repo-check", "--json"]
        for kv in (f'model_reasoning_effort="{effort}"', 'model_reasoning_summary="detailed"', 'web_search="disabled"',
                   'approval_policy="never"', f'mcp_servers.game.url="{url}"',
                   'mcp_servers.game.default_tools_approval_mode="approve"', "mcp_servers.game.tool_timeout_sec=900"):
            c += ["-c", kv]
        for f in OFF:
            c += ["--disable", f]
        c += ["-c", f'model_catalog_json="{direct_catalog(folder)}"']
        return c + [prompt]
    if model.startswith("gemini"):
        Path(folder, ".agents").mkdir()
        Path(folder, ".agents/mcp_config.json").write_text(json.dumps({"mcpServers": {"game": {"serverUrl": url}}}))
        deny = ["command(*)", "read_file(*)", "write_file(*)", "read_url(*)", "search_web(*)", "invoke_subagent(*)"]
        return ["agy", "--no-server", "--model", f"{model}-{effort}", "--add-dir", folder, "--disable-slash-commands",
                "--output-format", "stream-json", "--settings",
                json.dumps({"permissions": {"allow": ["mcp(game/*)"], "deny": deny}}), "-p", prompt]
    raise ValueError(model)


def foreign_tools(model, log):
    """Names of tools used other than the game's. Used to void a contaminated run."""
    found = set()
    for line in log.splitlines():
        try:
            e = json.loads(line)
        except ValueError:
            continue
        if model.startswith("claude"):
            for b in (e.get("message") or {}).get("content", []) if isinstance(e.get("message"), dict) else []:
                if isinstance(b, dict) and b.get("type") == "tool_use" and not b["name"].startswith("mcp__game__"):
                    found.add(b["name"])
        elif model.startswith("gpt"):
            i = e.get("item") or {}
            if i.get("type") in ("command_execution", "file_change", "web_search", "tool_call", "collab_tool_call") or (
                    i.get("type") == "mcp_tool_call" and i.get("server") != "game"):
                found.add(i.get("tool") or i["type"])
        else:
            s = e.get("step_update") or {}
            if s.get("step_type") == "tool":
                info = (s.get("tool_info") or {}).get("parameters") or {}
                if s.get("tool_name") != "call_mcp_tool" or info.get("ServerName", "game") != "game":
                    found.add(s.get("tool_name"))
    return sorted(found)


def replay(city, result, questions=None):
    """Check a recorded game under the rules it was played with."""
    result = {k: v for k, v in result.items() if k not in ("seeker", "hider", "effort")}
    if result["format"] == open_game2.FORMAT:
        return open_game2.replay(city, result, questions)
    return open_game.replay(city, result)


def player(role, model, effort, server, logs, wall, done):
    env = {k: v for k, v in os.environ.items() if k not in KEYS}
    env["MCP_TOOL_TIMEOUT"] = "900000"
    game = server.game
    with tempfile.TemporaryDirectory() as folder, open(logs / f"{role}.jsonl", "w") as out, open(logs / f"{role}.err", "w") as err:
        proc = subprocess.Popen(command(model, effort, server.url(role), folder, brief(role, game)), cwd=folder, env=env,
                                stdin=subprocess.DEVNULL, stdout=out, stderr=err)
        stop = time.time() + wall
        over_at = None
        while proc.poll() is None:
            if game.phase == "over":
                over_at = over_at or time.time()
            if time.time() > stop or (over_at and time.time() > over_at + 30):
                proc.kill()
                break
            time.sleep(1)
        proc.wait()
    done[role] = proc.returncode


def recorded(game, hiding):
    for e in hiding:
        if e["type"] == "ride": game.ride("hider", e["trip"], f"S{e['to']}", e["why"])
        elif e["type"] == "walk": game.walk("hider", f"S{e['to']}", e["why"])
        elif e["type"] == "wait": game.wait("hider", (e["end"]-e["start"])//60, e["why"])
        else: game.lock_in("hider", e["why"])


def match(name, seeker, hider, effort, wall, hiding=None, journey=None):
    folder = HERE / "matches" / name
    if folder.exists():
        raise FileExistsError(folder)
    logs = HERE / "logs" / name
    logs.mkdir(parents=True)
    # Everyone who hunts the same journey faces the same shuffled deck.
    game = CardGame(City.load(CITY), deck_seed=zlib.crc32((journey or name).encode()))
    server, done, began = MatchServer(game, tools=TOOLS), {}, time.time()
    threads = []
    try:
        if hiding:
            recorded(game, hiding)
        t = threading.Thread(target=player, args=("hider", hider, effort, server, logs, wall, done)); t.start(); threads.append(t)
        while game.phase == "hiding" and t.is_alive():
            time.sleep(.5)
        if game.phase == "hiding":
            game.abandon("hider did not lock in")
        elif seeker:
            # A seeker who asks before the hider is listening would cost the hider that decision.
            while not game.hider_live and t.is_alive():
                time.sleep(.2)
            t = threading.Thread(target=player, args=("seeker", seeker, effort, server, logs, wall, done)); t.start(); threads.append(t)
            t.join()
            game.abandon("seeker stopped")
        else:
            game.abandon("hiding only")
        for t in threads:
            t.join()
    finally:
        server.close()
    roles = {r: m for r, m in (("seeker", seeker), ("hider", hider)) if m}
    foreign = {r: foreign_tools(m, (logs / f"{r}.jsonl").read_text()) if (logs / f"{r}.jsonl").exists() else [] for r, m in roles.items()}
    result = game.result()
    replay(game.city, json.loads(json.dumps(result)))
    calls = {r: sum(c["role"] == r for c in server.calls) for r in roles}
    result.update(seeker=seeker, hider=hider, effort=effort)
    folder.mkdir(parents=True)
    (folder / "game.json").write_text(json.dumps(result, ensure_ascii=False, indent=1) + "\n")
    (folder / "calls.jsonl").write_text("".join(json.dumps(c, ensure_ascii=False) + "\n" for c in server.calls))
    summary = {k: result[k] for k in ("seeker", "hider", "effort", "reason", "hunt_seconds", "bonus_seconds", "score_seconds", "questions")}
    summary.update(tool_calls=calls, rejected=sum(bool(c["error"]) for c in server.calls), foreign_tools=foreign,
                   missed_decisions=sum(bool(e.get("auto")) for e in result["events"]),
                   exit_codes=done, wall_seconds=round(time.time()-began))
    if hiding:
        summary["journey"] = journey
    if not valid(summary):
        summary.update(void=True, score_seconds=None)
    (folder / "summary.json").write_text(json.dumps(summary, indent=1) + "\n")
    print(json.dumps(summary))
    return summary


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--seeker"); p.add_argument("--hider"); p.add_argument("--name"); p.add_argument("--effort", default="low")
    p.add_argument("--wall", type=int, default=2400); p.add_argument("--hiding", help="reuse this match's hiding journey; the same hider model plays its cards live")
    p.add_argument("--replay", action="store_true")
    a = p.parse_args()
    if a.replay:
        questions = Questions(City.load(CITY))
        for name, _ in games():
            f = HERE / "matches" / name / "game.json"
            replay(questions.city, json.loads(f.read_text()), questions)
            print("verified", f.parent.name)
        return
    hiding = None
    if a.hiding:
        old = json.loads((HERE / "matches" / a.hiding / "game.json").read_text())
        hiding = [e for e in old["events"] if e["role"] == "hider" and e["type"] in ("ride", "walk", "wait", "lock_in")]
        a.hider = old["hider"]
    match(a.name, a.seeker, a.hider, a.effort, a.wall, hiding, a.hiding)


if __name__ == "__main__":
    main()
