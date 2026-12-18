import hashlib
import tempfile
import unittest
import zipfile
from datetime import date
from pathlib import Path

from transit_seek.gtfs import _time, build_graph, load_polygon

ROOT = Path(__file__).parent
FEED = ROOT / "fixtures" / "tiny_gtfs"
REGION = ROOT / "fixtures" / "tiny_region.geojson"


def sid(raw):
    return "s_" + hashlib.sha256(("public\0" + raw).encode()).hexdigest()[:16]


class GtfsTest(unittest.TestCase):
    def graph(self, **kwargs):
        return build_graph(FEED, date(2026, 12, 18), polygon=load_polygon(REGION), walk_radius_m=0, **kwargs)

    def test_real_order_calendars_midnight_and_clipping(self):
        graph = self.graph()
        self.assertEqual({n["id"] for n in graph["nodes"]}, {sid(s) for s in "ABCD"})
        edges = {(e["from"], e["to"]): e["seconds"] for e in graph["edges"]}
        self.assertEqual(len(edges), 8)
        self.assertEqual(edges[sid("A"), sid("B")], 300)
        self.assertEqual(edges[sid("A"), sid("D")], 240)  # 25:00 times, exception added
        self.assertNotIn((sid("C"), sid("A")), edges)  # X is outside, do not bridge it
        self.assertNotIn((sid("B"), sid("D")), edges)  # removed service
        self.assertEqual(graph["metadata"]["selected_stops"], 5)
        self.assertEqual(graph["metadata"]["served_stops"], 4)
        self.assertEqual(_time("25:12:03"), 90723)
        self.assertIsNone(_time("25:61:00"))
        with self.assertRaisesRegex(ValueError, "no active trips"):
            build_graph(FEED, date(2026, 12, 19), polygon=load_polygon(REGION), walk_radius_m=0)

    def test_zip_directory_and_salt_are_reproducible(self):
        expected = self.graph()
        self.assertEqual(expected, self.graph())
        with tempfile.TemporaryDirectory() as temp:
            zip_path = Path(temp) / "feed.zip"
            with zipfile.ZipFile(zip_path, "w") as z:
                for file in sorted(FEED.iterdir()):
                    z.write(file, file.name)
            actual = build_graph(zip_path, date(2026, 12, 18), polygon=load_polygon(REGION), walk_radius_m=0)
        self.assertEqual(actual["nodes"], expected["nodes"])
        self.assertEqual(actual["edges"], expected["edges"])
        changed = self.graph(id_salt="held-out")
        self.assertTrue({n["id"] for n in expected["nodes"]}.isdisjoint({n["id"] for n in changed["nodes"]}))

    def test_walk_transfers_are_bidirectional_and_exclude_unserved(self):
        graph = build_graph(FEED, date(2026, 12, 18), polygon=load_polygon(REGION), walk_radius_m=800)
        edges = {(e["from"], e["to"]): e for e in graph["edges"]}
        self.assertIn((sid("A"), sid("C")), edges)
        self.assertIn((sid("C"), sid("A")), edges)
        self.assertEqual(edges[sid("A"), sid("C")]["mode"], "walk")
        self.assertNotIn(sid("U"), {n["id"] for n in graph["nodes"]})


if __name__ == "__main__":
    unittest.main()
