"""Two cities' buses as one. The hardest case: both servers give the very same ids and numbers (Rustavi's answers)."""
import json
from datetime import timedelta

import httpx
import pytest
from fastapi.testclient import TestClient
from helpers import Engine
from test_bus_ask import asker
from test_buses import FACTORY, FIVE, MONDAY, TWENTY, City, fetched, kept  # noqa: F401
from test_connect import PLACES
from test_transit import BUS, METRO, city

from natro_navigation.bus_api import Api
from natro_navigation.bus_times import joined
from natro_navigation.buses import RUSTAVI, TBILISI_CITY, Buses
from natro_navigation.cities import Cities
from natro_navigation.errors import TrafficError, Unavailable
from natro_navigation.metro import Metro, ask
from natro_navigation.planner import Planner
from natro_navigation.web import create


class Two:
    def __init__(self, kept, path, now=MONDAY):
        self.first, self.second = City(now), City(now)
        self.rustavi = self.first.buses(kept)
        self.tbilisi = Buses(self.second.api(), path / "tbilisi.json", self.second.clock, self.second.now, TBILISI_CITY)
        self.tbilisi.refresh(pause=lambda seconds: None)
        self.second.asked.clear()
        self.both = Cities(self.rustavi, self.tbilisi)


@pytest.fixture
def two(kept, tmp_path):  # noqa: F811
    return Two(kept, tmp_path)


def test_each_has_its_own_ids(two):
    assert set(two.tbilisi.guide.lines) == {f"t{id}" for id in two.rustavi.guide.lines}
    assert set(two.tbilisi.guide.stops) == {f"t{id}" for id in two.rustavi.guide.stops}
    again = Buses(None, two.tbilisi.path, city=TBILISI_CITY).guide
    assert again.told() == two.tbilisi.guide.told()  # as it's kept on the disk
    assert two.both.line(f"t{FIVE}")["id"] == f"t{FIVE}" and two.both.line(FIVE)["id"] == FIVE
    json.dumps(two.both.line(f"t{FIVE}"))


def test_each_server_is_asked_for_its_own(two):
    two.both.live(f"t{FIVE}")
    assert two.first.count("positions") == 0 and two.second.asked[-1][1] == f"/v3/routes/{FIVE}/positions"
    # All of them is all of Rustavi's: Tbilisi has too many.
    told = two.both.live(f"t{FIVE}", everything=True)["lines"]
    assert f"t{FIVE}" in told and {FIVE, TWENTY} <= told.keys() and f"t{TWENTY}" not in told
    assert two.both.live(FIVE)["version"] == two.both.overview()["version"]


def test_one_pole_is_one_stop(two):
    said = two.both.overview()
    assert {one["city"] for one in said["lines"]} == {"Rustavi", "Tbilisi"}
    assert len(said["stops"]) == len(two.rustavi.overview()["stops"])
    assert all((one["patterns"][0]["line"] is None) == (one["city"] == "Tbilisi") for one in said["lines"] if one["patterns"])
    told = two.both.stop(FACTORY)
    assert {one["line"] for one in told["next"]} >= {FIVE, f"t{FIVE}"}
    assert [one["minutes"] for one in told["next"]] == sorted(one["minutes"] for one in told["next"])
    found = two.both.find("5")["lines"]
    assert [(one["city"], one["id"]) for one in found] == [("Rustavi", FIVE), ("Tbilisi", f"t{FIVE}")]


def test_one_goes_on_without_the_other(two, tmp_path):
    two.second.wrong["positions"] = two.second.wrong["arrival"] = httpx.Response(503)
    assert two.both.live(f"t{FIVE}")["lines"][f"t{FIVE}"]["failing"] and not two.both.live(FIVE)["lines"][FIVE]["failing"]
    told = two.both.stop(FACTORY)
    assert not told["live"] and any(one["live"] for one in told["next"]) and any(not one["live"] for one in told["next"])
    empty = Buses(two.second.api(), tmp_path / "none.json", two.second.clock, two.second.now, TBILISI_CITY)
    first = Cities(two.rustavi, empty)  # still being fetched
    assert {one["city"] for one in first.overview()["lines"]} == {"Rustavi"} and first.stop(FACTORY)["next"]
    with pytest.raises(Unavailable):
        Cities(empty).overview()
    with pytest.raises(TrafficError):
        Cities(empty).of("1:1")


def test_a_share_of_the_lines_each_night(two):
    buses, night = two.tbilisi, two.tbilisi._night()
    lines = [type("Line", (), {"id": str(n), "at": night - 1000 + n, "broken": n == 7})() for n in range(10)]
    assert buses._wanted(lines, night) == ["0", "1", "7"]  # a fifth of ten, the oldest, and what failed
    lines[0].at = night + 5
    assert buses._wanted(lines, night) == ["1", "7"]  # after a break in the night, only what's left of it
    assert two.rustavi._wanted(lines, night) == [str(n) for n in range(1, 10)]


def test_a_fetch_thats_cut_short_goes_on_from_there(two, tmp_path, monkeypatch):
    monkeypatch.setattr("natro_navigation.buses.SAVED_EVERY", 1)

    class Stopped(BaseException):
        """Like the program being stopped: nothing catches it."""

    def new():
        return Buses(two.second.api(), tmp_path / "cut.json", two.second.clock, two.second.now, TBILISI_CITY)
    cut, whole = new(), len([line for line in two.tbilisi.guide.lines.values() if line.patterns])

    def pause(seconds):
        if sum(bool(line.patterns) for line in cut.guide.lines.values()):
            raise Stopped
    with pytest.raises(Stopped):
        cut.refresh(pause=pause)
    again = new()
    done = [line.id for line in again.guide.lines.values() if line.patterns]
    assert len(done) == 1 < whole and again.due()
    broken = [line.id for line in again.guide.lines.values() if line.broken]
    waits = {one["id"] for one in again.overview()["lines"] if one["waiting"]}
    assert waits and waits == again.guide.lines.keys() - {*done, *broken}
    assert done[0] not in again._wanted(again.guide.lines.values(), again._night())
    again.refresh(pause=lambda seconds: None)
    assert len([line for line in again.guide.lines.values() if line.patterns]) == whole and not again.due()


def test_trips_have_both(two):
    ours = [one.id for one in joined(city(METRO, BUS), two.rustavi.guide).lines]
    both = joined(joined(city(METRO, BUS), two.rustavi.guide), two.tbilisi.guide, TBILISI_CITY)
    assert {one.id for one in both.lines} == {*ours, *(f"t{id}" for id in ours if isinstance(id, str))}
    assert {one.sort for one in both.lines if str(one.id).startswith("t")} == {"city"}
    # A line of the map with that number goes only when it's that city's.
    five = type(BUS)(**{**BUS.__dict__, "id": 77, "ref": "5", "sort": "city"})
    assert 77 in {one.id for one in joined(city(METRO, five), two.rustavi.guide, RUSTAVI).lines}
    assert 77 not in {one.id for one in joined(city(METRO, five), two.tbilisi.guide, TBILISI_CITY).lines}


def test_natro_asks_about_either(two):
    tell = asker(two.both)
    told = tell(line="5").json()
    assert told["city"] == "Rustavi" and told["also_in"] == ["Tbilisi"]
    told = tell(line="bus 5 Tbilisi", near="{lat},{lng}".format(**two.rustavi.guide.stops[FACTORY])).json()
    assert told["city"] == "Tbilisi" and told["also_in"] == [] and len(told["buses"]) == 4 and told["stops"]
    near = tell(near="{lat},{lng}".format(**two.rustavi.guide.stops[FACTORY])).json()
    places = [(one["lat"], one["lng"]) for one in near["stops"]]
    assert near["city"] is None and len(places) == len(set(places))
    assert "Rustavi and Tbilisi" in tell(line="309").json()["message"]


def test_the_page_with_both(two):
    app = TestClient(create(Planner(PLACES, Engine()), buses=two.both, now=lambda: MONDAY))
    assert app.get("/api/buses").status_code == 200
    assert app.get("/api/buses/line", params={"id": f"t{TWENTY}"}).json()["directions"][0]["line"]
    assert app.get("/api/buses/stop", params={"id": f"t{FACTORY}"}).json()["next"]
    assert app.get("/api/buses/line", params={"id": "t1:nothing"}).status_code == 400


# --- the metro, from the same server

def trains(first, last, broken=False):
    """Its answers for a line of three stations, with a train back that leaves 3 minutes after the one there."""
    week = [(MONDAY.date() + timedelta(days=n)).isoformat() for n in range(7)]
    stops = [{"id": f"m{n}", "name": f"m{n}", "lat": 41.7 + n / 100, "lon": 44.8} for n in range(3)]

    def table(order, late):
        return [{"serviceDates": week, "stops": [{"id": stop["id"], "name": "", "arrivalTimes": ",".join(
            f"{(at + late + 5 * n) // 60}:{(at + late + 5 * n) % 60:02}" for at in range(first, last, 8))}
            for n, stop in enumerate(order)]}]
    path = "/v3/routes/1:M"
    return {"/v3/routes en": [{"id": "1:M", "shortName": "1"}],
            f"{path} en": {"patterns": [] if broken else [{"patternSuffix": "1:01"}, {"patternSuffix": "0:01"}]},
            f"{path}/stops 1:01": stops, f"{path}/stops 0:01": stops[::-1],
            f"{path}/schedule 1:01": table(stops, 0), f"{path}/schedule 0:01": table(stops[::-1], 3)}


def test_the_metro_has_its_own_times_each_way(tmp_path):
    town = City()
    town.said = trains(360, 1440)
    there, back = ask(town.api())
    assert there["ride"] == back["ride"] == [0, 5, 10] and there["start"] == [41.7, 44.8] and back["start"][0] == pytest.approx(41.72)
    assert there["days"][3][:2] == [360, 368] and back["days"][6][:2] == [363, 371]
    metro = Metro(tmp_path / "m.json", fetch=None, clock=MONDAY.timestamp, api=town.api())
    metro.refresh()
    assert metro.own and Metro(tmp_path / "m.json").own


def test_the_metro_without_the_city(tmp_path):
    from test_metro import feed
    town = City()
    town.said = trains(360, 1440, broken=True)
    metro = Metro(tmp_path / "m.json", fetch=feed, clock=MONDAY.timestamp, api=town.api())
    metro.refresh()
    assert not metro.own and metro.lines  # the volunteers' is better than none
    town.said = trains(360, 1440)
    metro.refresh()
    good = metro.lines
    town.said = trains(360, 1440, broken=True)
    metro.refresh()
    assert metro.own and metro.lines == good  # and worse than the city's own from last week


def test_where_each_key_goes(monkeypatch):
    monkeypatch.setenv("TBILISI_BUS_KEY", "one")
    monkeypatch.delenv("RUSTAVI_BUS_KEY", raising=False)
    assert Buses.from_env(RUSTAVI) is None
    api = Buses.from_env(TBILISI_CITY).api
    assert isinstance(api, Api) and api.key == "one" and "ttc.com.ge" in api.url
