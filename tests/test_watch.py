from datetime import datetime, timedelta

import pytest
from fastapi.testclient import TestClient
from helpers import Engine, seconds
from test_connect import AUTH, COMMUTE, EVENT, PLACES

from natro_navigation import connect, days, web
from natro_navigation.errors import TrafficError, Unavailable
from natro_navigation.live import Live
from natro_navigation.planner import Planner
from natro_navigation.watch import Commutes, NewCommute, Watch

DRIVE = seconds(PLACES.all[2], PLACES.all[1])  # about half an hour
WORK = {"name": "Work", "origin": "Isani", "destination": "Vake", "at": "10:00"}


class Road:
    """The usual time is the engine's; now it's so many minutes more."""

    def __init__(self, late=0):
        self.late, self.calls, self.down = late, 0, False

    def route(self, points, depart_at=None, arrive_by=None):
        self.calls += 1
        if self.down:
            raise Unavailable("Mapbox isn't answering.")
        return Live(DRIVE + self.late * 60, DRIVE, (DRIVE + self.late * 60,))


def watch(tmp_path, road, clock):
    return Watch(Planner(PLACES, Engine(), road), Commutes(tmp_path / "commutes.json"), lambda: clock[0])


def at(hour, minute=0, day=28):
    return datetime(2026, 12, day, hour, minute, tzinfo=days.TBILISI)


def through(one, clock, start, end):
    """Minute by minute."""
    clock[0] = start
    while clock[0] <= end:
        one.tick()
        clock[0] += timedelta(minutes=1)


def test_told_once_when_it_is_worse(tmp_path):
    clock, road = [at(6)], Road(late=14)
    one = watch(tmp_path, road, clock)
    one.commutes.add("me", NewCommute(**WORK), PLACES)
    cursor = one.since("me")["cursor"]
    told = []
    clock[0] = at(6)
    while clock[0] < at(12):
        one.tick()
        new = one.since("me", cursor)
        cursor = new["cursor"]
        told += [(clock[0], event) for event in new["events"]]
        clock[0] += timedelta(minutes=1)
    [(when, event)] = told
    leave_by = at(10) - timedelta(seconds=DRIVE + 14 * 60)
    assert timedelta(0) < leave_by - when <= timedelta(minutes=40)
    assert event["line"] == "Work: the drive is at least 10 minutes worse than usual. Leave early if you can."
    assert f"leave by {leave_by:%H:%M}" in event["detail"] and EVENT <= event.keys()
    assert road.calls <= 5


@pytest.mark.parametrize("late", [0, 9])
def test_quiet_when_it_is_not(tmp_path, late):
    clock = [at(6)]
    one = watch(tmp_path, Road(late), clock)
    one.commutes.add("me", NewCommute(**WORK), PLACES)
    through(one, clock, at(6), at(12))
    clock[0] = at(9)
    assert one.since("me")["events"] == []


def test_leaving_at_a_time(tmp_path):
    clock, road = [at(6)], Road(late=20)
    one = watch(tmp_path, road, clock)
    one.commutes.add("me", NewCommute(**WORK | {"at": "08:30", "at_is": "leave", "worse_by_minutes": 15}), PLACES)
    through(one, clock, at(6), at(7, 49))
    assert not road.calls
    one.tick()
    [event] = one.since("me")["events"]
    assert event["line"].startswith("Work: the drive is at least 15 minutes worse")
    clock[0] = at(9)  # too late to be of use
    assert one.since("me")["events"] == []


@pytest.mark.parametrize("which, day, asked", [
    ("working", 28, True), ("working", 27, False), (["sun"], 27, True), (["sun"], 28, False)])
def test_on_its_days(tmp_path, which, day, asked):
    clock, road = [at(6, day=day)], Road()
    one = watch(tmp_path, road, clock)
    one.commutes.add("me", NewCommute(**WORK | {"days": which}), PLACES)
    through(one, clock, at(8, day=day), at(10, day=day))
    assert bool(road.calls) is asked


def test_a_holiday_is_no_working_day(tmp_path):
    clock, road = [datetime(2027, 1, 7, 8, tzinfo=days.TBILISI)], Road(20)
    one = watch(tmp_path, road, clock)
    one.commutes.add("me", NewCommute(**WORK), PLACES)
    through(one, clock, clock[0], clock[0] + timedelta(hours=2))
    assert not road.calls


def test_it_tries_again_after_failing(tmp_path):
    clock, road = [at(6)], Road(late=20)
    road.down = True
    one = watch(tmp_path, road, clock)
    one.commutes.add("me", NewCommute(**WORK | {"at_is": "leave"}), PLACES)
    through(one, clock, at(9, 20), at(9, 30))
    assert one.since("me")["events"] == [] and road.calls >= 3
    road.down = False
    through(one, clock, at(9, 31), at(9, 35))
    assert len(one.since("me")["events"]) == 1


def test_kept_over_a_restart_but_not_the_times(tmp_path):
    clock = [at(6)]
    one = watch(tmp_path, Road(late=33), clock)
    saved = one.commutes.add("me", NewCommute(**WORK), PLACES)
    through(one, clock, at(6), at(10))
    cursor = one.since("me")["cursor"]
    text = (tmp_path / "commutes.json").read_text(encoding="utf-8")
    kept = text.replace(saved.id, "")  # an id is random: it may have any digits
    assert "Isani" in kept and "33" not in kept and "worse than" not in kept
    assert [file.name for file in tmp_path.iterdir()] == ["commutes.json"]
    again = watch(tmp_path, Road(late=33), clock)
    assert again.commutes.of("me") == [saved]
    # A reader's cursor from before still works: ids only go up.
    clock[0] = at(8, day=29)
    through(again, clock, at(8, day=29), at(9, day=29))
    assert len(again.since("me", cursor)["events"]) == 1


def test_a_line_has_no_time_of_mapboxs(tmp_path):
    clock = [at(9)]
    one = watch(tmp_path, Road(late=47), clock)
    one.commutes.add("me", NewCommute(**WORK), PLACES)
    through(one, clock, at(8), at(8, 45))
    [event] = one.since("me")["events"]
    numbers = {int(word) for word in event["line"].split() if word.isdigit()}
    assert numbers == {10}


def test_over_the_connector_and_the_page(tmp_path):
    clock = [at(6)]
    one = watch(tmp_path, Road(late=20), clock)
    natro = TestClient(connect.create(one.planner, "right", one), headers=AUTH)
    page = TestClient(web.create(one.planner, watch=one))
    made = natro.post("/connect/v1/commutes", json=WORK | {"stops": [{"any_of": [{"category": "metro"}]}]}).json()
    assert COMMUTE <= made.keys() and made["stops"] == ["metro"] and made["origin"] == "Isani"
    [seen] = page.get("/api/commutes").json()["commutes"]  # the owner's, on both. The page has the trip too, to open it
    assert {key: seen[key] for key in made} == made and seen["trip"]["origin"]["name"] == "Isani"
    friend = {"Tailscale-User-Login": "friend@example.com"}
    assert page.get("/api/commutes", headers=friend).json()["commutes"] == []
    assert page.delete(f"/api/commutes/{made['id']}", headers=friend).status_code == 400
    now = page.get(f"/api/commutes/{made['id']}/now").json()
    assert now["late_minutes"] == 20 and now["worse"] is True
    assert page.post(f"/api/commutes/{made['id']}", json={"on": False}).json()["on"] is False
    through(one, clock, at(6), at(9))
    assert natro.get("/connect/v1/events").json()["events"] == []
    page.post(f"/api/commutes/{made['id']}", json={"on": True})
    through(one, clock, at(8, 30), at(9))
    assert len(natro.get("/connect/v1/events", params={"since": 0}).json()["events"]) == 1
    assert page.get("/api/events", headers=friend).json()["events"] == []
    assert natro.delete(f"/connect/v1/commutes/{made['id']}").json() == {"commutes": []}


@pytest.mark.parametrize("wrong", [{"at": "25:00"}, {"days": ["someday"]}, {"destination": "Atlantis"},
                                   {"worse_by_minutes": 0}, {"stops": [{"any_of": [{"category": "spaceport"}]}]}])
def test_a_wrong_one_is_heard_of_now(tmp_path, wrong):
    one = watch(tmp_path, Road(), [at(6)])
    answer = TestClient(web.create(one.planner, watch=one)).post("/api/commutes", json=WORK | wrong)
    assert answer.status_code == 400 and one.commutes.all == []


def test_not_without_end(tmp_path, monkeypatch):
    monkeypatch.setattr("natro_navigation.watch.MOST", 2)
    one = watch(tmp_path, Road(), [at(6)])
    for _ in range(2):
        one.commutes.add("me", NewCommute(**WORK), PLACES)
    with pytest.raises(TrafficError, match="2 commutes"):
        one.commutes.add("me", NewCommute(**WORK), PLACES)
