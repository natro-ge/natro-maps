"""A city's buses, Rustavi's or Tbilisi's: their lines, stops and timetables, the next ones at a stop, and where each bus is now.

The lines and timetables are fetched once a night and kept on this disk, so they work when the city's server doesn't.
What's live is fetched while someone looks at it, once for everyone who does (bus_api.py), and all day long where the
history is collected (bus_history.py).

Timetables are in minutes from the midnight their day began at, and run past 24:00: the day ends at 4 in the morning.
"""
import json
import os
import re
import time
from array import array
from collections import defaultdict
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from functools import cached_property
from pathlib import Path

from natro_maps import bus_api
from natro_maps.bus_api import Api, Broken, Shared, rest
from natro_maps.days import TBILISI
from natro_maps.errors import TrafficError, Unavailable
from natro_maps.places import plain
from natro_maps.track import JITTER, Track, flat, unpack

DATA = Path(__file__).parent.parent / "data"
DAY_ENDS = 4  # o'clock; the guide is fetched anew then too, when no bus runs
WORTH_SAYING = timedelta(days=2)  # a copy older than this is told of
BROKEN_AGAIN = 6 * 3600  # seconds until lines the server had no answer for are tried again
LINE_EVERY, ALL_EVERY, STOP_EVERY = 10, 30, 30  # seconds: the positions change every 10
AT_ONCE = 3  # lines fetched for one question about all of them: the page soon asks for the rest
GONE = 5 * 60  # seconds without news after which a bus isn't shown any more
GAP = 90  # seconds without looking after which what a bus did before says nothing
MOVED = 30  # metres: less is only the GPS
SAVED_EVERY = 20  # lines: a fetch that's cut short goes on from there
SOON = 90  # seconds a stop's live times are good for
GEORGIAN = re.compile("[ა-ჿ]")
SAID = {"bus", "buses", "line", "route", "no", "ავტობუსი", "ავტობუსები", "ხაზი", "მარშრუტი"}  # with a number, or for one


@dataclass(frozen=True)
class City:
    """prefix: before each id of its lines and stops, as the cities number theirs alike. nights: in how many of them
    every line is fetched anew. Timetables reach 7 days ahead."""
    name: str
    url: str
    key: str
    file: str
    prefix: str = ""
    nights: int = 1


RUSTAVI = City("Rustavi", bus_api.RUSTAVI, "RUSTAVI_BUS_KEY", "buses.json")
# Its 280 lines take some 1,500 questions, or half an hour.
TBILISI_CITY = City("Tbilisi", bus_api.TBILISI, "TBILISI_BUS_KEY", "buses-tbilisi.json", "t", 5)


@dataclass(frozen=True)
class Pattern:
    """One direction of a line. stops: their ids in order. times: [(dates, [minutes at each stop])], in arrays:
    there are millions of them."""
    id: str
    line: str
    stops: tuple
    times: tuple

    @property
    def round(self):
        """It ends where it begins."""
        return self.stops[0] == self.stops[-1]

    def on(self, day):
        """The times of a day at each stop, or None when there are none. A copy that doesn't reach the day goes by
        the same day of the week."""
        said = day.isoformat()
        for dates, minutes in self.times:
            if said in dates:
                return minutes
        known = [one for dates, _ in self.times for one in dates]
        if known and not min(known) <= said <= max(known):
            for dates, minutes in self.times:
                if any(date.fromisoformat(one).weekday() == day.weekday() for one in dates):
                    return minutes
        return None


@dataclass(frozen=True)
class Line:
    """at: when it was fetched, in seconds since 1970; none when it never could be. broken: the last try failed."""
    id: str
    number: str
    name: str
    name_ka: str
    patterns: tuple = ()
    at: float | None = None
    broken: bool = False

    @property
    def waiting(self):
        """Its turn hasn't come yet in the first fetch, which takes half an hour in Tbilisi."""
        return not self.at and not self.broken


class Guide:
    """Everything that's fetched once a night."""

    def __init__(self, stops=None, lines=(), tried=0.0):
        """stops: {id: {"name", "ka", "lat", "lng"}}. tried: when all of it was last gone through."""
        self.stops, self.tried = stops or {}, tried
        self.lines = {line.id: line for line in lines}
        self.numbers = {line.number: line.id for line in lines}
        self.at = defaultdict(list)  # a stop's id -> [(line, pattern, number of the call)]
        for line in lines:
            for pattern in line.patterns:
                for number, stop in enumerate(pattern.stops):
                    self.at[stop].append((line, pattern, number))
        self._tracks = {}

    @property
    def version(self):
        """Changes with every line that's fetched anew."""
        return round(max((line.at or 0 for line in self.lines.values()), default=0))

    def boarding(self, stop):
        """[(line, pattern, number of the call)] of the buses one can get on there: not where they end."""
        return [one for one in self.at.get(stop, ()) if one[2] < len(one[1].stops) - 1]

    @cached_property
    def names(self):
        return [(id, plain(f"{one['name']} {one['ka']}").split()) for id, one in self.stops.items() if self.at.get(id)]

    def track(self, line, pattern):
        key = line.id, pattern.id
        if key not in self._tracks:
            self._tracks[key] = Track(unpack(pattern.line), [(id, self.stops[id]["lng"], self.stops[id]["lat"])
                                                             for id in pattern.stops])
        return self._tracks[key]

    def numbers_at(self, stop):
        return sorted({line.number for line, *_ in self.at.get(stop, ())}, key=order)

    # --- on the disk

    def told(self):
        return {"tried": self.tried, "stops": self.stops, "lines": [
            {**{name: getattr(line, name) for name in ("id", "number", "name", "name_ka", "at", "broken")},
             "patterns": [{"id": one.id, "line": one.line, "stops": one.stops, "times": [
                              (dates, [",".join(map(str, stop)) for stop in table]) for dates, table in one.times]}
                          for one in line.patterns]} for line in self.lines.values()]}

    @classmethod
    def read(cls, told):
        return cls(told["stops"], [Line(**{**line, "patterns": tuple(
            Pattern(one["id"], one["line"], tuple(one["stops"]), tuple(
                (tuple(dates), [packed(stop) for stop in table]) for dates, table in one["times"]))
            for one in line["patterns"])}) for line in told["lines"]], told["tried"])


class Buses:
    def __init__(self, api, path=None, clock=time.monotonic, now=lambda: datetime.now(TBILISI), city=RUSTAVI):
        self.api, self.clock, self.now, self.city = api, clock, now, city
        self.path = Path(path or (city is RUSTAVI and os.environ.get("NATRO_MAPS_BUSES")) or DATA / city.file)
        self.shared, self.seen = Shared(clock), {}
        self.history = None  # a bus_history.BusHistory, which is told of every look
        self.changed = None  # see follow()
        self.guide = Guide()
        if self.path.exists():
            try:
                self.guide = Guide.read(json.loads(self.path.read_text(encoding="utf-8")))
            except (ValueError, KeyError, TypeError):
                print("The kept bus timetables can't be read: they're fetched anew.", flush=True)

    @classmethod
    def from_env(cls, city=RUSTAVI):
        """None without a key: the page then has none of its buses. ..._BUS_URL: another way to its server (deploy/bus-relay.py)."""
        api = Api.from_env(city.key, os.environ.get(city.key.replace("_KEY", "_URL")) or city.url)
        return cls(api, city=city) if api else None

    def _ours(self, id):
        return self.city.prefix + id

    def _theirs(self, id):
        return id.removeprefix(self.city.prefix)

    # --- once a night

    def run(self, stop):
        """In a thread of its own, until stop (an Event) is set."""
        fails, after = 0, 0.0
        while not stop.is_set():
            if self.clock() >= after and self.due():
                try:
                    self.refresh(pause=stop.wait)
                    fails = 0
                    self._tell()
                except Unavailable as e:
                    fails += 1
                    after = self.clock() + 6 * rest(fails)
                    print(f"The bus timetables weren't fetched: {e}", flush=True)
                except Exception as e:  # an answer in another shape than before: the kept copy goes on
                    fails += 1
                    after = self.clock() + BROKEN_AGAIN
                    print(f"The bus timetables weren't fetched: {type(e).__name__}", flush=True)
            stop.wait(60)

    def follow(self, changed):
        """Calls changed(guide) now, and again after each night's fetch."""
        self.changed = changed
        self._tell()

    def _tell(self):
        try:
            if self.changed:
                self.changed(self.guide)
        except Exception as e:  # whoever goes by the guide goes on with what they had
            print(f"Trips don't have the new bus timetables: {type(e).__name__}", flush=True)

    def _night(self):
        """When the guide should last have been fetched, in seconds since 1970."""
        now = self.now()
        last = now.replace(hour=DAY_ENDS, minute=0, second=0, microsecond=0)
        return (last if last <= now else last - timedelta(days=1)).timestamp()

    def due(self):
        broken = any(line.broken for line in self.guide.lines.values())
        return self.guide.tried < self._night() or broken and self.now().timestamp() - self.guide.tried > BROKEN_AGAIN

    def refresh(self, pause=time.sleep):
        """Everything, one after another. A line that can't be fetched keeps what's known of it."""
        night, old = self._night(), self.guide
        stops = self._stops()
        said = [{self._ours(one["id"]): one for one in self.api.get("/v3/routes", hurry=False, modes="BUS", locale=locale)}
                for locale in ("en", "ka")]
        if not stops or not said[0]:
            raise Broken("The city's bus server gave no lines.")
        lines = {}
        for id, one in said[0].items():
            before = old.lines.get(id)
            lines[id] = Line(id, one["shortName"], *names(one["longName"], said[1].get(id, one)["longName"]),
                             *((before.patterns, before.at, before.broken) if before else ()))
        # A stop that's gone from the list may still be on a line that can't be fetched.
        kept = {**old.stops, **stops}
        self.guide = Guide(kept, lines.values(), old.tried)
        for number, id in enumerate(self._wanted(lines.values(), night), 1):
            line = lines[id]
            try:
                patterns, more = self._patterns(id, pause)
                kept = {**more, **kept}
                lines[id] = Line(id, line.number, line.name, line.name_ka, patterns, self.now().timestamp())
            except Broken:
                lines[id] = Line(id, line.number, line.name, line.name_ka, line.patterns, line.at, True)
            except Unavailable:
                self._write()
                raise
            self.guide = Guide(kept, lines.values(), old.tried)  # each is there to use as soon as it's in
            if number % SAVED_EVERY == 0:
                self._write()
        self.guide.tried = self.now().timestamp()
        self._write()

    def _wanted(self, lines, night):
        """The lines to fetch now: the ones that never were or failed, and this night's share of the rest."""
        lines = list(lines)
        missing = {line.id for line in lines if not line.at or line.broken}
        old = sorted((line for line in lines if line.id not in missing and line.at < night), key=lambda line: line.at)
        share = -(-len(lines) // self.city.nights) - sum(line.id not in missing and line.at >= night for line in lines)
        missing |= {line.id for line in old[:max(share, 0)]}
        return [line.id for line in lines if line.id in missing]

    def _stops(self):
        english, georgian = ({self._ours(one["id"]): one for one in self.api.get("/v2/stops", hurry=False, locale=locale)}
                             for locale in ("en", "ka"))
        found = {}
        for id, one in english.items():
            name, ka = names(one["name"], georgian.get(id, one)["name"])
            found[id] = {"name": name, "ka": ka, "lat": one["lat"], "lng": one["lon"]}
        return found

    def _patterns(self, id, pause):
        """(its directions, the stops on them)"""
        found, stops, id = [], {}, self._theirs(id)
        ids = [one["patternSuffix"] for one in self.api.get(f"/v3/routes/{id}", hurry=False, locale="en")["patterns"]]
        pause(1)
        shapes = self.api.get(f"/v3/routes/{id}/polylines", hurry=False, patternSuffixes=",".join(ids))
        for one in ids:
            pause(1)
            calls = self.api.get(f"/v3/routes/{id}/stops", hurry=False, patternSuffix=one, locale="en")
            for call in calls:
                stops[self._ours(call["id"])] = {"name": call["name"], "ka": "", "lat": call["lat"], "lng": call["lon"]}
            pause(1)
            table = self.api.get(f"/v3/routes/{id}/schedule", hurry=False, patternSuffix=one, locale="en")
            order = [call["id"] for call in calls]
            if len(order) < 2 or not shapes.get(one, {}).get("encodedValue"):
                raise Broken("The city's bus server gave a line with nothing on it.")
            times = tuple((tuple(block["serviceDates"]), [packed(minutes(call["arrivalTimes"])) for call in block["stops"]])
                          for block in table if [call["id"] for call in block["stops"]] == order)
            found.append(Pattern(one, shapes[one]["encodedValue"], tuple(self._ours(stop) for stop in order), times))
        if not found:
            raise Broken("The city's bus server gave a line that goes nowhere.")
        return tuple(sorted(found, key=lambda one: one.id, reverse=True)), stops  # 1:01 first: from Rustavi

    def _write(self):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        part = self.path.with_suffix(".part")
        part.write_text(json.dumps(self.guide.told(), ensure_ascii=False), encoding="utf-8")
        part.replace(self.path)

    # --- the guide

    def _ready(self):
        if not any(line.patterns for line in self.guide.lines.values()):
            raise Unavailable("The bus timetables are being fetched for the first time. Try again in a few minutes.")
        return self.guide

    def today(self):
        """The day whose timetable is on, and the minutes since its midnight."""
        now = self.now().astimezone(TBILISI)
        day = (now - timedelta(hours=DAY_ENDS)).date()
        return day, (now - datetime(day.year, day.month, day.day, tzinfo=TBILISI)).total_seconds() / 60

    def _old(self, at):
        """The day a copy is from, when it's old enough to say so."""
        if at is None or self.now().timestamp() - at < WORTH_SAYING.total_seconds():
            return None
        return datetime.fromtimestamp(at, TBILISI).date().isoformat()

    def _stop(self, id):
        return {"id": id, **self.guide.stops[id]}

    def _to(self, line, pattern):
        """Where a direction goes: its last stop, or the streets of a loop. town: when it goes to another one."""
        if pattern.round:
            return {"to": line.name, "to_ka": line.name_ka, "town": "", "round": True}
        first, last = (self.guide.stops[pattern.stops[end]] for end in (0, -1))
        return {"to": last["name"], "to_ka": last["ka"], "town": town(last) if town(last) != town(first) else "",
                "round": False}

    @staticmethod
    def _times(pattern, day, number):
        times = pattern.on(day)
        return times[number] if times else []

    def _hours(self, pattern, day):
        """The first and the last bus of a day from the first stop, and the least and most minutes between two."""
        first = self._times(pattern, day, 0)
        gaps = [b - a for a, b in zip(first, first[1:])]
        return {"first": first[0] if first else None, "last": first[-1] if first else None,
                "every": [min(gaps), max(gaps)] if gaps else None}

    def overview(self):
        """Every line and stop, as the map and the list of lines need them."""
        guide, (day, _) = self._ready(), self.today()
        lines = [{"id": line.id, "number": line.number, "name": line.name, "ka": line.name_ka, "waiting": line.waiting, "patterns": [
            {"id": one.id, "line": one.line, **self._to(line, one), **self._hours(one, day)} for one in line.patterns]}
            for line in sorted(guide.lines.values(), key=lambda line: order(line.number))]
        stops = [{**self._stop(id), "lines": guide.numbers_at(id)} for id in guide.stops if guide.at.get(id)]
        return {"version": guide.version, "lines": lines, "stops": stops,
                "old": min((old for line in guide.lines.values() if (old := self._old(line.at))), default=None)}

    def line(self, id):
        """A line up close: its stops in order and today's times at each."""
        line, (day, minute) = self._ready().lines.get(id), self.today()
        if not line:
            raise TrafficError("That bus isn't on the city's list any more.")
        directions = []
        for one in line.patterns:
            track, times = self.guide.track(line, one), one.on(day)
            directions.append({"id": one.id, "line": one.line, **self._to(line, one), **self._hours(one, day),
                               "stops": [{**self._stop(stop), "at": round(track.at(metres), 3)}
                                         for stop, metres in zip(one.stops, track.stops)],
                               "times": [list(stop) for stop in times] if times else [[] for _ in one.stops], "table": bool(one.times),
                               "tomorrow": [next(iter(self._times(one, day + timedelta(days=1), number)), None)
                                            for number in range(len(one.stops))]})
        return {"id": id, "number": line.number, "name": line.name, "ka": line.name_ka, "waiting": line.waiting, "directions": directions,
                "day": day.isoformat(), "minute": int(minute), "old": self._old(line.at), "version": self.guide.version}

    def find(self, text, most=3):
        """Lines by number and stops by name, in either alphabet."""
        words = plain(text).split()
        numbers = [word for word in words if word not in SAID]
        guide = self.guide
        lines = [line for line in guide.lines.values() if len(numbers) == 1 and plain(line.number) == numbers[0]]
        found = []
        if any(len(word) > 1 and not word[0].isdigit() for word in numbers):
            wanted = [word for word in words if word not in {"stop", "bus", "გაჩერება"}] or words
            found = [id for id, own in guide.names if all(any(one.startswith(word) for one in own) for word in wanted)]
            # The one more buses stop at is meant sooner.
            found.sort(key=lambda id: -len(guide.numbers_at(id)))
        return {"lines": [{"id": line.id, "number": line.number, "name": line.name, "ka": line.name_ka} for line in lines],
                "stops": [{**self._stop(id), "lines": guide.numbers_at(id)} for id in found[:most]]}

    def near(self, lat, lng, metres):
        """The numbers that stop around a point."""
        x, y = flat(lng, lat)
        found = set()
        for id in self.guide.at:
            across, up = flat(self.guide.stops[id]["lng"], self.guide.stops[id]["lat"])
            if (across - x) ** 2 + (up - y) ** 2 <= metres ** 2:
                found.update(self.guide.numbers_at(id))
        return found

    # --- at a stop

    def stop(self, id, line=None):
        """The next buses at a stop: live where they are, by the timetable where not. line: only that one's."""
        guide = self._ready()
        if id not in guide.stops:
            raise TrafficError("That stop isn't on the city's list any more.")
        kept = self.shared.get(("stop", id), STOP_EVERY, lambda: self.api.get(
            f"/v2/stops/{self._theirs(id)}/arrival-times", locale="en", ignoreScheduledArrivalTimes="false"))
        age = self.shared.age(kept)
        live = age is not None and age < SOON
        day, minute = self.today()
        coming = [told for one in kept.value if (told := self._coming(one, age, minute))
                  and line in (None, told["line"])] if live else []
        have = {(one["line"], one["pattern"]) for one in coming}
        by_table, tomorrow = {}, []
        for its, one, number in guide.boarding(id):
            if line not in (None, its.id):
                continue
            tomorrow += self._times(one, day + timedelta(days=1), number)[:1]
            left = [at for at in self._times(one, day, number) if at >= int(minute)]
            key = its.id, one.id
            if left and key not in have and (key not in by_table or left[0] < by_table[key]["at"]):
                by_table[key] = self._told(its, one, left[0] - minute, False, minute)
        found = {}
        for one in sorted([*coming, *by_table.values()], key=lambda one: one["minutes"]):  # a loop may pass twice
            found.setdefault((one["line"], one["pattern"], one["live"], one["minutes"]), one)
        found = list(found.values())
        for one in found:
            one["last"] = self._is_last(id, one, day, minute, found)
        return {**self._stop(id), "lines": guide.numbers_at(id), "next": found, "live": live,
                "tomorrow": min(tomorrow, default=None) if not found else None,
                "old": min((old for line, *_ in guide.at.get(id, ()) if (old := self._old(line.at))), default=None),
                "again": max(STOP_EVERY - (age or 0), 5)}

    def _coming(self, said, age, minute):
        """One of the server's own next buses. How late it says a bus is can't be trusted, so that isn't told."""
        live = bool(said.get("realtime")) and said.get("realtimeArrivalMinutes") is not None
        away = said.get("realtimeArrivalMinutes" if live else "scheduledArrivalMinutes")
        if away is None or not live and away < 0:
            return None
        away = max(away - age / 60, 0)
        line = self.guide.lines.get(self.guide.numbers.get(said["shortName"]))
        pattern = next((one for one in line.patterns if one.id == said.get("patternSuffix")), None) if line else None
        if pattern:
            return self._told(line, pattern, away, live, minute)
        return {"line": None, "pattern": None, "number": said["shortName"], "to": said.get("headsign") or "", "to_ka": "",
                "town": "", "round": False, "minutes": round(away), "at": round(minute + away), "live": live}

    def _told(self, line, pattern, away, live, minute):
        return {"line": line.id, "pattern": pattern.id, "number": line.number, **self._to(line, pattern),
                "minutes": max(round(away), 0), "at": round(minute + away), "live": live}

    def _is_last(self, stop, one, day, minute, found):
        """Whether no other bus of its line comes after it today."""
        if not one["line"] or any(other is not one and other["at"] > one["at"] and (other["line"], other["pattern"]) ==
                                  (one["line"], one["pattern"]) for other in found):
            return False
        times = [at for line, pattern, number in self.guide.boarding(stop)
                 if (line.id, pattern.id) == (one["line"], one["pattern"]) for at in self._times(pattern, day, number)]
        return bool(times) and max(times) <= one["at"]

    # --- where they are

    def live(self, line=None, everything=False):
        """Where the buses of a line are, or of all of them. again: seconds until it's worth asking again."""
        guide = self._ready()
        if line and (line not in guide.lines or not guide.lines[line].patterns):
            raise TrafficError("The city's server doesn't say where this bus is.")
        told = {line: self._positions(line, LINE_EVERY)} if line else {}
        waits = [LINE_EVERY if told[line]["failing"] else LINE_EVERY - told[line]["age"]] if line else []
        if everything:
            others = [id for id, one in guide.lines.items() if one.patterns and id != line]
            ready = self._oldest(others)
            told |= {id: self._positions(id, ALL_EVERY) for id in ready[:AT_ONCE]}
            failed = any(told[id]["failing"] for id in ready[:AT_ONCE])
            told |= {id: self._positions(id) for id in others if id not in told}
            missing = any(told[id]["age"] is None or told[id]["age"] > 2 * ALL_EVERY for id in ready[AT_ONCE:])
            waits.append(0.3 if missing and not failed else 5)
        return {"version": guide.version, "lines": told, "again": round(max(min(waits, default=LINE_EVERY), 0.3), 1)}

    def look(self, ids):
        """Fetches the one of these lines whose news is oldest, if it's old enough."""
        for id in self._oldest(ids)[:1]:
            self._positions(id, ALL_EVERY)

    def _oldest(self, ids):
        """The oldest news first, and none that's just been refused."""
        kept = {id: self.shared.peek(("line", id)) for id in ids}
        return sorted((id for id in ids if kept[id].not_before <= self.clock()),
                      key=lambda id: -1 if kept[id].at is None else kept[id].at)

    def _positions(self, id, every=None):
        """every: none to take what's there. stamp: tells one fetch from the next, in seconds."""
        key = "line", id
        kept = self.shared.get(key, every, lambda: self._fetch_positions(id, every == LINE_EVERY)) if every \
            else self.shared.peek(key)
        age = self.shared.age(kept)
        there = kept.value if age is not None and age < GONE else []
        return {"age": None if age is None else round(age, 1), "failing": kept.failing, "buses": there,
                "stamp": kept.at}

    def _fetch_positions(self, id, hurry):
        line = self.guide.lines[id]
        said = self.api.get(f"/v3/routes/{self._theirs(id)}/positions", hurry,
                            patternSuffixes=",".join(sorted(one.id for one in line.patterns)))
        now, before, found = self.clock(), self.seen.get(id, {}), {}
        told, passed = [], []
        for pattern in line.patterns:
            track = self.guide.track(line, pattern)
            for bus in said.get(pattern.id) or ():
                key, here = (pattern.id, bus["vehicleId"]), flat(bus["lon"], bus["lat"])
                was = before.get(key)
                if was and now - was["seen"] > GAP:
                    was = None
                next_stop = bus.get("nextStopId") and self._ours(bus["nextStopId"])
                spot = track.find(bus["lon"], bus["lat"], bus.get("heading"), next_stop,
                                  was and was["metres"], now - was["seen"] if was else 0)
                metres = spot.metres if spot else None
                if spot and was and was["metres"] is not None and -JITTER <= track.ahead(was["metres"], metres) < 0:
                    metres = was["metres"]  # it didn't go back: the GPS did
                stands = was and (here[0] - was["here"][0]) ** 2 + (here[1] - was["here"][1]) ** 2 <= MOVED ** 2
                found[key] = {"metres": metres, "seen": now, "here": was["here"] if stands else here,
                              "since": was["since"] if stands else now}
                passed.append((pattern, track, bus["vehicleId"], metres))
                told.append({"id": bus["vehicleId"], "pattern": pattern.id, "lat": bus["lat"], "lng": bus["lon"],
                             "at": None if metres is None else round(track.at(metres), 4), "heading": bus.get("heading"),
                             "next": None if metres is None else track.next(metres, next_stop),
                             "still": round(now - found[key]["since"])})
        self.seen[id] = found
        if self.history:
            self.history.saw(line, passed, self.now().timestamp())
        return told


def town(stop):
    return "Rustavi" if stop["lat"] < 41.61 and stop["lng"] > 44.9 else "Tbilisi"


def names(english, georgian):
    """(the name to show, the Georgian one when that's another). Many English ones are Georgian all the same."""
    english, georgian = (" ".join(one.split()).replace(" )", ")") for one in (english, georgian))
    if GEORGIAN.search(english):
        return georgian or english, ""
    return english or georgian, "" if georgian == english else georgian


def minutes(times):
    """"6:35,24:22" as minutes from midnight."""
    found = []
    for one in times.split(","):
        hour, colon, minute = one.strip().partition(":")
        if colon:
            found.append(int(hour) * 60 + int(minute))
    return sorted(found)


def packed(stop):
    """The minutes at a stop as they're kept: "395,410", or a list in copies from before 2026-12-29."""
    return array("H", map(int, stop.split(",")) if stop and isinstance(stop, str) else stop or ())


def order(number):
    """10 after 9, and 10ა after 10."""
    digits = re.match(r"\d*", number).group()
    return int(digits or 0), number

