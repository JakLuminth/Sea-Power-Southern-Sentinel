"""Sample Southern Sentinel's plotted ship routes against a local Sea Power install."""
import argparse
from array import array
from functools import lru_cache
import math
from pathlib import Path
import re
import sys

from sentinel import CAMPAIGN, position, read_ini, route

SIDE = 2400                       # 20 degrees per terrain tile
TILE_BYTES = SIDE * SIDE * 2      # signed, little-endian elevations in metres
MIN_DEPTH = 15                    # screening threshold, not a hull's actual draught
STEP = 0.25                       # nautical miles
SUB_DEPTH = {"belowlayer": 200, "shallow": 40, "periscope": MIN_DEPTH}


def unpack_tile(data):
    """Read the game's raw LZ4 block followed by its uncompressed length."""
    if len(data) < 5 or int.from_bytes(data[-4:], "little") != TILE_BYTES:
        raise ValueError("Unexpected terrain format or resolution")
    src = memoryview(data)[:-4]
    pos = 0
    out = bytearray()

    def length(nibble):
        nonlocal pos
        count = nibble
        if count == 15:
            while True:
                if pos >= len(src):
                    raise ValueError("Truncated terrain run")
                extra = src[pos]
                pos += 1
                count += extra
                if extra < 255:
                    break
        return count

    while pos < len(src):
        token = src[pos]
        pos += 1
        size = length(token >> 4)
        if pos + size > len(src) or len(out) + size > TILE_BYTES:
            raise ValueError("Invalid terrain literal length")
        out.extend(src[pos:pos + size])
        pos += size
        if pos == len(src):
            break
        if pos + 2 > len(src):
            raise ValueError("Truncated terrain match")
        distance = src[pos] + 256 * src[pos + 1]
        pos += 2
        count = length(token & 15) + 4
        if not 0 < distance <= len(out) or len(out) + count > TILE_BYTES:
            raise ValueError("Invalid terrain block")
        start = len(out) - distance
        if count <= distance:
            out.extend(out[start:start + count])
        else:
            # A match may overlap the output it is currently writing.
            out.extend((out[start:] * (count // distance + 1))[:count])
    if len(out) != TILE_BYTES or pos != len(src):
        raise ValueError("Incomplete terrain block")
    elevations = array("h", out)
    if sys.byteorder != "little":
        elevations.byteswap()
    return elevations


@lru_cache(maxsize=6)
def tile(root, row, col):
    return unpack_tile((root / f"y{row + 1}x{col + 1:02}.lz4").read_bytes())


def elevation(root, lat, lon):
    row, y = divmod(math.floor((90 - lat) * SIDE / 20), SIDE)
    col, x = divmod(math.floor((180 + lon) * SIDE / 20), SIDE)
    return tile(root, row, col)[y * SIDE + x]


def pair(value):
    x, y = value.split(",")
    return float(x), float(y)


def formation_radius(roster, unit):
    return max((math.hypot(*pair(offset))
                for name in unit.get("DynamicGenerationFormation", "").split("|") if name
                for key, offset in roster["Formation_" + name].items()
                if re.fullmatch(r"Offset\d+", key)), default=0)


def sweep(points, half_x, half_z, radius):
    """Cover the spawn rectangle, converging first leg and subsequent turns.

    At each track sample allow the furthest station to swing to any bearing.
    Round outward to the sample grid and avoid checking the same point twice.
    """
    seen = set()
    for i, ((x, z), (u, v)) in enumerate(zip(points, points[1:] or points)):
        steps = max(1, math.ceil(math.hypot(u - x, v - z) / STEP))
        for n in range(steps + 1):
            t = n / steps
            cx, cz = round((x + t * (u - x)) / STEP), round((z + t * (v - z)) / STEP)
            spread = 1 - t if i == 0 else 0
            dx = math.ceil(half_x * spread / STEP)
            dz = math.ceil(half_z * spread / STEP)
            r = math.ceil(radius / STEP)
            for a in range(-dx - r, dx + r + 1):
                reach = dz + math.isqrt(r * r - max(0, abs(a) - dx) ** 2)
                for b in range(-reach, reach + 1):
                    p = (cx + a, cz + b)
                    if p not in seen:
                        seen.add(p)
                        yield p[0] * STEP, p[1] * STEP


def spawn_extent(data, unit, lat, lon):
    """Half extents of all possible starts relative to the plotted ship."""
    if "DynamicGenerationSpawnZone" not in unit:
        return 0, 0
    area = data[unit["DynamicGenerationSpawnZone"]]
    corners = [pair(area[f"GeoPoint{i+1}"]) for i in range(int(area["NumberOfGeoPoints"]))]
    x, z = position(unit["RelativePositionInNM"])
    return (round(max(abs((b - lon) * 60 - x) for _, b in corners), 4),
            round(max(abs((a - lat) * 60 - z) for a, _ in corners), 4))


def deployment_box(data, lat, lon):
    zone = data["Zone_PlayerDeployment"]
    a, b = pair(zone["GeoPoint"])
    return ((b - lon) * 60, (a - lat) * 60, float(zone["WidthNm"]) / 2,
            float(zone["HeightNm"]) / 2)


def tracks(data, lat, lon, roster):
    for key, unit in data.items():
        if not re.fullmatch(r"(?:Taskforce\d+|Neutral)(?:Vessel|Submarine)\d+", key):
            continue
        points = route(unit)
        dx, dz = spawn_extent(data, unit, lat, lon)
        yield key, sweep(points, dx, dz, formation_radius(roster, unit))
    if "Zone_PlayerDeployment" in data:
        x, z, dx, dz = deployment_box(data, lat, lon)
        # Player formations vary. Allow an extra two miles around the box.
        yield "Deployment", sweep([(x, z)], dx, dz, 2)
    if "GroundForces" in data:
        # The optional route to the boat station is a player order, not an AI waypoint.
        ship = route(data["Taskforce1Vessel1"])
        transfer = position(data["Trigger4"]["Condition_Condition1_PositionNM"])
        exit_at = position(data["Trigger7"]["Condition_Condition1_PositionNM"])
        yield "Direct boat run", sweep([ship[0], transfer, exit_at], 0, 0, .25)
        yield "Boat run after approach", sweep(ship + [transfer, exit_at], 0, 0, .25)
        for key, center in (("Trigger4", transfer), ("Trigger7", exit_at)):
            radius = data[key].getfloat("Condition_Condition1_AreaRadiusNM")
            yield data[key]["Condition_Condition1_AreaLabel"], sweep([center], 0, 0, radius)
    if "Taskforce1Submarine1" in data:
        goal = data["Trigger3"]
        center = position(goal["Condition_Condition1_PositionNM"])
        approach = route(data["Taskforce1Submarine1"])[-1]
        yield "Withdrawal", sweep([approach, center], 0, 0, 1)
        yield "Exit", sweep([center], 0, 0, goal.getfloat("Condition_Condition1_AreaRadiusNM"))


def submarine_legs(data, lat, lon):
    # Conservatively hold each depth order until the following waypoint.
    # These are screening margins. The simulated layer can vary with conditions.
    for key, unit in data.items():
        if not re.fullmatch(r"Taskforce\d+Submarine\d+", key):
            continue
        legs = [unit["RelativePositionInNM"], *unit["Waypoints"].split("|")]
        dx, dz = spawn_extent(data, unit, lat, lon)
        for i, (start, end) in enumerate(zip(legs, legs[1:]), 1):
            depth = start.split(",")[1].lower()
            yield (f"{key} leg {i} / {depth}", SUB_DEPTH[depth],
                   sweep([position(start), position(end)], dx, dz, 0))
            dx = dz = 0


def land_sites(data):
    for key, unit in data.items():
        if re.fullmatch(r"Taskforce\d+LandUnit\d+", key):
            yield key, position(unit["RelativePositionInNM"])
    if "GroundForces" in data:
        yield "Relay landing", position(data["Trigger3"]["Condition_Condition1_PositionNM"])


def check(root):
    roster = read_ini(CAMPAIGN / "enemy_theater_roster.ini")
    failures = count = land_count = sub_count = 0
    for path in sorted((CAMPAIGN / "missions").glob("*.ini")):
        data = read_ini(path)
        lat = float(data["Environment"]["MapCenterLatitude"])
        lon = float(data["Environment"]["MapCenterLongitude"])
        # Test both the map's minute grid and latitude-corrected offsets.
        scales = (60, 60 * math.cos(math.radians(lat)))
        def check_water(key, samples, minimum):
            high, x, z = max((elevation(root, lat + z / 60, lon + x / scale), x, z)
                             for x, z in samples for scale in scales)
            if high > -minimum:
                print(f"{path.stem} / {key} at ({x:g}, {z:g}) NM: {high} m, require <= {-minimum} m")
                return 1
            return 0

        for key, samples in tracks(data, lat, lon, roster):
            count += 1
            failures += check_water(key, samples, MIN_DEPTH)
        for key, minimum, samples in submarine_legs(data, lat, lon):
            sub_count += 1
            failures += check_water(key, samples, minimum)
        for key, (x, z) in land_sites(data):
            land_count += 1
            low = min(elevation(root, lat + z / 60, lon + x / scale) for scale in scales)
            if low <= 0:
                print(f"{path.stem} / {key} at ({x:g}, {z:g}) NM: elevation {low} m")
                failures += 1
    if not count:
        raise ValueError("No tracks found")
    print(f"Checked {count} tracks and sea areas at {STEP} NM (minimum depth {MIN_DEPTH} m), "
          f"{sub_count} submarine legs and {land_count} land sites. {failures} failures.")
    return int(failures != 0)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--original-root", required=True, type=Path,
                        help="Sea Power_Data/StreamingAssets/original directory")
    sys.exit(check(parser.parse_args().original_root / "terrain" / "data"))
