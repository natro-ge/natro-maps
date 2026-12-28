"""The metro's timetable: how often trains go at any hour, and where they'd be by it.

It comes from the server of Tbilisi's buses (bus_api.py). It's not live: that has no word of where the trains really are.

Without that server's key it's in the GTFS file Transitous uses for Tbilisi, made by volunteers. That has each line one
way only (its "return" trips are copies of the same ones), so the other way is then taken to leave its own end at the
same minutes: `guessed`.

Without either, or with a copy that's too old, the metro goes by timetable.json, as it did before.
"""
import csv
import io
import json
import math
import time
import zipfile
from bisect import bisect_left
from collections import defaultdict
from datetime import date, datetime, timedelta
from itertools import pairwise
from pathlib import Path

import httpx

from natro_navigation import days
from natro_navigation.buses import minutes
from natro_navigation.errors import Unavailable
from natro_navigation.transit import ACROSS, METRES, lighter

URL = "https://jbb.ghsq.de/gtfs/ge-tbilisi.gtfs.zip"
DEFAULT_PATH = Path(__file__).parent.parent / "data" / "metro.json"
DAY = 24 * 3600
AGAIN, AFTER_FAILING = 7 * DAY, 6 * 3600  # seconds until it's fetched again
TOO_OLD = 60 * DAY  # by then the estimates are as good
BIGGEST = 80_000_000  # bytes; it's 9 million
SAME_PLACE = 1000  # metres between a line's first station here and there, at most
AHEAD = 90 * 60  # seconds of departures the map gets at once
COMING = 3


def read(data):
    """The metro in a GTFS file: [{ref, start, ride, days}]. start: its first station. ride: minutes from there to each
    station. days: for Monday to Sunday, the minutes trains leave the first station."""
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as file:
            def rows(name):
                return csv.DictReader(io.TextIOWrapper(file.open(name), "utf-8-sig"))
            routes = {one["route_id"]: one["route_short_name"] for one in rows("routes.txt") if one["route_type"] == "1"}
            trips = {one["trip_id"]: one for one in rows("trips.txt") if one["route_id"] in routes}
            week = {one["service_id"]: [one[day] == "1" for day in ("monday", "tuesday", "wednesday", "thursday", "friday",
                                                                 "saturday", "sunday")] for one in rows("calendar.txt")}
            places = {one["stop_id"]: (float(one["stop_lat"]), float(one["stop_lon"])) for one in rows("stops.txt")
                      if one["stop_lat"]}
            calls = _calls(file, trips)
    except (zipfile.BadZipFile, KeyError, ValueError, StopIteration) as e:
        raise Unavailable(f"The metro's timetable is in another shape than before ({type(e).__name__}).") from None
    found = defaultdict(lambda: ([set() for _ in range(7)], []))
    for id, stops in calls.items():
        stops.sort()
        first = stops[0][2]
        leaves, rides = found[routes[trips[id]["route_id"]], tuple(stop for _, stop, _ in stops)]
        rides.append([at - first for *_, at in stops])
        for day, goes in enumerate(week.get(trips[id]["service_id"], ())):
            if goes:
                leaves[day].add(first)
    lines = [{"ref": ref, "start": list(places[stops[0]]), "ride": [round(sum(one) / len(one), 2) for one in zip(*rides)],
              "days": [sorted(one) for one in leaves]} for (ref, stops), (leaves, rides) in found.items()]
    if not lines or not all(sound(one) for one in lines):
        raise Unavailable("The metro's timetable has something missing.")
    return lines


def ask(api):
    """The same from the server of Tbilisi's buses, each way with its own times."""
    lines = []
    try:
        for route in api.get("/v3/routes", hurry=False, modes="SUBWAY", locale="en"):
            path = f"/v3/routes/{route['id']}"
            for pattern in api.get(path, hurry=False, locale="en")["patterns"]:
                way = {"hurry": False, "patternSuffix": pattern["patternSuffix"], "locale": "en"}
                first = api.get(f"{path}/stops", **way)[0]
                leaves, rides = [set() for _ in range(7)], []
                for block in api.get(f"{path}/schedule", **way):
                    times = [minutes(stop["arrivalTimes"]) for stop in block["stops"]]
                    if len({len(stop) for stop in times}) == 1:
                        rides += [[at - train[0] for at in train] for train in zip(*times)]
                    for day in block["serviceDates"]:
                        leaves[date.fromisoformat(day).weekday()].update(times[0])
                lines.append({"ref": route["shortName"], "start": [first["lat"], first["lon"]],
                              "ride": [round(sum(one) / len(one), 2) for one in zip(*rides)],
                              "days": [sorted(one) for one in leaves]})
    except (KeyError, IndexError, TypeError, ValueError) as e:
        raise Unavailable(f"The metro's timetable is in another shape than before ({type(e).__name__}).") from None
    if not lines or not all(sound(one) for one in lines):
        raise Unavailable("The metro's timetable has something missing.")
    return lines


def _calls(file, trips):
    """{trip: [(number, stop, minute)]}. It's 100 MB with the buses, so only the metro's rows are taken apart."""
    calls = defaultdict(list)
    with io.TextIOWrapper(file.open("stop_times.txt"), "utf-8-sig") as lines:
        names = next(csv.reader([next(lines)]))
        id, stop, number, leaves = (names.index(one) for one in ("trip_id", "stop_id", "stop_sequence", "departure_time"))
        for row in csv.reader(one for one in lines if one.split(",", id + 1)[id].strip('"') in trips):
            hour, minute, _ = row[leaves].split(":")
            calls[row[id]].append((int(row[number]), row[stop], int(hour) * 60 + int(minute)))
    return calls


def sound(line):
    """Whether it can be a metro line's: trains all week, most of the day, that go forward."""
    return len(line["ride"]) > 1 and all(a < b for a, b in pairwise(line["ride"])) and all(
        len(day) > 50 and day[-1] - day[0] > 12 * 60 for day in line["days"])


class Trains:
    """One direction of a line of transit.Transit, by the newest timetable there is."""

    def __init__(self, metro, line, first, last):
        """first, last: (lat, lng) of its ends."""
        self.metro, self.ref, self.count, self.ends = metro, line.ref, len(line.calls), (first, last)

    def _told(self):
        """(the line in the timetable, whether it's really the other way's), or None."""
        same = [one for one in self.metro.fresh() if one["ref"] == self.ref and len(one["ride"]) == self.count]
        for end, guessed in zip(self.ends, (False, True)):
            for one in same:
                if _away(one["start"], end) < SAME_PLACE:
                    return one, guessed
        return None

    @property
    def guessed(self):
        told = self._told()
        return bool(told and told[1])

    def ride(self):
        """Seconds from the first station to each."""
        told = self._told()
        if not told:
            return None
        ride = told[0]["ride"]
        return [60 * (ride[-1] - at) for at in reversed(ride)] if told[1] else [60 * at for at in ride]

    def leaves(self, start, end):
        """When trains leave the first station between two moments, in seconds since 1970."""
        told = self._told()
        if not told:
            return []
        day, last, found = start.astimezone(days.TBILISI).date() - timedelta(days=1), end.astimezone(days.TBILISI).date(), []
        while day <= last:
            midnight = int(datetime(day.year, day.month, day.day, tzinfo=days.TBILISI).timestamp())
            found += [at for minute in told[0]["days"][_weekday(day)]
                      if start.timestamp() <= (at := midnight + 60 * minute) <= end.timestamp()]
            day += timedelta(days=1)
        return found

    def gap(self, moment):
        """Seconds between two trains around a moment, halfway along the line. None when it isn't known."""
        told = self._told()
        if not told:
            return None
        here = moment.astimezone(days.TBILISI) - timedelta(minutes=told[0]["ride"][-1] / 2)
        times = told[0]["days"][_weekday(here.date())]
        # Its minutes are whole, so 2.5 between two is 2 and 3 in turn: four of them together tell.
        first = min(max(bisect_left(times, here.hour * 60 + here.minute) - 2, 0), len(times) - 5)
        return (times[first + 4] - times[first]) * 60 / 4


def _weekday(day):
    return 6 if days.kind(day) == "holiday" else day.weekday()


def _away(a, b):
    return math.dist((a[0] * METRES, a[1] * METRES * ACROSS), (b[0] * METRES, b[1] * METRES * ACROSS))


class Metro:
    def __init__(self, path=None, fetch=None, clock=time.time, api=None):
        """api: bus_api.Api, Tbilisi's."""
        self.path, self.fetch, self.clock = Path(path or DEFAULT_PATH), fetch or download, clock
        self.api, self.at, self.lines, self.own = api, 0, [], False  # own: from the city, not the volunteers
        try:
            kept = json.loads(self.path.read_text(encoding="utf-8"))
            self.at, self.lines = kept["at"], kept["lines"]
            self.own = kept.get("own", False)
        except (OSError, ValueError, KeyError, TypeError):
            pass  # it's fetched, then

    def fresh(self):
        return self.lines if self.clock() - self.at < TOO_OLD else []

    def join(self, transit):
        """From now on the network's metro goes by this, whenever it's there."""
        for line in transit.lines:
            if line.kind == "metro" and len(line.calls) > 1:
                line.trains = Trains(self, line, *((transit.points[line.calls[end][0]].lat, transit.points[line.calls[end][0]].lng)
                                                   for end in (0, -1)))

    def run(self, stop):
        """In a thread of its own, until stop (an Event) is set."""
        after = 0
        while not stop.is_set():
            due = self.clock() - self.at >= AGAIN or self.api and not self.own
            if due and self.clock() >= after:
                try:
                    self.refresh()
                    if self.api and not self.own:
                        after = self.clock() + AFTER_FAILING
                except Exception as e:  # what's there goes on
                    after = self.clock() + AFTER_FAILING
                    print(f"The metro's timetable wasn't fetched: {e if isinstance(e, Unavailable) else type(e).__name__}",
                          flush=True)
            stop.wait(60)

    def refresh(self):
        lines, own = None, False
        if self.api:
            try:
                lines, own = ask(self.api), True
            except Unavailable as e:
                print(f"The metro's timetable wasn't fetched from the city: {e}", flush=True)
                if self.own and self.fresh():
                    return  # better than the volunteers'. run() tries again
        self.at, self.lines, self.own = self.clock(), lines or read(self.fetch()), own
        self.path.parent.mkdir(parents=True, exist_ok=True)
        part = self.path.with_suffix(".part")
        part.write_text(json.dumps({"at": self.at, "lines": self.lines, "own": own}), encoding="utf-8")
        part.replace(self.path)

    # --- for the page

    def moving(self, transit, now):
        """All that's needed to draw the trains for a while: each direction's line, stations and departures."""
        told = []
        for line in transit.lines:
            if line.trains and (ride := line.trains.ride()):
                points = [transit.points[stop] for stop, *_ in line.calls]
                shape = transit.shapes(line.id) or [(one.lng, one.lat) for one in points]
                long = sum(_away(a[::-1], b[::-1]) for a, b in pairwise(shape))
                told.append({"id": str(line.id), "name": line.name, "towards": line.towards, "guessed": line.trains.guessed,
                             "line": lighter(shape, 4), "ride": ride, "stations": [one.name for one in points],
                             "along": [round(min(metres / long, 1), 5) for _, metres, *_ in line.calls],
                             "leaves": line.trains.leaves(now - timedelta(seconds=ride[-1]), now + timedelta(seconds=AHEAD))})
        return {"now": now.timestamp(), "again": AHEAD * 2 // 3, "lines": told}

    @staticmethod
    def coming(transit, name, lat, lng, now):
        """The next trains by the timetable at a line's station near a point, the way it's known for: [{towards, times}]."""
        told = []
        for line in transit.lines:
            if line.name != name or not line.trains or line.trains.guessed or not (ride := line.trains.ride()):
                continue
            at = min(range(len(line.calls)), key=lambda i: _away((lat, lng), (transit.points[line.calls[i][0]].lat,
                                                                              transit.points[line.calls[i][0]].lng)))
            if at == len(line.calls) - 1:  # they end there
                continue
            there = timedelta(seconds=ride[at])
            times = [datetime.fromtimestamp(one, days.TBILISI) + there
                     for one in line.trains.leaves(now - there, now + timedelta(hours=1))][:COMING]
            if times:
                told.append({"towards": line.towards, "times": [f"{one:%H:%M}" for one in times]})
        return told


def download():
    data = bytearray()
    try:
        with httpx.stream("GET", URL, timeout=30, follow_redirects=True, headers={"User-Agent": "gtfs-reader/1.0"}) as answer:
            answer.raise_for_status()
            for part in answer.iter_bytes():
                data += part
                if len(data) > BIGGEST:
                    raise Unavailable("The metro's timetable is far bigger than before.")
    except httpx.HTTPError as e:
        raise Unavailable(f"its server isn't answering ({type(e).__name__}).") from None
    return bytes(data)
