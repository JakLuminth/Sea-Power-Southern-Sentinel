"""Offline checks for the campaign's starting positions and local terrain reader."""
from itertools import combinations
import math
import re
import unittest
from unittest.mock import patch

from check_terrain import deployment_box, formation_radius, pair, spawn_extent, unpack_tile
from sentinel import CAMPAIGN, load_missions, position, read_ini, route, timeline


class ShipTracks(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.missions = load_missions(timeline(read_ini(CAMPAIGN / "campaign.ini")))
        cls.enemy = read_ini(CAMPAIGN / "enemy_theater_roster.ini")

    def test_spawn_polygons_match_their_units(self):
        for code, data in self.missions.items():
            lat = data["Environment"].getfloat("MapCenterLatitude")
            lon = data["Environment"].getfloat("MapCenterLongitude")
            zones = [name for name in data if name.startswith("Spawn_")]
            assigned = []
            for key, unit in data.items():
                if "DynamicGenerationSpawnZone" not in unit:
                    continue
                with self.subTest(code=code, unit=key):
                    name = unit["DynamicGenerationSpawnZone"]
                    assigned.append(name)
                    zone = data[name]
                    self.assertTrue(unit.getboolean("DynamicGenerationSlot"))
                    self.assertEqual(zone["Type"], "Spawn")
                    self.assertEqual(zone["Side"], "Red" if key.startswith("Taskforce2") else "Neutral")
                    self.assertEqual(zone["AllowedUnitTypes"], re.fullmatch(r"(Taskforce2|Neutral)(\D+)\d+", key)[2])
                    self.assertEqual(zone.getint("NumberOfGeoPoints"), 4)
                    corners = [pair(zone[f"GeoPoint{i}"]) for i in range(1, 5)]
                    self.assertEqual(len(set(corners)), 4)
                    x, z = position(unit["RelativePositionInNM"])
                    self.assertAlmostEqual(sum(a for a, _ in corners) / 4, lat + z / 60, places=5)
                    self.assertAlmostEqual(sum(b for _, b in corners) / 4, lon + x / 60, places=5)
            self.assertCountEqual(assigned, zones, code)

    def test_possible_ship_starts_are_separate(self):
        # Rectangles include the extremes of each spawn polygon. Allow generated
        # followers to rotate all the way around their lead ship at setup.
        for code, data in self.missions.items():
            lat = data["Environment"].getfloat("MapCenterLatitude")
            lon = data["Environment"].getfloat("MapCenterLongitude")
            boxes = {}
            for key, unit in data.items():
                if not re.fullmatch(r"(?:Taskforce\d+|Neutral)Vessel\d+", key):
                    continue
                point = position(unit["RelativePositionInNM"])
                if unit.getboolean("TaskForceModeAnchor", False):
                    box = deployment_box(data, lat, lon)
                    self.assertLess(math.dist(point, box[:2]), .05, code)
                    boxes["Deployment"] = (*box, 0)
                else:
                    boxes[key] = (*point, *spawn_extent(data, unit, lat, lon),
                                  formation_radius(self.enemy, unit))
            for first, second in combinations(boxes, 2):
                x, y, dx, dy, r = boxes[first]
                a, b, da, db, s = boxes[second]
                gap = math.hypot(max(0, abs(x - a) - dx - da), max(0, abs(y - b) - dy - db))
                self.assertGreaterEqual(gap - r - s, .35, (code, first, second))

    def test_surface_ships_have_plotted_courses(self):
        for code, data in self.missions.items():
            for key, unit in data.items():
                if not re.fullmatch(r"(?:Taskforce\d+|Neutral)Vessel\d+", key):
                    continue
                if unit.getint("Telegraph") == 0:
                    continue
                start, first, *_ = route(unit)
                bearing = math.degrees(math.atan2(first[0] - start[0], first[1] - start[1]))
                error = (bearing - unit.getfloat("Heading") + 180) % 360 - 180
                self.assertLess(abs(error), 10, (code, key, error))
                for leg in unit["Waypoints"].split("|"):
                    if leg != "Loop":
                        self.assertEqual(float(leg.split(",")[1]), 0, (code, key))

    def test_reported_submarine_datums_have_chart_labels(self):
        for code, data in self.missions.items():
            english = data["Language_en"]
            if any("SUBMARINE REPORT / A01" in s for s in english.values()):
                labels = [english.get(symbol["LabelKey"] + "_en", "") for symbol in data.values()
                          if symbol.get("Kind") == "Circle" and "BriefingMap" in symbol["VisibleIn"]]
                self.assertTrue(any("A01" in text for text in labels), code)


class TerrainReader(unittest.TestCase):
    @patch("check_terrain.TILE_BYTES", 12)
    def test_overlapping_match_and_signed_values(self):
        block = b"\x22\xff\xff\x02\x00\x40\x04\x00\x00\x80" + (12).to_bytes(4, "little")
        self.assertEqual(list(unpack_tile(block)), [-1, -1, -1, -1, 4, -32768])

    @patch("check_terrain.TILE_BYTES", 4)
    def test_rejects_invalid_and_truncated_runs(self):
        for raw in [b"", b"\xf0", b"\x30\x41", b"\x10X\x02", b"\x00\x00\x00", b"\x50ABCDE"]:
            with self.subTest(raw=raw), self.assertRaises(ValueError):
                unpack_tile(raw + (4).to_bytes(4, "little"))
