from datetime import datetime, timedelta, timezone

import httpx
import pytest

from natro_navigation.errors import TrafficError
from natro_navigation.live import Mapbox, Step
from natro_navigation.query import Point

HERE, THERE = Point(lat=41.69339, lng=44.80153), Point(lat=41.55, lng=45.0)
GOOD = {"code": "Ok", "routes": [{"duration": 900.0, "duration_typical": 700.0, "legs": [{"duration": 900.0}]}]}


def mapbox(answer, asked=None):
    def handle(request):
        if asked is not None:
            asked.append(request)
        if isinstance(answer, Exception):
            raise answer
        return answer
    return Mapbox("secret-token", httpx.Client(transport=httpx.MockTransport(handle)))


def test_a_live_trip():
    asked = []
    found = mapbox(httpx.Response(200, json=GOOD), asked).route([HERE, THERE])
    assert (found.seconds, found.typical, found.legs) == (900, 700, (900,))
    assert asked[0].url.path.endswith("/driving-traffic/44.801530,41.693390;45.000000,41.550000")
    assert "depart_at" not in asked[0].url.params


def test_times():
    asked = []
    api = mapbox(httpx.Response(200, json=GOOD), asked)
    later = datetime.now(timezone(timedelta(hours=4))) + timedelta(hours=3)
    api.route([HERE, THERE], depart_at=later)
    api.route([HERE, THERE], arrive_by=later)
    api.route([HERE, THERE], depart_at=later - timedelta(hours=4))  # past: now
    utc = later.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    assert asked[0].url.params["depart_at"] == utc
    assert asked[1].url.params["arrive_by"] == utc and "/driving/" in asked[1].url.path
    assert "depart_at" not in asked[2].url.params


def test_no_way():
    assert mapbox(httpx.Response(200, json={"code": "NoRoute", "routes": []})).route([HERE, THERE]) is None


@pytest.mark.parametrize("answer", [httpx.Response(401, json={"message": "Not Authorized"}), httpx.Response(502),
                                    httpx.ConnectError("https://api.mapbox.com/?access_token=secret-token")])
def test_the_token_stays_out_of_errors(answer):
    import traceback
    with pytest.raises(TrafficError) as caught:
        mapbox(answer).route([HERE, THERE])
    assert "secret-token" not in "".join(traceback.format_exception(caught.value))


def test_the_token_stays_out_of_the_log(caplog):
    caplog.set_level("INFO")
    mapbox(httpx.Response(200, json=GOOD)).route([HERE, THERE])
    assert "secret-token" not in caplog.text


def test_other_roads():
    asked = []
    slower = {"duration": 960.0, "legs": [{"duration": 960.0}]}
    api = mapbox(httpx.Response(200, json={**GOOD, "routes": [*GOOD["routes"], slower]}), asked)
    assert [road.seconds for road in api.roads([HERE, THERE])] == [900, 960]
    assert asked[0].url.params["alternatives"] == "true"
    assert mapbox(httpx.Response(200, json={"code": "NoRoute", "routes": []})).roads([HERE, THERE]) == []


def test_a_road_of_ones_own():
    asked, by = [], Point(lat=41.6, lng=44.9)
    api = mapbox(httpx.Response(200, json=GOOD), asked)
    api.road([HERE, HERE, THERE], [(2, by), (1, THERE)])
    # The spots it's pulled to are between the right points, and nobody stops there.
    assert asked[0].url.path.endswith("/44.801530,41.693390;45.000000,41.550000;44.801530,41.693390;44.900000,41.600000;45.000000,41.550000")
    assert asked[0].url.params["waypoints"] == "0;2;4"
    assert mapbox(httpx.Response(200, json={"code": "NoRoute"})).road([HERE, THERE], []) is None


def test_jams_and_steps():
    def step(kind, metres, words, name=""):
        return {"maneuver": {"type": kind, "instruction": words}, "name": name, "duration": metres / 10, "distance": metres}
    # Four spots a hundredth of a degree apart, in Google's letters with six digits.
    route = {"duration": 260.0, "geometry": "_{rcoAowmkbt@_pR??_pR_pR?", "legs": [{"duration": 260.0, "annotation": {
        "congestion": ["low", "heavy", "moderate"], "congestion_numeric": [0, 75, None], "duration": [60.0, 100.0, 100.0],
        "distance": [1000.0, 800.0, 1000.0]}, "steps": [step("depart", 1000.0, "Drive north.", "A"), step("turn", 1800.0, "Turn right onto B.", "B"),
                                                        step("arrive", 0.0, "You have arrived.")]}]}
    asked = []
    api = mapbox(httpx.Response(200, json={"code": "Ok", "routes": [route]}), asked)
    api.draw = True
    found = api.route([HERE, THERE])
    assert asked[0].url.params["steps"] == "true" and asked[0].url.params["geometries"] == "polyline6"
    assert len(found.line) == 4 and found.jams == ("low", "heavy", "moderate") and found.metres == (1000, 800, 1000)
    assert found.lost == (0, 75, 50)  # a share of the time by the number, or by the word
    assert found.steps == (Step(0, 0, "A", "Drive north.", 100, 1000), Step(0, 1, "B", "Turn right onto B.", 180, 1800))
    api.time([HERE, THERE])
    assert "steps" not in asked[1].url.params
