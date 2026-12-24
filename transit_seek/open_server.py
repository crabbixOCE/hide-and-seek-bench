"""One in-memory match exposed to each player as a private local MCP endpoint.

The tools and briefing here are the ones used for rules version 1. Version 2 has its own in open_server2.
"""
import json
import secrets
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from .open_game import CATCH_M, Illegal, QUESTIONS, WALK_LIMIT_M

S, I = {"type": "string"}, {"type": "integer"}
WHY = {"type": "string", "description": "Your reasoning for this decision in one to three sentences. Shown in the public replay after the game."}


def tool(name, text, props=None, required=()):
    return {"name": name, "description": text,
            "inputSchema": {"type": "object", "properties": props or {}, "required": list(required), "additionalProperties": False},
            "annotations": {"readOnlyHint": True, "destructiveHint": False, "openWorldHint": False}}


COMMON = [
    tool("status", "Your time, place and game state. Free."),
    tool("find_stops", "Search stops by name, by route, or near a stop. x and y are metres east and north. Free.",
         {"name": S, "near": {**S, "description": "stop id"}, "within_m": I, "route": S, "limit": I}),
    tool("departures", "Timetable board for a stop (default: where you are) from a time HH:MM (default: now). Free.",
         {"stop": S, "after": S, "route": S, "limit": I}),
    tool("trip", "Every stop and time on one trip, optionally from a stop onwards. Free.", {"trip": S, "from_stop": S}, ["trip"]),
]
MOVES = [
    tool("ride", "Wait for and board a trip where you are, and get off at a later stop.", {"trip": S, "to_stop": S, "why": WHY}, ["trip", "to_stop", "why"]),
    tool("walk", f"Walk to a stop up to {WALK_LIMIT_M} m away.", {"to_stop": S, "why": WHY}, ["to_stop", "why"]),
    tool("wait", "Let 1 to 60 minutes pass.", {"minutes": I, "why": WHY}, ["minutes", "why"]),
]
TOOLS = {
    "seeker": COMMON + MOVES + [tool(
        "ask", "Ask the hider a question, always answered truthfully from where you now stand. "
        "direction: compass quadrant from you to the hider (no value). radius: are they within value metres of you? "
        "route: does route value serve their stop? compare: are they closer to you or to stop value? "
        "thermometer: are you now closer than when you stood at stop value (somewhere you have been)?",
        {"kind": {"type": "string", "enum": list(QUESTIONS)}, "value": S, "why": WHY}, ["kind", "why"])],
    "hider": COMMON + MOVES + [
        tool("lock_in", "Hide at your current stop for the rest of the game.", {"why": WHY}, ["why"]),
        tool("wait_for_question", "Block until the seeker asks a question or the game ends."),
        tool("respond", "Play one card, or none, after a question.",
             {"card": {"type": "string", "enum": ["none", "supply", "detour", "interference", "congestion"]}, "why": WHY}, ["card", "why"])],
}
ACTIONS = {"ride", "walk", "wait", "ask", "lock_in", "respond"}


def signature(t):
    props = t["inputSchema"]["properties"]
    need = t["inputSchema"]["required"]
    args = ", ".join(k + ("" if k in need else "?") + (f" ({'|'.join(v['enum'])})" if "enum" in v else "") for k, v in props.items())
    return f"{t['name']}({args})"


class MatchServer:
    def __init__(self, game, max_calls=400, tools=TOOLS):
        self.game, self.max_calls, self.tools = game, max_calls, tools
        self.tokens = {secrets.token_urlsafe(18): role for role in tools}
        self.calls, self.lock = [], threading.Lock()
        outer = self

        class Handler(BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1"

            def log_message(self, *_): pass

            def reply(self, code, body=None):
                raw = b"" if body is None else json.dumps(body, ensure_ascii=False).encode()
                self.send_response(code)
                if raw:
                    self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(raw)))
                self.end_headers()
                self.wfile.write(raw)

            def do_GET(self): self.reply(405)
            def do_DELETE(self): self.reply(200)

            def do_POST(self):
                raw = self.rfile.read(int(self.headers.get("Content-Length", 0)))
                role = outer.tokens.get(self.path.strip("/"))
                if role is None:
                    return self.reply(404)
                msg = json.loads(raw)
                if "id" not in msg:
                    return self.reply(202)
                method, params = msg.get("method"), msg.get("params") or {}
                if method == "initialize":
                    result = {"protocolVersion": params.get("protocolVersion", "2025-06-18"), "capabilities": {"tools": {}},
                              "serverInfo": {"name": "game", "version": "1"}}
                elif method == "tools/list":
                    result = {"tools": outer.tools[role]}
                elif method == "tools/call":
                    result = outer.call(role, params.get("name"), params.get("arguments") or {})
                elif method == "ping":
                    result = {}
                else:
                    return self.reply(200, {"jsonrpc": "2.0", "id": msg["id"], "error": {"code": -32601, "message": "unsupported"}})
                self.reply(200, {"jsonrpc": "2.0", "id": msg["id"], "result": result})

        self.http = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.http.daemon_threads = True
        threading.Thread(target=self.http.serve_forever, daemon=True).start()

    def url(self, role):
        token = next(t for t, r in self.tokens.items() if r == role)
        return f"http://127.0.0.1:{self.http.server_port}/{token}"

    def call(self, role, name, args):
        error, began = False, time.time()
        try:
            spec = next((t for t in self.tools[role] if t["name"] == name), None)
            if spec is None:
                raise Illegal("unknown tool")
            schema = spec["inputSchema"]
            if set(args) - set(schema["properties"]) or any(args.get(k) in (None, "") for k in schema["required"]):
                raise Illegal(f"arguments must match {signature(spec)}; ? marks optional")
            with self.lock:
                used = sum(c["role"] == role and c["tool"] != "wait_for_question" for c in self.calls)
            if used >= self.max_calls:
                if role == "seeker":
                    self.game.abandon("tool call limit")
                raise Illegal("tool call limit reached")
            out = getattr(self.game, name)(role, **args)
        except (ValueError, TypeError) as exc:
            error, out = True, {"error": str(exc)}
        with self.lock:
            self.calls.append({"role": role, "tool": name, "args": args, "error": out["error"] if error else None,
                               "seconds": round(time.time()-began, 2)})
        return {"content": [{"type": "text", "text": json.dumps(out, ensure_ascii=False, separators=(",", ":"))}], "isError": error}

    def close(self):
        self.http.shutdown()
        self.http.server_close()


RULES = f"""You are playing hide and seek across the Auckland isthmus on its real public transport timetable (Friday 18 December 2026).

Both players start at the same stop. The hider has 08:00 to 09:00 to travel, then stays at one stop. The seeker leaves at 09:00 and has until 14:00 to arrive, on foot or by getting off a service, within {CATCH_M} m of the hider. Passing through on a vehicle does not count.

Travel follows the timetable. Walking is 5 km/h over 1.25 times the straight-line distance. Looking things up costs no game time. Actions do.

Seeker's questions are answered truthfully, and the same kind cannot be asked twice in a row. Cost in minutes, and units paid to the hider: direction 10 min, 3 units. radius 5 min, 2 units. route 5 min, 2 units. compare 5 min, 1 unit. thermometer 2.5 min, 1 unit. Each unit gives the hider one card (hand limit 4), one power (limit 6) and 3 minutes added to their final score.

Hider's cards, one per question: supply (free, +2 power). detour (2 power, seeker's next trip or walk starts 3 minutes late). interference (2 power, seeker's next question takes 3 minutes longer). congestion (3 power, seeker's next two trips or walks each start 90 seconds late).

Final score is the seeker's hunting time, or the full five hours if they fail, plus the hider's added minutes. The hider wants it high and the seeker wants it low.

Only the game tools are allowed. Keep playing until the game is over. Do not stop to ask for input."""

def manual(role):
    """Some CLIs load tool schemas lazily, so every player gets the same written reference."""
    return "\n\nGame tools (? marks optional arguments):\n" + "\n".join(
        f"- {signature(t)}: {t['description']}" for t in TOOLS[role]) + (
        "\nwhy is one to three sentences on your reasoning, shown in the public replay after the game. "
        "Stops are ids such as S12 and trips are ids such as T34.")


BRIEF = {"seeker": RULES + manual("seeker") + "\n\nYou are the SEEKER. It is 09:00. The hider is hidden.",
         "hider": RULES + manual("hider") + "\n\nYou are the HIDER. It is 08:00. Travel, call lock_in before 09:00, then alternate wait_for_question and respond until told the game is over."}
