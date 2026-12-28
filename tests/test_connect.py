import json
from datetime import datetime

import pytest
from fastapi.testclient import TestClient
from helpers import Engine, FakeLive, seconds

from natro_navigation.ask import TBILISI
from natro_navigation.connect import create
from natro_navigation.errors import Unavailable
from natro_navigation.places import Place, Places
from natro_navigation.planner import Planner

NOW = datetime(2026, 12, 26, 9, 0, tzinfo=TBILISI)
PLACES = Places([
    Place("a1", "area", "Rustavi", 41.55, 45.0, "a1"), Place("a2", "area", "Vake", 41.71, 44.75, "a2"),
    Place("m1", "metro", "Isani", 41.69, 44.84, "s1", line="First (1)", hours="06:00-24:00"),
    Place("m2", "metro", "Delisi", 41.73, 44.73, "s2", line="Second (2)"),
    Place("p1", "pharmacy", "PSP", 41.6, 44.95, "p1")])
AUTH = {"Authorization": "Bearer right"}
TRIP = {"origin": "Rustavi", "destination": "Vake"}
METRO = {**TRIP, "stops": [{"any_of": [{"category": "metro"}]}]}

# What Natro may rely on (docs/CONNECT.md). Only ever add to it.
FIELDS = {"origin", "destination", "stay_minutes", "traffic", "sure", "options", "ways"}
OPTION = {"drive_minutes", "extra_minutes", "usual_minutes", "leave_at", "arrive_at", "stops", "map"}
STOP = {"name", "kind", "line", "opening_hours", "lat", "lng"}
WAY = {"kind", "minutes", "drive_minutes", "walk_minutes", "estimated", "traffic", "leave_at", "arrive_at", "legs",
       "stops", "map"}
LEG = {"kind", "minutes", "from", "to", "lines", "towards", "stops"}
COMMUTE = {"id", "name", "origin", "destination", "stops", "at", "at_is", "days", "worse_by_minutes", "on"}
EVENT = {"id", "kind", "commute", "line", "detail", "until"}


def client(provider=None, engine=None, **more):
    planner = Planner(PLACES, engine or Engine(), provider)
    return TestClient(create(planner, "right", now=lambda: NOW, **more), headers=AUTH)


def ask(body, **more):
    return client(**more).post("/connect/v1/route", json=body)


def test_the_contract():
    body = ask(METRO, provider=FakeLive(1)).json()
    assert FIELDS <= body.keys() and OPTION <= body["options"][0].keys() and STOP <= body["options"][0]["stops"][0].keys()
    assert body["traffic"] == "live" and {o["stops"][0]["name"] for o in body["options"]} == {"Isani", "Delisi"}


@pytest.mark.parametrize("auth", [{}, {"Authorization": "Bearer wrong"}, {"Authorization": "right"}])
@pytest.mark.parametrize("path", ["kinds", "route"])
def test_no_token_no_answer(auth, path):
    app = TestClient(create(Planner(PLACES, Engine()), "right"), headers=auth)
    answer = app.get("/connect/v1/kinds") if path == "kinds" else app.post("/connect/v1/route", json=TRIP)
    assert answer.status_code == 401 and answer.json()["error"] == "unauthorized"


def test_it_needs_a_token_of_its_own():
    with pytest.raises(ValueError):
        create(Planner(PLACES, Engine()), "")


def test_times():
    drive = seconds(PLACES.all[0], PLACES.all[1]) / 60
    leaving = ask(TRIP).json()["options"][0]
    assert leaving["leave_at"] == "2026-12-26T09:00+04:00" and leaving["drive_minutes"] == round(drive)
    # A local time without a zone is Tbilisi's, and time spent at a stop counts.
    stay = {**METRO, "stops": [{**METRO["stops"][0], "stay_minutes": 30}], "arrive_by": "2026-12-26T12:00"}
    answer = ask(stay, provider=FakeLive(1)).json()
    first = answer["options"][0]
    gone = datetime.fromisoformat(first["arrive_at"]) - datetime.fromisoformat(first["leave_at"])
    assert first["arrive_at"] == "2026-12-26T12:00+04:00" and answer["traffic"] == "predicted"
    assert abs(gone.total_seconds() / 60 - first["drive_minutes"] - 30) <= 1


def test_what_it_says_when_it_cannot():
    unknown = ask({**TRIP, "destination": "Atlantis"})
    assert unknown.status_code == 400 and "Atlantis" in unknown.json()["message"]
    kind = ask({**TRIP, "stops": [{"any_of": [{"category": "spaceport"}]}]})
    assert kind.status_code == 400 and kind.json()["choices"] == ["metro", "pharmacy"]
    both = ask({**TRIP, "arrive_by": "2026-12-26T12:00", "depart_at": "2026-12-26T11:00"})
    assert both.status_code == 400 and "not both" in both.json()["message"]
    assert ask({**TRIP, "wings": True}).status_code == 400

    class Down(Engine):
        def matrix(self, sources, targets):
            raise Unavailable("The map engine isn't answering.")
    assert ask(TRIP, engine=Down()).status_code == 503


def test_either_a_place_or_a_kind():
    either = {**TRIP, "stops": [{"any_of": [{"category": "pharmacy"}, {"place": "Isani"},
                                            {"place": {"lat": 41.7, "lng": 44.8, "name": "Work"}}]}]}
    assert {o["stops"][0]["name"] for o in ask(either).json()["options"]} == {"PSP", "Isani", "Work"}


def test_nothing_is_kept(tmp_path, monkeypatch, caplog):
    """Mapbox's terms: its times are shown, never stored."""
    monkeypatch.chdir(tmp_path)
    caplog.set_level("DEBUG")
    minutes = ask(METRO, provider=FakeLive(1)).json()["options"][0]["drive_minutes"]
    assert minutes and not list(tmp_path.iterdir()) and "drive_minutes" not in caplog.text


def test_the_documented_question_works():
    from pathlib import Path
    text = (Path(__file__).parent.parent / "docs" / "CONNECT.md").read_text(encoding="utf-8")
    question = json.loads(text.split("```json")[1].split("```")[0])
    from natro_navigation.ask import Asked
    assert Asked.model_validate(question).max_extra_minutes == 10
