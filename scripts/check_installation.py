"""Check selected variants, air groups, loadouts and UI bindings in an installed game."""
import argparse
from configparser import ConfigParser
from functools import lru_cache
from pathlib import Path
import re
import sys

from sentinel import CAMPAIGN, load_missions, read_ini, timeline


@lru_cache(maxsize=None)
def stock(path):
    # Stock catalogs include repeated sections, inline comments and bare directives.
    result = ConfigParser(interpolation=None, comment_prefixes=("#", ";", "//"),
                          inline_comment_prefixes=("#", ";", "//"), delimiters=("=",),
                          strict=False, allow_no_value=True)
    result.optionxform = str
    with path.open(encoding="utf-8-sig") as stream:
        result.read_file(stream)
    return result


def bindings(path):
    text = path.read_text(encoding="utf-8-sig")
    return set(re.findall(r"\{Binding ([^\s,}]+)", text))


def check(root):
    campaign = read_ini(CAMPAIGN / "campaign.ini")
    settings = campaign["TaskForceMode"]
    roster = read_ini(CAMPAIGN / settings["RosterFile"])
    waves = read_ini(CAMPAIGN / settings["FormationsFile"])
    nodes = timeline(campaign)
    missions = load_missions(nodes)
    year = settings.getint("MaxUnitYear")
    nations = set(roster["Side1"]["Nations"].split("|"))
    errors = []
    checked = set()

    def verify(ok, message):
        if not ok:
            errors.append(message)

    def identity(kind, model, ref, expected):
        suffix = "squadrons" if kind == "aircraft" else "variants"
        catalog = stock(root / kind / f"{model}_{suffix}.ini")
        label = f"{model}/{ref}"
        if ref not in catalog:
            errors.append(f"Missing {label}")
            return
        checked.add((model, ref))
        props = {**catalog["Default"], **catalog[ref]}
        nation = props.get("Nation")
        verify(nation in expected, f"{label} belongs to {nation}, expected {sorted(expected)}")
        years = [int(y) for y in re.findall(r"\b\d{4}\b", props.get("ServiceDate", ""))]
        if years:
            verify(years[0] <= year and (len(years) == 1 or year <= years[1]),
                   f"{label} outside {year} service window {years}")

    def loadout(model, choice, kind="aircraft"):
        weapons = stock(root / kind / f"{model}.ini")["WeaponSystems"]
        verify(choice in weapons["AvailableLoadouts"].split(","), f"{model} cannot use {choice}")
        verify(weapons.getint("LoadoutDate_" + choice, year) <= year, f"{model}/{choice} too late")

    def embarked(ship, air, squadron, count):
        allowed = stock(root / "vessels" / f"{ship}.ini")["AirGroup"]
        capacity = int(allowed.get(air, "Default,0").split(",")[1])
        verify(0 < int(count) <= capacity, f"{ship} cannot embark {count} {air}")
        identity("aircraft", air, squadron, nations)

    for ship, variants in roster["AllowedVessels"].items():
        for ref in variants.split(","):
            identity("vessels", ship, ref, nations)
        ship_data = stock(root / "vessels" / f"{ship}.ini")
        if "AirGroup" in ship_data:
            for model in ship_data["AirGroup"]:
                verify(model in roster["AllowedHelicopters"], f"No {model} available for {ship}")
    for section, pool in roster.items():
        if section == "AllowedHelicopters" or section.startswith("AircraftAirbaseIdentities_"):
            expected = nations if section == "AllowedHelicopters" else {section.split("_")[-1]}
            for model, entries in pool.items():
                for squadron in re.split("[,|]", entries):
                    identity("aircraft", model, squadron, expected)
    for name in waves.sections():
        for key, aircraft in waves[name].items():
            if key.endswith("Aircraft"):
                embarked(waves[name][key.replace("Aircraft", "Vessel")], *aircraft.split(","))

    for file in campaign["DynamicUnitGeneration"].values():
        for name, pool in read_ini(CAMPAIGN / file).items():
            if name.startswith(("Surface", "Submarines")):
                for model, entries in pool.items():
                    for ref in entries.partition("|")[0].split(","):
                        identity("vessels", model, ref, {name.split("_")[-1]})
            elif name.startswith("Aircraft"):
                for model, entries in pool.items():
                    for entry in entries.split("|"):
                        identity("aircraft", model, entry.partition(",")[0], {"Soviet"})

    for node in nodes.values():
        if node["Type"] != "Mission":
            continue
        data = missions[node["MapShortName_en"]]
        for name, unit in data.items():
            if not re.fullmatch(r"(?:Taskforce\d+|Neutral)(?:Vessel|Submarine|Aircraft|LandUnit)\d+", name):
                continue
            model = unit["Type"]
            expected = {"Soviet"} if name.startswith("Taskforce2") else nations
            if "Nation" in unit:
                expected = {unit["Nation"]}
            if "Aircraft" in name:
                identity("aircraft", model, unit["SquadronReference"], expected)
                if "LoadoutVariant" in unit:
                    for possible in unit.get("DynamicGenerationAllowedTypes", model).split("|"):
                        loadout(possible, unit["LoadoutVariant"])
                if "CampaignAirbase" in unit and "TaskForceModeAirTaskingFlight1" in node:
                    for choice in node["TaskForceModeAirTaskingFlight1"].split("|")[-1].split("/"):
                        loadout(model, choice)
            elif "LandUnit" not in name:
                identity("vessels", model, unit["VariantReference"], expected)
                if "LoadoutVariant" in unit:
                    loadout(model, unit["LoadoutVariant"], "vessels")
                for weapon in re.findall(r"/AttackAtWaypoint,([^,]+),", unit.get("Waypoints", "")):
                    for possible in unit.get("DynamicGenerationAllowedTypes", model).split("|"):
                        ship = stock(root / "vessels" / f"{possible}.ini")
                        verify(any(weapon in section.values() for section in ship.values()),
                               f"{possible} missing scripted weapon {weapon}")
            if unit.getboolean("CustomAirGroup", False):
                for key, value in unit.items():
                    if "Vessel" in name and value.startswith("Squadron"):
                        embarked(model, key, *value.split(","))
                    if re.fullmatch(r"FlightDeck_ReadyUpTask\d+", key):
                        air, squadron, stores, count, _ = value.split(",")
                        loadout(air, stores)
                        ref, total = unit[air].split(",")
                        verify(ref == squadron and int(count) <= int(total), f"{model}/{air} unavailable")
                        if key + "_GroundForces" in unit:
                            troops = int(unit[key + "_GroundForces"].split(",")[1])
                            capacity = stock(root / "aircraft" / f"{air}.ini")["WeaponSystem1" + stores]
                            verify(capacity.getint("TransportCapacity") >= troops, f"{air} too small")
            if "GroundForces" in data and name in data["GroundForces"]:
                troops = int(data["GroundForces"][name].split(",")[1])
                hull = stock(root / "vessels" / f"{model}.ini")
                verify(hull["General"].getint("TroopCapacity") >= troops, f"{model} too small")

    # Insignia are bundled game resources. Compare references with shipped campaigns.
    pacific = root / "campaigns" / "pacific-strike-task-force"
    british = root / "campaigns" / "south-atlantic-1982-uk"
    commander = read_ini(CAMPAIGN / settings["CommanderSettingsFile"])
    defaults = stock(pacific / "commander_settings.ini")
    ui = stock(root / "language_en" / "ui.ini")
    for nation in nations:
        pool = commander["CommanderSettings"]["CommanderNamePool" + nation]
        for key in ("FirstNames", "LastNames"):
            verify(ui.get(pool, key, fallback="").strip(), f"Missing {nation} {pool}/{key} in ui.ini")
        for section, key in [("OfficerRanks", nation), ("CommanderSettings", "NavyEmblem" + nation)]:
            verify(commander[section][key] == defaults[section][key], f"Check {nation} {key} resources")
    record = pacific / "art" / "event_task_force_77_combat_record.xml"
    seals = (british / "art" / "citations").glob("*_en.xml")
    for name, available in [("06_service_record", bindings(record)),
                            ("citation_en", set().union(*(bindings(p) for p in seals)))]:
        for unknown in bindings(CAMPAIGN / "art" / (name + ".xml")) - available:
            errors.append(f"Unconfirmed {name} binding {unknown}")

    for error in sorted(set(errors)):
        print(error)
    print(f"Checked {len(checked)} vessel and squadron identities, loadouts, capacities and "
          f"stock UI references. {len(set(errors))} issues.")
    return int(bool(errors))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--original-root", required=True, type=Path,
                        help="Sea Power_Data/StreamingAssets/original directory")
    sys.exit(check(parser.parse_args().original_root))
