"""Read Southern Sentinel's campaign files without changing INI key casing."""
from configparser import ConfigParser
from pathlib import Path
import re

ROOT = Path(__file__).resolve().parents[1]
CAMPAIGN = ROOT / "mod" / "campaigns" / "southern-sentinel-85"


def read_ini(path):
    data = ConfigParser(interpolation=None, comment_prefixes=(";", "#", "//"),
                        delimiters=("=",))
    data.optionxform = str
    data.read(path, encoding="utf-8-sig")
    if not data.sections():
        raise ValueError(f"No campaign data at {path}")
    return data


def timeline(campaign):
    return {int(key[7:]): section for key, section in campaign.items()
            if re.fullmatch(r"Mission\d+", key)}


def mission_path(node):
    """Only accept INIs in this campaign's missions directory."""
    name = node["MissionFile"]
    path = CAMPAIGN / "missions" / Path(name).name
    if name != path.relative_to(ROOT / "mod").as_posix() or path.suffix != ".ini" or path.resolve() != path:
        raise ValueError(f"Invalid mission path: {name}")
    return path


def load_missions(nodes):
    return {node["MapShortName_en"]: read_ini(mission_path(node))
            for node in nodes.values() if node["Type"] == "Mission"}


def position(value):
    """Read the horizontal components of a relative position or waypoint."""
    east, _, north = value.partition("/")[0].split(",")
    return float(east), float(north)


def route(unit):
    legs = unit.get("Waypoints", "").split("|")
    points = [position(unit["RelativePositionInNM"])]
    points.extend(position(leg) for leg in legs if leg and leg != "Loop")
    if legs[-1] == "Loop":
        points.append(points[1])
    return points
