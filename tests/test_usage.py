"""Limits for a day, who's been here, and blocking."""
import threading
from datetime import timedelta

import pytest
from helpers import Engine, FakeLive
from test_access import ACCESS, token
from test_connect import AUTH, METRO, NOW, PLACES, TRIP
from test_watch import WORK, Road
from test_web import READ, client, plan_reader, reader

from natro_maps import connect, usage as limits
from natro_maps.access import HEADER
from natro_maps.errors import TrafficError
from natro_maps.history import History
from natro_maps.people import OWNER
from natro_maps.planner import Planner
from natro_maps.usage import Usage
from natro_maps.watch import Commutes, NewCommute, Watch

FRIEND, OTHER = ({HEADER: token(email=f"{name}@example.com")} for name in ("friend", "other"))
BOSS = {HEADER: token()}


@pytest.fixture
def usage(tmp_path):
    return Usage(tmp_path / "usage.json", now=lambda: NOW)


def app(usage, provider=None, **more):
    return client(provider, access=ACCESS, owners={"boss@example.com"}, usage=usage, **more)


def test_each_request_to_mapbox_is_counted(usage):
    live = FakeLive(1)
    assert app(usage, live).post("/api/route", json=METRO, headers=FRIEND).json()["traffic"] == "live"
    assert live.calls and usage.people()["people"][0]["today"] == {"traffic": live.calls}


def test_trips_go_on_without_traffic(usage, monkeypatch):
    monkeypatch.setitem(limits.EACH, "traffic", 1)
    live = FakeLive(1)
    page = app(usage, live)
    assert not page.post("/api/route", json=TRIP, headers=FRIEND).json()["limited"]
    asked = live.calls
    answer = page.post("/api/route", json=TRIP, headers=FRIEND).json()
    assert answer["limited"] and answer["traffic"] == "none" and answer["options"] and live.calls == asked
    points = [{"lat": 41.7, "lng": 44.8}, {"lat": 41.72, "lng": 44.75}]
    assert page.post("/api/drive", json={"points": points}, headers=FRIEND).json() == {"others": [], "times": []}
    assert "midnight" in page.post("/api/road", json={"points": points}, headers=FRIEND).json()["message"]
    # It's only theirs that's used up.
    assert not page.post("/api/route", json=TRIP, headers=OTHER).json()["limited"]
    assert not page.post("/api/route", json=TRIP, headers=BOSS).json()["limited"]


def test_strangers_leave_some_for_the_owner(usage, monkeypatch):
    monkeypatch.setitem(limits.TOGETHER, "traffic", 10)
    monkeypatch.setitem(limits.AT_ALL, "traffic", 20)
    usage.count("one", "traffic", 10)
    assert not usage.left("another", "traffic") and usage.left(OWNER, "traffic")
    usage.count(OWNER, "traffic", 10)
    assert not usage.left(OWNER, "traffic")


def test_a_new_day(tmp_path):
    now = [NOW]
    usage = Usage(tmp_path / "usage.json", now=lambda: now[0])
    usage.count("a", "sentences", limits.EACH["sentences"])
    assert not usage.left("a", "sentences")
    now[0] += timedelta(days=1)
    assert usage.left("a", "sentences")
    assert usage.people()["people"][0]["month"] == {"sentences": limits.EACH["sentences"]}


def test_sentences_have_a_limit(usage, monkeypatch):
    monkeypatch.setitem(limits.EACH, "sentences", 1)
    asked = []
    page = app(usage, reader=reader(asked=asked))
    codes = [page.post("/api/read", json={"text": "to Vake"}, headers=FRIEND).status_code for _ in range(2)]
    assert codes == [200, 400] and len(asked) == 1
    assert page.post("/api/read", json={"text": "to Vake"}, headers=OTHER).status_code == 200


def test_the_plan_stays_the_owners(usage):
    page = app(usage, reader=plan_reader(READ))
    assert page.post("/api/read", json={"text": "to Vake"}, headers=FRIEND).status_code == 503
    assert page.post("/api/read", json={"text": "to Vake"}, headers=BOSS).status_code == 200


def test_too_much_in_a_minute(tmp_path, monkeypatch):
    monkeypatch.setattr(limits, "A_MINUTE", 2)
    clock = [0.0]
    page = app(Usage(tmp_path / "usage.json", now=lambda: NOW, clock=lambda: clock[0]))
    ask = lambda who: page.get("/api/places?q=vake", headers=who).status_code
    assert [ask(FRIEND) for _ in range(3)] == [200, 200, 429]
    assert [ask(BOSS) for _ in range(3)] == [200] * 3
    clock[0] = 61
    assert ask(FRIEND) == 200


def test_opens_and_points_have_limits(usage, tmp_path, monkeypatch):
    monkeypatch.setitem(limits.EACH, "opens", 1)
    monkeypatch.setitem(limits.EACH, "points", 1)
    page = app(usage, history=History(None, None, tmp_path / "drives.db"))
    assert [page.get("/api/setup", headers=FRIEND).status_code for _ in range(2)] == [200, 400]
    page.post("/api/drives", json={"on": True}, headers=FRIEND)
    points = {"points": [{"at": 1, "lat": 41.7, "lng": 44.8}]}
    assert [page.post("/api/drives/points", json=points, headers=FRIEND).status_code for _ in range(2)] == [200, 400]


def test_blocking(usage):
    page = app(usage)
    assert page.get("/api/setup", headers=FRIEND).json()["people"] is False
    assert page.get("/api/setup", headers=BOSS).json()["people"] is True
    told = page.post("/api/people", json={"person": "friend@example.com", "blocked": True}, headers=BOSS).json()
    assert {one["person"]: one["blocked"] for one in told["people"]} == {"friend@example.com": True, OWNER: False}
    assert all(page.get(path, headers=FRIEND).status_code == 403 for path in ("/", "/main.js", "/api/setup"))
    assert page.get("/", headers=OTHER).status_code == 200
    # It outlives a restart.
    assert Usage(usage.path).is_blocked("friend@example.com")
    page.post("/api/people", json={"person": "friend@example.com", "blocked": False}, headers=BOSS)
    assert page.get("/api/setup", headers=FRIEND).status_code == 200


def test_only_the_owner_sees_people(usage):
    page = app(usage)
    page.get("/api/setup", headers=OTHER)
    assert page.get("/api/people", headers=FRIEND).status_code == 400
    assert page.post("/api/people", json={"person": "other@example.com", "blocked": True}, headers=FRIEND).status_code == 400
    assert not usage.blocked
    for person in (OWNER, "nobody@example.com"):
        assert page.post("/api/people", json={"person": person, "blocked": True}, headers=BOSS).status_code == 400


def test_the_owners_tailscale_address_is_nobody_elses(usage):
    page = app(usage, owntracks="https://phone.example")
    assert page.get("/api/setup", headers=BOSS).json()["owntracks"] == "https://phone.example"
    assert page.get("/api/setup", headers=FRIEND).json()["owntracks"] == ""


def test_warnings_count_too(usage, tmp_path):
    road = Road(late=20)
    watch = Watch(Planner(PLACES, Engine(), road), Commutes(tmp_path / "commutes.json"), now=lambda: NOW, usage=usage)
    one = watch.commutes.add("friend@example.com", NewCommute(**WORK), PLACES)
    watch.now_for("friend@example.com", one.id)
    assert usage.people()["people"][0]["today"]["traffic"] == road.calls > 0
    usage.block("friend@example.com")
    asked = []
    watch._soon = lambda *_: asked.append(1)
    watch.tick()
    assert not asked


def test_natro_counts_as_the_owner(usage):
    from fastapi.testclient import TestClient
    live = FakeLive(1)
    natro = TestClient(connect.create(Planner(PLACES, Engine(), live), "right", now=lambda: NOW, usage=usage))
    natro.headers.update(AUTH)
    assert natro.post("/connect/v1/route", json=TRIP).status_code == 200
    assert usage.people()["people"][0]["today"] == {"traffic": live.calls}


def test_it_keeps_counts_only(usage):
    usage.count("a", "traffic", 3)
    usage.save()
    assert Usage(usage.path, now=lambda: NOW).days == usage.days
    with pytest.raises(TrafficError):
        usage.block("b")
    many = [threading.Thread(target=lambda: [usage.count("a", "traffic") for _ in range(200)]) for _ in range(5)]
    [one.start() for one in many], [one.join() for one in many]
    assert usage.people()["people"][0]["today"]["traffic"] == 1003
