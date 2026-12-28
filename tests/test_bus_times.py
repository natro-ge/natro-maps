"""Trips by Rustavi's timetable: on the made-up city of test_transit.py, and with the city's real lines put into it."""
import itertools
import math
import random
from dataclasses import replace
from datetime import datetime, timedelta

import pytest
from test_buses import FIVE, MONDAY, City, fetched, kept  # noqa: F401
from test_transit import (
    BUS,
    METRO,
    NOON,
    NUMBER,
    STOPS,
    TIMES,
    Flat,
    Jam,
    at,
    city,
    line,
    shop,
    stop,
    walks,
    ways,
)

from natro_navigation.bus_times import Table, joined, sound
from natro_navigation.buses import Pattern
from natro_navigation.connect import told_as
from natro_navigation.days import TBILISI
from natro_navigation.planner import Found
from natro_navigation.query import Kind, Point, Query, Stop
from natro_navigation.transit import (
    EARLY,
    ERRAND_WALK,
    LONGEST,
    METRES,
    NUISANCE,
    PACE,
    WINDING,
    Line,
    Transit,
)

DAYS = tuple((NOON.date() + timedelta(days=n)).isoformat() for n in range(-1, 3))


def timed(id, ref, ids, first, every, ride, count=200, last=26 * 60):
    """A line with a timetable: from its first stop at `first` minutes from midnight, `ride` minutes between stops."""
    leaves = [first + n * every for n in range(count) if first + n * every < last]
    ride = ride if isinstance(ride, list) else [ride] * (len(ids) - 1)
    table = [[one + sum(ride[:n]) for one in leaves] for n in range(len(ids))]
    one = line(id, ref, ids, sort="rustavi")
    one.table = Table(Pattern("1:01", "", tuple(ids), ((DAYS, table),)))
    return one


def clocks(way):
    """When each leg begins."""
    return [way.starts + timedelta(seconds=sum(leg.seconds for leg in way.legs[:n])) for n in range(len(way.legs) + 1)]


def hm(moment):
    return f"{moment.astimezone(TBILISI):%H:%M}"


FROM, TO = at(1000, 200), at(9000, 200)  # by b2 and b4


def test_it_waits_for_the_bus_that_comes():
    bus = timed(20, "5", ["b2", "b3", "b4"], 12 * 60 + 50, 24, 10)
    best = next(way for way in ways(city(bus), FROM, TO) if way.rides)
    ride = next(leg for leg in best.legs if leg.ride)
    # It's 13:00 and there was one at 12:50. The next is at 13:14, and it takes 20 minutes.
    assert hm(ride.leaves) == "13:14" and ride.seconds == 20 * 60 and ride.lines == ("5",)
    assert [leg.kind for leg in best.legs] == ["walk", "wait", "bus", "walk"] and best.starts == NOON
    assert clocks(best)[2] == ride.leaves
    # One can't be got to in time when it leaves in 2 minutes.
    late = next(way for way in ways(city(bus), FROM, TO, now=NOON + timedelta(minutes=12)) if way.rides)
    assert hm(next(leg.leaves for leg in late.legs if leg.ride)) == "13:38"


def test_there_by_a_time():
    bus = timed(20, "5", ["b2", "b3", "b4"], 12 * 60 + 50, 24, 10)
    by = NOON + timedelta(hours=1)
    best = next(way for way in ways(city(bus), FROM, TO, arrive_by=by) if way.rides)
    ride = next(leg for leg in best.legs if leg.ride)
    # 13:38 would be there at 13:58, and there's 38 seconds more to walk.
    assert hm(ride.leaves) == "13:38" and clocks(best)[-1] <= by
    assert best.starts == ride.leaves - timedelta(seconds=EARLY + best.legs[0].seconds)
    earlier = next(way for way in ways(city(bus), FROM, TO, arrive_by=by - timedelta(minutes=3)) if way.rides)
    assert hm(next(leg.leaves for leg in earlier.legs if leg.ride)) == "13:14"


def test_after_the_last_bus():
    bus = timed(20, "5", ["b2", "b3", "b4"], 7 * 60, 30, 10, last=22 * 60)
    night = datetime(2026, 12, 28, 23, 0, tzinfo=TBILISI)
    assert not any(way.rides for way in ways(city(bus), FROM, TO, now=night))
    # At 5 in the morning the first one is worth waiting for. It's the new day's.
    first = next(way for way in ways(city(bus), FROM, TO, now=night + timedelta(hours=6)) if way.rides)
    assert next(leg.leaves for leg in first.legs if leg.ride) == datetime(2026, 12, 29, 7, 0, tzinfo=TBILISI)
    # A day's last buses go after midnight.
    late = timed(20, "5", ["b2", "b3", "b4"], 7 * 60, 30, 10)
    after = next(way for way in ways(city(late), FROM, TO, now=night + timedelta(hours=2, minutes=5)) if way.rides)
    assert next(leg.leaves for leg in after.legs if leg.ride) == datetime(2026, 12, 29, 1, 30, tzinfo=TBILISI)


def test_the_one_with_a_timetable_isnt_shared():
    same = line(21, "7", ["b2", "b3", "b4"])
    bus = timed(20, "5", ["b2", "b3", "b4"], 12 * 60 + 5, 60, 5)
    best = next(way for way in ways(city(bus, same, BUS), FROM, TO) if way.rides)
    assert best.rides == ("5",) and best.legs[2].lines == ("5",)
    # Ten minutes later it's gone, and the others are as they were: whichever of the two comes first.
    other = next(way for way in ways(city(bus, same, BUS), FROM, TO, now=NOON + timedelta(minutes=10)) if way.rides)
    assert set(other.legs[2].lines) == {"2", "7"} and other.legs[2].leaves is None


def test_park_and_ride_and_then_a_bus():
    on = timed(20, "5", ["b4", "b5"], 12 * 60, 20, 6)
    trip = {"modes": ("park_ride",), "provider": Jam()}
    found = ways(city(METRO, on), at(-4000), at(9000, 3050), **trip)
    ride = found[0].legs[-2]
    assert ride.lines == ("5",) and ride.leaves.minute % 20 == 0 and found[0].starts == NOON
    assert clocks(found[0])[-4] <= ride.leaves - timedelta(seconds=EARLY - 1) and clocks(found[0])[-3] == ride.leaves
    by = NOON + timedelta(hours=1, minutes=50)
    best = ways(city(METRO, on), at(-4000), at(9000, 3050), arrive_by=by, **trip)[0]
    assert best.legs[-2].leaves.minute % 20 == 0
    assert by - timedelta(minutes=21) < clocks(best)[-1] <= by + timedelta(seconds=1)


def test_the_same_bus_with_less_walking():
    near = [stop(f"n{n}", 400 * n) for n in range(8)]
    ids, ride = tuple(range(8)), [2 * n for n in range(8)]
    table = [[13 * 60 + 20 + more, 14 * 60 + 20 + more] for more in ride]
    bus = Line(1, "bus", "5", "", "", "rustavi", None, "", [(n, 400 * n, n < 7, n > 0) for n in ids],
               table=Table(Pattern("1:01", "", ids, ((DAYS, table),))))
    transit = Transit(near, [bus], TIMES)
    # Any of the first stops can be walked to in time, and from any of the last ones one is there by 14:00.
    for when in ({}, {"arrive_by": NOON + timedelta(hours=1)}):
        way = transit._transit(*asked(transit, at(0, 30), at(2800, 30), **when))[0]
        ride = next(leg for leg in way.legs if leg.ride)
        assert (ride.start.name, ride.end.name) == ("n0", "n7") and hm(ride.leaves) == "13:20"


def test_the_first_to_get_there_isnt_always_best_off():
    """By 1 and 2 one is at b4 sooner than by 3 alone, but the next bus from there is the same one."""
    one, two = timed(1, "1", ["b2", "b3"], 13 * 60 + 5, 60, 4), timed(2, "2", ["b3", "b4"], 13 * 60 + 13, 60, 4)
    three, on = timed(3, "3", ["b2", "b4"], 13 * 60 + 5, 60, 15), timed(4, "4", ["b4", "b5"], 13 * 60 + 30, 60, 5)
    trip = city(one, two, three, on), FROM, at(9000, 3050)
    assert next(way for way in ways(*trip) if way.rides).rides == ("3", "4")
    by = NOON + timedelta(minutes=40)
    assert next(way for way in ways(*trip, arrive_by=by) if way.rides).rides == ("3", "4")
    # When it is another one, it's worth it.
    sooner = timed(4, "4", ["b4", "b5"], 13 * 60 + 21, 60, 5)
    assert next(way for way in ways(city(one, two, three, sooner), *trip[1:]) if way.rides).rides == ("1", "2", "4")


def rounds(transit, origin, destination, moment, places=(), stay=0):
    """{number of rides: when one can be there at the soonest}: every bus from every stop, a ride at a time."""
    engine, links, all = Flat(), walks(transit), range(len(transit.stops))
    starts, ends = transit._walks(origin, engine.walk), transit._walks(destination, engine.walk)
    ways = [transit.lines[i].table.around(moment) if transit.lines[i].table else None for i in range(len(transit.lines))]
    full, base = 1 if places else 0, moment.timestamp()
    close = [{stop: away * WINDING / PACE for away, stop in transit.near((one.lng * METRES * math.cos(math.radians(41.7)),
              one.lat * METRES), ERRAND_WALK)} for one in places]

    def on_foot(got):
        got = {(s, done): min(got.get((b, done), math.inf) + links[b][s] for b in all)
               for s in all for done in range(full + 1)}
        for around in close:
            there = min((got[s, 0] + walk for s, walk in around.items()), default=math.inf) + stay
            for s in all:
                got[s, 1] = min(got[s, 1], *(there + walk + links[b][s] for b, walk in around.items()), math.inf)
        return got
    now, found = on_foot({(s, 0): walk for s, walk in starts.items()}), {}
    for ride in range(6):
        found[ride] = min((now[s, full] + walk for s, walk in ends.items()), default=math.inf)
        after = dict(now)
        for one, table in zip(transit.lines, ways):
            slower = transit.times["bus"]["slower"]["day"] if one.kind == "bus" else 1
            for i, j in itertools.combinations(range(len(one.calls)), 2):
                on, off = one.calls[i][0], one.calls[j][0]
                for done in range(full + 1):
                    if now[on, done] == math.inf:
                        continue
                    if table:
                        bus = next((n for n, t in enumerate(table[i]) if t >= base + now[on, done] + EARLY), None)
                        there = math.inf if bus is None else table[j][bus] - base
                    else:
                        there = now[on, done] + transit.every(one, "day") / 2 + sum(one.ride[i:j]) * slower
                    after[off, done] = min(after[off, done], there)
        now = on_foot(after)
    return found


# Seven stops 5 km apart: nowhere worth walking to, so every trip is by bus, and most take a change or two.
FAR = [stop(f"f{n}", 5000 * n) for n in range(7)]


def made_up(rng):
    """Short lines with a timetable, now and then one without."""
    lines = []
    for n in range(8):
        ids = rng.sample(range(7), rng.choice([2, 2, 3, 4]))
        if rng.random() < 0.2:
            calls = [(id, 4000 * i, True, True) for i, id in enumerate(ids)]
            lines.append(Line(n, "bus", str(n), "", "", "city", rng.randint(5, 30), "", calls))
        else:
            leaves, ride = range(11 * 60 + rng.randint(0, 30), 16 * 60, rng.randint(6, 40)), [0]
            for _ in ids[1:]:
                ride.append(ride[-1] + rng.randint(1, 15))
            table = [[one + more for one in leaves] for more in ride]
            lines.append(Line(n, "bus", str(n), "", "", "rustavi", None, "", [
                (id, 4000 * i, i < len(ids) - 1, i > 0) for i, id in enumerate(ids)],
                table=Table(Pattern("1:01", "", tuple(ids), ((DAYS, table),)))))
    return Transit(FAR, lines, TIMES)


def spot(rng):
    return at(5000 * rng.randrange(7) + rng.uniform(0, 300), rng.uniform(0, 300))


def cost(transit, way, seconds):
    """What the search went by: every ride a nuisance, and no luck with two lines on one street."""
    more = 0
    for wait, ride in itertools.pairwise(way.legs):
        if ride.ride and not ride.leaves:
            more += transit.every(transit.by_id[ride.ride[0]], "day") / 2 - wait.seconds
    return seconds + more + NUISANCE * len(way.rides)


@pytest.mark.parametrize("seed", range(80))
def test_nothing_is_sooner(seed):
    rng = random.Random(seed)
    transit, start, end = made_up(rng), spot(rng), spot(rng)
    places = [shop(f"s{n}", 5000 * rng.randrange(7), rng.uniform(0, 400)) for n in range(3)] if seed % 2 else []
    stops = (Stop(any_of=[Kind(category="shop")], stay_minutes=10),) if places else ()
    best = transit._transit(*asked(transit, start, end, stops, places))
    least = min(there + NUISANCE * rides for rides, there in rounds(transit, start, end, NOON, places, 600).items())
    if not best:
        assert least >= LONGEST
        return
    way = best[0]
    check(way)
    # Sharing a street can only make it sooner than was thought, and a bus after that too.
    shared = any(len(leg.lines) > 1 for leg in way.legs)
    assert cost(transit, way, way.seconds) == pytest.approx(least, abs=2) or shared and way.seconds <= least


def asked(transit, start, end, stops=(), places=(), **when):
    query, engine = Query(origin=start, destination=end, stops=stops, modes=("transit",), **when), Flat()
    return query, [(places, 600)] if places else [], engine, transit._walks(start, engine.walk), \
        transit._walks(end, engine.walk), "day", NOON


def check(way):
    """It can be gone as it's told: each bus is one of the timetable's, and there's time to get to it."""
    for n, (begins, leg) in enumerate(zip(clocks(way), way.legs)):
        assert leg.seconds >= 0
        if leg.leaves:
            assert abs((begins - leg.leaves).total_seconds()) < 1 and way.legs[n - 1].seconds >= EARLY - 1


@pytest.mark.parametrize("seed", range(40))
def test_none_leaves_later(seed):
    """To be there by a time: leaving any later than told, one isn't."""
    rng = random.Random(100 + seed)
    transit, start, end, by = made_up(rng), spot(rng), spot(rng), NOON + timedelta(hours=2)
    best = transit._transit(*asked(transit, start, end, arrive_by=by))

    def latest(rides):
        low, high = 0, 2 * 3600  # seconds after noon
        if there(low, rides) > 2 * 3600:
            return None
        while high - low > 1:
            middle = (low + high) / 2
            low, high = (middle, high) if there(middle, rides) <= 2 * 3600 else (low, middle)
        return low

    def there(after, rides):
        return after + min(rounds(transit, start, end, NOON + timedelta(seconds=after))[n] for n in range(rides + 1))
    least = min((2 * 3600 - after + NUISANCE * rides for rides in range(5)
                 if (after := latest(rides)) is not None), default=None)
    if least is None:
        assert not best or (by - best[0].starts).total_seconds() > 2 * 3600 - 5
        return
    way = best[0]
    check(way)
    takes = (by - way.starts).total_seconds()
    assert clocks(way)[-1] <= by + timedelta(seconds=1)
    assert takes + NUISANCE * len(way.rides) == pytest.approx(least, abs=5)


# --- the city's real lines

@pytest.fixture
def real(kept):  # noqa: F811
    """A network where OpenStreetMap has a 5 of its own, a Rustavi line the city doesn't know, and Tbilisi's 2."""
    guide = City().buses(kept).guide
    old = line(30, "5", ["b1", "b5"], sort="rustavi to tbilisi")
    lines = [METRO, BUS, old, line(31, "99", ["b2", "b3"], sort="rustavi")]
    return Transit(STOPS, lines, TIMES, lambda id: [[1, 2]]), guide


def test_the_citys_lines_take_the_place_of_the_maps(real):
    transit, guide = real
    both = joined(transit, guide)
    assert sorted(one.ref for one in both.lines) == ["1", "2", "20", "20", "5", "99"]
    five, = (one for one in both.lines if one.ref == "5")
    assert five.table and five.id == f"{FIVE} 1:01" and len(five.calls) == 57 and five.sort == "rustavi"
    assert {one.sort for one in both.lines if one.ref == "20"} == {"rustavi to tbilisi"}
    names = {stop[0] for stop in both.stops}
    assert {"b1", "b5"}.isdisjoint(names) and {"b2", "b3", "b4", "sA", "dA"} <= names  # only the old 5 stopped at those
    two = next(one for one in both.lines if one.ref == "2")
    assert [both.stops[stop][0] for stop, *_ in two.calls] == ["b2", "b3", "b4"]
    assert not five.calls[-1][2] and not five.calls[0][3]
    assert len(both.shapes(five.id)) > 100 and both.shapes(1) == [[1, 2]]
    assert len(transit.lines) == 4 and transit.lines[1].calls[0][0] == NUMBER["b2"]  # the first one is as it was
    # The map draws the city's own.
    assert sum(only for *_, only in both.network()["stops"]) >= 57


def test_a_real_trip(real):
    transit, guide = real
    both, five = joined(transit, guide), guide.lines[FIVE].patterns[0]
    start, end = (guide.stops[five.stops[n]] for n in (3, 20))
    a, b = (Point(lat=one["lat"], lng=one["lng"], name=one["name"]) for one in (start, end))
    _, *later = five.on(MONDAY.date())[3]  # the sample has only every eighth bus or so
    now = MONDAY.replace(hour=0, minute=0) + timedelta(minutes=later[0] - 20)
    way = next(way for way in ways(both, a, b, now=now) if way.rides)
    ride = next(leg for leg in way.legs if leg.ride)
    leaves = ride.leaves.hour * 60 + ride.leaves.minute
    _, on, off = ride.ride
    times = five.on(MONDAY.date())
    assert way.rides == ("5",) and leaves in times[on] and now + timedelta(seconds=EARLY) <= ride.leaves
    assert ride.seconds == 60 * (times[off][0] - times[on][0]) and len(both.line_of(ride, Flat())) > 2
    # As the page and Natro are told it: no estimate, and the bus's own time.
    query = Query(origin=a, destination=b, stops=(), modes=("transit",))
    told = told_as(query, Found(None, (way,)), now)["ways"][0]
    leg = next(leg for leg in told["legs"] if leg["kind"] == "bus")
    assert told["estimated"] is False and leg["leave_at"] == ride.leaves.isoformat(timespec="minutes")
    assert all(leg["leave_at"] is None for leg in told["legs"] if leg["kind"] != "bus")
    guessed = next(way for way in ways(city(METRO), at(1000, 100), at(9000, 100)) if way.rides)
    assert told_as(query, Found(None, (guessed,)), NOON)["ways"][0]["estimated"] is True


def test_a_timetable_that_cant_be_read(real):
    transit, guide = real
    good = Pattern("1:01", "", ("a", "b"), ((DAYS, [[1, 2], [3, 4]]),))
    assert sound(good)
    for times in ([[1, 2], [3]], [[1, 2]], [[], []], [[5, 9], [3, 10]], [[2, 1], [4, 3]]):
        assert not sound(Pattern("1:01", "", ("a", "b"), ((DAYS, times),)))
    five = guide.lines[FIVE]
    guide.lines[FIVE] = replace(five, patterns=(replace(five.patterns[0], times=()),))
    assert [one.id for one in joined(transit, guide).lines if one.ref == "5"] == [30]  # OpenStreetMap's stays


def test_a_new_timetable_each_night(kept, capsys):  # noqa: F811
    town, told = City(MONDAY + timedelta(days=1)), []
    buses = town.buses(kept)

    class Once:
        """Until the first round is over."""
        over = False

        def is_set(self):
            return self.over

        def wait(self, seconds):
            town.wait(seconds)
            self.over = seconds == 60
    first = buses.guide
    buses.follow(told.append)
    buses.run(Once())
    assert told == [first, buses.guide] and buses.guide is not first and not buses.due()

    # When the network can't be made of it, the app starts all the same, and it isn't taken for a failed fetch.
    def fails(guide):
        raise KeyError("a stop")
    town.wait(24 * 3600)
    buses.follow(fails)
    assert buses.due()
    buses.run(Once())
    said = capsys.readouterr().out
    assert not buses.due() and said.count("Trips don't have the new bus timetables: KeyError") == 2
    assert "weren't fetched" not in said

