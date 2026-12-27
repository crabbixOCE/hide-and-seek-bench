import io, json, math, threading, unittest
from pathlib import Path

from PIL import Image

from transit_seek.city import City
from transit_seek.open_game import Illegal
from transit_seek.open_game3 import DAY_END, HUNT, Duel, World
from transit_seek.open_game4 import DAY, DAY_LENGTH, PHOTOS, RADARS, ZONE_M, ZoneRound, gallery, replay
from transit_seek.open_server4 import TOOLS, brief, serve
from transit_seek.streets import Streets

DATA = Path(__file__).resolve().parents[1] / "datasets"


class GridPhotos:
    """A photo every 100 m, everywhere. Each search returns only what is close, as the real service does."""

    def __init__(self, streets):
        self.streets = streets

    def near(self, lat, lon, metres):
        x, y = self.streets.project(lat, lon)
        out = []
        for a in range(math.ceil((x-metres)/100), math.floor((x+metres)/100)+1):
            for b in range(math.ceil((y-metres)/100), math.floor((y+metres)/100)+1):
                if math.hypot(a*100-x, b*100-y) <= metres:
                    p, q = self.streets.latlon(a*100, b*100)
                    out.append({"id": f"K{a+500}{b+500}", "lat": p, "lon": q, "url": f"{a},{b}", "faces": 90, "taken": "2020"})
        return out

    def image(self, photo):
        out = io.BytesIO()
        Image.new("RGB", (400, 300), (90, 80, 80)).save(out, "JPEG")
        return out.getvalue()


class Clock:
    t = 0.0

    def __call__(self):
        return self.t


def setUpModule():
    global WORLD, STOP
    streets = Streets.load(DATA / "auckland_streets.json.gz")
    WORLD = World(City.load(DATA / "auckland_city.json.gz"), streets, GridPhotos(streets))
    hub = streets.xy[WORLD.stop_spot[WORLD.city.hub]]
    STOP = min((s for s in range(len(WORLD.city.stops)) if math.dist(streets.xy[WORLD.stop_spot[s]], hub) > 2300),
               key=lambda s: math.dist(streets.xy[WORLD.stop_spot[s]], hub))


def near(g):
    """The closest stop to this round's start that is far enough away for a zone."""
    xy, here = WORLD.streets.xy, WORLD.streets.xy[g.hub_spot]
    return min((s for s in range(len(WORLD.city.stops)) if math.dist(xy[WORLD.stop_spot[s]], here) > 1800), key=lambda s: math.dist(xy[WORLD.stop_spot[s]], here))


def quiet(g):
    """Sends the first photo, keeps the first card and hides on the far side of the zone."""
    p = g.pending
    if p["stage"] == "spot":
        spots = [WORLD.streets.nearest(q["x"], q["y"]) for q in gallery(WORLD, g.zone)]
        for s in sorted(spots, key=lambda s: -math.dist(WORLD.streets.xy[s], WORLD.streets.xy[g.zone])):
            try:
                return g.take_spot("hider", ",".join(map(repr, map(float, WORLD.streets.xy[s]))), "far side")
            except Illegal:
                pass
    elif p["stage"] == "cards":
        g.cards("hider", p["drawn"][0] if len(g.hand) < 4 else "none")
    elif p["event"]["kind"] == "photo":
        g.send_photo("hider", next(iter(g._sendable_now())), why="here")
    else:
        g.answer("hider", "answer")


def hidden(**options):
    g = ZoneRound(WORLD, timer=Clock(), **options)
    g.walk("hider", f"S{STOP}")
    g.lock_in("hider", "zone")
    g.driver = quiet
    return g


def walk_to(g, spot):
    return g.walk("seeker", ",".join(map(repr, map(float, WORLD.streets.xy[spot]))))


class ZoneTest(unittest.TestCase):
    def test_zone_needs_a_stop_far_from_the_start(self):
        g = ZoneRound(WORLD, timer=Clock())
        with self.assertRaisesRegex(Illegal, "1500 m"):
            g.lock_in("hider")
        x, y = WORLD.streets.xy[g.hub_spot]
        off = next(i for i in WORLD.streets.within(x+2000, y, 600) if not g.stops_at(i))
        g.at["hider"] = off
        with self.assertRaisesRegex(Illegal, "stand at the stop"):
            g.lock_in("hider")

    def test_a_zone_offers_far_more_photos_than_one_search(self):
        g = hidden()
        self.assertGreater(len(gallery(WORLD, g.zone)), 60)
        seen = g.look("hider")
        self.assertEqual((len(seen["shown"]), len(seen["images"]), seen["next_skip"]), (12, 1, 12))
        close = g.look("hider", near=f"S{STOP}", within_m=150)
        self.assertLess(close["photos_here"], seen["photos_here"])
        self.assertEqual(len(g.look("hider", photo=seen["shown"][0]["photo"])["shown"]), 1)

    def test_hider_out_of_time_gets_a_zone(self):
        g = ZoneRound(WORLD, timer=Clock())
        g.leave("hider")
        g.timer.t += 3601
        g.enter("hider")
        self.assertEqual(g.phase, "hunt")
        self.assertGreaterEqual(math.dist(WORLD.streets.xy[g.zone], WORLD.streets.xy[g.hub_spot]), 1500)

    def test_spot_is_taken_only_when_the_seeker_arrives(self):
        g = hidden()
        self.assertFalse(g.fixed)
        out = walk_to(g, g.zone)                    # to the very middle, but the hider moves to the edge
        self.assertTrue(g.fixed)
        self.assertNotIn("result", out)
        self.assertNotIn("zone", json.dumps(out))   # and the seeker is not told
        self.assertLessEqual(math.dist(WORLD.streets.xy[g.target], WORLD.streets.xy[g.zone]), ZONE_M)
        self.assertGreater(math.dist(WORLD.streets.xy[g.target], WORLD.streets.xy[g.zone]), 300)
        spot = next(e for e in g.events if e["type"] == "take_spot")
        self.assertLess(spot["start"], g.busy["seeker"])
        near = {p["photo"] for p in g.look("hider")["shown"]}
        self.assertTrue(near <= {p["id"] for p in g._photos_from(g.target)})
        self.assertIn("caught", walk_to(g, g.target)["result"])


class QuestionTest(unittest.TestCase):
    def test_only_the_menu_can_be_asked(self):
        g = hidden()
        for kind, value in (("radar", "7950"), ("photo", "anything south of y=-3000"), ("thermometer", "1200")):
            with self.assertRaises(Illegal):
                g.ask("seeker", kind, value)
        self.assertEqual(g.asked.total(), 0)
        self.assertEqual(g.ask("seeker", "photo", "tree")["answer"], "photo")

    def test_an_answered_question_is_gone_and_takes_no_time(self):
        g = hidden()
        before = g.busy["seeker"]
        g.ask("seeker", "radar", "1000"); g.ask("seeker", "photo", "tree")
        self.assertEqual(g.busy["seeker"], before)
        for kind, value in (("radar", "1000"), ("photo", "tree")):
            with self.assertRaisesRegex(Illegal, "has been answered"):
                g.ask("seeker", kind, value)
        left = g.status("seeker")["questions_left_and_cards_hider_draws"]
        self.assertEqual(left["radar"], {"500": 2, "2500": 2, "5000": 2, "10000": 2})
        self.assertNotIn("tree", left["photo"])

    def test_a_vetoed_question_pays_the_hider_more_each_time(self):
        g = hidden()
        g.hand = ["veto", "veto"]
        g.driver = lambda g: g.answer("hider", "veto") if "veto" in g.hand and g.pending["stage"] == "answer" else quiet(g)
        for n in (1, 2):
            self.assertIn("vetoed", g.ask("seeker", "radar", "2500")["answer"])
            self.assertEqual(g.status("seeker")["questions_left_and_cards_hider_draws"]["radar"]["2500"], 2*(n+1))
        self.assertFalse(any(e["type"] == "cards" for e in g.events))
        g.driver = quiet
        self.assertIn(g.ask("seeker", "radar", "2500")["answer"], ("yes", "no"))
        self.assertEqual([len(e["drawn"]) for e in g.events if e["type"] == "cards"], [2, 2, 2])

    def test_hand_holds_six(self):
        g = hidden()
        g.hand = ["bonus5"]*5
        g.driver = lambda g: g.answer("hider", "answer") if g.pending["stage"] == "answer" else g.cards("hider", g.pending["drawn"][0])
        g.ask("seeker", "radar", "500")
        self.assertEqual(len(g.hand), 6)
        with self.assertRaisesRegex(Illegal, "limit is 6"):
            g.ask("seeker", "radar", "1000")

    def test_none_is_an_answer_only_where_it_can_be_true(self):
        g = hidden()

        def driver(g):
            if g.pending["stage"] == "answer":
                if g.pending["event"]["value"] == "water":
                    with self.assertRaisesRegex(Illegal, "not looked at"):
                        g.answer("hider", "none")
                    page = 0
                    while page is not None:
                        page = g.look("hider", skip=page)["next_skip"]
                return g.answer("hider", "none", "no water here")
            quiet(g)
        g.driver = driver
        self.assertIn("no photo of that", g.ask("seeker", "photo", "water")["answer"])
        self.assertEqual(len(g.hand), 1)            # the hider still draws
        with self.assertRaisesRegex(Illegal, "every zone has"):
            g.ask("seeker", "photo", "tree")

    def test_from_a_fixed_spot_any_subject_can_be_out_of_sight(self):
        g = hidden()
        walk_to(g, g.zone)
        able = g._sendable_now()
        x, y = WORLD.streets.xy[g.target]
        self.assertTrue(3 <= len(able) and all(math.hypot(p["x"]-x, p["y"]-y) <= 100 for p in able.values()))

        def driver(g):
            if g.pending["stage"] == "answer":
                g.look("hider")
                return g.answer("hider", "none", "no tree from here")
            quiet(g)
        g.driver = driver
        self.assertIn("no photo of that", g.ask("seeker", "photo", "tree")["answer"])

    def test_the_frame_covers_three_quarters(self):
        g = hidden()

        def driver(g):
            if g.pending["stage"] == "answer":
                photo = next(iter(g._sendable_now()))
                with self.assertRaisesRegex(Illegal, "75 percent"):
                    g.send_photo("hider", photo, top=30)
                return g.send_photo("hider", photo, top=25)
            quiet(g)
        g.driver = driver
        g.ask("seeker", "photo", "road")

    def test_each_photo_can_be_sent_once(self):
        g = hidden()
        for what in PHOTOS:
            g.ask("seeker", "photo", what)
        sent = [e["photo"] for e in g.events if e.get("photo")]
        self.assertEqual(len(set(sent)), len(PHOTOS))

    def test_thermometer_needs_its_distance(self):
        g = hidden()
        g.start_thermometer("seeker")
        walk_to(g, g.zone)
        with self.assertRaisesRegex(Illegal, "3000 m"):
            g.ask("seeker", "thermometer", "3000")
        self.assertEqual(g.ask("seeker", "thermometer", "1000")["answer"], "warmer")


class NightTest(unittest.TestCase):
    def test_the_hunt_goes_on_in_the_morning(self):
        g = hidden()
        with self.assertRaisesRegex(Illegal, "Wait until 20:00"):
            g.wait("seeker", "20:30")
        g.wait("seeker", "19:58")
        with self.assertRaisesRegex(Illegal, "next morning"):
            walk_to(g, g.zone)
        g.wait("seeker", "20:00")
        g.ask("seeker", "radar", "1000")
        e = g.events[-2]
        self.assertEqual((e["type"], e["start"], e["end"]), ("ask", DAY+HUNT, DAY+HUNT))
        self.assertEqual(g.elapsed(e["end"]+300), DAY_LENGTH+300)
        first = g.departures("seeker")["departures"][0]
        self.assertLess(first["departs"], "10:00")
        trip = WORLD.city.trips[int(first["trip"][1:])][2]
        here = {WORLD.stop_spot[c[0]] for c in trip}
        self.assertIn(g.at["seeker"], here)
        g.ride("seeker", first["trip"], f"S{next(c[0] for c in reversed(trip) if c[4])}")
        self.assertGreater(g.busy["seeker"], DAY+HUNT)

    def test_thinking_past_the_evening_runs_into_the_morning(self):
        g = hidden()
        g.wait("seeker", "19:59")
        g.now["seeker"] = g.busy["seeker"]
        g.leave("seeker")
        g.timer.t += 180
        g.enter("seeker")
        self.assertEqual(g.now["seeker"], DAY+HUNT+120)

    def test_clock_conversion(self):
        g = hidden()
        for s in (1, 500, DAY_LENGTH, DAY_LENGTH+1, 2*DAY_LENGTH+9):
            self.assertEqual(g.elapsed(g.at_elapsed(s)), s)
        self.assertEqual(g.at_elapsed(DAY_LENGTH), DAY_END)

    def test_doing_nothing_loses_the_last_round(self):
        d = Duel(WORLD, game=ZoneRound, timer=Clock())
        g = d.rounds[0]
        g.walk("hider", f"S{near(g)}"); g.lock_in("hider"); g.driver = quiet
        g.wait("seeker", "20:00"); g.wait("seeker", "10:00")
        walk_to(g, g.zone); walk_to(g, g.target)
        self.assertEqual(g.reason, "caught")
        self.assertGreater(d.total("A"), 12*3600)       # a day and a morning, with no ceiling
        d.advance()
        g = d.rounds[1]
        g.walk("hider", f"S{near(g)}"); g.lock_in("hider"); g.driver = quiet
        g.wait("seeker", "20:00"); g.wait("seeker", "20:00")
        self.assertEqual((g.phase, g.reason, d.winner()), ("over", "outlasted", "B"))
        self.assertEqual(d.rounds[0].hub, d.rounds[1].hub)
        self.assertNotEqual(g.hub, Duel(WORLD, seed="another", game=ZoneRound).rounds[0].hub)
        saved = json.loads(json.dumps(d.result()))
        replay(WORLD, saved)

    def test_bonus_cards_always_count_when_found(self):
        g = hidden()
        g.hand = ["bonus15"]*4
        g.wait("seeker", "20:00"); g.wait("seeker", "10:00")
        walk_to(g, g.zone); walk_to(g, g.target)
        r = g.result()
        self.assertEqual((r["reason"], r["score_seconds"]-r["hunt_seconds"]), ("caught", 3600))


class ServerTest(unittest.TestCase):
    def test_a_whole_round_between_two_clients(self):
        d = Duel(WORLD, seed="s", game=ZoneRound)
        s = serve(d, poll=5)
        self.addCleanup(s.close)

        def use(player, name, **args):
            return json.loads(s.call(player, name, args)["content"][0]["text"])
        seen = []

        def hide():
            use("A", "wait_for_turn")
            use("A", "walk", to=f"S{near(d.rounds[0])}", why="w")
            use("A", "lock_in", why="w")
            while True:
                out = use("A", "wait_for_turn")
                if out.get("rounds_ended"):
                    return
                seen.append(out.get("stage"))
                if out.get("stage") == "spot":
                    for q in gallery(WORLD, d.rounds[0].zone):
                        if "error" not in use("A", "take_spot", to=f"{q['x']},{q['y']}", why="w"):
                            break
                elif out.get("stage") == "answer" and out["question"] == "photo":
                    use("A", "send_photo", photo=use("A", "look")["shown"][0]["photo"], why="w")
                elif out.get("stage") == "answer":
                    use("A", "answer", choice="answer", why="w")
                elif out.get("stage") == "cards":
                    use("A", "cards", keep="none", why="w")
        t = threading.Thread(target=hide, daemon=True); t.start()
        self.assertEqual(use("B", "wait_for_turn")["phase"], "hunt")
        self.assertEqual(use("B", "status")["questions_left_and_cards_hider_draws"]["radar"], {str(r): 2 for r in RADARS})
        self.assertEqual(use("B", "ask", kind="photo", value="home", why="w")["answer"], "photo")
        self.assertIn("arrive", use("B", "walk", to=f"S{near(d.rounds[0])}", why="w"))
        spot = WORLD.streets.xy[d.rounds[0].target]
        self.assertIn("caught", use("B", "walk", to=f"{spot[0]},{spot[1]}", why="w").get("result", ""))
        t.join(10)
        self.assertIn("spot", seen)
        self.assertEqual(s.calls[0]["error"], None)

    def test_briefing_names_every_tool_and_question(self):
        text = brief(Duel(WORLD, game=ZoneRound))
        for t in TOOLS:
            self.assertIn(f"- {t['name']}(", text)
        for name in PHOTOS:
            self.assertIn(f"    {name}: ", text)
        for word in ("should", "strategy", "tip"):
            self.assertNotIn(f" {word} ", text)


if __name__ == "__main__":
    unittest.main()
