"""On the real places file: skipped until scripts/build_data.py has made it."""
from datetime import datetime

import pytest

from natro_navigation.ask import TBILISI, point
from natro_navigation.cli import clock
from natro_navigation.errors import TrafficError
from natro_navigation.places import DEFAULT_PATH, Places
from natro_navigation.query import Kind, Point, Stop

needs_data = pytest.mark.skipif(not DEFAULT_PATH.exists(), reason="no places file")


@pytest.fixture(scope="module")
def places():
    return Places.load()


@needs_data
def test_the_metro_is_whole(places):
    metro = [p for p in places.all if p.category == "metro"]
    lines = {}
    for door in metro:
        lines.setdefault(door.line, set()).add(door.group)
    # Akhmeteli-Varketili has 16 stations, Saburtalo 7.
    assert sorted(len(stations) for stations in lines.values()) == [7, 16]
    assert len(metro) == 48


@needs_data
@pytest.mark.parametrize("text,lat,lng", [("Rustavi", 41.55, 45.0), ("რუსთავი", 41.55, 45.0), ("vake", 41.71, 44.75),
                                          ("Tbilisi", 41.70, 44.80), ("Isani", 41.69, 44.84)])
def test_names_people_say(places, text, lat, lng):
    found = places.find(text)[0]
    assert abs(found.lat - lat) < 0.04 and abs(found.lng - lng) < 0.06, found


@needs_data
@pytest.mark.parametrize("text,name", [("12 Chavchavadze Ave, Tbilisi", "Chavchavadze"), ("Tbilisi Mall", "Tbilisi Mall"),
                                       ("Vake Park", "Vake Park"), ("Kostava St", "Merab Kostava"), ("Tbilisi airport", "International Airport"),
                                       ("airport", "International Airport"), ("Lisi Lake", "Lisi Lake")])
def test_places_people_go(places, text, name):
    found = point(places, text)
    assert name.casefold() in found.name.casefold()
    assert 41.62 < found.lat < 41.85 and 44.65 < found.lng < 45.0, "in Tbilisi"


@needs_data
def test_filters(places):
    green = places.candidates(Stop(any_of=[Kind(category="metro", line="saburtalo")]))
    assert len({p.group for p in green}) == 7
    either = places.candidates(Stop(any_of=[Kind(category="mall"), Point(lat=41.7, lng=44.8)]))
    assert {p.category for p in either} == {"mall", "point"}
    with pytest.raises(TrafficError, match="kind of place"):
        places.candidates(Stop(any_of=[Kind(category="spaceport")]))


def test_a_time_that_passed_is_tomorrow():
    now = datetime(2026, 12, 25, 9, 0, tzinfo=TBILISI)
    assert clock("10:00", now).day == 25 and clock("08:30", now).day == 26
    with pytest.raises(TrafficError):
        clock("25:00", now)
