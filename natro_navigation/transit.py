"""Trips by metro, bus and on foot, and by car to a metro station and on from there.

There's no timetable for Tbilisi to go by, only how often lines go (timetable.json), so every time here is an estimate:
a wait is half the time between two trains or buses. With no clock times in it, a trip can be worked out backwards
from its end, which gives the time left from every station at once: that's what park and ride needs.

The search is over (place, which stops are done). Places are bus stops, station entrances, platforms, a line at each
of its stops (being on board), and the places that would do for the stops asked for.
"""
import heapq
import json
import math
import os
import sqlite3
from collections import defaultdict
from dataclasses import dataclass, field, replace
from datetime import timedelta
from pathlib import Path

from natro_navigation import days
from natro_navigation.errors import TrafficError
from natro_navigation.live import Live
from natro_navigation.places import Place
from natro_navigation.query import Point
from natro_navigation.solver import KEEP, narrow

DEFAULT_PATH = Path(__file__).parent.parent / "data" / "transit.db"
TIMETABLE = Path(__file__).parent / "timetable.json"
METRES, ACROSS = 111320, math.cos(math.radians(41.7))
PACE = 1.33  # metres a second on foot
WINDING = 1.3  # a walk against the straight line, where the engine isn't asked
CHANGE_WALK = 350  # metres in a straight line, at most, between two stops when changing
ERRAND_WALK = 500  # and from a stop to a place asked for
FIRST_WALK, FIRST_WALK_TO_METRO = 1100, 1800  # and at either end of the trip
NEAREST = 4  # places of one kind looked at around each stop
# A change is a nuisance beyond its wait: one is worth it only when it saves this many seconds more.
NUISANCE = 120
LONGEST = 3 * 3600  # seconds; no trip here is worth more
LONGEST_WALK = 45 * 60  # on foot all the way, to be worth showing
PARKING_SECONDS = 5 * 60  # finding a place at the station and walking to its entrance
NEAR_STATION = 350  # metres from a station's entrance to a mapped car park
SHOWN = 3
PARK_CALLS = 4  # live checks for park and ride, on top of the car's own
SAME_LINES = 1.25  # another line on the same stretch counts if it takes at most this much longer


@dataclass(frozen=True)
class Leg:
    """kind: walk, wait, metro, bus, drive, park or stop (time at a place asked for)."""
    kind: str
    seconds: float
    start: Point
    end: Point
    lines: tuple[str, ...] = ()
    towards: str = ""
    stops: int = 0
    place: Place | None = None
    ride: tuple[int, int, int] | None = None  # line, first and last call: for its shape


@dataclass(frozen=True)
class Way:
    """One way there. kind: transit, park_ride or walk. live: the driving in it, when a provider was asked."""
    kind: str
    legs: tuple[Leg, ...]
    live: Live | None = None

    @property
    def seconds(self):
        return sum(leg.seconds for leg in self.legs)

    def spent(self, *kinds):
        return sum(leg.seconds for leg in self.legs if leg.kind in kinds)

    @property
    def rides(self):
        return tuple(leg.lines[0] for leg in self.legs if leg.kind in ("metro", "bus"))


@dataclass
class Line:
    id: int
    kind: str
    ref: str
    name: str
    towards: str
    sort: str
    every: int | None
    hours: str
    calls: list = field(default_factory=list)  # (stop's number, metres, may get on, may get off)
    first: int = 0  # the node of being on board at the first call
    ride: list = field(default_factory=list)  # seconds from each call to the next, with no traffic

    @property
    def shown(self):
        return self.name if self.kind == "metro" else self.ref


def clock(text):
    hour, minute = text.split(":")
    return int(hour) * 60 + int(minute)


class Transit:
    def __init__(self, stops, lines, times, shapes=None):
        """stops: (id, kind, name, Georgian name, lat, lng, station). lines: Line. times: timetable.json's."""
        self.stops, self.lines, self.times = stops, lines, times
        self.shapes = shapes or (lambda line: None)
        self.points = [Point(lat=s[4], lng=s[5], name=s[2] or s[3] or "a stop with no name") for s in stops]
        self.flat = [(s[5] * METRES * ACROSS, s[4] * METRES) for s in stops]
        self.number = {s[0]: i for i, s in enumerate(stops)}
        self.stations = [i for i, s in enumerate(stops) if s[1] == "station"]
        self.doors = [i for i, s in enumerate(stops) if s[1] == "door"]
        self.outside = [i for i, s in enumerate(stops) if s[1] != "station"]  # where one can walk to
        self.squares = defaultdict(list)
        for i in self.outside:
            self.squares[self._square(self.flat[i])].append(i)
        self.links = self._links()
        self.at = defaultdict(list)  # a stop's number -> (line's index, call)
        node = len(stops)
        for index, line in enumerate(lines):
            line.first = node
            node += len(line.calls)
            line.ride = [self._ride(line, a[1], b[1]) for a, b in zip(line.calls, line.calls[1:])]
            for call, (stop, *_) in enumerate(line.calls):
                self.at[stop].append((index, call))
        self.size = node
        self.line_at = [None] * len(stops) + [(index, call) for index, line in enumerate(lines)
                                              for call in range(len(line.calls))]

    @classmethod
    def load(cls, path=None, timetable=TIMETABLE):
        """The network, or None before scripts/build_transit.py has made it: trips are then by car only."""
        path = Path(path or os.environ.get("NATRO_NAVIGATION_TRANSIT") or DEFAULT_PATH)
        if not path.exists():
            return None
        where = f"{path.resolve().as_uri()}?mode=ro"
        db = sqlite3.connect(where, uri=True)
        try:
            stops = db.execute("SELECT id, kind, name, name_ka, lat, lng, station FROM stops ORDER BY id").fetchall()
            number = {stop[0]: i for i, stop in enumerate(stops)}
            lines = {row[0]: Line(*row) for row in db.execute(
                "SELECT id, kind, ref, name, towards, sort, every, hours FROM lines ORDER BY id")}
            for line, stop, *rest in db.execute("SELECT line, stop, metres, on_ok, off_ok FROM calls "
                                                "ORDER BY line, number"):
                lines[line].calls.append((number[stop], *rest))
        finally:
            db.close()

        def shape(line):  # read when it's drawn: they're most of the file
            db = sqlite3.connect(where, uri=True)
            try:
                return json.loads(db.execute("SELECT shape FROM lines WHERE id = ?", (line,)).fetchone()[0])
            finally:
                db.close()
        return cls(stops, list(lines.values()), json.loads(Path(timetable).read_text(encoding="utf-8")), shape)

    # --- how often, how fast, and when

    def _ride(self, line, start, end):
        metres = max(end - start, 1)
        if line.kind == "metro":
            return metres / (self.times["metro"]["km_h"] / 3.6)
        bus = self.times["bus"]
        open_road = min(max((metres - 1000) / 2000, 0), 1)
        km_h = bus["km_h"]["town"] + open_road * (bus["km_h"]["open"] - bus["km_h"]["town"])
        return bus["stop_seconds"] + metres / (km_h / 3.6)

    def every(self, line, part):
        """Seconds between two of a line."""
        own = self.times["lines"].get(line.ref if line.kind == "bus" else line.name, {}).get("every")
        if isinstance(own, dict):
            return own.get(part, own.get("day", 15)) * 60
        if line.kind == "metro":
            return (own or self.times["metro"]["every"][part]) * 60
        usual = own or line.every or self.times["bus"]["every"].get(line.sort, 15)
        return usual * self.times["bus"]["rarer"][part] * 60

    def runs(self, line, moment):
        """Whether it goes at a time. A line that closes at 00:30 is open into the next day."""
        here = moment.astimezone(days.TBILISI)
        own = self.times["lines"].get(line.ref if line.kind == "bus" else line.name, {})
        usual = self.times[line.kind]
        if "Sa,Su" in line.hours and days.kind(here.date()) == "working":
            return False
        opens, closes = clock(own.get("opens", usual["opens"])), clock(own.get("closes", usual["closes"]))
        closes += 24 * 60 * (closes <= opens)
        now = here.hour * 60 + here.minute
        return opens <= now < closes or now + 24 * 60 < closes

    # --- the map

    @staticmethod
    def _square(flat):
        return int(flat[0] // 500), int(flat[1] // 500)

    def near(self, flat, metres, among=None):
        """[(metres, stop)] in a straight line, nearest first."""
        x, y = self._square(flat)
        reach = int(metres // 500) + 1
        found = (i for a in range(x - reach, x + reach + 1) for b in range(y - reach, y + reach + 1)
                 for i in self.squares.get((a, b), ()))
        return sorted((away, i) for i in (found if among is None else among)
                      if (away := math.dist(flat, self.flat[i])) <= metres)

    def _links(self):
        """Walks between stops: [(stop, seconds)] for each. Doors lead to their platform, and the two Station Squares
        to each other."""
        links = [[] for _ in self.stops]
        for i in self.outside:
            links[i] += [(j, away * WINDING / PACE) for away, j in self.near(self.flat[i], CHANGE_WALK) if j != i]
        down = self.times["metro"]["platform_minutes"] * 60
        for door in self.doors:
            platform = self.number[self.stops[door][6]]
            links[door].append((platform, down))
            links[platform].append((door, down))
        for a in self.stations:
            for b in self.stations:
                if a != b and math.dist(self.flat[a], self.flat[b]) < CHANGE_WALK:
                    links[a].append((b, self.times["metro"]["change_minutes"] * 60))
        return links

    def _walks(self, point, walk):
        """{stop: seconds} on foot between a point and the stops around it. walk: the engine's, for real paths."""
        flat = (point.lng * METRES * ACROSS, point.lat * METRES)
        around = {i for _, i in self.near(flat, FIRST_WALK)[:50]}
        around |= {i for _, i in self.near(flat, FIRST_WALK_TO_METRO, self.doors)[:8]}
        around = sorted(around)
        if not around:
            return {}
        return {i: seconds for i, seconds in zip(around, walk(point, [self.points[i] for i in around]))
                if seconds is not None}

    # --- the search

    def _search(self, ends, slots, part, banned, fixed=False, starts=None):
        """Backwards from the destination: the quickest finish from every (node, stops done).

        ends: {stop: seconds on foot to the destination}. slots: for each stop asked for, (places, seconds spent there).
        banned: lines not to use. starts: {stop: seconds on foot from the origin}; with them the search ends at the
        origin. Gives (rest, onward, places): seconds left and the state after, by state."""
        lines, links, line_at, size = self.lines, self.links, self.line_at, self.size
        slower = self.times["bus"]["slower"][part]
        waits = [self.every(line, part) / 2 + NUISANCE for line in lines]
        places, around, by_stop = [], [], defaultdict(list)
        for slot, (found, _) in enumerate(slots):
            close = defaultdict(list)
            for place in found:
                flat = (place.lng * METRES * ACROSS, place.lat * METRES)
                for away, stop in self.near(flat, ERRAND_WALK):
                    close[stop].append((away * WINDING / PACE, place))
            chosen = {}
            for stop, options in close.items():
                for seconds, place in sorted(options, key=lambda option: option[0])[:NEAREST]:
                    number = chosen.get(place.id)
                    if number is None:
                        number = chosen[place.id] = len(places)
                        places.append((slot, place))
                        around.append([])
                    around[number].append((stop, seconds))
                    by_stop[stop].append((number, seconds, slot))
        origin = size + len(places)
        width, full = origin + 1, (1 << len(slots)) - 1
        rest, onward = [math.inf] * (width << len(slots)), {}
        queue = []

        def reach(state, seconds, after):
            if seconds < rest[state] and seconds < LONGEST:
                rest[state] = seconds
                onward[state] = after
                heapq.heappush(queue, (seconds, state))

        for stop, seconds in ends.items():
            reach(stop + full * width, seconds, None)
        while queue:
            seconds, state = heapq.heappop(queue)
            if seconds > rest[state]:
                continue
            done, node = divmod(state, width)
            base = done * width
            if node == origin:
                break
            if node >= size:  # at a place, its stop done: it was walked to from around it, with that stop still to do
                number = node - size
                slot, _ = places[number]
                before = (done & ~(1 << slot)) * width
                stay = slots[slot][1]
                for stop, walk in around[number]:
                    reach(before + stop, seconds + stay + walk, state)
                continue
            on_board = line_at[node]
            if on_board:
                index, call = on_board
                if call:
                    ride = lines[index].ride[call - 1]
                    reach(state - 1, seconds + (ride * slower if lines[index].kind == "bus" else ride), state)
                stop, _, on_ok, _ = lines[index].calls[call]
                if on_ok:
                    reach(base + stop, seconds + waits[index], state)
                continue
            for index, call in self.at.get(node, ()):
                if call and index not in banned and lines[index].calls[call][3]:
                    reach(base + lines[index].first + call, seconds, state)
            for stop, walk in links[node]:
                reach(base + stop, seconds + walk, state)
            for number, walk, slot in by_stop.get(node, ()):
                # Leaving the place for this stop. In a fixed order, the last one done is the last there is.
                if done >> slot & 1 and (not fixed or done >> slot == 1):
                    reach(base + size + number, seconds + walk, state)
            if starts and not done and node in starts:
                reach(origin, seconds + starts[node], state)
        return rest, onward, places, width

    def _legs(self, state, onward, places, width, part, slots, first=None):
        """The legs from a state to the last stop, as (kind, from node, to node, ...) made into Leg."""
        path = [state]
        while onward.get(path[-1]) is not None:
            path.append(onward[path[-1]])
        nodes = [state % width for state in path]
        legs, i = [], 0
        slower = self.times["bus"]["slower"][part]

        def spot(node):
            return places[node - self.size][1] if node >= self.size else self.points[node]

        while i < len(nodes) - 1:
            node, after = nodes[i], nodes[i + 1]
            on_board = self.line_at[after] if after < self.size else None
            if on_board:
                index, start = on_board
                j = i + 1
                while j + 1 < len(nodes) and nodes[j + 1] < self.size and self.line_at[nodes[j + 1]]:
                    j += 1
                end = self.line_at[nodes[j]][1]
                line = self.lines[index]
                ride = sum(line.ride[start:end]) * (slower if line.kind == "bus" else 1)
                shared = self._sharing(index, start, end, ride, slower, part)
                wait = 1 / sum(1 / self.every(one, part) for one in shared) / 2
                names = tuple(dict.fromkeys(one.shown for one in shared))
                here, there = self.points[line.calls[start][0]], self.points[line.calls[end][0]]
                legs.append(Leg("wait", wait, here, here, names))
                legs.append(Leg(line.kind, ride, here, there, names, line.towards, end - start, None,
                                (line.id, start, end)))
                i = j + 1
                continue
            if after >= self.size and places:  # a walk to a place, and the time there
                slot, place = places[after - self.size]
                legs.append(self._walk(spot(node), place))
                at = Point(lat=place.lat, lng=place.lng, name=place.name)
                legs.append(Leg("stop", slots[slot][1], at, at, place=place))
            elif node < self.size and after < self.size and self._inside(node, after):
                legs.append(Leg("walk", dict(self.links[node])[after], self.points[node], self.points[after]))
            else:
                legs.append(self._walk(spot(node), spot(after)))
            i += 1
        return legs

    def _inside(self, a, b):
        return "station" in (self.stops[a][1], self.stops[b][1])

    @staticmethod
    def _walk(a, b):
        away = math.dist((a.lng * METRES * ACROSS, a.lat * METRES), (b.lng * METRES * ACROSS, b.lat * METRES))
        a, b = (Point(lat=p.lat, lng=p.lng, name=p.name) for p in (a, b))
        return Leg("walk", away * WINDING / PACE, a, b)

    def _sharing(self, index, start, end, ride, slower, part):
        """The lines that would do as well on the same stretch: whichever comes first is taken."""
        line = self.lines[index]
        on, off = line.calls[start][0], line.calls[end][0]
        found = [line]
        for other, call in self.at[on]:
            one = self.lines[other]
            if other == index or one.kind != line.kind or not one.calls[call][2]:
                continue
            for last in range(call + 1, len(one.calls)):
                if one.calls[last][0] == off and one.calls[last][3]:
                    if sum(one.ride[call:last]) * (slower if one.kind == "bus" else 1) <= ride * SAME_LINES:
                        found.append(one)
                    break
        return found

    # --- what's asked

    def ways(self, query, candidates, engine, now, provider=None):
        """[Way], quickest first, by the query's modes. candidates: places for each of its stops. engine: its walk and
        matrix."""
        slots = [(places, stop.stay_minutes * 60) for places, stop in zip(candidates, query.stops)]
        around = query.depart_at or (query.arrive_by - timedelta(minutes=45) if query.arrive_by else now)
        part = days.part(around)
        ends = self._walks(query.destination, engine.walk)
        found = []
        if "transit" in query.modes and (walk := self._on_foot(query, engine)):
            found.append(walk)
        if "transit" in query.modes and ends:
            found += self._transit(query, slots, engine, ends, part, now)
        if "park_ride" in query.modes and ends:
            found += self._park_ride(query, slots, engine, ends, part, now, provider)
        return sorted(found, key=lambda way: way.seconds)

    def _on_foot(self, query, engine):
        if query.stops:
            return None
        seconds = engine.walk(query.origin, [query.destination])[0]
        if seconds is None or seconds > LONGEST_WALK:
            return None
        return Way("walk", (Leg("walk", seconds, query.origin, query.destination),))

    def _transit(self, query, slots, engine, ends, part, now):
        starts = self._walks(query.origin, engine.walk)
        closed = self._closed(query.depart_at or (query.arrive_by - timedelta(minutes=30) if query.arrive_by else now))
        found, avoid = [], set()
        for _ in range(6):  # a try can turn out to need a line that has stopped by then
            rest, onward, places, width = self._search(ends, slots, part, closed | avoid, query.order == "fixed", starts)
            origin = self.size + len(places)
            if rest[origin] == math.inf:
                break
            first = onward[origin]
            legs = self._legs(first, onward, places, width, part, slots)
            at = self.points[first % width]
            last = legs[-1].end if legs else at
            stop = self._stop_at(last, ends)
            legs = tidy([Leg("walk", starts[first % width], query.origin, at), *legs,
                         Leg("walk", ends[stop], self.points[stop], query.destination)])
            way = Way("transit", tuple(legs))
            if late := self._too_late(way, query, now):
                closed |= late
                continue
            if not way.rides:  # the stops can be walked to: that's a way too, and there's no line to avoid
                found.append(way)
                break
            if not found or way.seconds <= found[0].seconds * 1.5 + 300:
                found.append(way)
            if len(found) == SHOWN - 1:
                break
            # Another choice: without the line that does most of this one.
            longest = max((leg for leg in way.legs if leg.ride), key=lambda leg: leg.seconds)
            avoid |= {i for i, line in enumerate(self.lines) if line.shown in longest.lines}
        return found

    def _stop_at(self, point, ends):
        return min((stop for stop in ends), key=lambda stop: abs(self.points[stop].lat - point.lat)
                   + abs(self.points[stop].lng - point.lng))

    def _closed(self, moment):
        return {i for i, line in enumerate(self.lines) if not self.runs(line, moment)}

    def _too_late(self, way, query, now):
        """The lines of a way that don't go any more, or yet, when it gets to them."""
        at = query.arrive_by - timedelta(seconds=way.seconds) if query.arrive_by else query.depart_at or now
        late = set()
        for leg in way.legs:
            if leg.ride:
                late |= {i for i, line in enumerate(self.lines) if line.id == leg.ride[0] and not self.runs(line, at)}
            at += timedelta(seconds=leg.seconds)
        return late

    # --- by car to a station

    def _park_ride(self, query, slots, engine, ends, part, now, provider):
        moment = query.depart_at or (query.arrive_by - timedelta(minutes=30) if query.arrive_by else now)
        closed = self._closed(moment + timedelta(minutes=15))
        rest, onward, places, width = self._search(ends, slots, part, closed, query.order == "fixed")
        # The quickest finish from getting on a train at each station, with each set of stops already done by car.
        boarding = {}
        for station in self.stations:
            for index, call in self.at.get(station, ()):
                line = self.lines[index]
                for done in range(1 << len(slots)):
                    state = done * width + line.first + call
                    total = rest[state] + self.every(line, part) / 2
                    rides = onward.get(state) == state + 1  # not straight off again where it was got on
                    if rides and index not in closed and total < boarding.get((station, done), (math.inf,))[0]:
                        boarding[station, done] = (total, state)
        if not boarding:
            return []
        doors = defaultdict(list)
        for door in self.doors:
            doors[self.number[self.stops[door][6]]].append(door)
        # By car: past some of the stops, then to a station's nearest entrance.
        targets = [door for station in {station for station, _ in boarding} for door in doors[station]]
        drives = self._drives(query, slots, engine, [self.points[door] for door in targets])
        down = self.times["metro"]["platform_minutes"] * 60
        choices = []
        for (door, done), (seconds, stops) in ((key, best) for key, best in drives.items()):
            station = self.number[self.stops[targets[door]][6]]
            if (station, done) in boarding:
                left, state = boarding[station, done]
                stays = sum(slots[slot][1] for slot in range(len(slots)) if done >> slot & 1)
                choices.append((seconds + stays + PARKING_SECONDS + down + left, seconds, targets[door], stops, state))
        # Each is worth showing only if none is both quicker and less driving. One for each station.
        choices.sort(key=lambda choice: choice[:2])
        least, seen, checked = math.inf, set(), []
        for total, drive, door, stops, state in choices:
            if drive < least - 120 and self.stops[door][6] not in seen:
                least = drive
                seen.add(self.stops[door][6])
                if total <= choices[0][0] + 20 * 60:
                    checked.append((drive, door, stops, state))
        found = []
        for drive, door, stops, state in checked[:PARK_CALLS]:
            legs = self._ride_from(state, onward, places, width, part, slots, ends, query)
            after = sum(leg.seconds for leg in legs) + PARKING_SECONDS + down
            live = None
            if provider:
                live = provider.route([query.origin, *(place for _, place in stops), self.points[door]],
                                      depart_at=query.depart_at,
                                      arrive_by=query.arrive_by - timedelta(seconds=after) if query.arrive_by else None)
                if live is None:
                    continue
            by_car = self._car_legs(query, slots, stops, door, live, engine)
            platform = self.points[self.number[self.stops[door][6]]]
            way = Way("park_ride", tuple([*by_car, Leg("park", PARKING_SECONDS, self.points[door], self.points[door]),
                                          Leg("walk", down, self.points[door], platform), *legs]), live)
            if not self._too_late(way, query, now):
                found.append(way)
        return found[:SHOWN]

    def _ride_from(self, state, onward, places, width, part, slots, ends, query):
        """From getting on (a state on board) to the destination."""
        index, call = self.line_at[state % width]
        stop = self.lines[index].calls[call][0]
        start = -1  # a state of its own, before the first: standing on the platform
        legs = self._legs(start, {start: state, **_chain(state, onward)}, places, _Platform(width, start, stop), part,
                          slots)
        last = self._stop_at(legs[-1].end, ends)
        return tidy([*legs, Leg("walk", ends[last], self.points[last], query.destination)])

    def _drives(self, query, slots, engine, targets):
        """{(target's index, stops done): (engine seconds, ((slot, place), ...))}, the quickest of each."""
        matrix = engine.matrix
        kept = narrow(query.origin, query.destination, [places for places, _ in slots], matrix,
                      max(KEEP // max(len(slots), 1) // 2, 8))[0] if slots else []
        nodes = [(slot, place) for slot, found in enumerate(kept) for place in found]
        spots = [place for _, place in nodes]
        first = matrix([query.origin], [*spots, *targets])[0]
        onward = matrix(spots, [*spots, *targets]) if spots else []
        best = {(None, 0): (0.0, ())}
        for done in range(1 << len(slots)):  # a set of stops comes after every smaller one inside it
            for (at, so_far), (seconds, stops) in list(best.items()):
                if so_far != done:
                    continue
                for number, (slot, place) in enumerate(nodes):
                    if done >> slot & 1 or query.order == "fixed" and done != (1 << slot) - 1:
                        continue
                    leg = first[number] if at is None else onward[at][number]
                    key = (number, done | 1 << slot)
                    if leg is not None and seconds + leg < best.get(key, (math.inf,))[0]:
                        best[key] = (seconds + leg, (*stops, (slot, place)))
        drives = {}
        for (at, done), (seconds, stops) in best.items():
            for number in range(len(targets)):
                leg = (first if at is None else onward[at])[len(nodes) + number]
                if leg is not None and seconds + leg < drives.get((number, done), (math.inf,))[0]:
                    drives[number, done] = (seconds + leg, stops)
        return drives

    def _car_legs(self, query, slots, stops, door, live, engine):
        points = [query.origin, *(Point(lat=p.lat, lng=p.lng, name=p.name) for _, p in stops), self.points[door]]
        seconds = live.legs if live else [engine.matrix([a], [b])[0][0] for a, b in zip(points, points[1:])]
        legs = []
        for number, (a, b) in enumerate(zip(points, points[1:])):
            legs.append(Leg("drive", seconds[number], a, b))
            if number < len(stops):
                slot, place = stops[number]
                legs.append(Leg("stop", slots[slot][1], b, b, place=place))
        return legs

    # --- for the map and its cards

    def lines_at(self, lat, lng, metres):
        """What stops around a point: ([bus numbers], {metro line's name: Line})."""
        flat = (lng * METRES * ACROSS, lat * METRES)
        buses, metro = set(), {}
        for _, stop in self.near(flat, metres):
            station = self.number.get(self.stops[stop][6]) if self.stops[stop][1] == "door" else None
            for index, _ in self.at[stop if station is None else station]:
                line = self.lines[index]
                if line.kind == "bus":
                    buses.add(line.ref)
                else:
                    metro[line.name] = line
        return sorted(buses, key=lambda ref: (len(ref), ref)), metro

    def others_at(self, lat, lng, metres):
        """The buses around a point that aren't Rustavi's."""
        return sorted({line.ref for _, stop in self.near((lng * METRES * ACROSS, lat * METRES), metres)
                       for index, _ in self.at[stop] if (line := self.lines[index]).kind == "bus"
                       and not line.sort.startswith("rustavi")}, key=lambda ref: (len(ref), ref))

    def network(self):
        """The metro's lines and stations, the buses' streets and their stops, as light as a map needs them."""
        metro, buses = {}, set()
        for line in self.lines:
            shape = self.shapes(line.id) or [(self.points[stop].lng, self.points[stop].lat) for stop, *_ in line.calls]
            if line.kind == "metro":
                metro.setdefault(line.name, {"name": line.name, "line": lighter(shape, 4), "stations": [
                    {"name": self.points[stop].name, "lng": self.points[stop].lng, "lat": self.points[stop].lat}
                    for stop, *_ in line.calls]})
            else:  # many go by the same streets: each stretch is drawn once
                light = lighter(shape, 8)
                buses.update(tuple(sorted(pair)) for pair in zip(light, light[1:]) if pair[0] != pair[1])
        # The last: whether only Rustavi's buses stop there. The city's own stops are better known (buses.py).
        stops = [[round(self.points[i].lng, 5), round(self.points[i].lat, 5), self.points[i].name,
                  bool(self.at[i]) and all(self.lines[index].sort.startswith("rustavi") for index, _ in self.at[i])]
                 for i, stop in enumerate(self.stops) if stop[1] == "bus"]
        return {"metro": list(metro.values()), "buses": sorted(buses), "stops": stops}

    # --- drawing

    def line_of(self, leg, engine):
        """A leg's line on the map, as [(lng, lat)]."""
        straight = [(leg.start.lng, leg.start.lat), (leg.end.lng, leg.end.lat)]
        if leg.ride:
            id, start, end = leg.ride
            line = next(line for line in self.lines if line.id == id)
            shape = self.shapes(id)
            return cut(shape, line.calls[start][1], line.calls[end][1]) if shape else straight
        if leg.kind in ("walk", "drive") and leg.start != leg.end:
            try:
                route = engine.route([leg.start, leg.end], on_foot=leg.kind == "walk")
            except TrafficError:
                route = None
            return route[1] if route else straight
        return []


class _Platform(int):
    """The width of the search's states, for a path that starts with one of its own (-1)."""

    def __new__(cls, width, start, stop):
        one = super().__new__(cls, width)
        one.start, one.stop = start, stop
        return one

    def __rmod__(self, state):
        return self.stop if state == self.start else state % int(self)


def _chain(state, onward):
    path = {}
    while (after := onward.get(state)) is not None:
        path[state] = state = after
    return path


def tidy(legs):
    """Walks one after another as one, and nothing that takes no time."""
    tidied = []
    for leg in legs:
        if leg.kind == "walk" and leg.seconds < 1:
            continue
        if leg.kind == "walk" and tidied and tidied[-1].kind == "walk":
            tidied[-1] = replace(tidied[-1], seconds=tidied[-1].seconds + leg.seconds, end=leg.end)
        else:
            tidied.append(leg)
    return tidied


def lighter(shape, metres):
    """A line with fewer corners, nowhere further than so many metres from the full one (Douglas and Peucker)."""
    flat = [(lng * METRES * ACROSS, lat * METRES) for lng, lat in shape]
    keep, parts = {0, len(shape) - 1}, [(0, len(shape) - 1)]
    while parts:
        first, last = parts.pop()
        (ax, ay), (bx, by) = flat[first], flat[last]
        long = math.hypot(bx - ax, by - ay)
        worst, at = 0, None
        for i in range(first + 1, last):
            x, y = flat[i]
            away = abs((x - ax) * (by - ay) - (y - ay) * (bx - ax)) / long if long else math.hypot(x - ax, y - ay)
            if away > worst:
                worst, at = away, i
        if worst > metres:
            keep.add(at)
            parts += [(first, at), (at, last)]
    return [(round(shape[i][0], 5), round(shape[i][1], 5)) for i in sorted(keep)]


def cut(shape, start, end):
    """The part of a line between two distances along it, in metres."""
    part, so_far = [], 0.0
    for a, b in zip(shape, shape[1:]):
        long = math.dist((a[0] * METRES * ACROSS, a[1] * METRES), (b[0] * METRES * ACROSS, b[1] * METRES))
        for edge in (start, end):
            if so_far <= edge <= so_far + long and long and (edge == end or not part):
                share = (edge - so_far) / long
                part.append((a[0] + share * (b[0] - a[0]), a[1] + share * (b[1] - a[1])))
                if edge == end and part and so_far + long >= end and len(part) > 1:
                    return part
        so_far += long
        if start < so_far < end:
            part.append(tuple(b))
    return part


