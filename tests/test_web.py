import json

import anthropic
import claude_agent_sdk as sdk
import httpx
import httpx2
import pytest
from fastapi.testclient import TestClient
from helpers import Engine, FakeLive
from test_connect import METRO, NOW, PLACES, TRIP

from natro_maps.live import Mapbox
from natro_maps.planner import Planner
from natro_maps.query import Point
from natro_maps.read import MODEL, PlanReader, Reader, reader_from_env
from natro_maps.web import create

READ = {"origin": "here", "destination": "Vake", "order": "any", "time": "2026-12-26T10:00", "time_is": "arrive", "modes": [],
        "max_extra_minutes": 10,
        "stops": [{"stay_minutes": 5, "any_of": [{"place": None, "category": "pharmacy", "name": "PSP", "line": None}]},
                  {"stay_minutes": 0, "any_of": [{"place": None, "category": "spaceport", "name": None, "line": None}]}]}


def client(provider=None, **more):
    return TestClient(create(Planner(PLACES, Engine(), provider), now=lambda: NOW, **more))


def reader(text=None, asked=None, stop="end_turn", status=200):
    def handle(request):
        if asked is not None:
            asked.append(json.loads(request.content))
        return httpx2.Response(status, json={
            "id": "msg_1", "type": "message", "role": "assistant", "model": MODEL, "stop_reason": stop,
            "stop_sequence": None, "usage": {"input_tokens": 1, "output_tokens": 1},
            "content": [{"type": "text", "text": json.dumps(READ) if text is None else text}]})
    http = anthropic.DefaultHttpxClient(transport=httpx2.MockTransport(handle))
    return Reader(anthropic.Anthropic(api_key="secret-key", http_client=http, max_retries=0))


def test_the_page_and_what_it_needs():
    app = client(map_token="pk.public")
    page = app.get("/")
    policy = page.headers["content-security-policy"]
    assert page.status_code == 200 and "frame-ancestors 'none'" in policy
    assert " 'wasm-unsafe-eval'" in policy and " 'unsafe-eval'" not in policy  # the 3D landmarks, and nothing more
    assert all(app.get(f"/{file}").status_code == 200 for file in ("main.js", "core.js", "map.js", "find.js", "places.js", "trip.js", "extras.js", "buses.js", "moving.js", "trains.js", "tiles.js", "theme.js", "style.css",
                                                                 "app.webmanifest", "icons/192.png", "icons/512.png", "icons/180.png", "icon.svg",
                                                                 "fonts/figtree.woff2", "fonts/noto-sans-georgian.woff2"))
    setup = app.get("/api/setup").json()
    assert setup == {"kinds": ["metro", "pharmacy"], "metro_lines": ["First (1)", "Second (2)"], "reads": False,
                     "map_token": "pk.public", "transit": False, "commutes": False, "drives": False, "people": False, "owntracks": None,
                     "saves": False, "buses": False, "trains": False}
    assert app.get("/api/places", params={"q": "rust"}).json()["places"][0]["name"] == "Rustavi"


def test_the_strip_adds_up():
    body = {**METRO, "stops": [{**METRO["stops"][0], "stay_minutes": 7}]}
    answer = client(FakeLive(1)).post("/api/route", json=body)
    first = answer.json()["options"][0]
    assert first["stays"] == [7] and len(first["legs"]) == 2
    assert abs(sum(first["legs"]) - first["drive_minutes"]) <= 0.5
    assert answer.headers["cache-control"] == "no-store"


def test_empty_roads_have_legs_too():
    first = client().post("/api/route", json=METRO).json()["options"][0]
    assert len(first["legs"]) == 2 and first["line"] == []


@pytest.mark.parametrize("site, status", [("cross-site", 403), ("same-site", 403), ("same-origin", 200), ("none", 200)])
def test_other_sites_cannot_ask(site, status):
    assert client().post("/api/route", json=TRIP, headers={"Sec-Fetch-Site": site}).status_code == status


def test_reading_a_sentence():
    asked = []
    answer = client(reader=reader(asked=asked)).post("/api/read", json={"text": "to Vake by 10 with a PSP"}).json()
    assert answer["arrive_by"] == "2026-12-26T10:00" and answer["depart_at"] is None
    # A kind that isn't one is taken as a place's name, which is then asked about.
    assert answer["stops"] == [{"any_of": [{"category": "pharmacy", "name": "PSP"}], "stay_minutes": 5},
                               {"any_of": [{"place": "spaceport"}], "stay_minutes": 0}]
    sent = asked[0]
    assert sent["model"] == MODEL and sent["output_config"]["effort"] == "low"
    assert sent["output_config"]["format"]["type"] == "json_schema"
    assert "metro, pharmacy" in sent["system"] and "Saturday 2026-12-26T09:00" in sent["messages"][0]["content"]


@pytest.mark.parametrize("broken", [None, reader("{"), reader(stop="refusal"), reader(status=401)])
def test_when_it_cannot_read(broken):
    answer = client(reader=broken).post("/api/read", json={"text": "home"})
    assert answer.status_code == 503 and "Fill in the trip" in answer.json()["message"]
    assert "secret-key" not in answer.text


def plan_reader(found, error=False, seen=None):
    async def ask(prompt, options):
        if seen is not None:
            seen.append((prompt, options))
        yield sdk.ResultMessage(subtype="success", duration_ms=1, duration_api_ms=1, is_error=error, num_turns=1,
                                session_id="s", structured_output=found)
    return PlanReader("plan-token", ask)


def test_reading_on_the_plan(monkeypatch):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "secret-key")
    seen = []
    answer = client(reader=plan_reader(READ, seen=seen)).post("/api/read", json={"text": "to Vake by 10"}).json()
    assert answer["arrive_by"] == "2026-12-26T10:00" and answer["stops"][0]["stay_minutes"] == 5
    prompt, options = seen[0]
    assert "to Vake by 10" in prompt and options.model == MODEL and options.tools == []
    # The plan, never the key, and nothing of this computer's settings.
    assert options.env["ANTHROPIC_API_KEY"] == "" and options.env["CLAUDE_CODE_OAUTH_TOKEN"] == "plan-token"
    assert options.setting_sources == []


@pytest.mark.parametrize("broken", [plan_reader(None), plan_reader(READ, error=True), plan_reader({"origin": 1})])
def test_when_the_plan_cannot(broken):
    answer = client(reader=broken).post("/api/read", json={"text": "home"})
    assert answer.status_code == 503 and "Fill in the trip" in answer.json()["message"]


def test_the_plan_comes_first(monkeypatch):
    for name in ("CLAUDE_CODE_OAUTH_TOKEN", "NATRO_MAPS_PLAN", "ANTHROPIC_API_KEY"):
        monkeypatch.delenv(name, raising=False)
    assert reader_from_env() is None
    monkeypatch.setenv("ANTHROPIC_API_KEY", "k")
    assert isinstance(reader_from_env(), Reader)
    monkeypatch.setenv("NATRO_MAPS_PLAN", "login")
    assert isinstance(reader_from_env(), PlanReader)


def drawn(jams):
    each = len(jams)
    route = {"duration": 60, "legs": [{"duration": 60, "annotation": {
        "congestion": jams, "duration": [30.0] * each, "distance": [830.0] * each}}],
             "geometry": "_{rcoAowmkbt@?_pR?_pR"}
    http = httpx.Client(transport=httpx.MockTransport(
        lambda request: httpx.Response(200, json={"code": "Ok", "routes": [route]})))
    return Mapbox("t", http, draw=True).route([Point(lat=41.7, lng=44.8), Point(lat=41.7, lng=44.82)])


def test_drawing():
    assert drawn(["low", "heavy"]).jams == ("low", "heavy") and len(drawn(["low", "heavy"]).line) == 3
    assert drawn(["low"]).jams == ()  # doesn't match the line: drawn without
