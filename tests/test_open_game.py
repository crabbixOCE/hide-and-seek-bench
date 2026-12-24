import json
import threading
import unittest
import urllib.request

from transit_seek.city import City
from transit_seek.open_game import Illegal, OpenGame, replay
from transit_seek.open_server import BRIEF, MatchServer, TOOLS


def city():
    h = 3600
    stops = [[n, x, 0, 0, 0] for n, x in (("Hub", 0), ("Mid", 2000), ("Far", 5000), ("Farther", 6000))]
    def run(t): return ["7", "East", [[0, t, t, 1, 1], [1, t+300, t+300, 1, 1], [2, t+900, t+900, 1, 1]]]
    trips = [run(8*h), run(8*h+600), run(9*h), run(9*h+600), run(9*h+1200)]
    return City({"format": "transit-seek-city-v1", "source_sha256": "x", "date": "2026-12-18", "stops": stops, "trips": trips})


def hidden():
    g = OpenGame(city())
    g.ride("hider", "T0", "S2", "far")
    g.lock_in("hider", "ok")
    return g


class OpenTest(unittest.TestCase):
    def test_through_ride_does_not_catch_but_arrival_does(self):
        g = hidden()
        self.assertIn("not within", g.ride("seeker", "T2", "S1")["result"])
        self.assertIn("caught", g.ride("seeker", "T2", "S2")["result"])
        self.assertEqual(g.result()["hunt_seconds"], 900)
        replay(g.city, json.loads(json.dumps(g.result())))

    def test_missed_and_invalid_boarding(self):
        g = hidden()
        for args in (("T0", "S1"), ("T2", "S0"), ("T2", "S3")):
            with self.assertRaises(Illegal):
                g.ride("seeker", *args)

    def test_answers_costs_and_repeat(self):
        g = hidden()
        self.assertEqual(g.ask("seeker", "radius", "5000")["answer"], "yes")
        with self.assertRaises(Illegal):
            g.ask("seeker", "radius", "4000")
        self.assertEqual(g.ask("seeker", "compare", "S1")["answer"], "the other stop")
        self.assertEqual(g.ask("seeker", "route", "7")["answer"], "yes")
        self.assertEqual(g.bank, 5*180)
        self.assertEqual(g.now["seeker"], 9*3600+900)

    def test_card_reaches_seeker_before_answer_returns_and_replays(self):
        g = hidden()
        g.hider_live = True
        def play():
            while "nothing_yet" in g.wait_for_question("hider", 1): pass
            g.respond("hider", "detour", "slow them")
        t = threading.Thread(target=play, daemon=True); t.start()
        self.assertEqual(g.ask("seeker", "radius", "900")["penalties_waiting"]["detour"], 1)
        t.join()
        g.ride("seeker", "T3", "S2")
        self.assertEqual(g.events[-1]["penalty"], 180)
        replay(g.city, json.loads(json.dumps(g.result())))

    def test_timeout(self):
        g = OpenGame(city(), hunt_seconds=120)
        g.ride("hider", "T0", "S2"); g.lock_in("hider")
        g.ask("seeker", "radius", "900")
        r = g.result()
        self.assertEqual((r["caught"], r["score_seconds"], r["questions"]), (False, 120, 0))

    def test_no_target_or_candidate_leak_to_seeker(self):
        g = hidden(); s = MatchServer(g)
        try:
            def rpc(method, params):
                req = urllib.request.Request(s.url("seeker"), json.dumps({"jsonrpc": "2.0", "id": 1, "method": method, "params": params}).encode())
                return json.load(urllib.request.urlopen(req))["result"]
            self.assertEqual(len(rpc("tools/list", {})["tools"]), len(TOOLS["seeker"]))
            text = rpc("tools/call", {"name": "status", "arguments": {}})["content"][0]["text"]
            self.assertNotIn("Far", text); self.assertNotIn("hidden_at", text); self.assertNotIn("candidate", text)
            self.assertTrue(rpc("tools/call", {"name": "lock_in", "arguments": {"why": "x"}})["isError"])
        finally:
            s.close()
        self.assertNotIn("candidate", BRIEF["seeker"].lower())


if __name__ == "__main__":
    unittest.main()
