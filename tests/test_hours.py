from datetime import datetime

import pytest
from helpers import FakeLive, matrix

from natro_navigation.days import TBILISI
from natro_navigation.errors import TrafficError
from natro_navigation.hours import Shut, is_open, state, week
from natro_navigation.places import Place
from natro_navigation.query import Kind, Point, Query, Stop
from natro_navigation.solver import NothingOpen, solve

MONDAY = datetime(2026, 12, 28, 8, 0, tzinfo=TBILISI)


def at(hour, minute=0, day=28):
    return MONDAY.replace(day=day, hour=hour, minute=minute)


@pytest.mark.parametrize("text, moment, answer", [
    ("24/7", at(3), True), ("Mo-Su 09:00-23:00", at(8, 59), False), ("Mo-Su 09:00-23:00", at(9), True),
    ("08:30-23:45", at(23, 45), False), ("Mo-Fr 10:00-18:00; Sa 10:00-14:00; Su off", at(12, day=27), False),
    ("Mo-Su 08:00-02:00", at(1), True), ("Mo-Su 08:00-02:00", at(2), False), ("Mo-Su 08:00-00:00", at(23, 59), True),
    ("Fr-Mo 10:00-12:00", at(11), True), ("Fr-Mo 10:00-12:00", at(11, day=29), False),
    ("09:00-13:00, 14:00-18:00", at(13, 30), False), ("Mo-Su,PH 08:00-19:00", at(9), True),
    ("Su 22:00-03:00; Mo off", at(2), True),  # Sunday's night goes on into Monday
    ("", at(12), None), ("sunrise-sunset", at(12), None), ("Mo-Su 09:00+", at(12), None),
    ("Mo-Fr 09:00-20:00, Su 09:00-16:00", at(12), None)])
def test_open_or_not(text, moment, answer):
    assert is_open(text, moment) is answer


def test_holidays():
    new_year = datetime(2027, 1, 1, 12, 0, tzinfo=TBILISI)  # a Friday
    assert is_open("Mo-Fr 09:00-18:00", new_year) and is_open("Mo-Fr 09:00-18:00; PH off", new_year) is False


@pytest.mark.parametrize("text, moment, said", [
    ("24/7", at(3), {"open": True, "until": None}), ("Mo-Su 09:00-23:00", at(12), {"open": True, "until": "23:00"}),
    ("Mo-Su 08:00-02:00", at(1), {"open": True, "until": "02:00"}), ("08:30-22:00", at(7), {"open": False, "opens": "08:30"}),
    ("08:30-22:00", at(22, 5), {"open": False, "opens": "tomorrow 08:30"}),
    ("Th 10:00-12:00", at(9), {"open": False, "opens": "Thursday 10:00"}), ("unknown", at(9), None),
    ("Mo-Su 00:00-24:00", at(9), {"open": True, "until": None})])
def test_what_is_said(text, moment, said):
    assert state(text, moment) == said


def test_every_way_to_write_it_ends():
    assert week("; ;") is None and week("Mo-Xx 09:00-10:00") is None and week("Mo 9-10") is None


A, B = Point(lat=41.5, lng=44.7), Point(lat=41.7, lng=44.9)


def shop(number, lat, lng, hours=""):
    return Place(f"n{number}", "pharmacy", f"shop {number}", lat, lng, f"n{number}", hours=hours)


NEAR, FAR = (41.6, 44.8), (41.62, 44.85)


def trip(**more):
    return Query(origin=A, destination=B, stops=[Stop(any_of=[Kind(category="pharmacy")])], **more)


@pytest.mark.parametrize("provider", [None, FakeLive(3)])
def test_closed_ones_are_passed_over(provider):
    slots = [[shop(1, *NEAR, "10:00-20:00"), shop(2, *FAR, "24/7")]]
    query = trip()
    found = solve(query, slots, matrix, provider, hours=Shut(query, MONDAY))
    assert [option.plan.stops[0].id for option in found.options] == ["n2"]
    assert [place.id for place in found.shut] == ["n1"]
    later = solve(query, slots, matrix, provider, hours=Shut(query, MONDAY.replace(hour=12)))
    assert {option.plan.stops[0].id for option in later.options} == {"n1", "n2"} and later.shut == ()


def test_it_opens_on_the_way():
    # About an hour and a half to the shop: closed when leaving, open when there.
    query = trip()
    away = matrix([A], [shop(1, *NEAR)])[0][0]
    assert away > 40 * 60
    opens = shop(1, *NEAR, "08:30-20:00")
    assert solve(query, [[opens]], matrix, hours=Shut(query, MONDAY)).options
    # And closing before the time there is over counts as closed.
    waits = Query(origin=A, destination=B, stops=[Stop(any_of=[Kind(category="pharmacy")], stay_minutes=600)])
    with pytest.raises(NothingOpen):
        solve(waits, [[opens]], matrix, hours=Shut(waits, MONDAY.replace(hour=13)))


def test_arriving_by_a_time_counts_back():
    slots = [[shop(1, *NEAR, "10:00-20:00"), shop(2, *FAR)]]
    early, late = trip(arrive_by=MONDAY.replace(hour=9)), trip(arrive_by=MONDAY.replace(hour=15))
    assert [o.plan.stops[0].id for o in solve(early, slots, matrix, hours=Shut(early, MONDAY)).options] == ["n2"]
    assert len(solve(late, slots, matrix, hours=Shut(late, MONDAY)).options) == 2


def test_nothing_open_is_said():
    query = trip()
    with pytest.raises(NothingOpen):
        solve(query, [[shop(1, *NEAR, "20:00-21:00")]], matrix, hours=Shut(query, MONDAY))
    assert issubclass(NothingOpen, TrafficError)
