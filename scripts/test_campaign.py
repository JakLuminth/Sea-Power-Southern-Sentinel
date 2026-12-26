"""Regression checks for Southern Sentinel's authored mission contracts."""
from collections import Counter
from datetime import date
import math
import re
import struct
import unittest
from xml.etree import ElementTree as ET

from sentinel import ROOT, CAMPAIGN, read_ini, position, route, timeline, load_missions, mission_path


campaign = read_ini(CAMPAIGN / "campaign.ini")
settings = campaign["TaskForceMode"]
roster = read_ini(CAMPAIGN / settings["RosterFile"])
bases = read_ini(CAMPAIGN / settings["AirbasesFile"])
formations = read_ini(CAMPAIGN / settings["FormationsFile"])
commander = read_ini(CAMPAIGN / settings["CommanderSettingsFile"])
nodes = timeline(campaign)
operations = {n["MapShortName_en"]: n for n in nodes.values() if n["Type"] == "Mission"}
missions = load_missions(nodes)
XAML = "{http://schemas.microsoft.com/winfx/2006/xaml/presentation}"
UNIT = re.compile(r"(Taskforce[123]|Neutral)(Vessel|Aircraft|Submarine|Biologic|LandUnit)\d+")


class MissionStructure(unittest.TestCase):
    def test_reject_paths_outside_missions(self):
        for filename in ("../campaign.ini", "missions/../campaign.ini", "missions/BriefingText_en.xml"):
            with self.subTest(filename=filename), self.assertRaises(ValueError):
                mission_path({"MissionFile": f"campaigns/{CAMPAIGN.name}/{filename}"})

    def test_campaign_order_and_deadlines(self):
        self.assertEqual(campaign["Campaign"]["Type"], "Linear")
        self.assertEqual(campaign["Campaign"].getint("Length"), len(nodes))
        self.assertEqual(campaign["Missions"].getint("NumberOfMissions"), len(nodes))
        self.assertEqual(list(nodes), list(range(1, 20)))
        self.assertEqual(Counter(n["Type"] for n in nodes.values()), {"Mission": 13, "FreeEvent": 6})
        self.assertEqual(len(operations), 13, "Every operation needs a unique map code")
        self.assertEqual([c for c in operations if c.isdigit()], ["01", "02", "03", "04", "05", "06"])
        self.assertCountEqual((mission_path(n) for n in operations.values()), (CAMPAIGN / "missions").glob("*.ini"))
        parent = None
        for number, node in nodes.items():
            self.assertEqual(node.get("Parents"), parent, number)
            code = node.get("MapShortName_en", "")
            if code and not code.isdigit():
                expiry = node.getint("ExpiresAfterMissionComplete")
                self.assertGreater(expiry, number)
                self.assertEqual(nodes[expiry]["MapShortName_en"], code[:2])
            else:
                self.assertNotIn("ExpiresAfterMissionComplete", node)
                parent = str(number)

    def test_numbered_unit_and_trigger_sections(self):
        for code, data in missions.items():
            with self.subTest(code=code):
                info = data["Mission"]
                self.assertTrue(info.getboolean("CampaignMission"))
                declared = set()
                for key, count in info.items():
                    if key.startswith("NumberOf"):
                        stem = key.removeprefix("NumberOf").removesuffix("s")
                        declared.update(f"{stem}{i}" for i in range(1, int(count) + 1))
                actual = {name for name in data if UNIT.fullmatch(name) or re.fullmatch(r"Trigger\d+", name)}
                self.assertEqual(actual, declared)
                for name in actual:
                    if UNIT.fullmatch(name):
                        key = "Squadron" if "Aircraft" in name else "Variant"
                        self.assertRegex(data[name][key + "Reference"], rf"^(Default|{key}\d+)$", name)

    def test_chart_registries_and_labels(self):
        registries = [("Zones", "Zone", ("Zone_", "Spawn_")), ("MapSymbols", "Symbol", ("MapSymbol_",)),
                      ("GameplayAnchors", "Anchor", ("RecoveryPoint_",))]
        for code, data in missions.items():
            for section, key, prefixes in registries:
                with self.subTest(code=code, section=section):
                    actual = {name for name in data if name.startswith(prefixes)}
                    if section == "GameplayAnchors" and not actual and section not in data:
                        continue
                    table = data[section]
                    count = table.getint("NumberOf" + key + "s")
                    self.assertEqual(len(table), count + 1)
                    self.assertCountEqual([table[f"{key}{i}"] for i in range(1, count + 1)], actual)
                    for name in actual:
                        item = data[name]
                        if section == "MapSymbols" or "LabelKey" in item:
                            self.assertTrue(data["Language_en"][item["LabelKey"] + "_en"])
                        for field, value in item.items():
                            if field.startswith("GeoPoint"):
                                lat, lon = map(float, value.split(","))
                                self.assertTrue(-90 <= lat <= 90 and -180 <= lon <= 180, name)

    def test_fixed_unit_labels_do_not_cover_campaign_markers(self):
        # The campaign draws these units itself. The briefing needs its own labels.
        for code, symbol in (("05B", "MapSymbol_New6"), ("06A", "MapSymbol_New1"),
                             ("06A", "MapSymbol_New2")):
            with self.subTest(code=code, symbol=symbol):
                self.assertEqual(missions[code][symbol]["VisibleIn"], "BriefingMap")

    def test_trigger_references(self):
        for code, data in missions.items():
            english = data["Language_en"]
            objectives = data["Taskforce1_Objectives"]
            for goal in objectives:
                self.assertTrue(english["Objective_" + goal], code)
            triggers = {name for name in data if re.fullmatch(r"Trigger\d+", name)}
            for name in triggers:
                with self.subTest(code=code, trigger=name):
                    trigger = data[name]
                    conditions = re.findall(r"<(\w+)>", trigger["ConditionsCompleted"])
                    self.assertTrue(conditions)
                    for condition in conditions:
                        self.assertIn(f"Condition_{condition}_Type", trigger)
                    for key, value in trigger.items():
                        if key.endswith("_Units"):
                            units = value.split(",")
                            for unit in units:
                                self.assertIsNotNone(UNIT.fullmatch(unit), unit)
                                self.assertIn(unit, data)
                            if key.startswith("Condition_"):
                                groups = [data[u]["DynamicGenerationGroupIdentifier"] for u in units
                                          if "DynamicGenerationGroupIdentifier" in data[u]]
                                group_key = key.removesuffix("Units") + "DynamicGenerationGroupIdentifiers"
                                self.assertEqual(trigger.get(group_key, ""), ",".join(groups))
                        elif key.endswith("Triggers") or key == "Action_MissionTimerSourceTrigger":
                            self.assertFalse(set(value.split(",")) - triggers)
                        elif key.startswith("Action_Objectives"):
                            self.assertFalse(set(value.split(",")) - set(objectives))
                        elif key.endswith(("_AreaLabel", "_Message", "_Forecast")):
                            self.assertTrue(english[value])
                        elif key.endswith(("_Variable", "_VariableSet")):
                            self.assertIn(value.split(",")[0], data["CampaignVariables"])


class AirStations(unittest.TestCase):
    def test_hammer_retries_have_a_complete_strike_flight(self):
        # Campaign stocks stay depleted after a loss even when Play is available.
        mission = missions["05B"]
        flight = [f"Taskforce1Aircraft{i}" for i in range(1, 4)]
        self.assertEqual(mission["Mission"].getint("NumberOfTaskforce1Aircraft"), len(flight))
        members, label, *_ = mission["Mission"]["Taskforce1_Formation1"].split("|")
        self.assertEqual(members.split(","), flight)
        self.assertEqual(label, "Hammer")
        for name in flight:
            jet = mission[name]
            self.assertEqual(jet["Type"], "raaf_f-111c")
            self.assertEqual(jet["SquadronReference"], "Squadron2")
            self.assertEqual(jet["LoadoutVariant"], "AntiShipHeavy")
            self.assertNotIn("CampaignAirbase", jet)
            recovery = mission[jet["RecoveryPoint"]]
            self.assertEqual(recovery["Side"], "Taskforce1")
            self.assertTrue(recovery.getboolean("AircraftRecovery"))
            self.assertEqual(recovery["Label"], "Learmonth")
            self.assertNotIn("CampaignAirbase", recovery)
        self.assertNotIn("Learmonth", bases["Airbases"]["Bases"].split("|"))

    def test_finite_aircraft_have_theater_identities(self):
        identities = {(key, squadron)
                      for name, section in roster.items() if name.startswith("AircraftAirbaseIdentities_")
                      for key, squadrons in section.items() for squadron in squadrons.split("|")}
        stock = {}
        for base in bases["Airbases"]["Bases"].split("|"):
            station = bases["Airbase_" + base]
            self.assertIn(station["Ownership"], roster[station["Side"]]["Nations"].split("|"))
            for allocation in station["Aircraft"].split("|"):
                unit, squadron, count = allocation.split(",")
                self.assertIn((unit, squadron), identities, f"Unknown ORBAT allocation at {base}")
                self.assertNotIn(unit, roster["AllowedAircraft"])
                stock[base, unit, squadron] = int(count)
        for code, mission in missions.items():
            assigned = Counter()
            for name, unit in mission.items():
                if not unit.get("CampaignAirbase") or unit["Type"] == "GameplayAnchor":
                    continue
                base = unit["CampaignAirbase"]
                if "Aircraft" in name:
                    assigned[base, unit["Type"], unit["SquadronReference"]] += 1
                    self.assertEqual(mission[unit["RecoveryPoint"]]["CampaignAirbase"], base)
                elif "LandUnit" in name:
                    self.assertEqual(bases["Airbase_" + base]["CampaignTag"], unit["CampaignTag"])
                    for key in unit:
                        if re.fullmatch(r"FlightDeck_ReadyUpTask\d+", key):
                            air, squadron, _, amount, _ = unit[key].split(",")
                            assigned[base, air, squadron] += int(amount)
            for allocation, count in assigned.items():
                self.assertLessEqual(count, stock[allocation], (code, allocation))

    def test_recovery_anchors(self):
        for code, mission in missions.items():
            for name, unit in mission.items():
                if not re.fullmatch(r"Taskforce\d+Aircraft\d+", name):
                    continue
                self.assertEqual(unit["UnlimitedFuel"], "False", (code, name))
                anchor = unit["RecoveryPoint"]
                self.assertIn(anchor, mission["GameplayAnchors"].values())
                self.assertEqual(mission[anchor]["Type"], "GameplayAnchor")


def png_dimensions(relative):
    with (ROOT / "mod" / relative).open("rb") as stream:
        header = stream.read(24)
    if not header.startswith(b"\x89PNG\r\n\x1a\n") or header[12:16] != b"IHDR":
        raise ValueError(f"Invalid PNG at {relative}")
    return struct.unpack(">II", header[16:])


def roster_pairs(section):
    return {(key, item) for key, items in roster[section].items() for item in items.split(",")}


class TaskForce(unittest.TestCase):
    def test_commander_choices_and_ranks(self):
        config = commander["CommanderSettings"]
        pools = {"US": "Names_USA", "Australia": "Names_Australia", "UK": "Names_UK"}
        nations = set(pools)
        self.assertEqual(set(config["CommanderNations"].split("|")), nations)
        self.assertEqual(set(roster["Side1"]["Nations"].split("|")), nations)
        self.assertEqual(config.getfloat("SameNationUnitDiscount"), .2)
        for nation, pool in pools.items():
            self.assertTrue(config["CommanderNameDefault" + nation].strip())
            self.assertEqual(config["CommanderNamePool" + nation], pool)
            ranks = [line.split(",") for line in commander["OfficerRanks"][nation].split("|")]
            start = config.getint("CommanderStartingRankLevel")
            grades = {int(r[3]): r[0] for r in ranks}
            self.assertEqual(grades[start], "Captain")
            promotions = sum(node.getint("TaskForceModeCommanderIncreaseRank", 0)
                             for node in operations.values())
            self.assertEqual(grades[start + promotions], "Admiral")
            self.assertTrue(set(range(start, start + promotions)).issubset(grades))

    def test_builder_and_detached_ship_identities(self):
        ships = roster_pairs("AllowedVessels")
        aircraft = roster_pairs("AllowedHelicopters")
        british = {pair for pair in ships if pair[0].startswith("rn_")}
        self.assertEqual(len(ships), 46)
        self.assertEqual(len(british), 8)
        self.assertIn(("rn_lynx_has2", "Squadron1"), aircraft)
        self.assertIn(("fr_as-350", "Squadron1"), aircraft)
        fixed = set()
        offered = set()
        for code, mission in missions.items():
            with self.subTest(code=code):
                node = operations[code]
                uses_fleet = node.getboolean("TaskForceModeIncludesTaskForce")
                self.assertEqual(node.getboolean("TaskForceModeEnableTaskForceBuilder"), uses_fleet)
                self.assertEqual("Zone_PlayerDeployment" in mission, uses_fleet)
                for key, unit in mission.items():
                    if key.startswith("Taskforce1Vessel") and not unit.getboolean("TaskForceModeAnchor", False):
                        pair = unit["Type"], unit["VariantReference"]
                        self.assertNotIn(pair, ships | fixed)
                        fixed.add(pair)
                if not uses_fleet:
                    continue
                available = {(unit, variant)
                             for entry in node["TaskForceModeAllowedRosterUnits"].split("|")
                             for unit, *variants in [entry.split(",")] for variant in variants}
                self.assertFalse(available - ships - aircraft)
                self.assertTrue((british | aircraft).issubset(available))
                offered.update(available)
                zone = node["TaskForceModeDeploymentZone1_ZoneSection"]
                self.assertIn(zone, mission["Zones"].values())
                self.assertEqual(mission[zone]["Type"], "Deployment")
                self.assertIn("BriefingMap", mission[zone]["VisibleIn"])
                anchor = node["TaskForceModeDeploymentZone1_SpawnAnchor"]
                self.assertTrue(mission[anchor].getboolean("TaskForceModeAnchor"))
        self.assertEqual(offered, ships | aircraft)

    def test_australian_escorts_stay_on_station(self):
        for code, hull in (("05A", "ran_ffg_adelaide_shorthull"), ("05", "ran_ddg_perth")):
            with self.subTest(code=code):
                mission = missions[code]
                anchor = operations[code]["TaskForceModeDeploymentZone1_SpawnAnchor"]
                ship = mission["Taskforce1Vessel2"]
                self.assertEqual((ship["Type"], ship["VariantReference"]), (hull, "Variant2"))
                self.assertEqual(anchor, "Taskforce1Vessel1")
                self.assertTrue(ship.getboolean("TaskForceModeIgnoreUnit", False))
                self.assertTrue(ship.getboolean("JoinTaskForce", False))
                self.assertEqual(mission["Trigger2"]["Condition_Condition1_Units"], anchor)
                for name, trigger in mission.items():
                    if name.startswith("Trigger"):
                        for key, value in trigger.items():
                            if key.endswith("_Units") and value == anchor:
                                self.assertEqual(trigger.get(key + "SpawnAnchor"), anchor, name)

    def test_detached_escorts_are_addressed_by_ship(self):
        for code in ("04A", "05A"):
            with self.subTest(code=code):
                self.assertEqual(operations[code].getint("TaskForceModeMaxUnits"), 1)
                # A ship taken directly from Reserve has "Reserve" as its task force.
                messages = missions[code]["Language_en"]
                orders = [msg for msg in messages.values() if "PopupStyle=NavalMessage" in msg]
                self.assertTrue(orders)
                for msg in orders:
                    self.assertIn(r"\nTo=CO {SelectedUnitName}\n", msg)

    def test_historical_reinforcements_by_default(self):
        self.assertEqual(set(settings["UnitAcquisitionRules"].split("|")), {"points", "waves"})
        self.assertEqual(settings["DefaultUnitAcquisitionRule"], "waves")
        opening = operations["01"]
        self.assertTrue(opening.getboolean("HistoricalReinforcementsOnMissionOpen"))
        self.assertFalse(opening.getboolean("HistoricalReinforcementsToReserve"))
        group = formations["Force_Preset_" + opening["CampaignForcePresets"]]
        self.assertEqual(group.getint("NumberOfUnits"), 3)
        self.assertEqual({group[f"Unit{i}Vessel"].split("_")[0] for i in range(1, 4)}, {"ran", "usn", "rn"})

    def test_reinforcement_ships_are_unique_and_legal(self):
        assigned = set()
        used = set()
        for number, node in nodes.items():
            if "CampaignForcePresets" not in node:
                continue
            key = "Force_Preset_" + node["CampaignForcePresets"]
            self.assertNotIn(key, used)
            used.add(key)
            wave = formations[key]
            self.assertLess(int(node["HistoricalReinforcementsAfter"].removeprefix("Mission")), number)
            self.assertEqual(node.getboolean("HistoricalReinforcementsToReserve"), bool(assigned))
            for i in range(1, wave.getint("NumberOfUnits") + 1):
                prefix = f"Unit{i}"
                pair = wave[prefix + "Vessel"], wave[prefix + "Variant"]
                self.assertIn(pair, roster_pairs("AllowedVessels"))
                self.assertNotIn(pair, assigned)
                assigned.add(pair)
                if prefix + "Aircraft" in wave:
                    model, squadron, count = wave[prefix + "Aircraft"].split(",")
                    self.assertIn((model, squadron), roster_pairs("AllowedHelicopters"))
                    self.assertGreater(int(count), 0)
        self.assertEqual(used, set(formations.sections()))
        self.assertEqual(len(assigned), 10)

    def test_ribbon_eligibility_and_art(self):
        all_ribbons = set(commander["TaskForceRibbons"]["RibbonIds"].split("|"))
        assigned = set()
        for node in operations.values():
            if "TaskForceModeRibbonAwards" in node:
                assigned.update(node["TaskForceModeRibbonAwards"].split("|"))
            if "TaskForceModeRibbonAwardRules" in node:
                rules = [campaign["RibbonAward_" + name]
                         for name in node["TaskForceModeRibbonAwardRules"].split("|")]
                self.assertEqual(len({r["AwardByVariableAND"] for r in rules}), 1)
                names, nations = zip(*(r["Ribbon"].split(",") for r in rules))
                self.assertEqual(len(set(names)), 1)
                self.assertEqual(set(nations), set(roster["Side1"]["Nations"].split("|")))
                assigned.add(names[0])
        self.assertEqual(assigned, all_ribbons)
        for name in assigned:
            ribbon = commander["Ribbon_" + name]
            ET.parse(ROOT / "mod" / ribbon["CitationTemplatePath"])
            self.assertEqual(ribbon["CitationSealImagePath"], ribbon["ImagePath"])
            widths = [int(w) for w in ribbon["StripeWidths"].split("|")]
            self.assertEqual(len(widths), len(ribbon["StripeColors"].split("|")))
            self.assertEqual(png_dimensions(ribbon["ImagePath"]), (sum(widths), 64))


class ChartsAndOrders(unittest.TestCase):
    def test_operation_art_and_dates(self):
        dates = []
        for code, mission in missions.items():
            node = operations[code]
            with self.subTest(code=code):
                image = node["MissionImage_en"]
                self.assertTrue(image.endswith(f"/missions/{code}.png"))
                width, height = png_dimensions(image)
                self.assertGreater(width, 1200)
                self.assertTrue(1.7 < width / height < 2)
                english = mission["Language_en"]
                env = mission["Environment"]
                when = date(*map(int, env["Date"].split(",")))
                self.assertEqual(when.year, 1985)
                dates.append(when)
                day = f"{when.day:02d}"
                month = {6: "JUN", 7: "JUL"}[when.month]
                hour, minute = map(int, env["Time"].split(","))
                zulu = f"{hour:02d}{minute:02d}Z"
                self.assertFalse(env.getboolean("ConvertTimeToLocal"))
                self.assertTrue(english["Description"].startswith(f"{day} {month}  /  {zulu}"))
                self.assertIn(day + zulu, english["StartForecast"])
                opening, = [text for text in english.values() if "PopupStyle=Intro" in text]
                self.assertIn(f"{day} {month} {when.year}   /   {zulu}", opening)
        self.assertEqual(sorted(dates), dates)

    def test_briefing_links(self):
        panes = []
        for code, mission in missions.items():
            with self.subTest(code=code):
                english = mission["Language_en"]
                path = mission_path(operations[code])
                folder = path.with_name(path.stem + "_briefing").relative_to(ROOT / "mod")
                pane = folder / "BriefingText_en.xml"
                self.assertEqual(english["MissionBriefingAssetsDirectory"], folder.as_posix().replace("/", "\\"))
                self.assertEqual(english["MissionBriefingLeftPane"], pane.as_posix())
                self.assertTrue(english.getboolean("MissionBriefingGenerateMapFromSymbols"))
                panes.append(ROOT / "mod" / pane)
        self.assertCountEqual(panes, (CAMPAIGN / "missions").glob("*_briefing/BriefingText_en.xml"))

    def test_english_orders(self):
        sections = ["ORDERS", "AVAILABLE FORCES", "TACTICAL NOTES", "ON SUCCESS"]
        for code, mission in missions.items():
            with self.subTest(code=code):
                english = mission["Language_en"]
                self.assertEqual(english["Name"], code + " " + operations[code]["Name_en"])
                pane = ET.parse(ROOT / "mod" / english["MissionBriefingLeftPane"])
                self.assertEqual(pane.getroot().tag, XAML + "Grid")
                blocks = {e: e.get("Text", "".join(e.itertext())).strip() for e in pane.iter(XAML + "TextBlock")}
                self.assertIn(english["Name"], blocks.values())
                self.assertIn(english["Description"], blocks.values())
                self.assertEqual([text for text in blocks.values() if text in sections], sections)
                # Look inside each card so a footer cannot pass as a missing final paragraph.
                for panel in pane.iter():
                    lines = [blocks[child] for child in panel if child in blocks]
                    for i, title in enumerate(lines):
                        if title in sections:
                            self.assertTrue(i + 1 < len(lines) and lines[i + 1] and lines[i + 1] not in sections,
                                            f"Missing text under {title}")

    def test_event_assets_and_rules(self):
        ET.parse(CAMPAIGN / "campaign_rules_en.xml")
        for n in nodes.values():
            directory = ROOT / "mod" / n["AssetsPath_en"]
            self.assertEqual(directory, CAMPAIGN / "art")
            if n["Type"] == "FreeEvent":
                self.assertEqual(png_dimensions(n["TileImagePath_en"]), (128, 128))
                path = ROOT / "mod" / n["FilePath_en"]
                self.assertEqual(path.resolve().parent, directory.resolve())
                xml = ET.parse(path)
                self.assertEqual(xml.getroot().tag, XAML + "Page")
                # The builder can assign any group number, and the player can rename it.
                for line in xml.iter(XAML + "TextBlock"):
                    self.assertNotRegex(line.text or "", r"(?i)^\s*TO\s+(?:CTG|TASK GROUP)\s+\d", path)
                for asset in re.findall(r"\{Binding Assets\[(\w+)\]\}", ET.tostring(xml.getroot(), encoding="unicode")):
                    self.assertTrue((directory / (asset + ".png")).is_file(), asset)

    def test_service_record_exports_both_rosters(self):
        record = ET.parse(ROOT / "mod" / nodes[19]["FilePath_en"])
        export, = [button for button in record.iter(XAML + "Button")
                   if button.get("Command") == "{Binding ExportPngCommand}"]
        name = "{http://schemas.microsoft.com/winfx/2006/xaml}Name"
        target, = [element for element in record.iter() if element.get(name) == export.attrib["CommandParameter"]]
        self.assertCountEqual(
            [items.get("ItemsSource") for items in target.iter(XAML + "ItemsControl")],
            ["{Binding DataSource.TaskForceScoreboardSurfaceUnits}", "{Binding DataSource.TaskForceScoreboardSquadrons}"],
        )

    def test_area_objectives_match_plotted_circles(self):
        for code, data in missions.items():
            lat = float(data["Environment"]["MapCenterLatitude"])
            lon = float(data["Environment"]["MapCenterLongitude"])
            circles = []
            for section in data["MapSymbols"].values():
                if section not in data or data[section].get("Kind") != "Circle":
                    continue
                symbol = data[section]
                if "BriefingMap" in symbol["VisibleIn"]:
                    a, b = map(float, symbol["GeoPoint"].split(","))
                    circles.append(((b - lon) * 60, (a - lat) * 60, float(symbol["RadiusNm"])))
            for name, section in data.items():
                for key, value in section.items():
                    if value != "UnitsInTheArea":
                        continue
                    prefix = key.removesuffix("Type")
                    x, y = position(section[prefix + "PositionNM"])
                    radius = float(section[prefix + "AreaRadiusNM"])
                    self.assertTrue(any(math.dist((x, y, radius), point) < .05 for point in circles),
                                    (code, name, (x, y, radius), circles))
                    if section.get(prefix + "Units") == "Taskforce1Submarine1":
                        start = position(data["Taskforce1Submarine1"]["RelativePositionInNM"])
                        self.assertGreater(math.dist(start, (x, y)), radius)

    def test_convoy_members_stop_inside_exit(self):
        for code in ("02", "04A", "05A", "05"):
            data = missions[code]
            self.assertEqual(data["Relations"]["Taskforce1,Taskforce3"], "Friendly")
            self.assertEqual(data["Relations"]["Taskforce2,Taskforce3"], "Hostile")
            self.assertTrue(data["SensorSharing"].getboolean("Taskforce1,Taskforce3"))
            gate, = [s for s in data.values() if "Condition_Exit_Units" in s]
            center = position(gate["Condition_Exit_PositionNM"])
            radius = gate.getfloat("Condition_Exit_AreaRadiusNM")
            ships = {name for name in data if name.startswith("Taskforce3Vessel")}
            self.assertEqual(set(gate["Condition_Exit_Units"].split(",")), ships)
            previous = set()
            for name in sorted(ships):
                ship = data[name]
                self.assertEqual(ship["WeaponStatus"], "Hold")
                self.assertFalse(ship.getboolean("JoinTaskForce", False))
                path = route(ship)
                self.assertFalse(previous.intersection(path), (code, name))
                previous.update(path)
                with self.subTest(code=code, ship=name):
                    # Sea Power applies SetTelegraph when starting the leg to that waypoint.
                    # Both ends of the stop leg must be inside the exit circle.
                    self.assertGreater(ship.getint("Telegraph"), 0)
                    self.assertTrue(ship["Waypoints"].endswith("/SetTelegraph,0"))
                    self.assertEqual(ship["Waypoints"].count("/SetTelegraph,0"), 1)
                    for point in path[-2:]:
                        self.assertLess(math.dist(point, center), radius, point)

    def test_relay_ship_has_two_teams_and_time_to_transfer(self):
        data = missions["03B"]
        carrier = data["Taskforce1Vessel1"]
        forces = data["GroundForces"]
        team, count = forces["Taskforce1Vessel1"].split(",")
        self.assertEqual(read_ini(ROOT / "mod" / forces["Definitions"])[team]["Strength"], count)
        self.assertEqual(carrier["FlightDeck_ReadyUpTask1_GroundForces"], f"{team},8")
        self.assertGreaterEqual(int(count), 16)
        self.assertEqual(carrier["FlightDeck_ReadyUpTask1"], "rn_wessex_has3,Squadron1,Transport,1,0")
        # Sailing directly to the transfer point should require less than 18 kt.
        transfer = position(data["Trigger4"]["Condition_Condition1_PositionNM"])
        speed = math.dist(route(carrier)[0], transfer) * 3600 / data["Trigger6"].getint("Condition_Condition1_Time")
        self.assertLess(speed, 18)

    def test_dynamic_fallbacks_are_of_an_allowed_class(self):
        for code, data in missions.items():
            for name, unit in data.items():
                if "DynamicGenerationAllowedTypes" in unit:
                    self.assertIn(unit["Type"], unit["DynamicGenerationAllowedTypes"].split("|"), (code, name))
