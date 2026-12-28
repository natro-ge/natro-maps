"""The metro and bus network, from the OpenStreetMap file build_data.py makes (it runs this too):

    uv run scripts/build_transit.py

data/transit.db: the stops, the lines with their stops in order, how far along the line each stop is, and the line's
shape on the map. How often they go and how fast isn't in OpenStreetMap: that's natro_navigation/timetable.json.
"""
import json
import math
import re
import sqlite3
import sys
import time
from pathlib import Path

import osmium

DATA = Path(__file__).parent.parent / "data"
METRES = 111320  # in a degree of latitude
ACROSS = math.cos(math.radians(41.7))  # and this much of it in one of longitude here
NEAR = 90  # metres from a line's road to its stop, at most
SIMPLER = 5  # metres a line's shape may be off


def flat(lat, lng):
    return lng * METRES * ACROSS, lat * METRES


def metres(a, b):
    return math.dist(flat(*a), flat(*b))


def chain(ways):
    """A line's roads, joined in order: [(node, lat, lng)]. Each way is such a list, in OpenStreetMap's own direction."""
    line = []
    for number, way in enumerate(ways):
        after = {node[0] for node in ways[number + 1]} if number + 1 < len(ways) else set()
        ring = len(way) > 2 and way[0][0] == way[-1][0]
        if not line:
            if ring:
                end = next((i for i, node in enumerate(way) if node[0] in after), len(way) - 1)
                line = way[:end + 1]
            else:
                line = way[::-1] if way[0][0] in after and way[-1][0] not in after else list(way)
            continue
        last = line[-1][0]
        at = next((i for i, node in enumerate(way) if node[0] == last), None)
        if ring and at is not None:  # a roundabout: round it to where the next road leaves
            turned = way[at:-1] + way[:at + 1]
            end = next((i for i, node in enumerate(turned) if i and node[0] in after), len(turned) - 1)
            line += turned[1:end + 1]
        elif at is not None:
            onward, back = way[at + 1:], way[:at][::-1]
            ends = [part for part in (onward, back) if part]
            line += next((part for part in ends if part[-1][0] in after), max(ends, key=len, default=[]))
        else:  # a gap in the map
            here = line[-1][1:]
            line += way if metres(here, way[0][1:]) <= metres(here, way[-1][1:]) else way[::-1]
    return line


def simplify(points):
    """Fewer points, none of those left out further than SIMPLER from the line (Douglas-Peucker)."""
    keep, parts = {0, len(points) - 1}, [(0, len(points) - 1)]
    spots = [flat(*point) for point in points]
    while parts:
        first, last = parts.pop()
        far, at = 0, None
        for i in range(first + 1, last):
            off = beside(spots[i], spots[first], spots[last])[0]
            if off > far:
                far, at = off, i
        if far > SIMPLER:
            keep.add(at)
            parts += [(first, at), (at, last)]
    return [points[i] for i in sorted(keep)]


def beside(spot, start, end):
    """How far a spot is from a straight piece, and how far along the piece it is."""
    (x, y), (ax, ay), (bx, by) = spot, start, end
    dx, dy = bx - ax, by - ay
    long = dx * dx + dy * dy
    share = min(max(((x - ax) * dx + (y - ay) * dy) / long, 0), 1) if long else 0
    return math.hypot(x - ax - share * dx, y - ay - share * dy), share * math.sqrt(long)


def along(points, stops):
    """Metres along the line for each stop, never going back. A line can pass a stop twice, so the whole order is
    weighed together."""
    spots, so_far = [flat(*point) for point in points], [0.0]
    for a, b in zip(spots, spots[1:]):
        so_far.append(so_far[-1] + math.dist(a, b))
    choices = []
    for stop in stops:
        spot, found, best = flat(*stop), [], None
        for i in range(len(spots) - 1):
            off, on = beside(spot, spots[i], spots[i + 1])
            if off < NEAR:
                if best is None or off < best[0]:
                    best = (off, so_far[i] + on)
            elif best:
                found.append(best)
                best = None
        choices.append(found + [best] if best else found)
    # ways[position] = (cost, positions): the best way to place the stops so far, the last one there.
    ways = [(0.0, [0.0])]
    for found in choices:
        placed = []
        for off, position in found:
            before = [way for way in ways if way[1][-1] <= position + 1]
            if before:
                cost, positions = min(before, key=lambda way: way[0])
                placed.append((cost + off, [*positions, max(position, positions[-1])]))
        # Or it isn't by the road as mapped: placed with the one before it, and spread out below.
        placed += [(cost + 3 * NEAR, [*positions, positions[-1]]) for cost, positions in ways]
        ways = sorted(placed, key=lambda way: way[0])[:40]
    positions = min(ways, key=lambda way: way[0])[1][1:]
    for i in range(1, len(positions)):  # two stops at one spot can't be: as far as they are on the map
        apart = metres(stops[i - 1], stops[i])
        if positions[i] - positions[i - 1] < apart / 2:
            positions[i] = positions[i - 1] + apart
    return positions


def minutes(tags):
    """How often it goes, in minutes, when the map says."""
    said = tags.get("interval") or tags.get("standard_service_frequency", "")
    if found := re.fullmatch(r"(\d+):(\d\d)(?::\d\d)?", said):
        return int(found[1]) * 60 + int(found[2])
    found = re.search(r"\d+(?!.*\d)", said)
    return int(found[0]) if found else None


def kind_of(tags):
    ref = tags["ref"]
    if tags.get("network:en") == "Rustavi Local Bus Route":
        return "rustavi to tbilisi" if "Tbilisi" in tags.get("name:en", "") else "rustavi"
    if ref.isdecimal() and 300 <= int(ref) <= 310:
        return "corridor"
    return "minibus" if ref.isdecimal() and int(ref) >= 400 else "city"


def build(source):
    """The rows of the three tables."""
    routes, areas = [], []
    for relation in osmium.FileProcessor(str(source), osmium.osm.RELATION):
        tags, members = dict(relation.tags), [(m.type, m.ref, m.role) for m in relation.members]
        if tags.get("route") in ("bus", "subway") and tags.get("ref"):
            routes.append((relation.id, tags, members))
        elif tags.get("public_transport") == "stop_area":
            areas.append([ref for type, ref, _ in members if type == "n"])
    halts = {ref for _, _, members in routes for type, ref, role in members
             if type == "n" and role.startswith(("platform", "stop"))}
    in_areas = {ref for area in areas for ref in area}
    roads = {ref for _, _, members in routes for type, ref, role in members if type == "w" and role != "platform"}
    nodes, ways = {}, {}
    for thing in osmium.FileProcessor(str(source)).with_locations():
        if thing.is_node() and (thing.id in halts or thing.id in in_areas):
            nodes[thing.id] = (thing.lat, thing.lon, dict(thing.tags))
        elif thing.is_way() and thing.id in roads:
            ways[thing.id] = [(n.ref, n.location.lat, n.location.lon) for n in thing.nodes if n.location.valid()]

    def named(tags):
        return tags.get("name:en") or tags.get("name", ""), tags.get("name:ka") or tags.get("name", "")

    stops, station_of = {}, {}
    for area in areas:
        station = next((ref for ref in area if nodes.get(ref, (0, 0, {}))[2].get("station") == "subway"), None)
        if station is None:
            continue
        lat, lng, tags = nodes[station]
        stops[f"n{station}"] = (f"n{station}", "station", *named(tags), lat, lng, f"n{station}")
        doors = [ref for ref in area if nodes.get(ref, (0, 0, {}))[2].get("railway") == "subway_entrance"] or [station]
        for door in doors:
            stops[f"d{door}"] = (f"d{door}", "door", *named(tags), *nodes[door][:2], f"n{station}")
        station_of.update(dict.fromkeys(area, f"n{station}"))

    lines, calls = [], []
    for id, tags, members in routes:
        metro = tags["route"] == "subway"
        halts = [(ref, role) for type, ref, role in members
                 if type == "n" and role.startswith(("stop",) if metro else ("platform", "stop")) and ref in nodes]
        often = minutes(tags)
        if len(halts) < 3 or often and often > 180:
            continue
        joined = chain([ways[ref] for type, ref, role in members
                        if type == "w" and role != "platform" and len(ways.get(ref, ())) > 1])
        spots = [nodes[ref][:2] for ref, _ in halts]
        shape = simplify([point[1:] for point in joined] if len(joined) > 1 else spots)
        name = tags.get("name:en") or tags.get("name", "")
        to = re.split(r"\s*[→:]\s*", name.replace("\xa0", " "))[-1]
        line = name.split(":")[0] if metro else ""
        lines.append((id, "metro" if metro else "bus", tags["ref"], line, to, "metro" if metro else kind_of(tags), often,
                      tags.get("opening_hours") or tags.get("operating_hours") or "",
                      json.dumps([[round(lng, 5), round(lat, 5)] for lat, lng in shape])))
        for order, ((ref, role), at) in enumerate(zip(halts, along(shape, spots))):
            stop = station_of.get(ref) if metro else f"n{ref}"
            if metro and stop is None:
                raise SystemExit(f"The metro stop {ref} of {name} is in no station.")
            if stop not in stops:
                lat, lng, about = nodes[ref]
                stops[stop] = (stop, "bus", *named(about), lat, lng, stop)
            calls.append((id, order, stop, round(at), not role.endswith("exit_only"), not role.endswith("entry_only")))
    return list(stops.values()), lines, calls


def save(stops, lines, calls, target):
    part = target.with_name("part-" + target.name)
    part.unlink(missing_ok=True)
    db = sqlite3.connect(part)
    db.execute("CREATE TABLE stops (id TEXT PRIMARY KEY, kind TEXT, name TEXT, name_ka TEXT, lat REAL, lng REAL, "
               "station TEXT)")
    db.execute("CREATE TABLE lines (id INTEGER PRIMARY KEY, kind TEXT, ref TEXT, name TEXT, towards TEXT, sort TEXT, "
               "every INTEGER, hours TEXT, shape TEXT)")
    db.execute("CREATE TABLE calls (line INTEGER, number INTEGER, stop TEXT, metres INTEGER, on_ok INTEGER, "
               "off_ok INTEGER, PRIMARY KEY (line, number)) WITHOUT ROWID")
    db.executemany("INSERT INTO stops VALUES (?,?,?,?,?,?,?)", stops)
    db.executemany("INSERT INTO lines VALUES (?,?,?,?,?,?,?,?,?)", lines)
    db.executemany("INSERT INTO calls VALUES (?,?,?,?,?,?)", calls)
    db.commit()
    db.close()
    part.replace(target)


def main(source=DATA / "osm" / "area.osm.pbf", target=DATA / "transit.db"):
    stops, lines, calls = build(source)
    save(stops, lines, calls, target)
    print(f"{len(lines):6} metro and bus lines (each direction), {len(stops)} stops")


if __name__ == "__main__":
    start = time.monotonic()
    main()
    print(f"{time.monotonic() - start:.0f} s", file=sys.stderr)
