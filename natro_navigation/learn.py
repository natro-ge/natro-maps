"""Gives the map engine what recorded drives have shown: how fast each road is, for every five minutes of a week.

    uv run python -m natro_navigation.learn

Meant for each night (deploy/). The engine stops answering for a few seconds at the end. Only roads that were driven
change, and only where a time is asked for: the solver's own times stay those of empty roads.
"""
import base64
import math
import os
import shutil
import struct
import subprocess
import sys
import time
from collections import defaultdict
from pathlib import Path

import httpx

from natro_navigation.cli import load_env
from natro_navigation.engine import Valhalla
from natro_navigation.history import DEFAULT_PATH, History

HERE = Path(__file__).parent.parent
CONTAINER, INSIDE = "natro-valhalla", "/custom_files"
BUCKETS, COEFFICIENTS = 2016, 200  # five minutes each, from Sunday 00:00, local time; and what Valhalla keeps of them
WEEK = ("sunday", *["working"] * 5, "saturday")
# How much the road's own speed counts beside what was seen: as much as this many drives.
DOUBT = 1.0
SLOWEST, FASTEST = 4, 140  # km/h
LEVELS = {0: 4.0, 1: 1.0, 2: 0.25}  # the size of the engine's tiles, in degrees


def week(speed, seen):
    """A road's km/h for each bucket. speed: on an empty road. seen: {(kind of day, hour): (metres, seconds, seconds
    on an empty road)}."""
    buckets = []
    for day in WEEK:
        for hour in range(24):
            km_h = speed
            if (day, hour) in seen:
                long, took, empty = seen[day, hour]
                km_h = speed * (empty + DOUBT * empty) / (took + DOUBT * empty)
            buckets += [min(max(km_h, SLOWEST), FASTEST)] * 12
    return buckets


COSINES = None


def encode(buckets):
    """As Valhalla has it (src/baldr/predictedspeeds.cc): a DCT-II, its first 200 numbers in 16 bits, in base64."""
    global COSINES
    if COSINES is None:
        COSINES = [[math.cos(math.pi / BUCKETS * (n + 0.5) * c) for n in range(BUCKETS)] for c in range(COEFFICIENTS)]
    numbers = [sum(a * b for a, b in zip(row, buckets)) for row in COSINES]
    numbers[0] *= 1 / math.sqrt(2)
    scale = math.sqrt(2 / BUCKETS)
    return base64.b64encode(struct.pack(f">{COEFFICIENTS}h", *(round(scale * one) for one in numbers))).decode()


def parts(edge):
    """An edge's (level, tile, number) from the engine's own id."""
    return edge & 7, edge >> 3 & 0x3FFFFF, edge >> 25


def tile_path(level, tile):
    """Where a tile's file is, without its ending: 2/000/756/897."""
    size = LEVELS[level]
    most = int(360 / size) * int(180 / size) - 1
    digits = len(str(most))
    digits += -digits % 3
    name = str(tile).zfill(digits)
    return "/".join([str(level), *(name[i:i + 3] for i in range(0, digits, 3))])


def ways_to_edges(text):
    """valhalla_ways_to_edges' file: way,direction,edge,direction,edge..."""
    found = defaultdict(list)
    for line in text.splitlines():
        way, *rest = (int(part) for part in line.split(",") if part.strip())
        for forward, edge in zip(rest[::2], rest[1::2]):
            found[way, forward].append(edge)
    return found


def files(learned, edges):
    """{tile: lines} for valhalla_add_predicted_traffic. learned: History.learned()."""
    roads = defaultdict(dict)
    for way, forward, day, hour, long, took, empty in learned:
        roads[way, forward][day, hour] = (long, took, empty)
    tiles = defaultdict(list)
    for (way, forward), seen in roads.items():
        on = edges.get((way, forward), ())
        if not on:
            continue  # not on the map any more
        speed = sum(long for long, _, _ in seen.values()) / sum(empty for _, _, empty in seen.values()) * 3.6
        speeds = encode(week(speed, seen))
        for edge in on:
            level, tile, number = parts(edge)
            # No one speed for the day or the night: those would count where no time is asked for, too.
            tiles[tile_path(level, tile)].append(f"{level}/{tile}/{number},0,0,{speeds}")
    return tiles


def docker(*command):
    """NATRO_NAVIGATION_DOCKER: what to call instead, on a server (deploy/natro-valhalla)."""
    call = (os.environ.get("NATRO_NAVIGATION_DOCKER") or "docker").split()
    done = subprocess.run([*call, *command], capture_output=True, text=True, timeout=900)
    if done.returncode:
        raise SystemExit(f"docker {command[0]} failed: {(done.stderr or done.stdout)[-600:]}")


def inside(*command):
    docker("exec", CONTAINER, *command)


def main():
    load_env(HERE / ".env")
    drives = Path(os.environ.get("NATRO_NAVIGATION_DRIVES") or DEFAULT_PATH)
    data = Path(os.environ.get("NATRO_NAVIGATION_ENGINE_DATA") or HERE / "data" / "valhalla")
    traffic, built = data / "learned_speeds", data / "file_hashes.txt"  # what it was given last; when its map was built
    if not built.exists():
        return print("The map engine has no map yet: start it first.")
    if not needed(drives, traffic, built):
        return print("Nothing new from drives.")
    learned, started = History(Valhalla(), None, drives).learned(), time.monotonic()
    listed, tiles = data / "way_edges.txt", data / "valhalla_tiles"
    if learned and (not listed.exists() or listed.stat().st_mtime < built.stat().st_mtime):
        inside("valhalla_ways_to_edges", "-c", f"{INSIDE}/valhalla.json", "-i",
               f'{{"mjolnir":{{"tile_dir":"{INSIDE}/valhalla_tiles","tile_extract":""}}}}')
        shutil.move(tiles / "way_edges.txt", listed)
    shutil.rmtree(traffic, ignore_errors=True)
    traffic.mkdir()
    for name, lines in (files(learned, ways_to_edges(listed.read_text())) if learned else {}).items():
        file = traffic / f"{name}.csv"
        file.parent.mkdir(parents=True, exist_ok=True)
        file.write_text("edge_id,freeflow_speed,constrained_speed,historical_speeds\n" + "\n".join(lines) + "\n",
                        newline="\n")
    # On a copy: the tiles as built stay as they are, and each night starts from them. So a drive that was deleted is
    # gone from here too.
    config = (f'{{"mjolnir":{{"tile_dir":"{INSIDE}/learned_tiles","tile_extract":"{INSIDE}/learned.tar",'
              f'"traffic_extract":""}}}}')
    inside("sh", "-c", f"rm -rf {INSIDE}/learned_tiles {INSIDE}/learned.tar && "
                       f"cp -r {INSIDE}/valhalla_tiles {INSIDE}/learned_tiles")
    if learned:
        inside("valhalla_add_predicted_traffic", "-c", f"{INSIDE}/valhalla.json", "-i", config, "-j", "2",
               f"{INSIDE}/learned_speeds")
    inside("valhalla_build_extract", "-c", f"{INSIDE}/valhalla.json", "-i", config, "-O")
    inside("sh", "-c", f"mv {INSIDE}/learned.tar {INSIDE}/valhalla_tiles.tar && rm -rf {INSIDE}/learned_tiles")
    docker("restart", CONTAINER)
    answers()
    if not learned:
        shutil.rmtree(traffic)
    print(f"{len({one[:2] for one in learned})} roads learned, {time.monotonic() - started:.0f} s")


def needed(drives, traffic, built):
    """Whether the drives, or the engine's own map, changed since it was given them."""
    if not traffic.exists():
        return drives.exists() and drives.stat().st_size > 0 and bool(History(None, None, drives).learned())
    last = traffic.stat().st_mtime
    return not drives.exists() or drives.stat().st_mtime > last or built.stat().st_mtime > last


def answers(seconds=120):
    url = os.environ.get("VALHALLA_URL") or "http://127.0.0.1:8002"
    until = time.monotonic() + seconds
    while time.monotonic() < until:
        try:
            if httpx.get(f"{url}/status", timeout=3).status_code == 200:
                return
        except httpx.TransportError:
            pass
        time.sleep(1)
    sys.exit("The map engine didn't come back.")


if __name__ == "__main__":
    main()
