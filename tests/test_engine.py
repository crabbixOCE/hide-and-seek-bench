import random
import unittest

from test_game import game


class HiderEconomyTest(unittest.TestCase):
    def test_questions_earn_resources_and_cards_without_seed_correlation(self):
        first = game(target="E")
        second = game(target="D")
        self.assertEqual(first.hider_observation()["hand"], ["supply", "detour", "interference"])
        self.assertEqual(first.hider_observation()["hand"], second.hider_observation()["hand"])
        first.step({"type": "ask_radius", "radius_m": 500})
        hidden = first.hider_observation()
        self.assertEqual(hidden["hider_resources"], 1)
        self.assertEqual(hidden["hand"], ["supply", "detour", "interference", "congestion"])
        self.assertEqual(first.last_event["hider_action"], {"type": "pass"})
        self.assertEqual(first.last_event["hider_resources_earned"], 1)
        first.step({"type": "pass"}, {"type": "play", "card": "supply", "message": "stock up"})
        self.assertEqual(first.hider_resources, 3)
        self.assertEqual(first.last_event["hider_action"]["message"], "stock up")

    def test_new_detour_does_not_change_the_selected_move_and_can_be_cleared(self):
        g = game(target="E")
        g.step({"type": "ask_radius", "radius_m": 500}, {"type": "play", "card": "supply"})
        g.step({"type": "pass"})
        move = {"type": "move", "seeker": 0, "to": "C"}
        curse = {"type": "play", "card": "detour", "seeker": 0}
        self.assertIn(move, g.observation()["legal_actions"])
        self.assertIn(curse, g.hider_observation()["legal_actions"])
        g.step(move, curse)
        self.assertEqual(g.last_event["seconds"], 10)
        self.assertEqual(g.last_event["hider_effect"], "armed")
        self.assertTrue(g.observation()["curses"]["seekers"][0]["detour"])
        g.step({"type": "pass"})
        self.assertIn({"type": "clear_curse", "curse": "detour"}, g.legal_actions())
        g.step({"type": "clear_curse", "curse": "detour"})
        self.assertEqual(g.last_event["seconds"], 90)
        self.assertFalse(g.curses[0]["detour"])

    def test_detour_and_interference_apply_once(self):
        g = game(target="E")
        g.step({"type": "ask_radius", "radius_m": 500}, {"type": "play", "card": "supply"})
        g.step({"type": "pass"}, {"type": "play", "card": "detour", "seeker": 0})
        g.step({"type": "move", "seeker": 0, "to": "C"})
        self.assertEqual(g.last_event["seconds"], 190)
        self.assertEqual(g.last_event["modifiers"], [{"type": "detour", "seconds": 180}])
        self.assertFalse(g.curses[0]["detour"])

        g = game(target="E")
        g.step({"type": "ask_radius", "radius_m": 500}, {"type": "play", "card": "supply"})
        g.step({"type": "pass"}, {"type": "play", "card": "interference", "seeker": 0})
        g.step({"type": "ask_environment", "feature": "transit"})
        self.assertEqual(g.last_event["seconds"], 190)
        self.assertEqual(g.last_event["answer"], True)
        self.assertIn("E", g.candidates)
        self.assertFalse(g.curses[0]["interference"])

    def test_congestion_is_shared_and_can_be_cleared_by_either_seeker(self):
        g = game(target="E")
        g.step({"type": "ask_radius", "radius_m": 500}, {"type": "play", "card": "supply"})
        g.step({"type": "move", "seeker": 1, "to": "D"}, {"type": "play", "card": "congestion"})
        self.assertEqual(g.last_event["seconds"], 10)
        self.assertEqual(g.congestion_moves, 2)
        g.step({"type": "move", "seeker": 0, "to": "C"})
        self.assertEqual(g.last_event["seconds"], 100)
        self.assertEqual(g.congestion_moves, 1)
        g.step({"type": "clear_curse", "curse": "congestion"})
        self.assertEqual(g.last_event["seconds"], 90)
        self.assertEqual(g.congestion_moves, 0)

    def test_ward_requires_an_extra_clear_and_can_fizzle(self):
        g = game(target="E")
        g.step({"type": "ask_radius", "radius_m": 500}, {"type": "play", "card": "supply"})
        g.step({"type": "pass"}, {"type": "play", "card": "detour", "seeker": 0})
        g.step({"type": "ask_environment", "feature": "transit"})
        self.assertIn("ward", g.hider_observation()["hand"])
        g.step({"type": "pass"}, {"type": "play", "card": "ward", "seeker": 0})
        g.step({"type": "clear_curse", "curse": "detour"})
        self.assertEqual(g.last_event["cleared"], "ward")
        self.assertTrue(g.curses[0]["detour"])
        g.step({"type": "pass"})
        g.step({"type": "clear_curse", "curse": "detour"})
        self.assertEqual(g.last_event["cleared"], "detour")
        self.assertFalse(g.curses[0]["detour"])

        g = game(target="E")
        g.step({"type": "ask_radius", "radius_m": 500}, {"type": "play", "card": "supply"})
        g.step({"type": "pass"}, {"type": "play", "card": "detour", "seeker": 0})
        g.step({"type": "ask_environment", "feature": "transit"})
        g.step({"type": "pass"})
        g.step({"type": "clear_curse", "curse": "detour"}, {"type": "play", "card": "ward", "seeker": 0})
        self.assertEqual(g.last_event["hider_effect"], "fizzled")
        self.assertFalse(g.curses[0]["ward"])

    def test_recon_and_hand_limit(self):
        g = game(target="E")
        g.step({"type": "ask_radius", "radius_m": 500})
        g.step({"type": "ask_match", "attribute": "area"}, {"type": "play", "card": "supply"})
        g.step({"type": "ask_environment", "feature": "transit"},
               {"type": "play", "card": "detour", "seeker": 1})
        self.assertEqual(g.hider_observation()["hand"], ["interference", "congestion", "ward", "recon"])
        g.step({"type": "pass"}, {"type": "play", "card": "recon"})
        self.assertEqual(g.hider_observation()["hand"], ["interference", "congestion", "ward", "detour"])
        self.assertEqual(g.hider_resources, 2)

    def test_full_episode_replays_hider_effects_and_evidence(self):
        g = game(target="E")
        g.step({"type": "ask_match", "attribute": "area"}, {"type": "play", "card": "supply"})
        g.step({"type": "move", "seeker": 1, "to": "D"}, {"type": "play", "card": "detour", "seeker": 0})
        g.step({"type": "clear_curse", "curse": "detour"})
        g.step({"type": "wait", "seconds": 60})
        g.step({"type": "move", "seeker": 0, "to": "E"})
        result = g.result()
        replay = game(target="E")
        for event in result["events"]:
            replay.step(event["action"], event["hider_action"])
            self.assertEqual(replay.events[-1], event)
        self.assertEqual(replay.result(), result)
        self.assertEqual(result["hider_cards_played"], 2)
        self.assertEqual(result["hider_resources_earned"], 1)

    def test_varied_legal_plays_preserve_the_target_and_replay(self):
        rng = random.Random(718)
        for _ in range(30):
            target = rng.choice(["C", "D", "E", "F"])
            g = game(target=target)
            while not g.done:
                action = rng.choice(g.observation()["legal_actions"])
                hider_action = rng.choice(g.hider_observation()["legal_actions"])
                g.step(action, hider_action)
                self.assertIn(target, g.candidates)
                self.assertLessEqual(len(g.hider_observation()["hand"]), 4)
                self.assertLessEqual(g.hider_resources, 6)
            replay = game(target=target)
            for event in g.result()["events"]:
                replay.step(event["action"], event["hider_action"])
                self.assertEqual(replay.events[-1], event)
            self.assertEqual(replay.result(), g.result())


if __name__ == "__main__":
    unittest.main()
