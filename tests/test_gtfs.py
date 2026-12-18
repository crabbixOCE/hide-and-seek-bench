import hashlib
import csv
import shutil
import tempfile
import unittest
import zipfile
from datetime import date
from pathlib import Path

from transit_seek.gtfs import Feed, _service_day_offsets, _time, build_graph, load_polygon
from transit_seek.timetable import travel_option, travel_seconds

ROOT = Path(__file__).parent
FEED = ROOT / "fixtures" / "tiny_gtfs"
REGION = ROOT / "fixtures" / "tiny_region.geojson"


def sid(raw):
    return "s_" + hashlib.sha256(("public\0" + raw).encode()).hexdigest()[:16]


class Network:
    """The small part of the engine's network interface used by timetables."""
    def __init__(self, graph):
        self.data = graph
        self.edges = {node["id"]: {} for node in graph["nodes"]}
        for edge in graph["edges"]:
            self.edges[edge["from"]][edge["to"]] = (edge["seconds"], edge["mode"])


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
        self.assertEqual(actual["schedule"], expected["schedule"])
        changed = self.graph(id_salt="held-out")
        self.assertTrue({n["id"] for n in expected["nodes"]}.isdisjoint({n["id"] for n in changed["nodes"]}))

    def test_walk_transfers_are_bidirectional_and_exclude_unserved(self):
        graph = build_graph(FEED, date(2026, 12, 18), polygon=load_polygon(REGION), walk_radius_m=800)
        edges = {(e["from"], e["to"]): e for e in graph["edges"]}
        self.assertIn((sid("A"), sid("C")), edges)
        self.assertIn((sid("C"), sid("A")), edges)
        self.assertEqual(edges[sid("A"), sid("C")]["mode"], "walk")
        self.assertNotIn(sid("U"), {n["id"] for n in graph["nodes"]})

    def test_wait_departure_boundary_and_overnight_service(self):
        graph = self.graph()
        network = Network(graph)
        self.assertEqual(graph["schedule"]["start_time_seconds"], 8 * 3600)
        self.assertEqual(travel_seconds(network, sid("A"), sid("B"), 0), 300)
        self.assertIsNone(travel_seconds(network, sid("A"), sid("B"), 1))
        # The added Friday service has a 25:00 departure on Saturday.
        self.assertEqual(travel_seconds(network, sid("A"), sid("D"), 17 * 3600), 240)
        self.assertIsNone(travel_seconds(network, sid("A"), sid("D"), 17 * 3600 + 1))
        self.assertIsNone(travel_seconds(network, sid("B"), sid("D"), 0))
        after_midnight = Network(self.graph(start_time_seconds=25 * 3600))
        self.assertEqual(travel_seconds(after_midnight, sid("A"), sid("D"), 0), 240)

    def test_walking_competes_with_transit_and_remains_available(self):
        graph = build_graph(FEED, date(2026, 12, 18), polygon=load_polygon(REGION), walk_radius_m=800)
        network = Network(graph)
        walk = next(e["walk_seconds"] for e in graph["edges"] if e["from"] == sid("A") and e["to"] == sid("B"))
        self.assertGreater(walk, 300)
        self.assertEqual(travel_option(network, sid("A"), sid("B"), 0), (300, "transit"))
        self.assertEqual(travel_option(network, sid("A"), sid("B"), 1), (walk, "walk"))
        self.assertEqual(travel_option(network, sid("B"), sid("A"), 0), (walk, "walk"))

    def test_later_departure_can_arrive_earlier_and_old_graphs_fall_back(self):
        graph = {"schedule": {"format": "transit-seek-timetable-v1", "start_time_seconds": 0},
                 "nodes": [{"id": "A"}, {"id": "B"}],
                 "edges": [{"from": "A", "to": "B", "seconds": 30, "mode": "transit",
                            "departures": [[0, 600], [60, 180], [180, 210]]}]}
        network = Network(graph)
        self.assertEqual(travel_seconds(network, "A", "B", 0), 180)
        self.assertEqual(travel_seconds(network, "A", "B", 60), 120)
        self.assertEqual(travel_seconds(network, "A", "B", 61), 149)
        self.assertIsNone(travel_seconds(network, "B", "A", 0))
        self.assertIsNone(travel_seconds(network, "A", "B", 181))
        del graph["schedule"]
        self.assertEqual(travel_option(network, "A", "B", 100), (30, "transit"))
        with self.assertRaises(ValueError):
            travel_seconds(network, "A", "B", -1)

    def test_invalid_schedule_cannot_create_a_negative_travel_time(self):
        graph = {"schedule": {"format": "transit-seek-timetable-v1", "start_time_seconds": 0},
                 "nodes": [{"id": "A"}, {"id": "B"}],
                 "edges": [{"from": "A", "to": "B", "seconds": 30, "mode": "transit",
                            "departures": [[60, 30]]}]}
        with self.assertRaisesRegex(ValueError, "invalid scheduled"):
            travel_seconds(Network(graph), "A", "B", 0)

    def test_context_is_derived_from_the_feed_or_labelled_grid(self):
        graph = self.graph()
        nodes = {node["id"]: node for node in graph["nodes"]}
        self.assertEqual(nodes[sid("A")]["routes"], ["Red Line"])
        self.assertIn("wheelchair boarding accessible", nodes[sid("A")]["amenities"])
        self.assertIn("wheelchair boarding inaccessible", nodes[sid("B")]["amenities"])
        self.assertFalse(any("wheelchair" in a for a in nodes[sid("C")]["amenities"]))
        self.assertTrue(nodes[sid("A")]["area"].startswith("2 km grid "))

    def test_adjacent_service_dates_are_applied_before_and_after_midnight(self):
        with tempfile.TemporaryDirectory() as temp:
            feed = Path(temp) / "feed"
            shutil.copytree(FEED, feed)
            with (feed / "calendar.txt").open("a") as f:
                f.write("THURSDAY,0,0,0,1,0,0,0,20261201,20261231\n")
                f.write("SATURDAY,0,0,0,0,0,1,0,20261201,20261231\n")
            with (feed / "trips.txt").open("a") as f:
                f.write("R,THURSDAY,PREV\nR,SATURDAY,NEXT\n")
            with (feed / "stop_times.txt").open("a") as f:
                f.write("PREV,25:05:00,25:05:00,A,1\nPREV,25:07:00,25:07:00,B,2\n")
                f.write("NEXT,00:03:00,00:03:00,A,1\nNEXT,00:05:00,00:05:00,B,2\n")
            graph = build_graph(feed, date(2026, 12, 18), polygon=load_polygon(REGION),
                                walk_radius_m=0, start_time_seconds=0)
        network = Network(graph)
        self.assertEqual(travel_seconds(network, sid("A"), sid("B"), 3600), 420)
        self.assertEqual(travel_seconds(network, sid("A"), sid("B"), 3900), 120)
        self.assertEqual(travel_seconds(network, sid("A"), sid("B"), 86400), 300)

    def test_adjacent_day_only_stops_are_not_in_the_selected_day_cohort(self):
        with tempfile.TemporaryDirectory() as temp:
            feed = Path(temp) / "feed"
            shutil.copytree(FEED, feed)
            with (feed / "calendar.txt").open("a") as f:
                f.write("SATURDAY,0,0,0,0,0,1,0,20261201,20261231\n")
            with (feed / "trips.txt").open("a") as f:
                f.write("R,SATURDAY,NEXT_ONLY\n")
            with (feed / "stop_times.txt").open("a") as f:
                f.write("NEXT_ONLY,00:03:00,00:03:00,A,1\n")
                f.write("NEXT_ONLY,00:05:00,00:05:00,U,2\n")
                f.write("NEXT_ONLY,00:07:00,00:07:00,A,3\n")
            graph = build_graph(feed, date(2026, 12, 18), polygon=load_polygon(REGION),
                                walk_radius_m=0, start_time_seconds=0)
        self.assertNotIn(sid("U"), {node["id"] for node in graph["nodes"]})
        self.assertFalse(any(sid("U") in (edge["from"], edge["to"]) for edge in graph["edges"]))
        self.assertEqual(graph["metadata"]["served_stops"], 4)

    def test_no_pickup_or_dropoff_and_frequency_templates_are_not_fabricated(self):
        with tempfile.TemporaryDirectory() as temp:
            feed = Path(temp) / "feed"
            shutil.copytree(FEED, feed)
            path = feed / "stop_times.txt"
            with path.open(newline="") as f:
                rows = list(csv.DictReader(f))
            for row in rows:
                row["pickup_type"] = "1" if row["trip_id"] == "T1" and row["stop_id"] == "A" and row["stop_sequence"] == "10" else "0"
                row["drop_off_type"] = "1" if row["trip_id"] == "T1" and row["stop_id"] == "C" else "0"
            with path.open("w", newline="") as f:
                writer = csv.DictWriter(f, fieldnames=list(rows[0]))
                writer.writeheader()
                writer.writerows(rows)
            graph = build_graph(feed, date(2026, 12, 18), polygon=load_polygon(REGION), walk_radius_m=0)
            edges = {(edge["from"], edge["to"]) for edge in graph["edges"]}
            self.assertNotIn((sid("A"), sid("B")), edges)
            self.assertNotIn((sid("B"), sid("C")), edges)
            (feed / "frequencies.txt").write_text("trip_id,start_time,end_time,headway_secs,exact_times\nT1,08:00:00,09:00:00,600,0\n")
            with self.assertRaisesRegex(ValueError, "frequency-based trips"):
                build_graph(feed, date(2026, 12, 18), polygon=load_polygon(REGION), walk_radius_m=0)

    def test_service_day_offsets_follow_agency_timezone_across_dst(self):
        with tempfile.TemporaryDirectory() as temp:
            feed_dir = Path(temp) / "feed"
            shutil.copytree(FEED, feed_dir)
            (feed_dir / "agency.txt").write_text("agency_name,agency_url,agency_timezone\nExample,https://example.com,Pacific/Auckland\n")
            feed = Feed(feed_dir)
            try:
                offsets, zone = _service_day_offsets(feed, date(2026, 9, 26))
            finally:
                feed.close()
        self.assertEqual(zone, "Pacific/Auckland")
        self.assertEqual(offsets[1], 23 * 3600)


if __name__ == "__main__":
    unittest.main()
