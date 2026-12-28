import itertools
import random

import pytest
from helpers import FakeLive, brute, matrix, place, point, through

from natro_navigation.errors import TrafficError
from natro_navigation.query import Query, Stop
from natro_navigation.solver import MOST_CALLS, narrow, plans, solve


def city(seed, stops, each, stations=False):
    rng = random.Random(seed)
    numbers = itertools.count()
    # With stations, every two places are entrances of one.
    slots = [[place(rng, next(numbers), f"s{slot}-{n // 2}" if stations else None) for n in range(each)]
             for slot in range(stops)]
    return point(rng, "from"), point(rng, "to"), slots


def query(origin, destination, slots, **more):
    return Query(origin=origin, destination=destination, stops=[Stop(any_of=[origin]) for _ in slots], **more)


@pytest.mark.parametrize("fixed", [False, True])
@pytest.mark.parametrize("stations", [False, True])
@pytest.mark.parametrize("stops,each", [(0, 0), (1, 9), (2, 6), (3, 4), (4, 3)])
@pytest.mark.parametrize("seed", range(5))
def test_plans_are_every_plan_quickest_first(seed, stops, each, stations, fixed):
    origin, destination, slots = city(seed, stops, each, stations)
    found = [(p.seconds, tuple(zip(p.slots, (s.group for s in p.stops))))
             for p in plans(origin, destination, slots, matrix, fixed)]
    wanted = brute(origin, destination, slots, fixed)
    assert [key for _, key in found] == [key for _, key in wanted]
    assert [total for total, _ in found] == pytest.approx([total for total, _ in wanted])


def test_one_place_never_counts_for_two_stops():
    origin, destination, (slot,) = city(1, 1, 4)
    for plan in plans(origin, destination, [slot, slot], matrix):
        assert len({stop.id for stop in plan.stops}) == 2


def test_five_stops_with_many_places_is_quick():
    origin, destination, slots = city(3, 5, 25)
    first = next(plans(origin, destination, slots, matrix))
    assert first.seconds == pytest.approx(through([origin, *first.stops, destination]))


@pytest.mark.parametrize("seed", range(40))
def test_nothing_put_aside_beats_the_horizon(seed):
    origin, destination, slots = city(seed, 2, 12)
    kept, horizon = narrow(origin, destination, slots, matrix, keep=4)
    aside = {p.group for slot in slots for p in slot} - {p.group for slot in kept for p in slot}
    for total, key in brute(origin, destination, slots):
        if aside & {group for _, group in key}:
            assert total >= horizon - 1e-6


@pytest.mark.parametrize("stops,each", [(1, 40), (2, 8), (3, 4)])
@pytest.mark.parametrize("seed", range(60))
def test_when_live_is_sure_it_is_right(seed, stops, each):
    origin, destination, slots = city(seed, stops, each)
    live = FakeLive(seed)
    answer = solve(query(origin, destination, slots), slots, matrix, live, keep=6)
    assert answer.calls == live.calls <= MOST_CALLS
    if answer.sure:
        best = min(through([origin, *order, destination], live.cost)
                   for chosen in itertools.product(*slots) for order in itertools.permutations(chosen))
        assert answer.options[0].seconds == pytest.approx(best)


def test_it_is_sure_often_enough_to_mean_something():
    sure = 0
    for seed in range(60):
        origin, destination, slots = city(seed, 1, 40)
        sure += solve(query(origin, destination, slots), slots, matrix, FakeLive(seed)).sure
    assert 10 <= sure < 60


@pytest.mark.parametrize("live", [None, FakeLive(5)])
def test_the_extra_limit_holds(live):
    origin, destination, slots = city(5, 1, 40)
    free = solve(query(origin, destination, slots), slots, matrix, live)
    limit = free.options[0].extra / 60 + 0.5
    answer = solve(query(origin, destination, slots, max_extra_minutes=limit), slots, matrix, live)
    assert all(option.extra <= limit * 60 for option in answer.options)
    assert answer.options[0].seconds == free.options[0].seconds
    with pytest.raises(TrafficError, match="Nothing fits"):
        solve(query(origin, destination, slots, max_extra_minutes=0), slots, matrix, live)


def test_no_way_through():
    origin, destination, slots = city(6, 1, 3)
    with pytest.raises(TrafficError, match="no way"):
        solve(query(origin, destination, slots), slots, lambda a, b: [[None] * len(b) for _ in a])


def test_the_engine_is_asked_once_for_one_stop():
    asked = []

    def counting(sources, targets):
        asked.append((len(sources), len(targets)))
        return matrix(sources, targets)
    origin, destination, slots = city(8, 1, 300)
    solve(query(origin, destination, slots), slots, counting)
    assert asked == [(1, 301), (300, 1)]


def test_no_stops_is_one_call():
    origin, destination, _ = city(7, 0, 0)
    live = FakeLive(7)
    answer = solve(query(origin, destination, []), [], matrix, live)
    assert (answer.calls, len(answer.options), answer.sure) == (1, 1, True)
