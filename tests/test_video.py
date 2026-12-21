import importlib.util
import json
import tempfile
import unittest
from pathlib import Path

from transit_seek.video import FPS, Replay, read

ROOT = Path(__file__).resolve().parents[1]
HELSINKI = ROOT / "datasets/second_city.json"
TRACE = ROOT / "experiments/solo/helsinki/smoke.json"
AUCKLAND = ROOT / "datasets/auckland_isthmus_2026-12-18.json"


class VideoTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.replay = Replay(HELSINKI, TRACE, read(ROOT / "configs/video_helsinki.json"))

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
