"""Audit Southern Sentinel's roster choices without an installation of Sea Power."""
from collections import defaultdict
from itertools import chain, product
import re
import unittest

from sentinel import CAMPAIGN, mission_path, read_ini, timeline


def can_assign(stations):
    """Try distinct reserved hulls for the few simultaneous stations in each recipe."""
    ordered = sorted(stations, key=len)

    def fill(index, used):
        return index == len(ordered) or any(
            fill(index + 1, used | {hull}) for hull in ordered[index] - used
        )

    return fill(0, set())


class Reserves(unittest.TestCase):
    def test_count_hulls_once(self):
        self.assertTrue(can_assign([{"A", "B"}, {"A"}]))
        self.assertFalse(can_assign([{"A"}, {"A"}]))

    def catalog(self, rosters):
        """Index reusable types and the named hulls guaranteed to each mission."""
        pools = defaultdict(set)
        named = set()
        for side, roster in rosters.items():
            for name in roster.sections():
                if name.startswith("Formation_"):
                    continue
                family, nation = name.rsplit("_", 1)
                if side == "Taskforce2":
                    self.assertIn(nation, ("Soviet", "USSR"), name)
                    nation = "Soviet"
                kind = re.match(r"Surface|Submarines|Aircraft", family)[0]
                for model, value in roster[name].items():
                    key = side, nation, kind, model
                    if "Reusable" in family:
                        if kind == "Aircraft":
                            for flight in value.split("|"):
                                self.assertRegex(flight, r"^Squadron\d+,1$", model)
                        pools[key].add(("shared", None))
                    else:
                        variants, tag = value.split("|")
                        self.assertEqual(family, f"{kind}Persistent_{tag}")
                        for variant in variants.split(","):
                            self.assertRegex(variant, r"^Variant\d+$")
                            hull = model, variant
                            self.assertNotIn(hull, named)
                            named.add(hull)
                            pools[key].add((tag, hull))
        return pools

    def test_depleted_campaign_can_fill_every_formation(self):
        campaign = read_ini(CAMPAIGN / "campaign.ini")
        files = campaign["DynamicUnitGeneration"]
        rosters = {side: read_ini(CAMPAIGN / files[side + "RosterFile"])
                   for side in ("Taskforce2", "Neutral")}
        pools = self.catalog(rosters)
        slots = combinations = 0
        for node in timeline(campaign).values():
            if node["Type"] != "Mission":
                continue
            path = mission_path(node)
            tag = "ss" + path.stem.split()[0].lower()
            mission = read_ini(path)
            self.assertTrue(node.getboolean("DynamicGenerationPersistent"))
            for key, file in files.items():
                self.assertEqual(mission["DynamicUnitGeneration"][key], "../" + file, path.name)
            choices = []
            for key, unit in mission.items():
                if not unit.getboolean("DynamicGenerationSlot", False):
                    continue
                slots += 1
                side = unit["DynamicGenerationRoster"]
                self.assertEqual(side, "Taskforce2" if key.startswith("Taskforce2") else "Neutral")
                nation = unit["DynamicGenerationAllowedNations"]
                kind = "Aircraft" if "Aircraft" in key else "Submarines" if "Submarine" in key else "Surface"

                def candidates(types, tags):
                    if tags:
                        self.assertEqual(set(tags.split(",")), {tag, "shared"}, (path.name, key))
                    available = set()
                    for model in types.split("|"):
                        entries = pools[side, nation, kind, model]
                        self.assertTrue(entries, (path.name, key, model, nation))
                        # A persistent type needs a tag filter to protect later missions.
                        if any(hull for _, hull in entries):
                            self.assertTrue(tags, (path.name, key, model))
                        available.update(hull for pool, hull in entries if hull is None or pool == tag)
                    self.assertTrue(available, (path.name, key, types, tag))
                    return available

                recipes = []
                if "DynamicGenerationFormation" in unit:
                    for name in unit["DynamicGenerationFormation"].split("|"):
                        group = rosters[side]["Formation_" + name]
                        self.assertEqual(group["Nation"], nation)
                        size = int(name.rsplit("_", 1)[1])
                        self.assertTrue(1 <= group.getint("MinStations") <= size)
                        recipes.append([candidates(group[f"Station{i}"], group[f"Station{i}Tags"])
                                        for i in range(1, size + 1)])
                else:
                    recipes.append([candidates(unit["DynamicGenerationAllowedTypes"],
                                               unit.get("DynamicGenerationRequiredTags"))])
                choices.append(recipes)
            for recipe in product(*choices):
                # Reusable units (None) do not consume a persistent hull.
                stations = [options for options in chain.from_iterable(recipe) if None not in options]
                self.assertTrue(can_assign(stations), (path.name, stations))
                combinations += 1
        self.assertEqual((slots, combinations), (58, 23))
