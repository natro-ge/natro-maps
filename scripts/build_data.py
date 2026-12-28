"""Builds the data from an OpenStreetMap file of Georgia (https://download.geofabrik.de/europe/georgia.html):

    uv run scripts/build_data.py data/osm/georgia-261224.osm.pbf

- data/osm/area.osm.pbf: Tbilisi, Rustavi and around
- data/valhalla/area.osm.pbf: the same with a speed on each main road, for the map engine
- data/valhalla/valhalla.json: our settings for it; it fills in the rest itself when it starts
- data/valhalla/default_speeds.json: speeds for the small roads
- data/places.db: the places a trip can stop at, areas, streets and house numbers
- data/transit.db: the metro and bus lines (build_transit.py)
"""
import collections
import filecmp
import json
import math
import shutil
import sqlite3
import sys
import time
from pathlib import Path

import build_transit
import osmium

DATA = Path(__file__).parent.parent / "data"
SOUTH, NORTH, WEST, EAST = 41.35, 41.95, 44.45, 45.25


# The one-to-many search. Valhalla's own choice took over 9 s and 1.2 GB for one place to 860, against 0.6 s and 126 MB,
# and was up to 4 minutes off its own routes on 5 of 144 pairs (this one: none).
ENGINE = {"thor": {"source_to_target_algorithm": "timedistancematrix"},
          "service_limits": {"auto": {"max_matrix_location_pairs": 20000}}}


def settings(target):
    """Ours over what's there."""
    config = json.loads(target.read_text(encoding="utf-8")) if target.exists() else {}
    config.setdefault("thor", {}).update(ENGINE["thor"])
    config.setdefault("service_limits", {}).setdefault("auto", {}).update(ENGINE["service_limits"]["auto"])
    target.write_text(json.dumps(config, indent=2), encoding="utf-8", newline="\n")


def clip(source, target):
    """What touches the box: ways whole, and relations with at least one member there."""
    inside, ways, corners = set(), set(), set()
    for node in osmium.FileProcessor(source, osmium.osm.NODE):
        if SOUTH <= node.lat <= NORTH and WEST <= node.lon <= EAST:
            inside.add(node.id)
    for way in osmium.FileProcessor(source, osmium.osm.WAY):
        refs = [node.ref for node in way.nodes]
        if not inside.isdisjoint(refs):
            ways.add(way.id)
            corners.update(refs)
    keep = {"n": inside | corners, "w": ways}
    part = target.with_name("part-" + target.name)
    with osmium.SimpleWriter(str(part), overwrite=True) as out:
        for thing in osmium.FileProcessor(source):
            if thing.is_relation():
                if any(member.ref in keep.get(member.type, ()) for member in thing.members):
                    out.add_relation(thing)
            elif thing.id in keep["n" if thing.is_node() else "w"]:
                out.add(thing)
    part.replace(target)


# How fast a main road goes when it's clear, as a share of its limit: lights and crossings are most of the rest.
# Estimates, until recorded drives say better (PLAN.md, milestone 5). Without them Valhalla takes a daytime average for
# each kind of road (its default_speeds.json, which wins over any tag), and gave Tbilisi's riverside highways 35 km/h where the signs say 60 to 80.
# Never tune these with Mapbox's times: its terms forbid making data from its results.
CLEAR = {"motorway": 0.95, "trunk": 0.85, "primary": 0.7, "secondary": 0.65, "tertiary": 0.65}
# Georgia's limits where no sign is mapped.
LIMITS = {"GE:urban": 60, "GE:rural": 80, "GE:motorway": 110}
# km/h where no limit is mapped: the limit in town, and narrow streets slower than their limit.
UNSIGNED = {"motorway": 104, "trunk": 51, "primary": 42, "secondary": 39, "tertiary": 30}
# The rest of the roads, in Valhalla's own form: from motorways down to service roads. Main roads are left out (null),
# as this would win over the speeds above.
SMALL = {"way": [None] * 5 + [25, 20, 10], "link_exiting": [50, 40, 30, 25, 20], "link_turning": [40, 28, 24, 20, 18],
         "roundabout": [40, 30, 25, 22, 20, 18, 15, 10], "driveway": 10, "alley": 8, "parking_aisle": 10,
         "drive-through": 8}
SPEEDS = [{"iso3166-1": "GE", "rural": SMALL, "suburban": SMALL, "urban": SMALL}]


def clear_speed(tags):
    """km/h for a main road with no traffic; None to leave it to Valhalla."""
    kind, sign = tags.get("highway"), tags.get("maxspeed", "")
    if kind not in CLEAR or "maxspeed:practical" in tags:
        return None
    limit = LIMITS.get(sign) or (int(sign) if sign.isdecimal() else 0)
    return round(limit * CLEAR[kind]) if limit else UNSIGNED[kind]


def with_speeds(source, target):
    """The map with maxspeed:practical on main roads, the tag Valhalla takes a road's real speed from."""
    # Written outside the engine's folder, as it builds every .pbf it finds there.
    speeds, wanted = target.with_name("default_speeds.json"), json.dumps(SPEEDS)
    part, count = source.with_name("part-speeds.osm.pbf"), 0
    with osmium.SimpleWriter(str(part), overwrite=True) as out:
        for thing in osmium.FileProcessor(str(source)):
            speed = clear_speed(thing.tags) if thing.is_way() else None
            if speed:
                count += 1
                thing = thing.replace(tags={**dict(thing.tags), "maxspeed:practical": str(speed)})
            out.add(thing)
    if (target.exists() and filecmp.cmp(part, target, shallow=False)
            and speeds.exists() and speeds.read_text(encoding="utf-8") == wanted):
        part.unlink()
        return count
    part.replace(target)
    speeds.write_text(wanted, encoding="utf-8")
    # The engine keeps its old roads even when the map changes, so they go: it builds new ones when it starts.
    target.with_name("valhalla_tiles.tar").unlink(missing_ok=True)
    shutil.rmtree(target.with_name("valhalla_tiles"), ignore_errors=True)
    print("New roads: start the engine again to build them.")
    return count


CATEGORIES = {
    "pharmacy": {"amenity": {"pharmacy"}},
    "fuel": {"amenity": {"fuel"}},
    "charging": {"amenity": {"charging_station"}},
    "parking": {"amenity": {"parking"}},
    "car wash": {"amenity": {"car_wash"}},
    "atm": {"amenity": {"atm"}},
    "bank": {"amenity": {"bank"}},
    "currency exchange": {"amenity": {"bureau_de_change"}},
    "cafe": {"amenity": {"cafe"}},
    "restaurant": {"amenity": {"restaurant"}},
    "fast food": {"amenity": {"fast_food"}},
    "hospital": {"amenity": {"hospital"}},
    "clinic": {"amenity": {"clinic"}},
    "post office": {"amenity": {"post_office"}},
    "supermarket": {"shop": {"supermarket"}},
    "grocery": {"shop": {"supermarket", "convenience", "greengrocer"}},
    "bakery": {"shop": {"bakery"}},
    "mall": {"shop": {"mall"}},
    "flowers": {"shop": {"florist"}},
    # Not a kind of stop: only for going there by name.
    "landmark": {"leisure": {"park", "stadium", "sports_centre", "garden"}, "aeroway": {"aerodrome"},
                 "tourism": {"attraction", "museum", "hotel", "zoo", "theme_park"}, "railway": {"station"},
                 "amenity": {"university", "theatre", "cinema", "school", "bus_station", "courthouse", "townhall"},
                 "natural": {"water"}, "shop": {"department_store"}},
    "area": {"place": {"city", "town", "village", "suburb", "neighbourhood", "quarter"}},
}
# Two streets of one name are one street if they are this close, in degrees (about 3 km).
SAME_STREET = 0.03


def names(tags):
    """Shown, Georgian and English."""
    own, english = tags.get("name", ""), tags.get("name:en", "")
    return english or own, tags.get("name:ka", own), english


def places(source):
    """The rows of the places table."""
    rows, stations, entrances, stops_of, lines_of, streets = [], {}, {}, {}, {}, {}
    middles, terminals, airports = {}, [], []
    for thing in osmium.FileProcessor(source).with_locations():
        tags = thing.tags
        if thing.is_way() and (corners := [node.location for node in thing.nodes if node.location.valid()]):
            middles[thing.id] = (sum(c.lat for c in corners) / len(corners), sum(c.lon for c in corners) / len(corners))
        if not len(tags):
            continue
        if tags.get("aeroway") == "terminal" and "name" not in tags or "iata" in tags:
            at = middles.get(thing.id) if thing.is_way() else next(
                (middles[m.ref] for m in thing.members if m.ref in middles), None) if thing.is_relation() else None
            if at and "iata" in tags:
                airports.append((f"{thing.type_str()}{thing.id}", names(tags), at))
            elif at:
                terminals.append(at)
        if thing.is_relation():
            nodes = [member.ref for member in thing.members if member.type == "n"]
            if tags.get("route") == "subway":
                for node in nodes:
                    lines_of[node] = f"{names(tags)[0].split(':')[0]} ({tags.get('ref', '')})"
            elif tags.get("public_transport") == "stop_area":
                stops_of[thing.id] = nodes
            continue
        if thing.is_node():
            lat, lng = thing.lat, thing.lon
            if tags.get("railway") == "subway_entrance":
                entrances[thing.id] = (lat, lng)
                continue
            if tags.get("railway") == "station" and tags.get("station") == "subway":
                stations[thing.id] = (*names(tags), lat, lng, tags.get("opening_hours", ""))
                continue
        else:
            if thing.id not in middles:
                continue
            lat, lng = middles[thing.id]
            if "highway" in tags and "name" in tags:
                middle = corners[len(corners) // 2]
                streets.setdefault(tags["name"], []).append((thing.id, names(tags), middle.lat, middle.lon))
                continue
        if tags.get("access") in ("private", "no") or not (SOUTH <= lat <= NORTH and WEST <= lng <= EAST):
            continue
        shown, georgian, english = names(tags)
        for category, wanted in CATEGORIES.items():
            if any(tags.get(key) in values for key, values in wanted.items()):
                place = f"{'n' if thing.is_node() else 'w'}{thing.id}"
                brand = tags.get("brand:en") or tags.get("brand") or tags.get("operator:en", "")
                if category in ("area", "landmark") and not shown:
                    continue
                rows.append((f"{place} {category}", category, shown or brand or category, lat, lng, place, georgian,
                             english, brand, "", tags.get("opening_hours", "")))
    for place, (shown, georgian, english), at in airports:
        # At its terminal: the middle of an airport is its runway.
        lat, lng = min(terminals, key=lambda t: math.dist(t, at), default=at)
        rows.append((place, "airport", shown, lat, lng, place, georgian, english, "", "", ""))
    rows += metro(stations, entrances, stops_of, lines_of)
    for parts in streets.values():
        rows += whole_streets(parts)
    return rows


def metro(stations, entrances, stops_of, lines_of):
    """A row for each entrance: that's where a car stops, which can be far from the platform below."""
    rows, used = [], set()
    for nodes in stops_of.values():
        station = next((node for node in nodes if node in stations), None)
        if station is None:
            continue
        shown, georgian, english, lat, lng, hours = stations[station]
        line = next((lines_of[node] for node in nodes if node in lines_of), "")
        doors = [node for node in nodes if node in entrances] or [station]
        used.add(station)
        for door in doors:
            at = entrances.get(door, (lat, lng))
            rows.append((f"n{door}", "metro", shown, *at, f"n{station}", georgian, english, "", line, hours))
    if missing := stations.keys() - used:
        raise SystemExit(f"Metro stations without a stop_area: {[stations[node][0] for node in missing]}")
    return rows


def whole_streets(parts):
    """One row for each street: the part nearest its middle."""
    rows, groups = [], []
    for part in parts:
        for group in groups:
            if any(abs(part[2] - other[2]) + abs(part[3] - other[3]) < SAME_STREET for other in group):
                group.append(part)
                break
        else:
            groups.append([part])
    for group in groups:
        lat, lng = (sum(part[i] for part in group) / len(group) for i in (2, 3))
        way, (shown, georgian, english), lat, lng = min(group, key=lambda p: abs(p[2] - lat) + abs(p[3] - lng))
        rows.append((f"w{way}", "street", shown, lat, lng, f"w{way}", georgian, english, "", "", ""))
    return rows


def addresses(source, rows):
    """Every house number with its street, whose English name is the nearest such street's."""
    streets = {}
    for _, category, _, lat, lng, _, georgian, english, *_ in rows:
        if category == "street" and english:
            streets.setdefault(georgian, []).append((lat, lng, english))
    found = []
    for thing in osmium.FileProcessor(source).with_locations():
        number, street = thing.tags.get("addr:housenumber"), thing.tags.get("addr:street")
        if not number or not street or thing.is_relation():
            continue
        if thing.is_node():
            lat, lng = thing.lat, thing.lon
        else:
            corners = [node.location for node in thing.nodes if node.location.valid()]
            if not corners:
                continue
            lat, lng = sum(c.lat for c in corners) / len(corners), sum(c.lon for c in corners) / len(corners)
        known = min(streets.get(street, ()), key=lambda one: math.dist(one[:2], (lat, lng)), default=None)
        found.append((number, street, known[2] if known else "", round(lat, 6), round(lng, 6)))
    return found


def save(rows, houses, target):
    part = target.with_name("part-" + target.name)
    part.unlink(missing_ok=True)
    db = sqlite3.connect(part)
    db.execute("CREATE TABLE places (id TEXT PRIMARY KEY, category TEXT, name TEXT, lat REAL, lng REAL, grp TEXT, "
               "name_ka TEXT, name_en TEXT, brand TEXT, line TEXT, hours TEXT)")
    db.executemany("INSERT INTO places VALUES (?,?,?,?,?,?,?,?,?,?,?)", rows)
    db.execute("CREATE TABLE addresses (number TEXT, street TEXT, street_en TEXT, lat REAL, lng REAL)")
    db.executemany("INSERT INTO addresses VALUES (?,?,?,?,?)", houses)
    db.commit()
    db.close()
    part.replace(target)


if __name__ == "__main__":
    start = time.monotonic()
    source, area = Path(sys.argv[1]), DATA / "osm" / "area.osm.pbf"
    engine = DATA / "valhalla"
    engine.mkdir(parents=True, exist_ok=True)
    # Clipping takes over a minute, so it's done again only for a newer file.
    if not area.exists() or area.stat().st_mtime < source.stat().st_mtime:
        clip(str(source), area)
    print(f"{with_speeds(area, engine / 'area.osm.pbf'):6} roads with a speed of their own")
    settings(engine / "valhalla.json")
    rows = places(str(area))
    houses = addresses(str(area), rows)
    save(rows, houses, DATA / "places.db")
    print(f"{len(houses):6} house numbers")
    for category, count in collections.Counter(row[1] for row in rows).most_common():
        print(f"{count:6} {category}")
    build_transit.main(area)
    print(f"{time.monotonic() - start:.0f} s")
