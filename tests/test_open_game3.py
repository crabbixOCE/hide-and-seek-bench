import io, json, math, threading, unittest
from pathlib import Path

from PIL import Image

from transit_seek.city import City
from transit_seek.open_game import Illegal
from transit_seek.open_game3 import DAY_END, HUNT, START, Duel, StreetRound, World, replay
from transit_seek.open_server3 import DuelServer, TOOLS, brief
from transit_seek.photos import Unavailable
from transit_seek.streets import Streets

DATA = Path(__file__).resolve().parents[1] / "datasets"


class FakePhotos:
    def __init__(self, streets):
        self.streets = streets

    def near(self, lat, lon, metres):
        assert metres <= 500                # as the real service insists
        x, y = self.streets.project(lat, lon)
        out = []
        for n, dx in enumerate((3, 30, 80, 120, 150, 450)):
            a, b = self.streets.latlon(x+dx, y)
            out.append({"id": f"K{n}", "lat": a, "lon": b, "url": str(n), "faces": n*90, "taken": "2020"})
        return out

    def image(self, photo):
        out = io.BytesIO()
        Image.new("RGB", (400, 300), (int(photo["url"])*40, 80, 80)).save(out, "JPEG")
        return out.getvalue()


class Clock:
    t = 0.0

    def __call__(self):
        return self.t


def setUpModule():
    global WORLD
    streets = Streets.load(DATA / "auckland_streets.json.gz")
    WORLD = World(City.load(DATA / "auckland_city.json.gz"), streets, FakePhotos(streets))


def quiet(g):
    """A hider that sends the first photo and keeps nothing."""
    if g.pending["stage"] == "answer" and g.pending["event"]["kind"] == "photo":
        g.sent["K0"] = WORLD.photos_near(g.streets.xy[g.target], 100)[0]
        g._settle("send", "here", photo="K0", crop=[0, 0, 100, 100])
    elif g.pending["stage"] == "answer":
        g._settle("answer")
    else:
        g._deal(next((c for c in g.pending["drawn"]), "none") if len(g.hand) < 4 else "none", "none", None, "none", "")


def hidden(dx=900, dy=0, **options):
    g = StreetRound(WORLD, timer=Clock(), **options)
    x, y = g.streets.xy[g.hub_spot]
    g.walk("hider", f"{x+dx},{y+dy}")
    g.lock_in("hider")
    g.driver = quiet
    return g


class ClockTest(unittest.TestCase):
    def test_thinking_costs_time_but_not_while_travelling(self):
        g = hidden()
        g.leave("seeker")
        g.timer.t += 40
        g.enter("seeker")
        self.assertEqual(g.now["seeker"], HUNT+40)
        x, y = g.streets.xy[g.hub_spot]
        g.walk("seeker", f"{x-600},{y}")
        arrive = g.busy["seeker"]
        self.assertGreater(arrive, HUNT+40+300)
        g.leave("seeker")
        g.timer.t += 100                    # shorter than the walk, so it is free
        g.enter("seeker")
        self.assertLess(g.now["seeker"], arrive)
        g.wait("seeker", "09:59")
        self.assertEqual(g.events[-1]["start"], arrive)
        g.leave("seeker")
        g.timer.t += 3600
        g.enter("seeker")
        with self.assertRaises(Illegal):
            g.wait("seeker", "10:00")       # thinking ran past it

    def test_a_bus_missed_while_thinking_is_missed(self):
        g = hidden()
        first = g.departures("seeker")["departures"][0]
        g.leave("seeker")
        g.timer.t += 3600
        g.enter("seeker")
        calls = WORLD.city.trips[int(first["trip"][1:])][2]
        with self.assertRaisesRegex(Illegal, "at or after 10:00"):
            g.ride("seeker", first["trip"], f"S{calls[-1][0]}")

    def test_hider_out_of_time_ends_up_somewhere_allowed(self):
        g = StreetRound(WORLD, timer=Clock())
        g.leave("hider")
        g.timer.t += 3601
        g.enter("hider")                    # still at the start, which is not allowed
        self.assertEqual(g.phase, "hunt")
        self.assertTrue(g.events[-1]["moved"])
        self.assertTrue(500 <= math.dist(g.streets.xy[g.target], g.streets.xy[g.hub_spot]) < 1500)
        g = StreetRound(WORLD, timer=Clock())
        x, y = g.streets.xy[g.hub_spot]
        g.walk("hider", f"{x+900},{y}")
        stood = g.at["hider"]
        g.leave("hider")
        g.timer.t += 3601
        g.enter("hider")
        self.assertEqual(g.target, stood)

    def test_a_shop_name_cannot_be_looked_up_across_the_city(self):
        g = hidden()
        n, (name, _, x, y) = next((i, p) for i, p in enumerate(WORLD.places) if p[1] == "shop=laundry")
        self.assertEqual([p for p in g.find_places("seeker", name)["places"] if p["kind"].startswith("shop")], [])
        self.assertIn(f"P{n}", [p["id"] for p in g.find_places("seeker", name, near=f"{x},{y}", within_m=9000)["places"]])
        far = g.find_places("seeker", kind="shop", near=f"{x},{y}", within_m=9000, limit=60)["places"]
        self.assertLessEqual(max(p["metres"] for p in far), 500)
        self.assertTrue(g.find_places("seeker", "Queen Street")["places"])

    def test_one_lost_picture_does_not_hide_the_others(self):
        g = hidden()
        real = WORLD.photos.image

        def flaky(photo):
            if photo["id"] == "K1":
                raise Unavailable("no")
            return real(photo)
        WORLD.photos.image = flaky
        try:
            seen = g.look("hider")
        finally:
            del WORLD.photos.image
        self.assertEqual((len(seen["images"]), len(seen["shown"]), seen["could_not_load"]), (2, 2, ["K1"]))

    def test_round_ends_when_thinking_runs_out_the_day(self):
        g = hidden()
        g.leave("seeker")
        g.timer.t += DAY_END-HUNT+5
        g.enter("seeker")
        self.assertEqual((g.phase, g.reason, g.result()["hunt_seconds"]), ("over", "day ended", DAY_END-HUNT))


class PlayTest(unittest.TestCase):
    def test_hiding_needs_distance_and_a_photo(self):
        g = StreetRound(WORLD, timer=Clock())
        with self.assertRaisesRegex(Illegal, "at least"):
            g.lock_in("hider")
        x, y = g.streets.xy[g.hub_spot]
        g.walk("hider", f"{x+900},{y}")
        near, g.world = g.world.photos_near, type("W", (), {**vars(WORLD), "photos_near": lambda *_: []})()
        with self.assertRaisesRegex(Illegal, "street photos within"):
            g.lock_in("hider")

    def test_walking_past_catches_and_stops_there(self):
        g = hidden()
        tx, ty = g.streets.xy[g.target]
        hx, hy = g.streets.xy[g.hub_spot]
        out = g.walk("seeker", f"{tx},{ty}")
        self.assertIn("caught", out["result"])
        self.assertEqual(g.reason, "caught")
        self.assertLess(g.result()["hunt_seconds"], 3600)

    def test_exact_questions_share_a_rising_price_and_photos_do_not(self):
        g = hidden()
        self.assertEqual(g.ask("seeker", "radar", "5000")["answer"], "yes")
        self.assertEqual((g.price("radar"), g.price("thermometer"), g.price("photo")), (600, 600, 300))
        g.start_thermometer("seeker")
        with self.assertRaises(Illegal):
            g.ask("seeker", "thermometer")
        tx, ty = g.streets.xy[g.target]
        hx, hy = g.streets.xy[g.hub_spot]
        g.walk("seeker", f"{(tx+hx)/2},{(ty+hy)/2}")
        self.assertEqual(g.ask("seeker", "thermometer")["answer"], "warmer")
        out = g.ask("seeker", "photo", "the sky")
        self.assertEqual(out["answer"], "photo")
        self.assertEqual(Image.open(io.BytesIO(out["images"][0])).size, (768, 576))
        self.assertNotIn("K0", json.dumps({k: v for k, v in out.items() if k != "images"}))

    def test_the_hider_cannot_answer_a_photo_request_in_words(self):
        g = hidden()
        said = []

        def driver(g):
            for choice in ("cannot", "answer", "veto"):
                with self.assertRaises(Illegal) as e:
                    g.answer("hider", choice)
                said.append(str(e.exception))
            quiet(g)
            if g.pending:
                quiet(g)
        g.driver = driver
        self.assertEqual(g.ask("seeker", "photo", "a volcano")["answer"], "photo")
        self.assertEqual(said, ["call send_photo, or answer with veto"]*2+["you hold no veto"])

    def test_a_photo_can_be_sent_once_until_all_are_used(self):
        g, sent = hidden(), []

        def driver(g):
            if g.pending["stage"] == "cards":
                return g.cards("hider")
            g.look("hider")
            photos = [f"K{n}" for n in range(5)]
            for photo in sent[-1:]+photos:
                try:
                    g.send_photo("hider", photo)
                    return sent.append(photo)
                except Illegal as e:
                    self.assertIn("already", str(e))
        g.driver = driver
        for _ in range(6):
            g.ask("seeker", "photo", "a tree")
        self.assertEqual(sorted(sent[:5]), ["K0", "K1", "K2", "K3", "K4"])
        self.assertEqual(sent[5], sent[4])          # all used, so repeats are allowed

    def test_a_photo_that_never_loads_is_not_counted(self):
        from tempfile import TemporaryDirectory
        from unittest.mock import patch
        from transit_seek.photos import KartaView
        row = {"id": 1, "lat": 0, "lng": 0, "imageLthUrl": "u", "heading": None, "shotDate": None, "autoImgProcessingResult": "BLURRED",
               "visibility": "public", "projection": "PLANE"}

        def get(self, url, suffix, tries=4):
            if suffix == ".jpg":
                raise Unavailable("no")
            return json.dumps({"result": {"data": [row]}})
        with TemporaryDirectory() as folder, patch.object(KartaView, "_get", get):
            k = KartaView(folder)
            photo, = k.near(0, 0, 100)
            with self.assertRaises(Unavailable):
                k.image(photo)
            self.assertEqual(k.near(0, 0, 100), [])

    def test_bonuses_cannot_push_a_score_past_the_day(self):
        g = hidden()
        g.hand = ["bonus15"]
        g.wait("seeker", "23:59")
        r = g.result()
        self.assertEqual((r["reason"], r["bonus_seconds"], r["score_seconds"]), ("day ended", 900, DAY_END-HUNT))

    def test_no_reply_at_all_is_marked_as_missed(self):
        g = hidden()
        g.driver, g.hider_live = None, False
        self.assertEqual(g.ask("seeker", "photo", "a tree")["answer"], "No photo came back.")
        self.assertTrue(g.events[-1]["auto"])
        self.assertEqual(g.hand, [])


class DuelTest(unittest.TestCase):
    def round(self, g, dx, dawdle=0):
        x, y = g.streets.xy[g.hub_spot]
        g.walk("hider", f"{x+dx},{y}")
        g.lock_in("hider")
        g.driver = quiet
        g.ask("seeker", "photo", "a street sign", "why")
        g.ask("seeker", "radar", "700")
        g.start_thermometer("seeker")
        if dawdle:
            g.wait("seeker", dawdle)
        if g.phase == "hunt":
            g.walk("seeker", ",".join(map(str, g.streets.xy[g.target])))

    def test_longer_hide_wins_and_last_round_stops_early(self):
        d = Duel(WORLD, seed="t", timer=Clock())
        self.round(d.rounds[0], 900)
        d.advance()
        self.assertEqual((d.role("A"), d.role("B")), ("seeker", "hider"))
        need = d.rounds[1].must_last
        self.assertEqual(need, d.total("A")+1)
        self.round(d.rounds[1], 700, "12:00")
        self.assertEqual((d.rounds[1].reason, d.over, d.winner()), ("outlasted", True, "B"))
        saved = json.loads(json.dumps(d.result()))
        replay(WORLD, saved)
        saved["rounds"][0]["events"][3]["answer"] = "no such"
        with self.assertRaises(ValueError):
            replay(WORLD, saved)

    def test_two_players_over_the_server(self):
        d = Duel(WORLD, seed="s")
        s = DuelServer(d, poll=5)
        self.addCleanup(s.close)

        def use(player, name, **args):
            r = s.call(player, name, args)
            return json.loads(r["content"][0]["text"]), len(r["content"])-1

        def hide():
            out, _ = use("A", "wait_for_turn")
            self.assertEqual(out["you_are"], "hider")
            x, y = d.world.streets.xy[d.rounds[0].hub_spot]
            use("A", "walk", to=f"{x+900},{y}", why="w")
            use("A", "lock_in", why="w")
            while True:
                out, _ = use("A", "wait_for_turn")
                if out.get("rounds_ended"):
                    return seen.append(out)
                if out.get("stage") == "answer" and out["question"] == "photo":
                    listed, pictures = use("A", "look")
                    self.assertEqual(pictures, 3)
                    use("A", "send_photo", photo=listed["shown"][0]["photo"], right=50, why="w")
                elif out.get("stage") == "answer":
                    use("A", "answer", choice="answer", why="w")
                elif out.get("stage") == "cards":
                    use("A", "cards", keep=out["drawn"][0], why="w")
        seen = []
        t = threading.Thread(target=hide, daemon=True); t.start()
        out, _ = use("B", "wait_for_turn")
        self.assertEqual((out["you_are"], out["phase"]), ("seeker", "hunt"))
        out, pictures = use("B", "ask", kind="photo", value="anything", why="w")
        self.assertEqual((out["answer"], pictures), ("photo", 1))
        out, _ = use("B", "ask", kind="radar", value="5000", why="w")
        self.assertEqual(out.get("answer"), "yes", out)
        spot = d.world.streets.xy[d.rounds[0].target]
        out, _ = use("B", "walk", to=f"{spot[0]},{spot[1]}", why="w")
        self.assertIn("caught", out["result"])
        self.assertEqual(out["your_role_now"], "hider")
        t.join(10)
        self.assertEqual(seen[0]["your_role_now"], "seeker")
        self.assertEqual(sum(c["error"] is not None for c in s.calls), 0, [c for c in s.calls if c["error"]])

    def test_briefing_names_every_tool_and_leaks_nothing_strategic(self):
        text = brief(Duel(WORLD))
        for t in TOOLS:
            self.assertIn(f"- {t['name']}(", text)
        for word in ("should", "strategy", "tip", "best"):
            self.assertNotIn(f" {word} ", text)


if __name__ == "__main__":
    unittest.main()
