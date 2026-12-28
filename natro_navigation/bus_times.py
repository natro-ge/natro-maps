"""Real departures of buses, for trips: a city's own lines (buses.py) in the place of OpenStreetMap's.

joined() gives the network with them. Their buses are waited for until they come, by the clock, where the metro is
only known by how often it goes. The timetable doesn't allow for traffic, and neither does this.
"""
from array import array
from bisect import bisect_left
from dataclasses import replace
from datetime import datetime, timedelta

from natro_navigation.buses import DAY_ENDS, RUSTAVI, town
from natro_navigation.days import TBILISI
from natro_navigation.track import unpack
from natro_navigation.transit import LONGEST, Line, Transit


class Around:
    """The times at each stop, in seconds since 1970, of some days. A stop's are worked out when it's asked about: a
    trip looks at few of the thousands."""

    def __init__(self, days, count):
        """days: [(midnight, times at each stop)]. count: how many stops."""
        self.days, self.count, self.kept = days, count, {}

    def __getitem__(self, stop):
        stop %= self.count
        if stop not in self.kept:
            self.kept[stop] = array("q", [midnight + 60 * at for midnight, times in self.days for at in times[stop]])
        return self.kept[stop]


class Table:
    """When a line's buses are at each of its stops. pattern: buses.Pattern, one that's sound()."""

    def __init__(self, pattern):
        self.pattern, self.kept = pattern, {}
        times = max((times for _, times in pattern.times), key=lambda times: len(times[0]))
        first = times[0]
        self.every = (first[-1] - first[0]) * 60 / (len(first) - 1) if len(first) > 1 else 24 * 3600
        self.ride = [(b[0] - a[0]) * 60 for a, b in zip(times, times[1:])]

    def around(self, moment):
        """[the times at each stop], in seconds since 1970, of the days a trip at that moment can touch. The buses are
        in the same order at every stop."""
        reach = timedelta(seconds=LONGEST)
        day, last = ((one.astimezone(TBILISI) - timedelta(hours=DAY_ENDS)).date()
                     for one in (moment - reach, moment + reach))
        key, kept = (day, last), self.kept
        if key not in kept:
            found = []
            while day <= last:
                midnight = int(datetime(day.year, day.month, day.day, tzinfo=TBILISI).timestamp())
                if times := self.pattern.on(day):
                    found.append((midnight, times))
                day += timedelta(days=1)
            if len(kept) > 6:  # days that were asked about once
                kept = self.kept = {}
            kept[key] = Around(found, len(self.pattern.stops))
        return kept[key]

    def runs(self, moment):
        """Whether a bus is on its way then, or leaves within the hour."""
        times, at = self.around(moment), moment.timestamp()
        number = bisect_left(times[-1], at)
        return number < len(times[-1]) and times[0][number] <= at + 3600


def sound(pattern):
    """Whether its timetable can be read as buses going along it one after another."""
    return bool(pattern.times) and len(pattern.stops) > 1 and all(
        len(times) == len(pattern.stops) and times[0] and len({len(stop) for stop in times}) == 1
        and all(list(bus) == sorted(bus) for bus in zip(*times)) and all(list(stop) == sorted(stop) for stop in times)
        for _, times in pattern.times)


def joined(transit, guide, city=RUSTAVI):
    """transit.Transit with the lines of a buses.Guide, that city's. A line whose timetable can't be used stays OpenStreetMap's."""
    ours = [line for line in guide.lines.values() if line.patterns and all(sound(one) for one in line.patterns)]
    numbers = {line.number for line in ours}
    kept = [line for line in transit.lines if not (
        line.kind == "bus" and line.ref in numbers and line.sort.startswith("rustavi") == (city is RUSTAVI))]
    # The stops only those lines had go with them: the city has the same ones, in better places.
    served, before = ({stop for line in lines for stop, *_ in line.calls} for lines in (kept, transit.lines))
    stops, moved = [], {}
    for i, stop in enumerate(transit.stops):
        if i in served or i not in before:
            moved[i] = len(stops)
            stops.append(stop)
    lines = [replace(line, calls=[(moved[stop], *rest) for stop, *rest in line.calls]) for line in kept]
    number, shapes = {}, {}
    for line in ours:
        for pattern in line.patterns:
            for id in pattern.stops:
                if id not in number:
                    one = guide.stops[id]
                    number[id] = len(stops)
                    stops.append((f"city {id}", "bus", one["name"], one["ka"], one["lat"], one["lng"], f"city {id}"))
            towns = [town(guide.stops[id]) for id in pattern.stops]
            towards = line.name if pattern.round else guide.stops[pattern.stops[-1]]["name"]
            last, id = len(pattern.stops) - 1, f"{line.id} {pattern.id}"
            shapes[id] = unpack(pattern.line)
            sort = "city" if city is not RUSTAVI else "rustavi to tbilisi" if "Tbilisi" in towns else "rustavi"
            lines.append(Line(id, "bus", line.number, "", towards, sort, None, "",
                              [(number[stop], metres, i < last, i > 0) for i, (stop, metres)
                               in enumerate(zip(pattern.stops, guide.track(line, pattern).stops))],
                              table=Table(pattern)))
    return Transit(stops, lines, transit.times, lambda id: shapes.get(id) or transit.shapes(id))
