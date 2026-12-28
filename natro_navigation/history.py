"""Recorded drives: GPS points, matched to roads by the map engine, kept as how fast each road went and when.

Only for people who turned it on, and only from their own phones: nothing of Mapbox's ever comes here. The points are
deleted once a drive is matched. What's kept is each road's metres and seconds, by OpenStreetMap way and direction
(the engine's own ids change each time its map is built), with the kind of day and the hour.
"""
import hashlib
import json
import math
import os
import sqlite3
import threading
import time
from datetime import datetime
from pathlib import Path

from pydantic import BaseModel, Field

from natro_navigation import days
from natro_navigation.engine import unpack
from natro_navigation.errors import TrafficError, Unavailable
from natro_navigation.query import Point

DEFAULT_PATH = Path(__file__).parent.parent / "data" / "private" / "drives.db"
AREA = (41.35, 44.45, 41.95, 45.25)  # the map's: south, west, north, east
WORST_ACCURACY = 50  # metres
PAUSE = 5 * 60  # seconds without moving, or without a point: the drive is over
STILL = 80  # metres: closer than this to where it stood is not moving
SETTLED = 10 * 60  # seconds after its last point that a drive is looked at: phones send late
GAP = 90  # seconds between two points, at most, to say how fast the road between them went
LEAST_METRES, LEAST_SECONDS = 800, 120
WALKING = 4.2  # metres a second: a drive goes faster than this at some point
MOST_KM_H = 160
MOST_OF_ROAD = 0.6  # of a piece of road, driven, to count
MOST_POINTS = 5000  # in one request
OLDEST = 7 * 24 * 3600

TABLES = """
CREATE TABLE IF NOT EXISTS people (person TEXT PRIMARY KEY, since INTEGER);
CREATE TABLE IF NOT EXISTS points (person TEXT, at INTEGER, lat REAL, lng REAL, PRIMARY KEY (person, at)) WITHOUT ROWID;
CREATE TABLE IF NOT EXISTS drives (id INTEGER PRIMARY KEY, person TEXT, at INTEGER, seconds INTEGER, metres INTEGER,
    predicted INTEGER, start TEXT, finish TEXT);
CREATE TABLE IF NOT EXISTS pieces (id TEXT PRIMARY KEY, way INTEGER, forward INTEGER, name TEXT, metres REAL,
    km_h REAL, shape TEXT);
CREATE TABLE IF NOT EXISTS passes (drive INTEGER REFERENCES drives ON DELETE CASCADE, piece TEXT, day TEXT,
    hour INTEGER, metres REAL, seconds REAL);
CREATE INDEX IF NOT EXISTS passes_when ON passes (day, hour);
CREATE INDEX IF NOT EXISTS passes_drive ON passes (drive);
"""


class Fix(BaseModel):
    """One GPS point. at: epoch seconds. accuracy: metres."""
    at: float
    lat: float = Field(ge=-90, le=90)
    lng: float = Field(ge=-180, le=180)
    accuracy: float | None = None


def metres(a, b):
    """Between two (lat, lng)."""
    return math.hypot((a[0] - b[0]) * 111320, (a[1] - b[1]) * 111320 * math.cos(math.radians(a[0])))


class History:
    """engine: engine.Valhalla. places: for the names of where a drive began and ended."""

    def __init__(self, engine, places, path=None, now=time.time):
        self.engine, self.places, self.now = engine, places, now
        path = Path(path or os.environ.get("NATRO_NAVIGATION_DRIVES") or DEFAULT_PATH)
        path.parent.mkdir(parents=True, exist_ok=True)
        self.lock = threading.RLock()
        self.db = sqlite3.connect(path, check_same_thread=False)
        self.db.execute("PRAGMA foreign_keys = ON")
        self.db.execute("PRAGMA secure_delete = ON")  # a deleted point is gone from the file too
        self.db.executescript(TABLES)

    # --- who

    def is_on(self, person):
        with self.lock:
            return self.db.execute("SELECT 1 FROM people WHERE person = ?", (person,)).fetchone() is not None

    def turn(self, person, on):
        with self.lock, self.db:
            if on:
                self.db.execute("INSERT OR IGNORE INTO people VALUES (?, ?)", (person, int(self.now())))
            else:
                self.db.execute("DELETE FROM people WHERE person = ?", (person,))
                self.db.execute("DELETE FROM points WHERE person = ?", (person,))

    def forget(self, person):
        """Everything of theirs, and no more recording."""
        self.turn(person, False)
        with self.lock, self.db:
            self.db.execute("DELETE FROM drives WHERE person = ?", (person,))
            self.db.execute("DELETE FROM pieces WHERE id NOT IN (SELECT piece FROM passes)")

    def forget_drive(self, person, id):
        with self.lock, self.db:
            if not self.db.execute("DELETE FROM drives WHERE id = ? AND person = ?", (id, person)).rowcount:
                raise TrafficError("There's no such drive.")
            self.db.execute("DELETE FROM pieces WHERE id NOT IN (SELECT piece FROM passes)")

    # --- points in

    def add(self, person, fixes):
        """Keeps the points that can be used; says how many."""
        if not self.is_on(person):
            raise TrafficError("Recording is off. Turn it on under My drives first.")
        south, west, north, east = AREA
        now = self.now()
        good = [(person, int(one.at), one.lat, one.lng) for one in fixes[:MOST_POINTS]
                if (one.accuracy is None or one.accuracy <= WORST_ACCURACY) and now - OLDEST < one.at < now + 60
                and south < one.lat < north and west < one.lng < east]
        with self.lock, self.db:
            self.db.executemany("INSERT OR IGNORE INTO points VALUES (?, ?, ?, ?)", good)
        return len(good)

    # --- drives out of them

    def run(self, stop):
        """In a thread of its own, until stop (an Event) is set."""
        while not stop.wait(120):
            try:
                self.settle()
            except TrafficError:
                pass  # the engine is down: the points wait
            except Exception as e:  # only the kind: the rest could be private
                print(f"A drive couldn't be matched: {type(e).__name__}", flush=True)

    def settle(self, person=None, finished=False):
        """Matches the drives that are over, and deletes their points. finished: the person says it's over.
        Returns how many drives were kept."""
        kept = 0
        with self.lock:
            people = [person] if person else [row[0] for row in self.db.execute("SELECT DISTINCT person FROM points")]
            for one in people:
                points = self.db.execute("SELECT at, lat, lng FROM points WHERE person = ? ORDER BY at",
                                         (one,)).fetchall()
                if not points or not finished and self.now() - points[-1][0] < SETTLED:
                    continue
                for track in split(points):
                    kept += self._keep(one, track)
                with self.db:
                    self.db.execute("DELETE FROM points WHERE person = ? AND at <= ?", (one, points[-1][0]))
        return kept

    def _keep(self, person, track):
        if not is_drive(track):
            return False
        matched = self.engine.match([(lat, lng, at) for at, lat, lng in track])
        found = passes(matched, [at for at, *_ in track]) if matched else []
        if not found:
            return False
        begun, over = track[0], track[-1]
        moment = datetime.fromtimestamp(begun[0], days.TBILISI)
        predicted = self._predicted(track, moment)
        with self.db:
            drive = self.db.execute(
                "INSERT INTO drives (person, at, seconds, metres, predicted, start, finish) VALUES (?,?,?,?,?,?,?)",
                (person, begun[0], over[0] - begun[0], round(sum(one["metres"] for one in found)), predicted,
                 self._near(begun), self._near(over))).lastrowid
            for one in found:
                then = datetime.fromtimestamp(one["at"], days.TBILISI)
                self.db.execute("INSERT OR IGNORE INTO pieces VALUES (?,?,?,?,?,?,?)", (
                    one["id"], one["way"], one["forward"], one["name"], one["long"], one["km_h"],
                    json.dumps(one["shape"])))
                self.db.execute("INSERT INTO passes VALUES (?,?,?,?,?,?)", (
                    drive, one["id"], days.kind(then.date()), then.hour, one["metres"], one["seconds"]))
        return True

    def _predicted(self, track, moment):
        """What the engine says the same drive takes at that time, by the drives before this one."""
        middle = [track[len(track) * part // 4] for part in (1, 2, 3)] if len(track) > 8 else []
        try:
            route = self.engine.route([Point(lat=lat, lng=lng) for _, lat, lng in (track[0], *middle, track[-1])],
                                      when=days.like(moment))
        except Unavailable:
            return None
        return round(sum(route[0])) if route else None

    def _near(self, point):
        """The area it's in, by name: no address."""
        areas = [place for place in self.places.all if place.category == "area"]
        nearest = min(areas, key=lambda place: metres((place.lat, place.lng), point[1:]), default=None)
        return nearest.name if nearest else ""

    # --- what they show

    def drives(self, person, most=50):
        with self.lock:
            rows = self.db.execute("SELECT id, at, seconds, metres, predicted, start, finish FROM drives "
                                   "WHERE person = ? ORDER BY at DESC LIMIT ?", (person, most)).fetchall()
        return [{"id": id, "at": datetime.fromtimestamp(at, days.TBILISI).isoformat(timespec="minutes"),
                 "minutes": round(seconds / 60), "km": round(long / 1000, 1),
                 "predicted_minutes": None if predicted is None else round(predicted / 60), "from": start, "to": finish}
                for id, at, seconds, long, predicted, start, finish in rows]

    def waiting(self, person):
        with self.lock:
            return self.db.execute("SELECT COUNT(*) FROM points WHERE person = ?", (person,)).fetchone()[0]

    def hours(self, person):
        """{kind of day: {hour: how many times longer than on empty roads}}, where there's a drive."""
        with self.lock:
            rows = self.db.execute(
                "SELECT day, hour, SUM(passes.seconds) / SUM(passes.metres / (km_h / 3.6)) FROM passes "
                "JOIN pieces ON pieces.id = piece JOIN drives ON drives.id = drive WHERE person = ? GROUP BY day, hour",
                (person,)).fetchall()
        found = {}
        for day, hour, slower in rows:
            found.setdefault(day, {})[hour] = round(slower, 2)
        return found

    def jams(self, person, day, hour):
        """How each road went at an hour, for the map: slower is times longer than on an empty road."""
        with self.lock:
            rows = self.db.execute(
                "SELECT name, km_h, shape, SUM(passes.metres), SUM(passes.seconds), COUNT(DISTINCT drive) FROM passes "
                "JOIN pieces ON pieces.id = piece JOIN drives ON drives.id = drive "
                "WHERE person = ? AND day = ? AND hour = ? GROUP BY piece", (person, day, hour)).fetchall()
        return [{"name": name, "km_h": round(long / seconds * 3.6), "slower": round(km_h / (long / seconds * 3.6), 2),
                 "drives": drives, "line": json.loads(shape)}
                for name, km_h, shape, long, seconds, drives in rows]

    def learned(self):
        """[(way, forward, day, hour, metres, seconds, seconds on an empty road)] from everyone's drives, for the
        engine (learn.py). Holidays apart: a week has none."""
        with self.lock:
            return self.db.execute(
                "SELECT way, forward, day, hour, SUM(passes.metres), SUM(passes.seconds), "
                "SUM(passes.metres / (km_h / 3.6)) FROM passes JOIN pieces ON pieces.id = piece "
                "WHERE day != 'holiday' GROUP BY way, forward, day, hour").fetchall()


def split(points):
    """[(at, lat, lng)] in order, cut where it stopped for PAUSE or no point came for as long."""
    tracks, track, stood = [], [], None
    for point in points:
        if track and point[0] - track[-1][0] >= PAUSE:
            tracks.append(track)
            track, stood = [], None
        if stood is None or metres(stood[1:], point[1:]) > STILL:
            stood = point
        elif point[0] - stood[0] >= PAUSE:  # still there: it ended when it got there
            track = [one for one in track if one[0] <= stood[0]]
            if len(track) > 1:
                tracks.append(track)
            track = []
            continue
        track.append(point)
    return [one for one in [*tracks, track] if len(one) > 1]


def is_drive(track):
    long = sum(metres(a[1:], b[1:]) for a, b in zip(track, track[1:]))
    if long < LEAST_METRES or track[-1][0] - track[0][0] < LEAST_SECONDS:
        return False
    # Over about a minute, so one wrong point doesn't make a walk a drive.
    for i, start in enumerate(track):
        after = next((one for one in track[i + 1:] if one[0] - start[0] >= 45), None)
        if after and metres(start[1:], after[1:]) / (after[0] - start[0]) > WALKING:
            return True
    return False


def passes(matched, times):
    """Each piece of road a matched drive went over: how much of it, and how long that took. The time between two
    points is shared out by distance over the roads between them."""
    edges, spots = matched["edges"], unpack(matched["shape"])
    starts, so_far = [], 0.0
    for edge in edges:
        starts.append(so_far)
        so_far += edge["length"] * 1000
    fixes = []
    for point, at in zip(matched["matched_points"], times):
        number = point.get("edge_index", -1)
        if point["type"] != "unmatched" and 0 <= number < len(edges):
            fixes.append((starts[number] + point.get("distance_along_edge", 0) * edges[number]["length"] * 1000, at,
                          number))
    driven, took, seen = [0.0] * len(edges), [0.0] * len(edges), [None] * len(edges)
    for (here, at, first), (there, then, last) in zip(fixes, fixes[1:]):
        if there < here or then <= at or then - at > GAP:
            continue
        if (there - here) / (then - at) * 3.6 > MOST_KM_H:
            continue
        for number in range(first, last + 1):
            long = edges[number]["length"] * 1000
            part = min(there, starts[number] + long) - max(here, starts[number])
            share = part / (there - here) if there > here else 1 / (last - first + 1)
            driven[number] += max(part, 0)
            took[number] += (then - at) * max(share, 0)
            if seen[number] is None:
                seen[number] = at
    found = []
    for edge, metres_, seconds, at in zip(edges, driven, took, seen):
        long = edge["length"] * 1000
        if at is None or not edge.get("way_id") or long < 5 or metres_ < long * MOST_OF_ROAD or seconds <= 0:
            continue
        shape = [[round(lng, 5), round(lat, 5)]
                 for lng, lat in spots[edge["begin_shape_index"]:edge["end_shape_index"] + 1]]
        key = f"{edge['way_id']} {edge['forward']} {shape[0]} {shape[-1]}"
        found.append({"id": hashlib.sha1(key.encode()).hexdigest()[:16], "way": edge["way_id"],
                      "forward": bool(edge["forward"]), "name": (edge.get("names") or [""])[0], "long": long,
                      "km_h": max(edge["speed"], 5), "shape": shape, "metres": metres_, "seconds": seconds, "at": at})
    return found


