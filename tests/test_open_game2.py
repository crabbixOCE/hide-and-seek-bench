import json
import random
import threading
import unittest
from collections import Counter

from transit_seek.city import City
from transit_seek.open_game import Illegal
from transit_seek.open_game2 import CardGame, DECK, HAND_LIMIT, NONE_DUE, Questions, replay
from transit_seek.open_routes import Routes

H = 3600


def city():
    """A line of stops east of the hub. Route 7 runs along it and route 8 is a slower copy."""
    stops = [[n, x, 0, 0, 0] for n, x in (("Hub", 0), ("Mid Train Station 1", 2000), ("Far", 5000), ("End Train Station", 9000), ("Edge", 10000))]

    def run(route, t, leg):
        return [route, "East", [[s, t+i*leg, t+i*leg, 1, 1] for i, s in enumerate(range(5))]]
    trips = [run("7", t, 300) for t in range(8*H, 14*H, 600)] + [run("8", t+60, 700) for t in range(8*H, 14*H, 600)]
    trips.sort(key=lambda t: t[2][0][2])
    return City({"format": "transit-seek-city-v1", "source_sha256": "x", "date": "2026-12-18", "stops": stops, "trips": trips})


def hidden(stop="S3", **options):
    g = CardGame(city(), **options)
    g.ride("hider", "T0", stop, "far")
    g.lock_in("hider", "ok")
    return g


def give(g, hand=(), draw=()):
    """Stack the hand and the top of the deck. Such a game cannot be replayed."""
    g.hand, g.deck = list(hand), ["bonus5"]*20 + list(draw)[::-1]


def play(answer="answer", **cards):
    def driver(g):
        if g.pending["stage"] == "answer":
            due = g.pending["due"]
            g.answer("hider", f"T{due[-1][1]}" if due and answer == "answer" else answer, "a reason")
        else:
            g.cards("hider", **cards)
    return driver


def next_trip(g, route, stop):
    return next(f"T{t}" for d, t, _ in g.city.departures(g.at["seeker"], g.now["seeker"])
                if g.city.trips[t][0] == route and d >= g.now["seeker"])


class QuestionTest(unittest.TestCase):
    def test_radar_distances_are_fixed_and_used_once(self):
        g = hidden()
        for bad in ("700", "", "far"):
            with self.assertRaises(Illegal):
                g.ask("seeker", "radar", bad)
        self.assertEqual(g.ask("seeker", "radar", "5000")["answer"], "no")
        with self.assertRaises(Illegal):
            g.ask("seeker", "radar", "5000")
        self.assertEqual(g.now["seeker"], 9*H+300)

    def test_reusing_a_category_costs_more(self):
        g = hidden()
        g.ask("seeker", "radar", "5000"); g.ask("seeker", "radar", "2000"); g.ask("seeker", "radar", "1000")
        self.assertEqual(g.now["seeker"], 9*H+300*(1+2+3))
        g.ask("seeker", "reach", "Mid")
        self.assertEqual(g.now["seeker"], 9*H+300*7)

    def test_thermometer_needs_a_start_and_a_kilometre(self):
        g = hidden()
        with self.assertRaises(Illegal):
            g.ask("seeker", "thermometer")
        g.start_thermometer("seeker")
        with self.assertRaises(Illegal):
            g.ask("seeker", "thermometer")
        g.ride("seeker", next_trip(g, "7", 1), "S1")
        self.assertEqual(g.ask("seeker", "thermometer")["answer"], "warmer")
        with self.assertRaises(Illegal):        # it stopped, so it must be started again
            g.ask("seeker", "thermometer")

    def test_station_and_out_of_range(self):
        g = hidden("S4")
        self.assertEqual(g.ask("seeker", "station")["answer"], "out of range")
        with self.assertRaises(Illegal):
            g.ask("seeker", "station")
        g.ride("seeker", next_trip(g, "7", 2), "S2")
        self.assertEqual(g.ask("seeker", "station")["answer"], "End")

    def test_reach_uses_the_timetable(self):
        q = Questions(city())
        # From Far at 09:10 the 09:10 bus is at End at 09:15. From Edge it is a 15 minute walk back.
        self.assertEqual(q.answer("reach", "End", 0, 9*H+600, 2), "yes")
        self.assertEqual(q.answer("reach", "End", 0, 9*H+600, 4), "yes")
        self.assertEqual(q.answer("reach", "Mid", 0, 9*H+600, 2), "no")    # nothing runs west
        g = hidden("S4")
        for name in ("Mid", "End Train Station", "s1"):
            if name == "s1":
                with self.assertRaises(Illegal):
                    g.ask("seeker", "reach", name)
            else:
                g.ask("seeker", "reach", name)

    def test_clue_reveals_only_the_minute_the_hider_picked(self):
        g = hidden("S2")
        g.driver = play()
        out = g.ask("seeker", "clue")
        self.assertRegex(out["answer"], r"^\d\d:\d\d$")
        self.assertNotIn("route", json.dumps(out).replace("closed_routes", ""))
        self.assertIn(2, g.q.fits(next(e for e in g.events if e["type"] == "ask"), range(5)))
        with self.assertRaises(Illegal):
            g.ask("seeker", "clue")
        self.assertEqual(hidden("S4").ask("seeker", "clue")["answer"], NONE_DUE)     # the end of the line

    def test_fits_always_keeps_the_true_stop(self):
        g = hidden("S2")
        g.driver = play()
        g.start_thermometer("seeker")
        for kind, value in (("radar", "5000"), ("station", ""), ("reach", "End"), ("clue", "")):
            g.ask("seeker", kind, value)
        for e in g.events:
            if e["type"] == "ask":
                self.assertIn(2, g.q.fits(e, range(5)))


class CardTest(unittest.TestCase):
    def test_veto_takes_the_time_but_draws_nothing_and_can_be_asked_again(self):
        g = hidden()
        give(g, ["veto"]); g.driver = play("veto")
        self.assertIn("vetoed", g.ask("seeker", "radar", "5000")["answer"])
        self.assertEqual((g.hand, g.now["seeker"]), ([], 9*H+300))
        g.driver = None
        self.assertEqual(g.ask("seeker", "radar", "5000")["answer"], "no")
        self.assertEqual(g.now["seeker"], 9*H+900)

    def test_closed_route_cannot_be_boarded_until_it_reopens(self):
        g = hidden()
        give(g, ["close_route"]); g.driver = play(keep="none", play="close_route", route="7")
        self.assertEqual(g.ask("seeker", "radar", "5000")["closed_routes"], {"7": "09:35:00"})
        with self.assertRaisesRegex(Illegal, "closed to you until"):
            g.ride("seeker", next_trip(g, "7", 1), "S1")
        g.ride("seeker", next_trip(g, "8", 1), "S1")
        g.wait("seeker", 30)
        g.ride("seeker", next_trip(g, "7", 2), "S2")

    def test_move_along(self):
        g = hidden()
        give(g, [], ["move_along"]*2); g.driver = play(keep="move_along", play="move_along")
        g.ask("seeker", "radar", "5000")
        g.driver = None
        with self.assertRaisesRegex(Illegal, "move_along"):
            g.ask("seeker", "radar", "2000")
        g.ride("seeker", next_trip(g, "7", 1), "S1")
        g.ask("seeker", "radar", "2000")
        g.ask("seeker", "radar", "1000")        # it only applied once

    def test_only_bonuses_still_held_score(self):
        g = hidden()
        give(g, ["bonus5"], ["bonus15", "bonus10"]); g.driver = play(keep="bonus15", discard="bonus5")
        g.ask("seeker", "radar", "5000")
        r = g.result()
        self.assertEqual((g.hand, r["bonus_seconds"]), (["bonus15"], 900))
        self.assertEqual(r["score_seconds"], 5*H+900)

    def test_hand_limit_and_bad_plays_change_nothing(self):
        g = hidden()
        give(g, ["bonus5"]*3+["close_route"], ["bonus10", "bonus15"])
        errors = []

        def driver(game):
            for args in (dict(keep="bonus15"), dict(keep="veto"), dict(keep="none", play="bonus5"), dict(keep="none", play="move_along"),
                         dict(keep="none", play="close_route", route="99"), dict(keep="none", discard="veto")):
                before = list(game.hand), list(game.spent)
                try:
                    game.cards("hider", **args)
                except Illegal as e:
                    errors.append(str(e))
                self.assertEqual(before, (game.hand, game.spent))
            game.cards("hider", keep="bonus15", play="close_route", route="8")
        g.driver = driver
        g.ask("seeker", "radar", "5000")
        self.assertEqual(len(errors), 6)
        self.assertEqual(len(g.hand), HAND_LIMIT)

    def test_no_card_is_lost_or_created(self):
        g = hidden("S4", deck_seed=3)
        rng = random.Random(1)

        def driver(game):
            if game.pending["stage"] == "answer":
                return game._settle(f"T{game.pending['due'][0][1]}" if game.pending["due"] else rng.choice(["answer", "veto"]))
            game._deal(game.pending["drawn"][0], "none", None, rng.choice(game.hand) if len(game.hand) == HAND_LIMIT else "none", "")
        g.driver = driver
        g.uses = dict.fromkeys(g.uses, -1)      # free questions, so that the deck runs out and is reshuffled
        for i in range(60):
            g.uses["radar"], g.answered = -1, set()
            g.ask("seeker", "radar", "5000")
            self.assertEqual(Counter(g.deck+g.spent+g.hand), Counter(DECK))


class LiveTest(unittest.TestCase):
    def run_hider(self, g, *steps):
        def loop():
            for step in steps:
                while "nothing_yet" in (view := g.wait_for_question("hider", 1)): pass
                step(view)
        t = threading.Thread(target=loop, daemon=True); t.start()
        while not g.hider_live: pass
        return t

    def test_both_decisions_arrive_before_the_seeker_hears_back_and_replay(self):
        g = hidden("S2", deck_seed=11)
        seen = []

        def clue(view):
            seen.append(view)
            after = g.answer("hider", view["departures_you_can_reveal"][-1]["trip"], "the common one")
            seen.append(after)
            g.cards("hider", keep=after["drawn"][0], why="keep it")
        t = self.run_hider(g, clue)
        out = g.ask("seeker", "clue")
        t.join()
        self.assertEqual(out["answer"], seen[0]["departures_you_can_reveal"][-1]["departs"])
        self.assertEqual(out["hider_cards_held"], 1)
        self.assertEqual([e["type"] for e in g.events[-3:]], ["ask", "reply", "cards"])
        g.start_thermometer("seeker")
        g.ride("seeker", next_trip(g, "7", 2), "S2")
        self.assertEqual(g.reason, "caught")
        replay(g.city, json.loads(json.dumps(g.result())))

    def test_silent_hider_times_out_truthfully_and_replays(self):
        g = hidden("S2", hider_timeout=.05)
        g.hider_live = True
        self.assertRegex(g.ask("seeker", "clue")["answer"], r"^\d\d:\d\d$")
        self.assertFalse(g.hider_live)
        self.assertEqual(g.hand, [])
        g.abandon("seeker stopped")
        replay(g.city, json.loads(json.dumps(g.result())))

    def test_stopping_mid_question_leaves_a_replayable_record(self):
        g = hidden("S2")
        g.hider_live = True
        t = threading.Thread(target=g.ask, args=("seeker", "clue"), daemon=True); t.start()
        while not g.pending: pass
        g.abandon("seeker stopped")
        t.join(2)
        self.assertFalse(t.is_alive())
        replay(g.city, json.loads(json.dumps(g.result())))

    def test_out_of_time_question_is_not_answered(self):
        g = hidden(hunt_seconds=120)
        self.assertNotIn("answer", g.ask("seeker", "radar", "5000"))
        r = g.result()
        self.assertEqual((r["caught"], r["score_seconds"], r["questions"]), (False, 120, 0))
        replay(g.city, json.loads(json.dumps(r)))

    def test_seeker_never_sees_the_target_hand_or_clue_route(self):
        g = hidden("S3")
        give(g, ["veto", "bonus15"]); g.driver = play(keep="none")
        text = json.dumps([g.ask("seeker", "radar", "2000"), g.ask("seeker", "clue"), g.status("seeker")])
        for secret in ("End", "bonus", "veto", "hidden_at"):
            self.assertNotIn(secret, text)


class RoutesTest(unittest.TestCase):
    def test_reaching_agrees_with_forward_search_on_the_real_timetable(self):
        c = City.load("datasets/auckland_city.json.gz")
        q = Questions(c)
        self.assertEqual(len(q.stations), 24)
        rng = random.Random(5)
        for name in ("Newmarket", "Panmure", "Onehunga"):
            start = 9*H + rng.randrange(4*H)
            inside = q.routes.reaching(q.stations[name], start, start+1800)
            for s in rng.sample(range(len(c.stops)), 150):
                best, _ = q.routes.arrivals(s, start, start+1800)
                self.assertEqual(any(p in best for p in q.stations[name]), s in inside, (name, s))

    def test_closed_route_changes_the_journey(self):
        r = Routes(city())
        self.assertEqual(r.arrivals(0, 9*H, 10*H)[0][1], 9*H+300)
        self.assertEqual(r.arrivals(0, 9*H, 10*H, {"7": 9*H+1800})[0][1], 9*H+760)
        self.assertEqual([s[0] for s in r.path(r.arrivals(0, 9*H, 10*H)[1], 2)], ["ride"])


if __name__ == "__main__":
    unittest.main()
