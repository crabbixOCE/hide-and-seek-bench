import json
import tempfile
import unittest
from pathlib import Path

from experiments.open.results import games, next_name


class ResultTest(unittest.TestCase):
    def test_first_clean_attempt_even_if_timeout(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)

            def save(name, reason, hider=0, seeker=0, tools=None, missed=0):
                folder = root / "matches" / name
                folder.mkdir(parents=True)
                (folder / "game.json").write_text("{}")
                (folder / "summary.json").write_text(json.dumps({
                    "seeker": "model", "reason": reason,
                    "missed_decisions": missed,
                    "exit_codes": {"hider": hider, "seeker": seeker},
                    "foreign_tools": {"hider": [], "seeker": tools or []},
                }))

            save("p1-a", "caught", hider=1)
            save("p1-a-r2", "seeker stopped", seeker=1)
            save("p1-a-r3", "caught", tools=["shell"])
            self.assertEqual(list(games("p1", root)), [])
            (root / "logs" / "p1-a-r4").mkdir(parents=True)
            self.assertEqual(next_name("p1-a", root), "p1-a-r5")
            save("p1-a-r5", "caught", missed=1)
            save("p1-a-r6", "timeout")
            save("p1-a-r10", "caught")
            save("p1-b", "seeker stopped")
            save("p10-a", "caught")
            self.assertEqual([n for n, _ in games("p1", root)], ["p1-a-r6", "p1-b"])
