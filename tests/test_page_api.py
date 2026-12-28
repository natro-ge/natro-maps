"""What the page asks for besides trips: places, spots, reach, lines, more of a drive, and what's saved."""
from datetime import datetime, timedelta

import pytest
from fastapi.testclient import TestClient
from helpers import Engine, FakeLive
from test_connect import NOW, PLACES
from test_transit import BUS, METRO, city

from natro_navigation.errors import Unavailable
from natro_navigation.live import Live, Step
from natro_navigation.places import Place, Places
from natro_navigation.planner import Planner
from natro_navigation.saved import MOST, Saved
from natro_navigation.web import create

TOWN = Places([
    Place("v", "area", "Vake", 41.71, 44.75, "v", "ვაკე", "Vake"),
    Place("p1", "pharmacy", "PSP", 41.7101, 44.7501, "p1", "პსპ", "PSP", hours="24/7"),
    Place("p2", "pharmacy", "Aversi", 41.7105, 44.7505, "p2", "ავერსი", "Aversi", hours="Mo-Su 10:00-10:20"),
    Place("p3", "pharmacy", "Far one", 41.80, 44.75, "p3"),
    Place("s", "street", "Ilia Chavchavadze Avenue", 41.7101, 44.7502, "s", "ილია ჭავჭავაძის გამზირი", "Ilia Chavchavadze Avenue"),
], [("37", "ილია ჭავჭავაძის გამზირი", "Ilia Chavchavadze Avenue", 41.7102, 44.7502),
    ("37ა", "ილია ჭავჭავაძის გამზირი", "Ilia Chavchavadze Avenue", 41.7103, 44.7502),
    ("37", "ილია ჭავჭავაძის ქუჩა", "Ilia Chavchavadze Street", 41.55, 45.0),
    ("5", "უსახელო ქუჩა", "", 41.7110, 44.7502)])


class Roads(FakeLive):
    """Two roads: one straight, one that bends north by about a kilometre."""

    def bent(self, points, by, slower=1.0):
        live, (start, *_, end) = self.route(points), points
        line = ((start.lng, start.lat), ((start.lng + end.lng) / 2, (start.lat + end.lat) / 2 + by), (end.lng, end.lat))
        return Live(live.seconds * slower, None, live.legs, line, ("low", "heavy"), (500.0, 700.0), (0.0, 240.0),
                    (Step(0, 0, "ილია ჭავჭავაძის გამზირი", "Turn right onto ილია ჭავჭავაძის გამზირი.", 60.0, 1200.0),))

    def roads(self, points, depart_at=None, arrive_by=None):
        return [self.bent(points, 0.01, 1.2), self.bent(points, 0), self.bent(points, 0.0001)]

    def road(self, points, by, depart_at=None, arrive_by=None):
        self.by = by
        return self.bent(points, by[0][1].lat - points[0].lat if by else 0)

    def time(self, points, depart_at=None):
        return self.route(points)


class Reaches(Engine):
    def reach(self, point, minutes=(10, 20, 30)):
        return {one: {"type": "Polygon", "coordinates": []} for one in minutes} if point.lat > 41 else {}


def client(places=TOWN, provider=None, transit=None, **more):
    return TestClient(create(Planner(places, Reaches(), provider, transit), now=lambda: NOW, **more))


@pytest.mark.parametrize("text, first", [
    ("chavchavadze 37", "37 Ilia Chavchavadze Avenue"), ("37 Chavchavadze ave", "37 Ilia Chavchavadze Avenue"),
    ("ჭავჭავაძის 37", "37 Ilia Chavchavadze Avenue"), ("chavchavadze 37a", "37ა Ilia Chavchavadze Avenue"),
    ("chavchavadze st 37", "37 Ilia Chavchavadze Street"), ("უსახელო 5", "უსახელო ქუჩა 5"), ("chavch", "Ilia Chavchavadze Avenue")])
def test_house_numbers(text, first):
    assert client().get("/api/places", params={"q": text}).json()["places"][0]["name"] == first


def test_the_nearest_house_comes_first():
    found = client().get("/api/places", params={"q": "chavchavadze 37", "lat": 41.55, "lng": 45.0}).json()["places"]
    assert found[0]["name"].endswith("Street") and found[0]["kind"] == "address"


def test_a_kind_in_view():
    app, view = client(), {"south": 41.70, "north": 41.72, "west": 44.74, "east": 44.76}
    found = app.get("/api/around", params={"kind": "pharmacy", **view}).json()["places"]
    assert [one["name"] for one in found] == ["PSP", "Aversi"]
    assert found[0]["open"] == {"open": True, "until": None} and found[1]["open"] == {"open": False, "opens": "10:00"}
    assert app.get("/api/around", params={"kind": "spaceport", **view}).status_code == 400


def test_a_spot_on_the_map():
    app = client()
    here = app.get("/api/spot", params={"lat": 41.7102, "lng": 44.7502}).json()
    assert here["label"] == "37 Ilia Chavchavadze Avenue" and here["area"] == "Vake" and here["place"] is None
    named = app.get("/api/spot", params={"lat": 41.7102, "lng": 44.7502, "name": "ავერსი"}).json()["place"]
    assert named["id"] == "p2" and named["address"].startswith("37")
    assert app.get("/api/spot", params={"lat": 41.7985, "lng": 44.75}).json()["label"] == "Near Far one"
    assert app.get("/api/spot", params={"lat": 41.4, "lng": 44.5}).json()["label"] == "41.40000, 44.50000"
    assert app.get("/api/place", params={"id": "p1"}).json()["name"] == "PSP"
    assert app.get("/api/place", params={"id": "gone"}).status_code == 400


def test_how_far():
    app = client()
    assert [one["minutes"] for one in app.get("/api/reach", params={"lat": 41.7, "lng": 44.8}).json()["reach"]] == [30, 20, 10]
    assert app.get("/api/reach", params={"lat": 0, "lng": 0}).status_code == 400


def test_the_lines():
    assert client().get("/api/lines").status_code == 503
    lines = client(transit=city(METRO, BUS)).get("/api/lines").json()
    assert lines["metro"] and lines["buses"] and lines["stops"] and lines["metro"][0]["stations"][0]["name"]


POINTS = [{"lat": 41.55, "lng": 45.0, "name": "A"}, {"lat": 41.71, "lng": 44.75, "name": "B"}]


def test_more_of_a_drive():
    now = client(provider=Roads(1)).post("/api/drive", json={"points": POINTS}).json()
    assert len(now["others"]) == 2 and len(now["times"]) == 9 and now["times"][0]["now"]
    quick, slow = now["others"]
    assert quick["seconds"] < slow["seconds"] and quick["line"][1] != slow["line"][1]
    assert quick["by"] == ["Ilia Chavchavadze Avenue"] and quick["metres"] == 1200
    assert quick["steps"][0]["words"] == "Turn right onto Ilia Chavchavadze Avenue"
    assert quick["slow"] == [{"first": 1, "last": 2, "level": "heavy", "metres": 700, "minutes": 4, "street": "Ilia Chavchavadze Avenue"}]
    later = client(provider=Roads(1)).post("/api/drive", json={"points": POINTS, "leave_at": "2026-12-26T12:00"}).json()["times"]
    assert [one["at"][11:16] for one in later][:3] == ["11:30", "11:45", "12:00"] and not later[0]["now"]
    # Never a time that has passed.
    soon = client(provider=Roads(1)).post("/api/drive", json={"points": POINTS, "leave_at": "2026-12-26T09:10"}).json()["times"]
    assert datetime.fromisoformat(soon[0]["at"]) >= NOW
    by = NOW + timedelta(hours=4)
    late = client(provider=Roads(1)).post("/api/drive", json={
        "points": POINTS, "leave_at": "2026-12-26T12:00", "arrive_by": by.isoformat()}).json()["times"]
    assert late[-1]["late"] and [one["late"] for one in late] == sorted(one["late"] for one in late)


def test_a_road_of_ones_own():
    provider = Roads(1)
    app, by = client(provider=provider), {"lat": 41.6, "lng": 44.9, "after": 1}
    found = app.post("/api/road", json={"points": POINTS, "by": [by]}).json()
    assert found["line"][1][1] == round((41.55 + 41.71) / 2 + 0.05, 5) and found["legs"] and found["steps"]
    assert [(after, point.lat) for after, point in provider.by] == [(1, 41.6)]
    app.post("/api/road", json={"points": POINTS, "by": [{**by, "after": 2}]})  # past the end
    assert provider.by == []
    provider.road = lambda *args, **more: None
    assert app.post("/api/road", json={"points": POINTS, "by": [by]}).status_code == 400
    assert app.post("/api/road", json={"points": POINTS, "by": [{**by, "after": 0}]}).status_code == 400
    assert client().post("/api/road", json={"points": POINTS}).status_code == 503


def test_more_of_a_drive_can_fail_quietly():
    class Down(Roads):
        def time(self, *args, **more):
            raise Unavailable("No.")

        def roads(self, *args, **more):
            raise Unavailable("no")
        route = roads
    assert client(provider=Down(1)).post("/api/drive", json={"points": POINTS}).json() == {"others": [], "times": []}
    assert client().post("/api/drive", json={"points": POINTS}).json() == {"others": [], "times": []}
    assert client().post("/api/drive", json={"points": POINTS[:1]}).status_code == 400


def test_closed_stops_are_told():
    trip = {"origin": POINTS[0], "destination": POINTS[1], "stops": [{"any_of": [{"category": "pharmacy"}]}]}
    body = client().post("/api/route", json=trip).json()
    assert "Aversi" not in [option["stops"][0]["name"] for option in body["options"]]
    assert [one["name"] for one in body["shut"]] == ["Aversi"] and not body["shut"][0]["open"]["open"]
    only = client(Places([TOWN.by_id["p2"]])).post("/api/route", json=trip).json()  # nothing else: told as closed
    assert only["options"][0]["stops"][0]["open"]["open"] is False


def test_saving(tmp_path):
    path = tmp_path / "saved.json"
    app = client(saved=Saved(path))
    home = {"label": "home", "name": "Home street", "lat": 41.55, "lng": 45.0}
    app.post("/api/saved/places", json=home)
    app.post("/api/saved/places", json={**home, "name": "New home", "lat": 41.56})
    app.post("/api/saved/places", json={"name": "Gym", "lat": 41.7, "lng": 44.8})
    trip = {"name": "To work", "destination": {"lat": 41.7, "lng": 44.8, "name": "Work"}, "stops": [{"any_of": [{"category": "pharmacy"}]}]}
    app.post("/api/saved/trips", json=trip)
    kept = app.post("/api/saved/trips", json={**trip, "name": "Again"}).json()
    assert [one["name"] for one in kept["places"]] == ["New home", "Gym"] and [one["name"] for one in kept["trips"]] == ["Again"]
    # Each has their own, and it's still there the next time it starts.
    again = client(saved=Saved(path))
    assert again.get("/api/saved", headers={"Tailscale-User-Login": "friend@example.com"}).json() == {"places": [], "trips": []}
    assert again.get("/api/saved").json() == kept
    left = again.delete(f"/api/saved/{kept['places'][0]['id']}").json()
    assert [one["name"] for one in left["places"]] == ["Gym"]
    assert again.delete("/api/saved/nothing").status_code == 400
    assert again.post("/api/saved/places", json={**home, "minutes": 5}).status_code == 400


def test_not_without_end(tmp_path):
    saved = Saved(tmp_path / "saved.json")
    saved.all = {"me": {"places": [{"id": str(n), "label": "place", "lat": 0, "lng": n} for n in range(MOST)], "trips": []}}
    app = client(saved=saved)
    assert app.post("/api/saved/places", json={"name": "One more", "lat": 1, "lng": 1}).status_code == 400
