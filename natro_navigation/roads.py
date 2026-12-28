"""A drive up close: where it's slow, what its streets are called in English, and other roads for it."""
import math
import re
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from itertools import accumulate, pairwise

from natro_navigation.errors import TrafficError
from natro_navigation.query import Point

LEVELS = ("moderate", "heavy", "severe")
GAP = 150  # metres that go well between two slow stretches, and don't make them two jams
SPECK = 80  # metres: a shorter one is a traffic light
WORTH = 45  # seconds: a jam that costs less isn't told of, only coloured
APART = 350  # metres between two roads somewhere, for them to be two
ROADS = 3
TOLD = 300  # metres: a road isn't known by a shorter street
WORST = 1.6  # times the quickest road: nobody takes a longer one
AROUND = 0.0025  # degrees: half of the square a road is sent around

LETTERS = dict(zip("აბგდევზთიკლმნოპჟრსტუფქღყშჩცძწჭხჯჰ", (
    "a", "b", "g", "d", "e", "v", "z", "t", "i", "k", "l", "m", "n", "o", "p", "zh", "r", "s", "t", "u", "p", "k", "gh",
    "q", "sh", "ch", "ts", "dz", "ts", "ch", "kh", "j", "h")))
SORTS = {"ქუჩა": "Street", "ჩიხი": "Dead End", "შესახვევი": "Lane", "გასასვლელი": "Passage", "მოედანი": "Square",
         "გამზირი": "Avenue", "ხიდი": "Bridge", "აღმართი": "Rise", "გზატკეცილი": "Highway", "სანაპირო": "Embankment",
         "ხეივანი": "Alley", "დაღმართი": "Descent", "გზა": "Road", "გვირაბი": "Tunnel"}
ENDINGS = (("ძის", "ძე"), ("თლის", "თელი"), ("ოვის", "ოვ"), ("იის", "ია"), ("ის", "ი"), ("ას", "ა"), ("ეს", "ე"),
           ("ოს", "ო"), ("უს", "უ"))
GEORGIAN = re.compile(r"[ა-ჰ][ა-ჰ-]*")
NUMBER = re.compile(r"[A-ZА-Яა-ჰ]{1,3} ?\d+")  # of a road: its name is better
NUMBERED = re.compile(r"\b([ა-ჰ]) (?=\d)")


@dataclass(frozen=True)
class Jam:
    """A slow stretch: first and last are places on the line."""
    first: int
    last: int
    level: str
    metres: float
    seconds: float  # lost there


def jams(live):
    """(the slow stretches of a drive, how slow each piece of its line is without the specks: "" where it goes)"""
    levels = [jam if jam in LEVELS else "" for jam in live.jams]
    if len(live.metres) != len(levels):
        return [], levels
    runs, first, clear = [], None, 0.0
    for n, level in enumerate(levels):
        if level:
            first, last, clear = n if first is None else first, n, 0.0
        elif first is not None:
            clear += live.metres[n]
            if clear > GAP:
                runs.append((first, last))
                first = None
    if first is not None:
        runs.append((first, last))
    found, smooth = [], [""] * len(levels)
    for first, last in runs:
        pieces = range(first, last + 1)
        length = sum(live.metres[n] for n in pieces)
        if length < SPECK:
            continue
        before = levels[first]
        for n in pieces:
            before = smooth[n] = levels[n] or min(before, next(one for one in levels[n:] if one), key=LEVELS.index)
        # As bad as at least a third of it is.
        level = next(one for one in reversed(LEVELS) if one == LEVELS[0] or 3 * sum(
            live.metres[n] for n in pieces if smooth[n] in LEVELS[LEVELS.index(one):]) >= length)
        found.append(Jam(first, last + 1, level, length, sum(live.lost[n] for n in pieces)))
    return found, smooth


class Streets:
    """Mapbox has most streets here in Georgian only. places: places.Places, which knows their English names. engine:
    engine.Valhalla, which knows the name of every piece of a road: Mapbox only says what it's called where one turns."""

    def __init__(self, places, engine=None):
        self.engine = engine
        self.known = {place.name_ka or place.name: place.name_en for place in places.all
                      if place.category == "street" and place.name_en}
        self.known |= {street: english for street, english in places.houses if english}

    def english(self, name):
        name = NUMBERED.sub(r"\1", name)
        if name in self.known:
            return self.known[name]
        words = [word for word in re.split(r"\s+", name.strip()) if word]
        for n, word in enumerate(words):
            if n and word in SORTS:  # "of Kostava" is Kostava
                last = words[n - 1]
                words[n - 1] = next((last.removesuffix(end) + whole for end, whole in ENDINGS
                                     if last.endswith(end) and last != end), last)
        return " ".join(SORTS.get(word) or spelled(word) for word in words)

    def along(self, live):
        """The street of each piece of a drive's line; None where only the steps know."""
        if self.engine is None or len(live.metres) != len(live.line) - 1:
            return None
        try:
            names = self.engine.along(live.line)
        except TrafficError:
            return None
        return names and ["" if NUMBER.fullmatch(name) else self.english(name) for name in names]

    def words(self, step):
        """What to do, with every name in Latin letters."""
        words = step.words.rstrip(".")
        if step.street:
            words = words.replace(step.street, self.english(step.street))
        return spelled(words)


def spelled(text):
    """Georgian letters as Latin ones, the way passports have them. A road's number is one word: S4."""
    return GEORGIAN.sub(lambda word: "-".join(part[:1].upper() + part[1:] for part in
                                              "".join(LETTERS.get(c, c) for c in word[0]).split("-")), NUMBERED.sub(r"\1", text))


def drawn(live, streets):
    """A drive as the page shows it. slow: its jams that are worth telling. by: the streets it's mostly on, the longest first."""
    if not live or not live.line:
        return {"line": (), "jams": (), "slow": [], "steps": [], "metres": None, "by": []}
    slow, smooth = jams(live)
    steps, long, names = [], {}, streets.along(live)

    def mostly(first, last, otherwise):
        """The street of most of a stretch, unless it's hardly on it."""
        met = {}
        for n in range(first, last):
            met[names[n]] = met.get(names[n], 0) + live.metres[n]
        best = max((name for name in met if name), key=met.get, default="")
        return best if best and met[best] * 4 >= sum(met.values()) else otherwise
    for n, step in enumerate(live.steps):
        last = live.steps[n + 1].start if n + 1 < len(live.steps) else len(live.line) - 1
        street = streets.english(step.street)
        if names:
            street = mostly(step.start, last, street)
            names[step.start:last] = [name or street for name in names[step.start:last]]
        steps.append({"leg": step.leg, "first": step.start, "last": last, "street": street, "words": streets.words(step),
                      "seconds": round(step.seconds), "metres": round(step.metres)})
        if not names:
            long[street] = long.get(street, 0) + step.metres
    for name, metres in zip(names or (), live.metres):
        long[name] = long.get(name, 0) + metres

    def street_at(jam):
        middle = (jam.first + jam.last) // 2
        told = next((one["street"] for one in reversed(steps) if one["first"] <= middle), "")
        return mostly(jam.first, jam.last, told) if names else told
    return {"line": [(round(lng, 5), round(lat, 5)) for lng, lat in live.line], "jams": smooth,
            "slow": [{"first": jam.first, "last": jam.last, "level": jam.level, "metres": round(jam.metres),
                      "minutes": max(1, round(jam.seconds / 60)), "street": street_at(jam)}
                     for jam in slow if jam.seconds >= WORTH],
            "steps": steps, "metres": round(sum(live.metres)) or None,
            "by": sorted((street for street in long if street and long[street] >= TOLD), key=long.get, reverse=True)[:8]}


def thin(line, most):
    return line if len(line) <= most else [line[round(n * (len(line) - 1) / (most - 1))] for n in range(most)]


def between(a, b):
    """Metres between two (lng, lat)."""
    return math.hypot((a[0] - b[0]) * math.cos(math.radians(a[1])), a[1] - b[1]) * 111320


def furthest(line, others):
    """(metres, where): how far a line gets from all of the others, and where that is."""
    reference = [at for other in others for at in thin(other, 160)]
    return max(((min(between(at, one) for one in reference), at) for at in thin(line, 80)), key=lambda one: one[0])


def other_roads(points, provider, engine, **when):
    """Up to three different roads for a drive, with the traffic on them, the quickest first. The provider knows two at
    most here, so the map engine looks for more, and the provider says how long those take."""
    found = []

    def add(roads):
        for road in roads:
            if road and road.line and all(furthest(road.line, [one.line])[0] > APART for one in found):
                found.append(road)
    add(provider.roads(points, **when))
    if found and len(found) < ROADS:
        passes = []
        for leg, line in _more_lines(points, found[0], engine):
            away, at = furthest(line, [road.line for road in found])
            if away > APART and all(between(at, (one.lng, one.lat)) > APART for _, one in passes):
                passes.append((leg, Point(lat=at[1], lng=at[0])))

        def through(one):
            try:
                return provider.road(points, [one], **when)
            except TrafficError:
                return None
        with ThreadPoolExecutor(3) as side:
            more = [road for road in side.map(through, passes[:3]) if road]
        quickest = min(road.seconds for road in found)
        add(sorted((road for road in more if road.seconds < quickest * WORST), key=lambda road: road.seconds))
    return sorted(found[:ROADS], key=lambda road: road.seconds)


def _more_lines(points, road, engine):
    """Lines for the longest leg of a drive that go another way: (which leg it is from 1, line)."""
    leg = max(range(len(road.legs)), key=lambda n: road.legs[n])
    start, end = points[leg], points[leg + 1]
    so_far = list(accumulate((between(a, b) for a, b in pairwise(road.line)), initial=0))
    ends = [min(range(len(road.line)), key=lambda n: between(road.line[n], (point.lng, point.lat))) for point in (start, end)]
    first, last = min(ends), max(ends)
    without = [None]  # and around its middle, if that's not enough
    for share in (0.5, 0.3, 0.7):
        goal = so_far[first] + (so_far[last] - so_far[first]) * share
        without.append(road.line[next(n for n, metres in enumerate(so_far) if metres >= goal)])
    for spot in without:
        try:
            lines = engine.roads(start, end, spot and _square(spot))
        except TrafficError:
            continue
        yield from ((leg + 1, line) for line in lines)


def _square(at):
    lng, lat = at
    return [[lng + a * AROUND * 1.34, lat + b * AROUND] for a, b in ((-1, -1), (1, -1), (1, 1), (-1, 1), (-1, -1))]
