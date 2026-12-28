"""Rustavi's buses, by answers the city's server gave on 2026-12-28 (samples/rustavi_buses.json). It's never asked here."""
import json
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta
from pathlib import Path

import httpx
import pytest
from fastapi.testclient import TestClient
from helpers import Engine
from test_transit import BUS, METRO, city

from natro_navigation.bus_api import APART, Api, Broken, Shared, seconds_in
from natro_navigation.buses import Buses, minutes, names, order
from natro_navigation.days import TBILISI
from natro_navigation.errors import TrafficError, Unavailable
from natro_navigation.places import Place, Places
from natro_navigation.planner import Planner
from natro_navigation.track import Track, unpack
from natro_navigation.web import create

SAMPLES = json.loads((Path(__file__).parent / "samples" / "rustavi_buses.json").read_text(encoding="utf-8"))
MONDAY = datetime(2026, 12, 28, 17, 30, tzinfo=TBILISI)
FIVE, TWENTY, TEN = "1:R835", "1:R2401", "1:R12237"  # a loop, two ways, and one the server can't answer
FACTORY = "1:198"  # where the 5 begins and ends


class City:
    """The city's server, and the time: waiting costs nothing here."""

    def __init__(self, now=MONDAY):
        self.began, self.passed, self.asked, self.wrong = now, 0.0, [], {}
        self.said = dict(SAMPLES)

    def clock(self):
        return self.passed

    def now(self):
        return self.began + timedelta(seconds=self.passed)

    def wait(self, seconds):
        self.passed += seconds

    def answer(self, request):
        path, params = request.url.path.removeprefix("/pis-gateway/api"), request.url.params
        self.asked.append((self.passed, path))
        assert request.headers["x-api-key"] == "the-key"
        for part, wrong in self.wrong.items():
            if part in path:
                if isinstance(wrong, Exception):
                    raise wrong
                return wrong
        name = next((name for more in (params.get("locale"), params.get("patternSuffix"))
                     if (name := f"{path} {more}") in self.said), path)
        if name not in self.said:
            return httpx.Response(500, text="An unexpected error has occurred")
        return httpx.Response(200, json=self.said[name])

    def api(self):
        return Api("the-key", httpx.Client(transport=httpx.MockTransport(self.answer)), self.clock, self.wait)

    def buses(self, path):
        return Buses(self.api(), path, self.clock, self.now)

    def count(self, part):
        return sum(part in path for _, path in self.asked)


@pytest.fixture(scope="module")
def fetched(tmp_path_factory):
    """The guide as it's kept after a night."""
    path = tmp_path_factory.mktemp("buses") / "buses.json"
    City().buses(path).refresh(pause=lambda seconds: None)
    return path.read_text(encoding="utf-8")


@pytest.fixture
def kept(fetched, tmp_path):
    path = tmp_path / "buses.json"
    path.write_text(fetched, encoding="utf-8")
    return path


# --- the line and where a bus is on it

def test_a_line_is_read():
    # The example in Google's own description of the format.
    assert unpack("_p~iF~ps|U_ulLnnqC_mqNvxq`@") == [(-120.2, 38.5), (-120.95, 40.7), (-126.453, 43.252)]
    line = unpack(SAMPLES[f"/v3/routes/{FIVE}/polylines"]["1:01"]["encodedValue"])
    assert all(44.9 < lng < 45.1 and 41.5 < lat < 41.6 for lng, lat in line)


LAT, LNG = 1 / 111320, 1 / (111320 * 0.74664)  # a metre


def spot(x, y):
    return 45 + x * LNG, 41.7 + y * LAT


LOOP = Track([spot(0, 0), spot(1000, 0), spot(1000, 1000), spot(0, 1000), spot(0, 0)],
             [("a", *spot(0, 0)), ("b", *spot(1000, 500)), ("c", *spot(0, 500)), ("a", *spot(0, 0))])
# Up a street and back down the same one, with a turn at its end.
STREET = Track([spot(0, 0), spot(0, 2000), spot(10, 2000), spot(10, 0)],
               [("a", *spot(0, 0)), ("b", *spot(0, 1000)), ("c", *spot(5, 2000)), ("b", *spot(10, 1000)), ("d", *spot(10, 0))])


def test_the_distance_along_a_loop():
    assert LOOP.closed and LOOP.long == pytest.approx(4000, abs=5)
    assert LOOP.stops == pytest.approx([0, 1500, 3500, 4000], abs=5)
    # The same corner is the start and the end of it, and either is 100 m on from just before it.
    assert LOOP.ahead(3900, LOOP.find(*spot(0, 0), before=3900, seconds=10).metres) == pytest.approx(100, abs=5)
    assert LOOP.find(*spot(0, 20), before=3950, seconds=10).metres == pytest.approx(3980, abs=5)
    assert LOOP.find(*spot(2, 30), heading=180).metres == pytest.approx(3970, abs=5)
    # Past the end is its start again, not 3,900 m back.
    assert LOOP.ahead(3950, 50) == pytest.approx(100, abs=5) and LOOP.ahead(50, 3950) == pytest.approx(-100, abs=5)
    assert LOOP.find(*spot(50, 0), before=3950, seconds=10).metres == pytest.approx(50, abs=5)


def test_a_street_gone_through_both_ways():
    assert STREET.stops == pytest.approx([0, 1000, 2005, 3010, 4010], abs=12)
    here = spot(5, 1000)
    assert STREET.find(*here, heading=0).metres == pytest.approx(1000, abs=5)
    assert STREET.find(*here, heading=180).metres == pytest.approx(3010, abs=5)
    assert STREET.find(*here, before=2900, seconds=10).metres == pytest.approx(3010, abs=5)
    assert STREET.find(*spot(5, 600), next_stop="b", before=500, seconds=10).metres == pytest.approx(600, abs=5)
    assert STREET.find(*spot(5, 600), next_stop="d").metres == pytest.approx(3410, abs=5)
    assert STREET.next(600, "b") == 1 and STREET.next(2900, "b") == 3 and STREET.next(4009) is None


def test_a_bus_that_left_its_line():
    assert LOOP.find(*spot(500, 400)) is None and LOOP.find(*spot(500, 60)).off == pytest.approx(60, abs=2)


# --- asking gently

def test_requests_are_spaced():
    town = City()
    api = town.api()
    for _ in range(4):
        api.get("/v3/routes", locale="en")
    assert [at for at, _ in town.asked] == [0, APART, 2 * APART, 3 * APART]


def test_it_waits_longer_after_each_failure():
    town = City()
    api, asked = town.api(), []
    town.wrong["routes"] = httpx.Response(503)
    while len(asked) < 5:
        before = len(town.asked)
        with pytest.raises(Unavailable):
            api.get("/v3/routes", locale="en")
        if len(town.asked) > before:
            asked.append(town.passed)
        town.wait(1)
    assert [round(b - a) for a, b in zip(asked, asked[1:])] == [10, 20, 40, 80]
    town.wrong.clear()
    town.wait(1000)
    assert api.get("/v3/routes", locale="en") and api.fails == 0


def test_it_waits_as_long_as_its_told():
    town = City()
    api = town.api()
    town.wrong["routes"] = httpx.Response(429, headers={"Retry-After": "300"})
    for _ in range(290):
        with pytest.raises(Unavailable):
            api.get("/v3/routes")
        town.wait(1)
    assert len(town.asked) == 1
    assert seconds_in("Mon, 28 Dec 2099 10:00:00 GMT") > 1e6 and seconds_in("soon") == 0 and seconds_in(None) == 0


def test_what_someone_waits_for_goes_first():
    town, begun, go = City(), threading.Event(), threading.Event()
    api, answer = town.api(), town.answer

    def slow(request):
        begun.set()
        assert go.wait(5)
        return answer(request)
    api.client = httpx.Client(transport=httpx.MockTransport(slow))
    with ThreadPoolExecutor(5) as people:
        asked = [people.submit(api.get, "/v3/routes", hurry=False, locale="en")]
        assert begun.wait(5)
        asked += [people.submit(api.get, "/v2/stops", hurry=False, locale="en") for _ in range(3)]
        asked.append(people.submit(api.get, f"/v2/stops/{FACTORY}/arrival-times"))
        until = time.monotonic() + 5
        while not api.hurried and time.monotonic() < until:
            time.sleep(0.01)
        go.set()
        assert all(one.result(5) for one in asked)
    assert [path for _, path in town.asked][:2] == ["/v3/routes", f"/v2/stops/{FACTORY}/arrival-times"]
    assert [at for at, _ in town.asked] == [0, 1, 2, 3, 4]


def test_an_error_never_tells_the_key():
    town = City()
    town.wrong["routes"] = httpx.ConnectError("the-key")
    with pytest.raises(Unavailable) as e:
        town.api().get("/v3/routes")
    assert "the-key" not in str(e.value) and e.value.__cause__ is None


def test_many_at_once_cost_one():
    shared, gate, fetched = Shared(), threading.Event(), []

    def fetch():
        gate.wait(5)
        fetched.append(1)
        return "here"
    with ThreadPoolExecutor(10) as people:
        asked = [people.submit(shared.get, "a line", 10, fetch) for _ in range(10)]
        gate.set()
        assert {one.result().value for one in asked} == {"here"} and len(fetched) == 1


def test_a_failure_keeps_the_old_one():
    town = City()
    shared, answers = Shared(town.clock), iter(["old", Broken("no"), Broken("no"), "new"])

    def fetch():
        if isinstance(one := next(answers), Exception):
            raise one
        return one
    assert shared.get("it", 10, fetch).value == "old"
    town.wait(11)
    one = shared.get("it", 10, fetch)
    assert (one.value, one.failing) == ("old", True) and shared.age(one) == 11
    shared.get("it", 10, fetch)  # too soon after failing: not asked
    town.wait(11)
    shared.get("it", 10, fetch)
    town.wait(11)  # the second time it's 20 seconds
    assert shared.get("it", 10, fetch).failing
    town.wait(10)
    assert (shared.get("it", 10, fetch).value, one.failing) == ("new", False)


# --- the guide

def test_one_line_failing_leaves_the_others(kept):
    buses = City().buses(kept)
    lines = {one["number"]: one for one in buses.overview()["lines"]}
    assert list(lines) == ["5", "10", "20"] and lines["10"]["patterns"] == [] and buses.guide.lines[TEN].broken
    assert [one["id"] for one in lines["20"]["patterns"]] == ["1:01", "0:01"] and lines["5"]["patterns"][0]["round"]
    assert [one["town"] for one in lines["20"]["patterns"]] == ["Tbilisi", "Rustavi"] and lines["5"]["patterns"][0]["town"] == ""
    assert lines["5"]["patterns"][0]["first"] == 6 * 60 + 35 and lines["5"]["patterns"][0]["last"] == 20 * 60 + 35
    assert lines["5"]["patterns"][0]["every"] == [192, 216]  # the sample has every eighth or so
    assert "timetables" not in json.dumps(buses.line(TEN)) and buses.line(TEN)["directions"] == []
    with pytest.raises(TrafficError):
        buses.line("1:R0")


def test_a_failed_night_keeps_what_was_known(kept):
    town = City(MONDAY + timedelta(days=1))
    buses = town.buses(kept)
    assert buses.due()
    town.wrong[f"{TWENTY}/schedule"] = httpx.Response(500)
    buses.refresh(pause=town.wait)
    twenty, five = buses.guide.lines[TWENTY], buses.guide.lines[FIVE]
    assert twenty.broken and twenty.patterns and twenty.at < five.at and not five.broken
    assert not buses.due()
    # Those are tried again some hours later, and the ones that came aren't.
    town.wait(7 * 3600)
    town.wrong.clear()
    asked = town.count(FIVE)
    assert buses.due()
    buses.refresh(pause=town.wait)
    assert not buses.guide.lines[TWENTY].broken and town.count(FIVE) == asked


def test_the_server_is_down_at_night(kept):
    town = City(MONDAY + timedelta(days=4))
    buses = town.buses(kept)
    town.wrong["/"] = httpx.ConnectError("no")
    with pytest.raises(Unavailable):
        buses.refresh()
    told = buses.line(FIVE)
    assert told["old"] == "2026-12-28" and told["directions"][0]["times"][0][0] == 6 * 60 + 35
    assert City().buses(kept).line(FIVE)["old"] is None  # on the day itself there's nothing to say


def test_nothing_yet(tmp_path):
    town = City()
    buses = town.buses(tmp_path / "buses.json")
    assert buses.due()
    with pytest.raises(Unavailable, match="first time"):
        buses.overview()
    (tmp_path / "bad.json").write_text("{", encoding="utf-8")
    assert town.buses(tmp_path / "bad.json").due()


def test_the_days_timetable(kept):
    def last(day, hour=12):
        told = City(datetime(2026, 12, day, hour, tzinfo=TBILISI) if day < 32 else
                    datetime(2027, 1, day - 31, hour, tzinfo=TBILISI)).buses(kept).line(TWENTY)
        return told["day"], len(told["directions"][0]["times"][0])
    # Each stop has the same buses in the same order, so the page can say when one of them gets to each.
    five = City().buses(kept).line(FIVE)["directions"][0]
    assert all(list(bus) == sorted(bus) for bus in zip(*five["times"], strict=True))
    assert five["tomorrow"][0] == 6 * 60 + 35 and five["tomorrow"] == [stop[0] for stop in five["times"]]
    assert last(28) == ("2026-12-28", 14) and last(28 + 5) == ("2027-01-02", 10)  # a Saturday
    # At 1 in the morning it's still the day before's.
    assert last(29, 1) == ("2026-12-28", 14)
    # The kept ones reach a week ahead. After that, the same day of the week.
    assert last(28 + 12) == ("2027-01-09", 10)


def test_times():
    assert minutes("6:35,24:22, 23:59") == [395, 1439, 1462] and minutes("") == []
    assert sorted(["20", "10ა", "5", "10"], key=order) == ["5", "10", "10ა", "20"]
    assert names("Kostava Ave.", "კოსტავას გამზ.") == ("Kostava Ave.", "კოსტავას გამზ.")
    assert names("კოსტავას", "კოსტავას გამზ.") == ("კოსტავას გამზ.", "") and names("A", "A") == ("A", "")


# --- the next ones at a stop

def at(buses, stop=FACTORY):
    return {(one["number"], one["pattern"]): one for one in buses.stop(stop)["next"]}


def test_live_and_by_the_timetable(kept):
    town = City()
    buses = town.buses(kept)
    told = buses.stop(FACTORY)
    five = at(buses)["5", "1:01"]
    assert told["live"] and five["live"] and five["minutes"] == 16 and five["line"] == FIVE
    assert not any("late" in one or "scheduled" in one for one in told["next"])  # what it says of that is wrong
    assert next(one for one in told["next"] if one["number"] == "23")["line"] is None  # not on this list
    town.wrong["arrival"] = httpx.Response(502)
    town.wait(60)
    assert at(buses)["5", "1:01"]["minutes"] == 15  # an old answer goes on for a while, and time with it
    town.wait(60)
    told = buses.stop(FACTORY)
    assert not told["live"] and [(one["number"], one["live"], one["at"]) for one in told["next"]] == [("5", False, 20 * 60 + 35)]


def test_no_more_buses_today(kept):
    town = City(MONDAY.replace(hour=21))
    town.said["/v2/stops/1:198/arrival-times"] = []
    told = town.buses(kept).stop(FACTORY)
    # The 5 still comes in at 21:53, but that's where it ends.
    assert told["next"] == [] and told["tomorrow"] == 6 * 60 + 35 and told["live"]


def test_the_last_one(kept):
    town = City(MONDAY.replace(hour=20, minute=30))
    town.wrong["arrival"] = httpx.Response(500)
    assert at(town.buses(kept))["5", "1:01"]["last"]
    town = City()
    town.wrong["arrival"] = httpx.Response(500)
    early = City(MONDAY.replace(hour=7))
    early.wrong["arrival"] = httpx.Response(500)
    assert not at(early.buses(kept))["5", "1:01"]["last"]


def test_after_midnight(kept):
    """The last 20 leaves Isani at 22:59 and gets in at 23:35: here it's told as an hour later."""
    guide = json.loads(kept.read_text(encoding="utf-8"))
    back = next(one for line in guide["lines"] if line["id"] == TWENTY for one in line["patterns"] if one["id"] == "0:01")
    for _, times in back["times"]:
        times[3] = ",".join(str(int(one) + 60) for one in times[3].split(","))
    kept.write_text(json.dumps(guide), encoding="utf-8")
    late = int(back["times"][0][1][3].split(",")[-1])
    assert late > 24 * 60
    town = City(datetime(2026, 12, 29, 0, 5, tzinfo=TBILISI))
    town.wrong["arrival"] = httpx.Response(500)
    told = at(town.buses(kept), back["stops"][3])["20", "0:01"]
    assert (told["at"], told["minutes"], told["last"]) == (late, late - 24 * 60 - 5, True)


# --- where they are

def test_ten_people_cost_what_one_does(kept):
    town = City()
    buses = town.buses(kept)
    for _ in range(10):
        told = buses.live(FIVE)
    assert town.count("positions") == 1 and len(told["lines"][FIVE]["buses"]) == 4 and told["again"] == 10
    town.wait(9)
    assert buses.live(FIVE)["again"] == 1 and town.count("positions") == 1
    town.wait(1)
    buses.live(FIVE)
    assert town.count("positions") == 2
    town.wait(1000)  # nobody looks: nothing's asked
    assert town.count("positions") == 2


def test_a_bus_on_its_line(kept):
    told = {one["id"]: one for one in City().buses(kept).live(FIVE)["lines"][FIVE]["buses"]}
    line = City().buses(kept).line(FIVE)["directions"][0]
    going, waiting = told["1:3"], told["1:13"]
    assert line["stops"][going["next"]]["id"] == "1:469" and line["stops"][going["next"]]["at"] >= going["at"] - 0.5
    assert waiting["heading"] is None and waiting["at"] is not None


def test_it_never_goes_back(kept):
    town = City()
    buses = town.buses(kept)
    bus = dict(SAMPLES[f"/v3/routes/{FIVE}/positions"]["1:01"][0])
    track = buses.guide.track(buses.guide.lines[FIVE], buses.guide.lines[FIVE].patterns[0])

    def here(move):
        lng, lat = unpack(buses.guide.lines[FIVE].patterns[0].line)[move]
        town.said[f"/v3/routes/{FIVE}/positions"] = {"1:01": [{**bus, "lat": lat, "lon": lng, "heading": None, "nextStopId": None}]}
        told = buses.live(FIVE)["lines"][FIVE]["buses"][0]
        town.wait(10)
        return told
    first = here(20)
    near = next(n for n in range(19, 0, -1) if track.so_far[20] - track.so_far[n] > 5)
    assert track.so_far[20] - track.so_far[near] < 60, "the sample's points are too far apart for this"
    assert here(near)["at"] == first["at"]
    assert here(near)["still"] == 20 or track.so_far[20] - track.so_far[near] > 30


def test_one_that_stands_still(kept):
    town = City()
    buses = town.buses(kept)
    for _ in range(31):
        told = buses.live(FIVE)["lines"][FIVE]["buses"]
        town.wait(10)
    assert {one["still"] for one in told} == {300}
    town.wait(100)  # nobody looked for a while: what it did meanwhile isn't known
    assert {one["still"] for one in buses.live(FIVE)["lines"][FIVE]["buses"]} == {0}


def test_when_positions_stop_coming(kept):
    town = City()
    buses = town.buses(kept)
    buses.live(FIVE)
    town.wrong["positions"] = httpx.ConnectError("no")
    town.wait(60)
    told = buses.live(FIVE)
    assert told["lines"][FIVE]["failing"] and told["lines"][FIVE]["age"] == 60 and told["lines"][FIVE]["buses"]
    assert told["again"] == 10
    town.wait(300)
    assert buses.live(FIVE)["lines"][FIVE]["buses"] == []
    with pytest.raises(TrafficError):
        buses.live(TEN)


def test_all_of_them(kept):
    town = City()
    buses = town.buses(kept)
    told = buses.live(everything=True)
    assert set(told["lines"]) == {FIVE, TWENTY} and len(told["lines"][TWENTY]["buses"]) == 10
    town.wait(20)
    buses.live(everything=True)
    assert town.count("positions") == 2  # every 30 seconds, not 10
    buses.live(FIVE, everything=True)
    assert town.count("positions") == 3  # but the one that's looked at


def test_the_oldest_news_first(kept, monkeypatch):
    monkeypatch.setattr("natro_navigation.buses.AT_ONCE", 1)
    town = City()
    buses = town.buses(kept)
    asked = lambda: [path.split("/")[3] for _, path in town.asked]
    assert buses.live(everything=True)["again"] == 0.3  # there's one more to fetch, right away
    assert buses.live(everything=True)["again"] == 5 and sorted(asked()) == [TWENTY, FIVE]
    town.wait(31)
    buses.live(everything=True)
    buses.live(everything=True)
    assert asked()[2:] == asked()[:2]
    town.wait(200)  # someone comes back to it: what's far too old is fetched as if it weren't there
    assert buses.live(everything=True)["again"] == 0.3


def test_all_of_them_while_its_down(kept, monkeypatch):
    monkeypatch.setattr("natro_navigation.buses.AT_ONCE", 1)
    town = City()
    town.wrong["positions"] = httpx.ConnectError("no")
    buses = town.buses(kept)
    assert buses.live(everything=True)["again"] == 5
    town.wrong["positions"] = httpx.Response(500)  # only this question: the other line gets its turn
    town.wait(100)
    buses.live(everything=True)
    buses.live(everything=True)
    assert {path for _, path in town.asked[-2:]} == {f"/v3/routes/{one}/positions" for one in (FIVE, TWENTY)}


# --- the page

def page(buses=None, transit=None):
    places = Places([Place("r", "area", "Rustavi", 41.55, 45.0, "r")])
    return TestClient(create(Planner(places, Engine(), None, transit), now=lambda: MONDAY, buses=buses))


def test_without_a_key(monkeypatch):
    monkeypatch.delenv("RUSTAVI_BUS_KEY", raising=False)
    assert Buses.from_env() is None
    assert page().get("/api/setup").json()["buses"] is False and page().get("/api/buses").status_code == 404
    assert page(transit=city(METRO, BUS)).get("/api/lines").json()["stops"][0][3] is False


def test_the_page_asks(kept):
    app = page(City().buses(kept))
    assert app.get("/api/setup").json()["buses"] is True
    said = app.get("/api/buses").json()
    assert len(said["lines"]) == 3 and next(one for one in said["stops"] if one["id"] == FACTORY)["lines"] == ["5"]
    line = app.get("/api/buses/line", params={"id": FIVE}).json()["directions"][0]
    assert len(line["stops"]) == len(line["times"]) == 57
    along = [one["at"] for one in line["stops"]]
    assert along == sorted(along)
    assert app.get("/api/buses/stop", params={"id": FACTORY}).json()["others"] == []
    assert app.get("/api/buses/stop", params={"id": "nowhere"}).status_code == 400
    assert app.get("/api/buses/live", params={"line": FIVE}).json()["lines"][FIVE]["buses"]
    assert app.get("/api/buses/live", params={"everything": True}).json()["lines"]
    # A place near a stop knows of its buses.
    here = next(one for one in said["stops"] if one["id"] == FACTORY)
    assert app.get("/api/spot", params={"lat": here["lat"], "lng": here["lng"]}).json()["buses"] == ["5"]


@pytest.mark.parametrize("text, lines, stops", [
    ("5", ["5"], False), ("bus 20", ["20"], False), ("ავტობუსი 5", ["5"], False), ("bus", [], False), ("25", [], False),
    ("gagarini", [], True), ("გაგარინის", [], True), ("bus stop gagarini", [], True), ("nowhere at all", [], False)])
def test_finding(kept, text, lines, stops):
    found = City().buses(kept).find(text)
    assert [one["number"] for one in found["lines"]] == lines and bool(found["stops"]) == stops
