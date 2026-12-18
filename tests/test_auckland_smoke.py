import json
import unittest
from pathlib import Path

from experiments.auckland_smoke.summarize import summarize_trace
from transit_seek.game import Network, Rules
from transit_seek.runner import run_benchmark


ROOT = Path(__file__).resolve().parent.parent


class AucklandSmokeTest(unittest.TestCase):
    def test_published_builtin_summaries_reproduce_on_the_committed_graph(self):
        published = json.loads((ROOT / "experiments/auckland_smoke/results.json").read_text())
        network = Network(json.loads((ROOT / published["graph"]).read_text()))
        self.assertEqual(published["format"], "transit-seek-smoke-summary-v2")
        self.assertEqual(network.fingerprint, published["graph_sha256"])
        self.assertEqual(published["builtin_seeds"], [1, 2, 3, 4, 5])
        rules = Rules(**published["rules"])
        for policy in ("info", "search"):
            with self.subTest(policy=policy):
                report = run_benchmark(network, published["builtin_seeds"], rules, policy=policy)
                self.assertEqual(summarize_trace(network, report), published["results"][policy])


if __name__ == "__main__":
    unittest.main()
