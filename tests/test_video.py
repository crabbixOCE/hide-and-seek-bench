import importlib.util
import json
import tempfile
import unittest
from pathlib import Path

from transit_seek.video import FPS, Replay, clock, read

ROOT = Path(__file__).resolve().parents[1]
HELSINKI = ROOT / "datasets/second_city.json"
TRACE = ROOT / "experiments/solo/helsinki/smoke.json"
AUCKLAND = ROOT / "datasets/auckland_isthmus_2026-12-18.json"


class VideoTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.replay = Replay(HELSINKI, TRACE, read(ROOT / "configs/video_helsinki.json"))

        config = {
            "trace": "experiments/nine_hour/game-1.json",
            "events": {"1": {"title": "For a different match"}},
            "landmarks": {"s_ced2bf6bead3ff37": "Queens Arcade"},
        }
        cls.showcase = Replay(AUCKLAND, ROOT / "experiments/nine_hour/game-3.json", config)

    def test_showcase_matches_archive(self):
        r = self.showcase
        summary = read(ROOT / "experiments/nine_hour/summary.json")
        self.assertEqual(r.net.fingerprint, summary["graph_sha256"])
        self.assertNotIn("events", r.config)
        self.assertEqual(r.stats["initial"], 1760)
        self.assertEqual(
            [len(t.after.candidates) for t in r.turns if "answer" in t.event],
            [946, 766, 463, 213, 122, 115, 103, 68, 59, 34, 9, 3, 1],
        )
        self.assertEqual(sum("card" in t.event["hider_action"] for t in r.turns), 14)
        self.assertEqual(r.stats["identified_s"], 16460)
        self.assertEqual(r.stats["post_id_s"], 15050)
        self.assertEqual(clock(r.schedule["start_time_seconds"] + r.stats["elapsed_s"]), "16:45:10")
        self.assertTrue(r.turns[-1].event["captured"])
        self.assertTrue(set(r.config["landmarks"]).issubset(r.net.nodes))

    def test_hand_curses_and_cooldowns(self):
        turns = self.showcase.turns
        self.assertEqual(turns[0].draws, ("congestion",))
        self.assertEqual(turns[0].after.resources, 3)
        self.assertEqual(turns[1].before.cooldowns, {"ask_environment"})
        self.assertEqual(turns[1].after.curses, (("interference",), ()))
        self.assertEqual(turns[2].after.curses, ((), ("detour",)))
        self.assertEqual(turns[5].after.curses, ((), ()))  # ward fizzled
        self.assertEqual(turns[33].after.congestion, 2)
        self.assertEqual(turns[34].after.congestion, 0)
        self.assertEqual(turns[-1].after.hand, ("congestion", "congestion", "ward"))

    def test_compressed_scenes(self):
        r = Replay(
            AUCKLAND,
            ROOT / "experiments/nine_hour/game-3.json",
            {"duration": 60, "intro": 8, "outro": 5.5, "events": {"56": {"through": 88, "dwell": 2}}},
        )
        self.assertEqual(r.frames, 60 * FPS)
        self.assertEqual((r.cuts[0], r.cuts[-1]), (8 * FPS, r.frames - 165))
        self.assertEqual(len(r.cuts), 154)
        for i, (start, end) in enumerate(zip(r.cuts, r.cuts[1:])):
            self.assertLess(start, end)
            self.assertEqual(r.locate(end - 1), (i, 1))
        self.assertEqual(r.scenes[55], (55, 88))
        self.assertEqual(r.cuts[88] - r.cuts[55], 2 * FPS)
        self.assertEqual(r.scene(r.cuts[55], 55)[1], 0)
        self.assertEqual(r.scene(r.cuts[88] - 1, 87)[1], 1)

    @unittest.skipUnless(importlib.util.find_spec("PIL"), "video extra required")
    def test_frames_are_seekable(self):
        from transit_seek.video_render import Renderer

        for r in (self.showcase, self.replay):
            renderer = Renderer(r)
            poster = renderer.poster()
            frames = [r.frames - 1, r.cuts[-2], r.cuts[1], r.cuts[0], 0]
            frames.extend(r.cuts[j + 1] - 1 for j, t in enumerate(r.turns) if "answer" in t.event)
            for frame in frames:
                image = renderer.frame(frame)
                self.assertEqual(image.size, (1280, 720))
                self.assertEqual(image.mode, "RGB")
            self.assertEqual(poster.tobytes(), renderer.poster().tobytes())

    def test_cuts_and_actual_draws(self):
        r = self.replay
        self.assertEqual(r.frames, 60 * FPS)
        self.assertEqual(r.locate(0), (-1, 0))
        self.assertEqual(r.locate(r.frames - 1), (19, 1))
        self.assertEqual(r.cuts[1] - r.cuts[0], 96)
        for i, (a, b) in enumerate(zip(r.cuts, r.cuts[1:])):
            self.assertEqual(r.locate(a), (i, 0))
            self.assertEqual(r.locate(b - 1), (i, 1))
        self.assertEqual([len(t.after.candidates) for t in r.turns[:4]], [157, 54, 31, 20])
        self.assertEqual(r.turns[1].draws, ("ward", "recon"))  # third draw hits hand limit
        self.assertEqual(r.turns[-1].after.bonus, 3960)
        self.assertEqual(r.stats["oracle_s"], 396)
        self.assertEqual(r.stats["post_id_s"], 696)

    def test_transit_clock(self):
        turn = self.replay.turns[-2]
        self.assertEqual((turn.wait, turn.penalty), (216, 90))
        self.assertEqual(turn.progress(0), (5544, 0))
        self.assertEqual(turn.progress(0.17), (5760, 0))
        self.assertEqual(turn.progress(0.68), (5820, 1))
        self.assertEqual(turn.progress(1), (5910, 1))
        for turn in self.replay.turns:
            seconds = [turn.progress(n / 100)[0] for n in range(101)]
            self.assertEqual(seconds, sorted(seconds))
            self.assertEqual(seconds[-1], turn.after.seconds)

    def test_tampering_rejected(self):
        data = read(TRACE)
        data["episodes"][0]["events"][1]["answer"] = "south"
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "bad.json"
            path.write_text(json.dumps(data))
            with self.assertRaisesRegex(ValueError, "mismatch"):
                Replay(HELSINKI, path)

    def test_auckland_standalone_timeout(self):
        r = Replay(AUCKLAND, ROOT / "experiments/solo/auckland/gpt-6.3-astra/trace.json")
        self.assertEqual(r.city, "Auckland")
        self.assertEqual(r.stats["initial"], 12)
        self.assertFalse(r.stats["captured"])
        self.assertTrue(r.turns[-1].event["denied"])
        self.assertIsNone(r.stats["identified_s"])
        if importlib.util.find_spec("PIL"):
            from transit_seek.video_render import Renderer

            renderer = Renderer(r)
            for frame in (r.cuts[0], r.frames - 1):
                image = renderer.frame(frame)
                self.assertEqual(image.size, (1280, 720))
                self.assertEqual(image.mode, "RGB")

    def test_archived_two_seeker_game(self):
        r = Replay(AUCKLAND, ROOT / "experiments/nine_hour/game-1.json")
        self.assertFalse(r.solo)
        self.assertEqual(r.rules.time_budget_seconds, 32400)
        self.assertEqual(len(r.turns[0].before.positions), 2)
        self.assertNotIn("banked_s", r.stats)
