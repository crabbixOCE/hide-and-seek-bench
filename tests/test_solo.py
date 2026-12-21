import json
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from test_game import network
from transit_seek.game import InvalidAction, Network, Rules
from transit_seek.metrics import measure
from transit_seek.solo import Solo, placement, replay
from harbor.transfer.tests.grade import grade


class SoloTests(unittest.TestCase):
    def test_single_seeker_and_early_travel(self):
        g = Solo(network(), 1, target="A")
        self.assertEqual(len(g.positions), 1)
        self.assertNotIn("ask_relative", [a["type"] for a in g.legal_actions()])
        with self.assertRaises(InvalidAction):
            g.play({"type": "ask_relative"})
        g.play({"type": "ask_radius", "radius_m": 500})
        self.assertGreater(len(g.candidates), 1)
        g.play({"type": "move", "seeker": 0, "to": "C"})
        self.assertEqual(g.active_seeker, 0)
        self.assertIn("ask_thermometer", [a["type"] for a in g.legal_actions()])
        self.assertTrue(
            all(a.get("seeker", 0) == 0 for a in g.hider_observation()["legal_actions"])
        )

    def test_scaling_and_nondischargeable_bank(self):
        for question, units in [
            ("ask_direction", 3),
            ("ask_match", 2),
            ("ask_environment", 1),
        ]:
            g = Solo(network(), 1, target="A")
            g.play(next(a for a in g.legal_actions() if a["type"] == question))
            self.assertEqual(g.last_event["hider_resources_earned"], units)
            self.assertEqual(g.bonus, 180 * units)
            g.play({"type": "pass"})
            clear = next(a for a in g.legal_actions() if a["type"] == "clear_curse")
            g.play(clear)
            self.assertEqual(g.bonus, 180 * units)

    def test_capture_and_metrics(self):
        g = Solo(network(), 2, target="C", prior=["C", "B"])
        g.play({"type": "ask_radius", "radius_m": 2000})
        self.assertEqual(g.candidates, {"C"})
        g.play({"type": "move", "seeker": 0, "to": "C"})
        result = g.result()
        self.assertEqual(result["survival_seconds"], 670)
        self.assertEqual(measure(g.network, result)["oracle_s"], 10)
        replay(g.network, result)
        result["banked_seconds"] = 0
        with self.assertRaises(ValueError):
            replay(g.network, result)

    def test_denied_action(self):
        g = Solo(network(), 2, Rules(120, 300, 5))
        g.play({"type": "ask_direction"})
        self.assertEqual(g.result()["survival_seconds"], 120)
        self.assertEqual(g.bonus, 0)

    def test_harbor_controls(self):
        with TemporaryDirectory() as d:
            path = Path(d) / "plan.json"
            self.assertEqual(grade(path), 0)
            path.write_text('{"clue":"radius","yes":["X","A","B"],"no":["Y","C","D"]}')
            self.assertEqual(grade(path), 1)
            path.write_text('{"clue":"route","yes":["A"],"no":[]}')
            self.assertEqual(grade(path), 0)

    def test_helsinki(self):
        base = Path(__file__).resolve().parents[1]
        net = Network(json.loads((base / "datasets/second_city.json").read_text()))
        episode = json.loads(
            (base / "experiments/solo/helsinki/smoke.json").read_text()
        )["episodes"][0]
        self.assertEqual(net.data["schedule"]["timezone"], "Europe/Helsinki")
        self.assertTrue(replay(net, episode).result()["captured"])
        self.assertNotIn(net.starts()[0], {placement(net, i, "deep") for i in range(5)})
