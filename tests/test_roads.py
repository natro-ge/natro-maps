"""A drive up close: jams, streets in English, and other roads."""
import pytest

from natro_navigation import roads
from natro_navigation.errors import Unavailable
from natro_navigation.live import Live, Step
from natro_navigation.places import Place, Places
from natro_navigation.query import Point

STREETS = Places([Place("s", "street", "Kostava Street", 41.7, 44.8, "s", "მერაბ კოსტავას ქუჩა", "Merab Kostava Street")])
A, B = Point(lat=41.7, lng=44.8), Point(lat=41.7, lng=44.9)


def drive(levels, metres=100.0, lost=30.0, steps=(), north=0.0, seconds=600.0):
    """A drive to the east, bent north in the middle; each piece of it as jammed as said."""
    count = len(levels)
    line = tuple((44.8 + 0.1 * n / count, 41.7 + (north if 0 < n < count else 0)) for n in range(count + 1))
    return Live(seconds, None, (seconds,), line, tuple(levels), (metres,) * count,
                tuple(lost if level != "low" else 0.0 for level in levels), tuple(steps))


class Named:
    """The map engine: what each piece of the line is called, and the lines it knows from one point to another."""

    def __init__(self, names=None, lines=()):
        self.names, self.lines, self.asked = names, lines, []

    def along(self, line):
        if isinstance(self.names, Exception):
            raise self.names
        return self.names

    def roads(self, start, end, without=None):
        self.asked.append(without)
        return self.lines


@pytest.mark.parametrize("levels, found", [
    (["low"] * 4, []),
    (["low", "heavy", "heavy", "low"], [(1, 3, "heavy")]),
    (["heavy", "low", "heavy", "low"], [(0, 3, "heavy")]),  # a short clear piece doesn't make two of it
    (["heavy", "low", "low", "heavy"], [(0, 1, "heavy"), (3, 4, "heavy")]),
    (["moderate"] * 5 + ["severe"], [(0, 6, "moderate")]),  # as bad as a third of it at least
    (["moderate", "moderate", "severe"], [(0, 3, "severe")]),
    (["unknown", "unknown"], [])])
def test_jams(levels, found):
    slow, smooth = roads.jams(drive(levels))
    assert [(jam.first, jam.last, jam.level) for jam in slow] == found
    assert len(smooth) == len(levels) and all(one in ("", *roads.LEVELS) for one in smooth)


def test_a_red_light_is_no_jam():
    slow, smooth = roads.jams(drive(["low", "severe", "low"], metres=60.0))
    assert not slow and smooth == [""] * 3


def test_only_jams_that_cost_something_are_told():
    streets = roads.Streets(STREETS)
    assert roads.drawn(drive(["heavy"], lost=20.0), streets)["slow"] == []
    told = roads.drawn(drive(["heavy", "heavy"], lost=60.0), streets)
    assert told["slow"][0]["minutes"] == 2 and told["jams"] == ["heavy", "heavy"]
    assert roads.drawn(None, streets)["line"] == ()


@pytest.mark.parametrize("name, english", [
    ("მერაბ კოსტავას ქუჩა", "Merab Kostava Street"), ("უცნობი კაცის გამზირი", "Utsnobi Katsi Avenue"),
    ("Rustavi Highway", "Rustavi Highway"), ("ს 4", "S4"), ("", "")])
def test_streets_in_english(name, english):
    assert roads.Streets(STREETS).english(name) == english


def test_steps_have_the_street_one_drives_on():
    """Mapbox names a step by its first metres. The map engine knows each piece."""
    kostava, long = "მერაბ კოსტავას ქუჩა", "ეველინა თავაძის ქუჩა"
    live = drive(["low"] * 3 + ["heavy"] * 3, metres=400.0, lost=60.0, steps=[
        Step(0, 0, kostava, f"Turn right onto {kostava}.", 200.0, 2400.0)])
    plain = roads.drawn(live, roads.Streets(STREETS, Named()))
    assert plain["steps"][0]["street"] == "Merab Kostava Street" == plain["by"][0]
    told = roads.drawn(live, roads.Streets(STREETS, Named([kostava, "", *[long] * 4])))
    assert told["steps"][0]["street"] == "Evelina Tavadze Street" == told["slow"][0]["street"]
    assert told["steps"][0]["words"] == "Turn right onto Merab Kostava Street"  # that's what it is at the corner
    assert told["by"] == ["Evelina Tavadze Street", "Merab Kostava Street"]
    # A number isn't a name, and an engine that's down changes nothing.
    for names in (["E 117"] * 6, Unavailable("no")):
        assert roads.drawn(live, roads.Streets(STREETS, Named(names))) == plain


class Provider:
    def __init__(self, known, through=None):
        self.known, self.through, self.passed = known, through, []

    def roads(self, points, **when):
        return self.known

    def road(self, points, by, **when):
        self.passed += by
        if self.through is None:
            raise Unavailable("no")
        return self.through


def test_three_different_roads():
    straight, bent, far = drive(["low"] * 8), drive(["low"] * 8, north=0.02, seconds=700.0), drive(["low"] * 8, north=-0.02, seconds=650.0)
    twin = drive(["low"] * 8, north=0.0005, seconds=610.0)
    assert roads.other_roads([A, B], Provider([]), Named()) == []
    engine = Named(lines=[list(straight.line), list(far.line)])
    provider = Provider([straight, twin, bent], far)
    assert roads.other_roads([A, B], provider, engine) == [straight, far, bent]
    assert all(after == 1 and point.lat < 41.69 for after, point in provider.passed)
    # Nobody takes a road that's much longer, and without the map engine's lines there are just fewer.
    assert roads.other_roads([A, B], Provider([straight, bent], drive(["low"] * 8, north=-0.02, seconds=1500.0)), engine) == [straight, bent]
    assert roads.other_roads([A, B], Provider([straight, bent]), engine) == [straight, bent]
