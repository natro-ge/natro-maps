import json

import httpx
import pytest

from natro_navigation.engine import MOST_PAIRS, Valhalla
from natro_navigation.query import Point


@pytest.mark.parametrize("tall,wide", [(1, 1), (1, 30000), (30000, 1), (127, 127), (3, 20001), (2, 45000), (0, 3)])
def test_big_matrices_go_in_parts_and_come_back_whole(tall, wide):
    def answer(request):
        body = json.loads(request.content)
        assert len(body["sources"]) * len(body["targets"]) <= MOST_PAIRS
        rows = [[a["lat"] * 1000 + b["lon"] for b in body["targets"]] for a in body["sources"]]
        return httpx.Response(200, json={"sources_to_targets": {"durations": rows}})
    engine = Valhalla("http://engine", httpx.Client(transport=httpx.MockTransport(answer)))
    sources = [Point(lat=n / 1000, lng=0) for n in range(tall)]
    targets = [Point(lat=0, lng=n / 1000) for n in range(wide)]
    found = engine.matrix(sources, targets)
    assert [len(row) for row in found] == [wide] * tall
    if not tall:
        return
    assert found[-1][-1] == pytest.approx(tall - 1 + (wide - 1) / 1000)
    assert found[0][-1] == pytest.approx((wide - 1) / 1000)


def test_how_far():
    area = {"type": "Polygon", "coordinates": []}

    def answer(request):
        asked = json.loads(request.content)["contours"]
        return httpx.Response(200, json={"features": [{"properties": {"contour": one["time"]}, "geometry": area} for one in asked]})
    engine = Valhalla("http://engine", httpx.Client(transport=httpx.MockTransport(answer)))
    assert engine.reach(Point(lat=41.7, lng=44.8)) == {10: area, 20: area, 30: area}
    lost = httpx.MockTransport(lambda request: httpx.Response(400, json={"error_code": 171, "error": "No suitable edges"}))
    assert Valhalla("http://engine", httpx.Client(transport=lost)).reach(Point(lat=0, lng=0)) == {}
