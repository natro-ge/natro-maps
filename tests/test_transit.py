"""A made-up city on a line: a metro along it, a bus beside it, and one that takes the long way."""
import itertools
import json
import math
from datetime import datetime

import pytest
from helpers import seconds

from natro_maps import days
from natro_maps.live import Live
from natro_maps.places import Place, Places
from natro_maps.planner import Planner
from natro_maps.query import Kind, Point, Query, Stop
from natro_maps.transit import ACROSS, METRES, PACE, TIMETABLE, Line, Transit, cut, lighter, tidy

TIMES = json.loads(TIMETABLE.read_text(encoding="utf-8")) | {"lines": {"9": {"opens": "20:00", "closes": "00:30"}}}
NOON = datetime(2026, 12, 28, 13, 0, tzinfo=days.TBILISI)


def at(east, north=0.0, name=""):
    """So many metres from the city's corner."""
    return Point(lat=41.7 + north / METRES, lng=44.8 + east / METRES / ACROSS, name=name)


def stop(id, east, north=0.0, kind="bus", station=None):
    p = at(east, north)
    return (id, kind, id, id, p.lat, p.lng, station or id)


STOPS = sorted([
    stop("sA", 1000, kind="station"), stop("sB", 5000, kind="station"), stop("sC", 9000, kind="station"),
    stop("dA", 1000, 50, "door", "sA"), stop("dB", 5000, 50, "door", "sB"), stop("dC", 9000, 50, "door", "sC"),
    stop("b1", 0, 100), stop("b2", 1000, 150), stop("b3", 5000, 150), stop("b4", 9000, 150), stop("b5", 9000, 3000)])
NUMBER = {one[0]: i for i, one in enumerate(STOPS)}


def line(id, ref, ids, kind="bus", sort="city", **more):
    calls, so_far = [], 0
    for before, after in itertools.pairwise([None, *ids]):
        if before:
            so_far += math.dist([STOPS[NUMBER[before]][4] * METRES, STOPS[NUMBER[before]][5] * METRES * ACROSS],
                                [STOPS[NUMBER[after]][4] * METRES, STOPS[NUMBER[after]][5] * METRES * ACROSS])
        calls.append((NUMBER[after], so_far, True, True))
    return Line(id, kind, ref, "Red" if kind == "metro" else "", ids[-1], sort, more.get("every"), "", calls)


def city(*lines):
    return Transit(STOPS, list(lines), TIMES)


METRO = line(1, "1", ["sA", "sB", "sC"], "metro", "metro")
BUS = line(2, "2", ["b2", "b3", "b4"])
UP = line(3, "3", ["b4", "b5"])
NIGHT = line(4, "9", ["b2", "b3", "b4"])


class Flat:
    """Walks and drives in a straight line."""

    def __init__(self, km_h=30):
        self.speed, self.asked = km_h / 3.6, 0

    @staticmethod
    def far(a, b):
        return math.dist((a.lat * METRES, a.lng * METRES * ACROSS), (b.lat * METRES, b.lng * METRES * ACROSS))

    def walk(self, point, others):
        return [self.far(point, one) / PACE for one in others]

    def matrix(self, sources, targets):
        self.asked += 1
        return [[self.far(a, b) / self.speed for b in targets] for a in sources]

    def route(self, points, when=None, on_foot=False):
        return [0], [(p.lng, p.lat) for p in points]


def ways(transit, origin, destination, now=NOON, stops=(), found=(), modes=("transit",), provider=None, **more):
    query = Query(origin=origin, destination=destination, stops=stops, modes=modes, **more)
    return transit.ways(query, found, Flat(), now, provider)


def test_the_metro_end_to_end():
    best = next(way for way in ways(city(METRO), at(1000, 100), at(9000, 100)) if way.rides)
    # 50 m to the door, 3 minutes down, half of 5 minutes waiting, 8 km at 33 km/h, and up again.
    assert best.seconds == pytest.approx(50 / PACE + 180 + 150 + 8000 / (33 / 3.6) + 180 + 50 / PACE, rel=0.01)
    assert [leg.kind for leg in best.legs] == ["walk", "wait", "metro", "walk"]
    assert best.legs[2].stops == 2 and best.legs[2].towards == "sC" and best.rides == ("Red",)


def test_only_what_runs():
    trip = at(1000, 100), at(9000, 100)
    late = datetime(2026, 12, 28, 3, 0, tzinfo=days.TBILISI)
    assert not any(way.rides for way in ways(city(METRO, BUS), *trip, now=late))
    # A line that closes at 00:30 still goes just after midnight, and not at noon.
    after = datetime(2026, 12, 28, 0, 10, tzinfo=days.TBILISI)
    assert {ride for way in ways(city(METRO, NIGHT), *trip, now=after) for ride in way.rides} == {"9"}
    assert {ride for way in ways(city(METRO, NIGHT), *trip) for ride in way.rides} == {"Red"}


def test_a_line_that_stops_before_it_is_reached():
    """The metro still goes when he leaves at 23:45, not when he gets to it half an hour later."""
    times = TIMES | {"lines": {"5": {"closes": "02:00", "every": 40}}}
    late = datetime(2026, 12, 28, 23, 45, tzinfo=days.TBILISI)
    back = Line(6, "metro", "1", "Red", "sA", "metro", None, "", [(NUMBER["sC"], 0, True, True),
                                                                 (NUMBER["sA"], 8000, True, True)])
    night = Transit(STOPS, [back, line(5, "5", ["b5", "b4"])], times)
    assert not any("Red" in way.rides for way in ways(night, at(9000, 3000), at(1000, 100), now=late))
    assert any("Red" in way.rides for way in ways(night, at(9000, 3000), at(1000, 100)))


def test_changing_lines_and_sharing_a_stretch():
    best = next(way for way in ways(city(BUS, UP), at(1000, 200), at(9000, 3050)) if way.rides)
    assert best.rides == ("2", "3")
    twin = line(7, "7", ["b2", "b3", "b4"])
    shared = next(way for way in ways(city(BUS, twin), at(1000, 200), at(9000, 200)) if way.rides)
    alone = next(way for way in ways(city(BUS), at(1000, 200), at(9000, 200)) if way.rides)
    # Whichever comes first is taken: half the wait.
    assert set(shared.legs[1].lines) == {"2", "7"}
    assert shared.spent("wait") == pytest.approx(alone.spent("wait") / 2)


def shop(id, east, north=0.0):
    p = at(east, north)
    return Place(id, "shop", id, p.lat, p.lng, id)


def test_stops_on_the_way():
    near, far = shop("near", 5000, 250), shop("far", 5000, 2500)
    stops = (Stop(any_of=[Kind(category="shop")], stay_minutes=10),)
    best = next(way for way in ways(city(METRO), at(1000, 100), at(9000, 100), stops=stops, found=[[near, far]])
                if way.rides)
    assert [leg.place.id for leg in best.legs if leg.place] == ["near"] and best.spent("stop") == 600
    assert best.rides == ("Red", "Red")


@pytest.mark.parametrize("order", ["any", "fixed"])
def test_the_order_of_stops(order):
    east, west = shop("east", 9000, 250), shop("west", 1000, 250)
    stops = (Stop(any_of=[Kind(category="shop")]), Stop(any_of=[Kind(category="shop")]))
    back = Line(8, "metro", "1", "Red", "sA", "metro", None, "",
                [(NUMBER[id], i * 4000, True, True) for i, id in enumerate(["sC", "sB", "sA"])])
    best = next(way for way in ways(city(METRO, back), at(900, 100), at(5000, 100), stops=stops,
                                    found=[[east], [west]], order=order) if way.rides)
    passed = [leg.place.id for leg in best.legs if leg.place]
    assert passed == (["west", "east"] if order == "any" else ["east", "west"])


class Jam:
    """Driving takes three times the engine's time."""
    calls = 0

    def route(self, points, depart_at=None, arrive_by=None):
        self.calls += 1
        legs = tuple(3 * Flat.far(a, b) / (30 / 3.6) for a, b in itertools.pairwise(points))
        return Live(sum(legs), sum(legs), legs)


def test_park_and_ride():
    live = Jam()
    found = ways(city(METRO), at(-4000), at(9000, 100), modes=("park_ride",), provider=live)
    best = found[0]
    assert best.kind == "park_ride" and best.live and live.calls <= 4
    assert [leg.kind for leg in best.legs][:4] == ["drive", "park", "walk", "wait"]
    assert best.legs[0].end.name == "dA" and all(way.rides for way in found)
    # A stop near the start is done by car.
    stops = (Stop(any_of=[Kind(category="shop")], stay_minutes=5),)
    best = ways(city(METRO), at(-4000), at(9000, 100), modes=("park_ride",), stops=stops,
                found=[[shop("s", -3000)]])[0]
    assert [leg.kind for leg in best.legs][:4] == ["drive", "stop", "drive", "park"]


def test_together_with_the_car():
    planner = Planner(Places([]), Flat(), Jam(), city(METRO))
    trip = {"origin": at(-4000), "destination": at(9000, 100)}
    found = planner.find(Query(**trip, modes=("car", "transit", "park_ride")), NOON)
    assert found.car.options and {way.kind for way in found.ways} >= {"park_ride"}
    drive = found.car.options[0].seconds
    assert all(way.spent("drive") <= 0.8 * drive for way in found.ways)
    assert planner.find(Query(**trip, modes=("park_ride",)), NOON).car is None


def test_drawing():
    transit = Transit(STOPS, [METRO], TIMES, lambda id: [[44.8, 41.7], [44.8 + 10000 / METRES / ACROSS, 41.7]])
    best = next(way for way in ways(transit, at(1000, 100), at(9000, 100)) if way.rides)
    ride = transit.line_of(best.legs[2], Flat())
    assert ride[0][0] == pytest.approx(44.8) and ride[-1][0] == pytest.approx(44.8 + 8000 / METRES / ACROSS)
    assert transit.line_of(best.legs[1], Flat()) == []
    assert len(cut([[44.8, 41.7], [44.81, 41.7], [44.82, 41.7]], 400, 1200)) == 3


def test_what_stops_there():
    transit, there = city(METRO, BUS), at(5000, 100)
    buses, metro = transit.lines_at(there.lat, there.lng, 200)  # the metro by its door
    assert buses == ["2"] and list(metro) == ["Red"]
    assert transit.lines_at(there.lat, there.lng, 20) == ([], {})


def test_the_network_for_the_map():
    straight = [[44.8, 41.7], [44.85, 41.700001], [44.9, 41.7]]
    bend = [[44.8, 41.7], [44.85, 41.71], [44.9, 41.7]]
    assert len(lighter(straight, 4)) == 2 and len(lighter(bend, 4)) == 3
    back = line(9, "2", ["b4", "b3", "b2"])
    drawn = Transit(STOPS, [METRO, BUS, back], TIMES, lambda id: bend).network()
    assert [one["name"] for one in drawn["metro"]] == ["Red"] and len(drawn["metro"][0]["stations"]) == 3
    assert {whose: len(them) for whose, them in drawn["buses"].items()} == {"rustavi": 0, "tbilisi": 2, "minibus": 0}
    assert len(drawn["stops"]) == 5  # there and back is one street


def test_tidy():
    best = next(way for way in ways(city(METRO), at(1000, 100), at(9000, 100)) if way.rides)
    assert tidy([best.legs[0], best.legs[0]])[0].seconds == 2 * best.legs[0].seconds
    assert seconds  # the helpers' city is the solver's


def brute(transit, start, end, part="day"):
    """The least time with at most two rides, tried one by one."""
    from natro_maps.transit import NUISANCE
    engine, best = Flat(), engine_walk(start, end)
    starts, ends = transit._walks(start, engine.walk), transit._walks(end, engine.walk)
    rides = []
    for one in transit.lines:
        slower = transit.times["bus"]["slower"][part] if one.kind == "bus" else 1
        for i, j in itertools.combinations(range(len(one.calls)), 2):
            rides.append((one.calls[i][0], one.calls[j][0],
                          transit.every(one, part) / 2 + NUISANCE + sum(one.ride[i:j]) * slower))
    links = walks(transit)
    for a, b, first in rides:
        for s, walk in starts.items():
            begun = walk + links[s][a] + first
            for e, last in ends.items():
                best = min(best, begun + links[b][e] + last)
                for c, d, second in rides:
                    best = min(best, begun + links[b][c] + second + links[d][e] + last)
    return best


def engine_walk(a, b):
    return Flat.far(a, b) / PACE


def walks(transit):
    """The least walk between every two stops."""
    size = len(transit.stops)
    least = [[0 if a == b else math.inf for b in range(size)] for a in range(size)]
    for a, found in enumerate(transit.links):
        for b, long in found:
            least[a][b] = min(least[a][b], long)
    for k, a, b in itertools.product(range(size), repeat=3):
        least[a][b] = min(least[a][b], least[a][k] + least[k][b])
    return least


@pytest.mark.parametrize("seed", range(20))
def test_nothing_is_quicker(seed):
    """Against every way with at most two rides."""
    import random

    from natro_maps.transit import NUISANCE
    rng = random.Random(seed)
    lines = [METRO] * rng.choice([0, 1]) + [
        line(n + 10, str(n + 10), rng.sample(["b1", "b2", "b3", "b4", "b5"], rng.randint(2, 5))) for n in range(3)]
    transit = city(*lines)
    start, end = at(rng.uniform(0, 9000), rng.uniform(0, 400)), at(rng.uniform(0, 9000), rng.uniform(0, 3000))
    found = ways(transit, start, end)
    if not found:
        return
    with_nuisance = min(way.seconds + sum(NUISANCE for leg in way.legs if leg.ride)
                        + sum(transit.every(next(one for one in lines if one.id == leg.ride[0]), "day") / 2
                              for leg in way.legs if leg.ride) - way.spent("wait") for way in found)
    assert with_nuisance <= brute(transit, start, end) + 1
