"""Where a bus is along its line.

A spot on the map can be two places on the line: the ends of a loop, or a street that's gone through both ways. Which
one it is comes from where the bus was before, the way it's facing and the stop it's going to next.
"""
import math
from bisect import bisect_right
from dataclasses import dataclass

from natro_navigation.transit import ACROSS, METRES

FAR = 120  # metres from the line: it isn't on it (45 was the worst seen)
BESIDE = 40  # metres further from the line than the nearest part of it, to still be in question
FASTEST = 25  # metres a second
JITTER = 60  # metres back that are only the GPS's doing
CLOSED = 80  # metres between a loop's two ends


def unpack(text):
    """An encoded line (Google's way, 5 decimals, latitude first) as [(lng, lat)]."""
    spots, at, here = [], 0, [0, 0]
    while at < len(text):
        for side in (0, 1):
            value = shift = 0
            while True:
                byte = ord(text[at]) - 63
                at += 1
                value |= (byte & 31) << shift
                shift += 5
                if byte < 32:
                    break
            here[side] += ~(value >> 1) if value & 1 else value >> 1
        spots.append((here[1] / 1e5, here[0] / 1e5))
    return spots


@dataclass(frozen=True)
class Spot:
    """A place on the line. metres: from its start. at: the same as a point's number and the share of the way to the
    next one, which the page can use without measuring as we do. off: metres beside the line."""
    metres: float
    at: float
    off: float
    facing: float


class Track:
    def __init__(self, line, stops=()):
        """line: [(lng, lat)]. stops: [(id, lng, lat)] in the order they're passed."""
        self.flat = [flat(*one) for one in line]
        self.so_far = [0.0]
        for a, b in zip(self.flat, self.flat[1:]):
            self.so_far.append(self.so_far[-1] + math.dist(a, b))
        self.long = self.so_far[-1]
        self.closed = len(line) > 2 and math.dist(self.flat[0], self.flat[-1]) < CLOSED
        self.stops = self._along([flat(lng, lat) for _, lng, lat in stops])
        self.numbers = {}
        for number, (id, *_) in enumerate(stops):
            self.numbers.setdefault(id, []).append(number)

    def spots(self, here):
        """Every piece of the line that a point could be on."""
        found = []
        for i, (a, b) in enumerate(zip(self.flat, self.flat[1:])):
            across, up = b[0] - a[0], b[1] - a[1]
            long = math.hypot(across, up)
            if not long:
                continue
            share = min(max(((here[0] - a[0]) * across + (here[1] - a[1]) * up) / long ** 2, 0), 1)
            off = math.dist(here, (a[0] + share * across, a[1] + share * up))
            found.append(Spot(self.so_far[i] + share * long, i + share, off, math.degrees(math.atan2(across, up)) % 360))
        least = min((one.off for one in found), default=math.inf)
        return [one for one in found if one.off <= least + BESIDE]

    def _along(self, stops):
        """Metres along the line of each stop: the nearest ones that come in the right order."""
        ways = []  # for each stop so far: [(cost, metres, the choice before it)]
        for stop in stops:
            before, now = ways[-1] if ways else None, []
            for one in self.spots(stop):
                earlier = [(cost, n) for n, (cost, metres, _) in enumerate(before) if metres <= one.metres + 1] \
                    if before is not None else [(0.0, None)]
                if earlier:
                    cost, n = min(earlier, key=lambda choice: choice[0])
                    now.append((cost + one.off, one.metres, n))
            if not now:  # out of order: the line and the stops don't agree. Each by itself, then
                return [min(self.spots(one), key=lambda spot: spot.off, default=Spot(0, 0, 0, 0)).metres for one in stops]
            ways.append(now)
        if not ways:
            return []
        n, found = min(range(len(ways[-1])), key=lambda n: ways[-1][n][0]), []
        for choices in reversed(ways):
            _, metres, before = choices[n]
            found.append(metres)
            n = before
        return found[::-1]

    def ahead(self, before, metres):
        """Metres from one place on to another, less than none when it's behind. Past the end of a loop is its start."""
        gone = metres - before
        if self.closed and abs(gone) > self.long / 2:
            gone -= math.copysign(self.long, gone)
        return gone

    def find(self, lng, lat, heading=None, next_stop=None, before=None, seconds=0.0):
        """The Spot a bus is at, or None when it's not on the line. before: its metres, so many seconds ago."""
        near = [one for one in self.spots(flat(lng, lat)) if one.off <= FAR]
        if not near:
            return None

        def doubt(one):
            cost = one.off
            if heading is not None:
                turned = abs((one.facing - heading + 180) % 360 - 180)
                cost += max(turned - 30, 0)
            if next_stop in self.numbers:  # between the stop before and that one
                cost += min(min(max(self.stops[max(n - 1, 0)] - 100 - one.metres, one.metres - self.stops[n] - 100, 0)
                                for n in self.numbers[next_stop]), 1000) * 0.2
            if before is not None:
                gone = self.ahead(before, one.metres)
                cost += min(max(-gone - JITTER, gone - FASTEST * seconds - 150, 0), 1000) * 0.3
            return cost
        return min(near, key=doubt)

    def next(self, metres, next_stop=None):
        """The number of the stop a bus goes to next, or None past the last one. next_stop: its id, when it's told."""
        told = [n for n in self.numbers.get(next_stop, ()) if self.stops[n] >= metres - 150]
        if told:
            return min(told, key=lambda n: self.stops[n])
        number = bisect_right(self.stops, metres + 20)
        return number if number < len(self.stops) else None

    def at(self, metres):
        """The place on the line, as a Spot's at."""
        i = min(max(bisect_right(self.so_far, metres) - 1, 0), len(self.so_far) - 2)
        long = self.so_far[i + 1] - self.so_far[i]
        return i + (min((metres - self.so_far[i]) / long, 1) if long else 0)


def flat(lng, lat):
    return lng * METRES * ACROSS, lat * METRES
