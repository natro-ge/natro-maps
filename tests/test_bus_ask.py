"""Rustavi's buses over Natro's connector: the city's saved answers, never the live server."""
import httpx
import pytest
from fastapi.testclient import TestClient
from helpers import Engine
from test_buses import FACTORY, MONDAY, City, fetched, kept  # noqa: F401
from test_connect import AUTH, PLACES

from natro_navigation.connect import create
from natro_navigation.planner import Planner

# What Natro may rely on (docs/CONNECT.md). Only ever add to it.
FIELDS = {"near", "line", "stops", "more_stops", "directions", "buses", "timetable_from"}
STOP = {"name", "lat", "lng", "metres", "lines", "next", "first_tomorrow"}
NEXT = {"line", "to", "town", "minutes", "at", "live", "last"}
DIRECTION = {"to", "town", "first", "last", "every"}
BUS = {"to", "town", "next_stop", "stops_away", "standing_minutes", "lat", "lng"}


def asker(buses):
    app = TestClient(create(Planner(PLACES, Engine()), "right", buses=buses), headers=AUTH)
    return lambda **asked: app.post("/connect/v1/buses", json=asked)


def test_the_next_one_and_where_it_is(kept):  # noqa: F811
    town = City()
    buses = town.buses(kept)
    factory = buses.guide.stops[FACTORY]
    told = asker(buses)(near={"lat": factory["lat"], "lng": factory["lng"], "name": "Work"}, line="bus 5").json()
    assert FIELDS <= told.keys() and told["near"] == "Work" and told["line"] == "5" and told["timetable_from"] is None
    stop = told["stops"][0]
    assert STOP <= stop.keys() and stop["name"] == factory["name"] and stop["metres"] == 0
    coming, = stop["next"]  # the 23 stops there too, but wasn't asked for
    assert NEXT <= coming.keys() and (coming["line"], coming["live"], coming["minutes"]) == ("5", True, 16)
    assert coming["at"] == "2026-12-28T17:46+04:00"
    direction, = told["directions"]
    assert DIRECTION <= direction.keys() and direction["first"] == "2026-12-28T06:35+04:00"
    assert len(told["buses"]) == 4 and all(BUS <= one.keys() and one["next_stop"] for one in told["buses"])
    # A loop ends where it began, so each has it ahead. The nearest comes first.
    away = [one["stops_away"] for one in told["buses"]]
    assert None not in away and away == sorted(away)
    assert town.count("arrival") == len(told["stops"]) and town.count("positions") == 1


def test_all_that_stop_near_a_place(kept):  # noqa: F811
    town = City()
    buses = town.buses(kept)
    told = asker(buses)(near="{lat},{lng}".format(**buses.guide.stops[FACTORY])).json()
    assert told["line"] is None and told["buses"] is None and told["directions"] == []
    assert {one["line"] for one in told["stops"][0]["next"]} >= {"5", "23"}
    # Each stop after the first has a line or a direction that the nearer ones don't.
    assert len(told["stops"]) <= 4 and [one["metres"] for one in told["stops"]] == sorted(
        one["metres"] for one in told["stops"])
    # Far from every stop: the nearest one, and how far.
    far = asker(buses)(near="Vake", line="5").json()
    assert far["near"] == "Vake" and len(far["stops"]) == 1 and far["stops"][0]["metres"] > 10000


def test_a_stop_by_its_name(kept):  # noqa: F811
    town = City()
    buses = town.buses(kept)
    name = buses.guide.stops[FACTORY]["name"]
    told = asker(buses)(near=name).json()
    assert told["near"] == name and told["stops"][0]["metres"] is None and told["more_stops"] >= 0
    assert name in {one["name"] for one in told["stops"]}


def test_no_more_today_and_a_server_that_is_down(kept):  # noqa: F811
    town = City(MONDAY.replace(hour=21))
    town.wrong["arrival"] = town.wrong["positions"] = httpx.Response(503)
    buses = town.buses(kept)
    told = asker(buses)(near="{lat},{lng}".format(**buses.guide.stops[FACTORY]), line="5").json()
    assert told["stops"][0]["next"] == [] and told["stops"][0]["first_tomorrow"] == "2026-12-29T06:35+04:00"
    assert told["buses"] is None  # not known, which isn't none
    # Earlier that day, still down: by the timetable, and told as such.
    town = City()
    town.wrong["arrival"] = httpx.Response(503)
    told = asker(town.buses(kept))(near="{lat},{lng}".format(**buses.guide.stops[FACTORY]), line="5").json()
    coming, = told["stops"][0]["next"]
    assert coming["live"] is False and coming["at"] == "2026-12-28T20:35+04:00"


@pytest.mark.parametrize("asked,status,said", [
    ({}, 400, "Say a place"), ({"line": "309"}, 400, "no bus \"309\""), ({"line": "10"}, 400, "no stops or times"),
    ({"near": "Atlantis"}, 400, "Atlantis"), ({"line": "5", "wings": True}, 400, "wings")])
def test_what_it_says_when_it_cannot(kept, asked, status, said):  # noqa: F811
    answer = asker(City().buses(kept))(**asked)
    assert answer.status_code == status and said in answer.json()["message"]


def test_the_lines_it_knows(kept):  # noqa: F811
    assert asker(City().buses(kept))(line="309").json()["choices"] == ["5", "20"]


def test_without_a_key_or_a_token(kept):  # noqa: F811
    off = asker(None)(line="5")
    assert off.status_code == 503 and "switched off" in off.json()["message"]
    app = TestClient(create(Planner(PLACES, Engine()), "right", buses=City().buses(kept)))
    assert app.post("/connect/v1/buses", json={"line": "5"}).status_code == 401
