"""Offline checks for the committed Pages bundles and browser simulation."""
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
import json
from pathlib import Path
import shutil
import subprocess
import threading
import unittest
from urllib.request import urlopen

from scripts.build_pages_demo import GRAPHS, OUTPUT, ROOT, bundles, read
from transit_seek import clues
from transit_seek.game import Network
from transit_seek.solo import Solo, replay_start
from transit_seek.timetable import travel_option

DEMO = OUTPUT.parent
NODE = shutil.which("node")


def javascript(body, payload):
    code = """
    const fs = require('fs');
    const engine = require('./engine.js');
    const input = JSON.parse(fs.readFileSync(0,'utf8'));
    const data = key => JSON.parse(fs.readFileSync('./data/'+key+'.json','utf8'));
    const net = engine.network(data(input.city), data(input.city+'-times'));
    """ + body
    result = subprocess.run([NODE, "-e", code], cwd=DEMO, input=json.dumps(payload),
                            capture_output=True, text=True)
    if result.returncode:
        raise AssertionError(result.stderr)
    return json.loads(result.stdout)


class DemoTests(unittest.TestCase):
    def test_bundles_reproducible(self):
        expected = set()
        for city in GRAPHS:
            for key, data in bundles(city):
                path = OUTPUT / (key + ".json")
                expected.add(path)
                self.assertEqual(path.read_text(encoding="utf-8"),
                                 json.dumps(data, separators=(",", ":"), ensure_ascii=False) + "\n")
        self.assertEqual(expected, set(OUTPUT.glob("*.json")))

    def test_static_http(self):
        class Quiet(SimpleHTTPRequestHandler):
            def log_message(self, *args):
                pass

        # Mount under a path prefix as on project Pages.
        handler = partial(Quiet, directory=str(ROOT))
        with ThreadingHTTPServer(("127.0.0.1", 0), handler) as server:
            thread = threading.Thread(target=server.serve_forever, daemon=True)
            thread.start()
            try:
                base = f"http://127.0.0.1:{server.server_port}/docs/"
                with urlopen(base, timeout=5) as response:
                    page = response.read().decode()
                for file in [*DEMO.glob("*.js"), DEMO / "style.css", *OUTPUT.glob("*.json")]:
                    url = file.relative_to(ROOT / "docs").as_posix()
                    if file.suffix != ".json":
                        self.assertIn('"' + url + '"', page)
                    with urlopen(base + url, timeout=5) as response:
                        self.assertEqual(response.status, 200)
                        self.assertEqual(response.read(), file.read_bytes())
            finally:
                server.shutdown()
                thread.join()

    @unittest.skipUnless(NODE, "requires Node")
    def test_featured_hunt_hand_and_clock(self):
        result = read(ROOT / "experiments/solo/auckland_llm/astra_vs_sol.json")
        net = Network(read(ROOT / "datasets" / (GRAPHS["auckland"] + ".json")))
        game = replay_start(net, result)
        expected = []
        for event in result["events"]:
            game.step(event["action"], event["hider_action"])
            expected.append([game.elapsed, game.hider_observation()["hand"],
                             game.hider_resources, game.bonus])
        actual = javascript("""
            const replay=data("astra-vs-sol"), s=engine.initial(net,replay);
            const turns=replay.result.events.map(e=>{
                engine.step(net,s,e.action,e);
                return [s.elapsed,s.hand.slice(),s.resources,s.bonus];
            });
            console.log(JSON.stringify([replay.result.hiding_events,turns]));
        """, dict(city="auckland"))
        self.assertEqual(actual, [result["hiding_events"], expected])

    @unittest.skipUnless(NODE, "requires Node")
    def test_javascript_syntax(self):
        for file in DEMO.glob("*.js"):
            subprocess.run([NODE, "--check", file], check=True)

    @unittest.skipUnless(NODE, "requires Node")
    def test_clues_and_timetables(self):
        for city, file in GRAPHS.items():
            net = Network(read(ROOT / "datasets" / (file + ".json")))
            positions = net.starts()
            moves = [positions[::-1], None]
            cases = clues.available(net, positions, moves, 0, dict.fromkeys(clues.COOLDOWNS, 0))
            self.assertEqual({a["type"] for a in cases}, set(clues.COOLDOWNS))
            # Partition every possible target, including axis/tie cases.
            expected = [[clues.answer(net, a, positions, moves, 0, sid) for sid in sorted(net.nodes)]
                        for a in cases]
            checks = []
            for edge in net.data["edges"][::23]:
                times = [0, 3600, 14299]
                departure = next((d - 28800 for d, _ in edge.get("departures", []) if d >= 28800), None)
                if departure is not None:
                    times.extend((departure, departure + 1))
                for elapsed in times:
                    checks.append([edge["from"], edge["to"], elapsed])
            results = javascript("""
                const state = {positions:net.starts, moves:[net.starts.slice().reverse(),null], active:0};
                const partitions = input.cases.map(a=>net.stops.map(n=>engine.answer(net,state,a,n.id)));
                const journeys = input.checks.map(([a,b,t])=>{
                  const trip=engine.travelOption(net.nodes.get(a).links.get(b),t);
                  return trip && [trip.seconds,trip.mode];
                });
                console.log(JSON.stringify({partitions,journeys}));
            """, dict(city=city, cases=cases, checks=checks))
            self.assertEqual(results["partitions"], expected)
            for args, actual in zip(checks, results["journeys"], strict=True):
                trip = travel_option(net, *args)
                self.assertEqual(actual, list(trip) if trip else None, args)

    @unittest.skipUnless(NODE, "requires Node")
    def test_recordings_and_automated_hider(self):
        for city, matches in [("auckland", ["astra-vs-sol", "game-1", "game-2", "game-3"]), ("helsinki", ["smoke"])]:
            for key in matches:
                # Also play Helsinki's actions from scratch with live pricing and card selection.
                for live in ([False, True] if key == "smoke" else [False]):
                    result = read(OUTPUT / (key + ".json"))["result"]
                    actual = javascript("""
                        const replay=data(input.key), s=engine.initial(net,replay);
                        const events=replay.result.events.map(e=>{
                          const v=engine.step(net,s,e.action,input.live ? null : e);
                          return [v.answer,v.after,v.seconds,v.card,v.cleared,v.fizzled||false];
                        });
                        console.log(JSON.stringify([events,s.elapsed,s.reason,s.candidates.size,s.bonus,
                            s.questions,s.actions,Number(s.bits.toFixed(9))]));
                    """, dict(city=city, key=key, live=live))
                    expected = [[e.get("answer"), e.get("candidates_after"), e["seconds"],
                                 e["hider_action"].get("card"), e.get("cleared"),
                                 e.get("hider_effect") == "fizzled"] for e in result["events"]]
                    self.assertEqual(actual, [expected, result["elapsed_seconds"], result["reason"],
                                             result["remaining_candidates"], result.get("banked_seconds", 0),
                                             result["questions"], result["actions"], result["information_bits"]])

    @unittest.skipUnless(NODE, "requires Node")
    def test_playable_timed_hunt(self):
        for city, file in GRAPHS.items():
            net = Network(read(ROOT / "datasets" / (file + ".json")))
            game = Solo(net, 0, hide_budget_seconds=3600)
            game.hide_step(next(a for a in game.hider_observation()["legal_actions"]
                                if a["type"] == "hider_move"))
            if game.phase == "hiding":
                game.hide_step({"type": "lock_in"})
            target = game.hiding_stop
            turns = []
            for kind in ["ask_direction", "ask_environment", "clear_curse", "move",
                         "ask_relative", "ask_radius", "ask_thermometer", "ask_match", "pass"]:
                action = next(a for a in game.legal_actions() if a["type"] == kind
                              and a.get("to") != target)
                game.play(action)
                obs = game.hider_observation()
                turns.append([action, obs["hand"], obs["hider_resources"], obs["elapsed_seconds"],
                              obs["banked_seconds"], obs["candidates"], obs["positions"]])
            actual = javascript("""
                const s=engine.initial(net);
                if (!s.candidates.has(input.target)) throw Error("Missing reachable stop");
                s.target=input.target;
                console.log(JSON.stringify(input.actions.map(a=>{
                    engine.step(net,s,a);
                    return [a,s.hand.slice(),s.resources,s.elapsed,s.bonus,[...s.candidates].sort(),s.positions.slice()];
                })));
            """, dict(city=city, target=target, actions=[t[0] for t in turns]))
            self.assertEqual(actual, turns)
