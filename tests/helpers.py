"""A made-up city: places on a plane, driving at a steady speed, with one-way unevenness."""
import itertools
import math
import random

from natro_navigation.live import Live
from natro_navigation.places import Place
from natro_navigation.query import Point
from natro_navigation.solver import OPTIMISM


def spot(rng):
    return rng.uniform(41.5, 41.8), rng.uniform(44.7, 45.0)


def point(rng, name):
    return Point(lat=(at := spot(rng))[0], lng=at[1], name=name)


def place(rng, number, group=None):
    lat, lng = spot(rng)
    return Place(f"n{number}", "thing", f"thing {number}", lat, lng, group or f"n{number}")


def seconds(a, b):
    """Driving time: never the same both ways, and always shortest straight (so stops never save time)."""
    uphill = 200 * (b.lat - a.lat)
    return 20000 * math.dist((a.lat, a.lng), (b.lat, b.lng)) + uphill + 60


def matrix(sources, targets):
    return [[seconds(a, b) for b in targets] for a in sources]


class Engine:
    """The map engine of the made-up city. On foot it's 8 times slower."""
    matrix = staticmethod(matrix)

    def walk(self, point, others):
        return [8 * seconds(point, other) for other in others]

    def route(self, points, when=None, on_foot=False):
        cost = [seconds(a, b) * (8 if on_foot else 1) for a, b in itertools.pairwise(points)]
        return cost, [(p.lng, p.lat) for p in points]

    def roads(self, start, end, without=None):
        return []

    def along(self, line):
        return None


def through(points, cost=seconds):
    return sum(cost(a, b) for a, b in itertools.pairwise(points))


def brute(origin, destination, slots, fixed=False):
    """Every plan there is, as (seconds, groups in order), the quickest entrance of each group."""
    best = {}
    orders = [tuple(range(len(slots)))] if fixed else itertools.permutations(range(len(slots)))
    for order in orders:
        for stops in itertools.product(*(slots[slot] for slot in order)):
            if len({stop.group for stop in stops}) < len(stops):
                continue
            key = tuple(zip(order, (stop.group for stop in stops)))
            total = through([origin, *stops, destination])
            best[key] = min(total, best.get(key, math.inf))
    return sorted((total, key) for key, total in best.items())


class FakeLive:
    """Jams that make a road take from `least` to 3 times the engine's time, the same each time it's asked."""

    def __init__(self, seed, least=OPTIMISM):
        self.seed, self.least, self.calls = seed, least, 0

    def cost(self, a, b):
        jam = random.Random(f"{self.seed} {a.lat} {a.lng} {b.lat} {b.lng}").uniform(self.least, 3)
        return seconds(a, b) * jam

    def route(self, points, depart_at=None, arrive_by=None):
        self.calls += 1
        legs = tuple(self.cost(a, b) for a, b in itertools.pairwise(points))
        return Live(sum(legs), sum(legs) / 1.2, legs)
