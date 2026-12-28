import json
import math
import os
import struct
from base64 import b64decode
from datetime import datetime

import pytest
from fastapi.testclient import TestClient
from helpers import Engine
from test_connect import PLACES

from natro_navigation import days, learn
from natro_navigation.errors import TrafficError, Unavailable
from natro_navigation.history import Fix, History, is_drive, passes, split
from natro_navigation.planner import Planner
from natro_navigation.web import create

MONDAY = datetime(2026, 12, 28, 8, 5, tzinfo=days.TBILISI).timestamp()
STEP = 100 / 111320  # 100 m north, in degrees


def pack(spots):
    """Valhalla's encoded line, from [(lat, lng)]."""
    text, last = "", (0, 0)
    for spot in spots:
        now = tuple(round(part * 1e6) for part in spot)
        for a, b in zip(now, last):
            value = (a - b) << 1
            value = ~value if a < b else value
            while value >= 32:
                text += chr((32 | value & 31) + 63)
                value >>= 5
            text += chr(value + 63)
        last = now
    return text


class Matcher(Engine):
    """A road straight north from (41.6, 44.8): a way of its own each kilometre, 60 km/h when it's empty."""

    def __init__(self):
        self.seen, self.down = [], False

    def match(self, track):
        if self.down:
            raise Unavailable("down")
        self.seen.append(track)
        spots = [(41.6 + n * 10 * STEP, 44.8) for n in range(6)]
        return {"shape": pack(spots),
                "edges": [{"way_id": 100 + n, "forward": True, "length": 1.0, "speed": 60, "names": [f"Road {n}"],
                           "begin_shape_index": n, "end_shape_index": n + 1} for n in range(5)],
                "matched_points": [{"type": "matched", "edge_index": min(int(way), 4),
                                    "distance_along_edge": min(way - min(int(way), 4), 1)}
                                   for lat, _, _ in track for way in [round((lat - 41.6) / STEP / 10, 6)]]}


def drive(start=MONDAY, km_h=30, metres=5000, every=6):
    each = km_h / 3.6 * every
    return [Fix(at=start + n * every, lat=41.6 + n * each / 100 * STEP, lng=44.8, accuracy=5)
            for n in range(int(metres / each) + 1)]


def history(tmp_path, now=MONDAY + 7200):
    clock = [now]
    one = History(Matcher(), PLACES, tmp_path / "drives.db", lambda: clock[0])
    one.clock = clock
    return one


def test_nothing_without_a_yes(tmp_path):
    one = history(tmp_path)
    with pytest.raises(TrafficError, match="off"):
        one.add("me", drive())
    assert one.waiting("me") == 0


def test_a_drive_becomes_speeds(tmp_path):
    one = history(tmp_path)
    one.turn("me", True)
    assert one.add("me", drive()) == 101 and one.settle() == 1
    assert one.waiting("me") == 0  # the points are gone
    [told] = one.drives("me")
    assert told["minutes"] == 10 and told["km"] == 5.0 and told["at"] == "2026-12-28T08:05+04:00"
    roads = one.jams("me", "working", 8)
    assert len(roads) == 5 and all(road["km_h"] == 30 and road["slower"] == 2 for road in roads)
    assert one.hours("me") == {"working": {8: 2.0}} and one.jams("me", "working", 9) == []


def test_a_jam_is_time_standing_still(tmp_path):
    """Two minutes at a light belong to the road it's on."""
    one = history(tmp_path)
    one.turn("me", True)
    way = drive()
    cut = 30  # on the second kilometre
    late = [fix.model_copy(update={"at": fix.at + 120}) for fix in way[cut:]]
    waited = [way[cut - 1].model_copy(update={"at": way[cut - 1].at + n}) for n in (30, 60, 90, 120)]
    one.add("me", [*way[:cut], *waited, *late])
    one.settle()
    slower = {road["name"]: road["slower"] for road in one.jams("me", "working", 8)}
    assert slower["Road 1"] == pytest.approx(4, abs=0.1) and slower["Road 3"] == 2


def test_it_waits_for_the_end(tmp_path):
    one = history(tmp_path, now=MONDAY + 640)
    one.turn("me", True)
    one.add("me", drive())
    assert one.settle() == 0 and one.waiting("me") == 101  # points could still come
    assert one.settle("me", finished=True) == 1


def test_points_wait_when_the_engine_is_down(tmp_path):
    one = history(tmp_path)
    one.turn("me", True)
    one.add("me", drive())
    one.engine.down = True
    with pytest.raises(Unavailable):
        one.settle()
    assert one.waiting("me") == 101
    one.engine.down = False
    assert one.settle() == 1


def test_what_is_not_a_drive(tmp_path):
    tracks = [(fix.at, fix.lat, fix.lng) for fix in drive()]
    assert is_drive(tracks)
    walk = [(fix.at, fix.lat, fix.lng) for fix in drive(km_h=5, metres=2000)]
    assert not is_drive(walk) and not is_drive(tracks[:12])
    one = history(tmp_path)
    one.turn("me", True)
    one.add("me", drive(km_h=5, metres=2000))
    assert one.settle() == 0 and one.waiting("me") == 0 and not one.engine.seen


def test_points_that_cannot_be_used(tmp_path):
    one = history(tmp_path)
    one.turn("me", True)
    good = drive()[0]
    bad = [{"accuracy": 200}, {"lat": 50.0}, {"at": MONDAY - 30 * 86400}, {"at": MONDAY + 86400}]
    assert one.add("me", [good, *(good.model_copy(update=one_) for one_ in bad)]) == 1


def test_two_drives_with_a_stop_between():
    first = [(fix.at, fix.lat, fix.lng) for fix in drive()]
    over = first[-1]
    parked = [(over[0] + 30 * n, over[1], over[2]) for n in range(1, 40)]
    second = [(at + 3600, lat, lng) for at, lat, lng in first]
    assert [len(track) for track in split(first + parked + second)] == [101, 101]
    assert [len(track) for track in split(first + second)] == [101, 101]


def test_forgetting(tmp_path):
    one = history(tmp_path)
    for person in ("me", "friend@example.com"):
        one.turn(person, True)
        one.add(person, drive())
    one.settle()
    assert len(one.drives("me")) == 1 and one.drives("me")[0]["id"] != one.drives("friend@example.com")[0]["id"]
    with pytest.raises(TrafficError):
        one.forget_drive("me", one.drives("friend@example.com")[0]["id"])
    one.forget("friend@example.com")
    assert not one.is_on("friend@example.com") and one.drives("friend@example.com") == [] and one.jams("me", "working", 8)
    one.forget("me")
    left = {name: one.db.execute(f"SELECT COUNT(*) FROM {name}").fetchone()[0]
            for name in ("people", "points", "drives", "pieces", "passes")}
    assert set(left.values()) == {0}


def test_passes_leave_out_gaps():
    engine = Matcher()
    way = [(fix.lat, fix.lng, fix.at) for fix in drive()]
    whole = passes(engine.match(way), [at for *_, at in way])
    assert [round(one["metres"]) for one in whole] == [1000] * 5
    late = [(lat, lng, at + (600 if n > 50 else 0)) for n, (lat, lng, at) in enumerate(way)]
    kept = passes(engine.match(late), [at for *_, at in late])
    assert all(one["seconds"] <= 125 for one in kept)  # the ten minutes without a point are nobody's


# --- what the engine is given

def decode(text, bucket):
    """As the engine reads it (Valhalla's decompress_speed_bucket)."""
    numbers = struct.unpack(">200h", b64decode(text))
    total = numbers[0] / math.sqrt(2) + sum(
        one * math.cos(math.pi / 2016 * (bucket + 0.5) * c) for c, one in enumerate(numbers) if c)
    return total * math.sqrt(2 / 2016)


def test_a_week_of_speeds():
    seen = {("working", 8): (1000, 180, 60)}  # three times slower, once
    buckets = learn.week(60, seen)
    assert len(buckets) == 2016
    monday_8 = 24 * 12 + 8 * 12
    assert buckets[monday_8] == 30 and buckets[monday_8 + 12] == 60 and buckets[8 * 12] == 60  # Sunday is itself
    text = learn.encode(buckets)
    assert len(b64decode(text)) == 400
    assert decode(text, monday_8 + 6) == pytest.approx(30, abs=6)
    assert decode(text, 24 * 12 + 3 * 12) == pytest.approx(60, abs=4)


def test_the_files_it_makes():
    edge = 2 | 756897 << 3 | 41 << 25
    assert learn.parts(edge) == (2, 756897, 41) and learn.tile_path(2, 756897) == "2/000/756/897"
    assert learn.tile_path(0, 2936) == "0/002/936"
    edges = learn.ways_to_edges(f"100,1,{edge}\n101,0,{edge + (1 << 25)}\n")
    made = learn.files([(100, 1, "working", 8, 1000, 180, 60), (999, 1, "working", 8, 1000, 180, 60)], edges)
    [line] = made["2/000/756/897"]
    assert line.startswith("2/756897/41,0,0,") and list(made) == ["2/000/756/897"]


# --- over the page

def page(one, **more):
    return TestClient(create(Planner(PLACES, Engine()), history=one, **more))


def test_recording_over_the_page(tmp_path):
    one = history(tmp_path)
    app = page(one)
    assert app.get("/api/drives").json()["on"] is False
    points = [json.loads(fix.model_dump_json()) for fix in drive()]
    assert app.post("/api/drives/points", json={"points": points}).status_code == 400
    assert app.post("/api/drives", json={"on": True}).json()["on"] is True
    assert app.post("/api/drives/points", json={"points": points[:50]}).json() == {"kept": 50, "drives": 0}
    assert app.post("/api/drives/points", json={"points": points[50:], "done": True}).json()["drives"] == 1
    state = app.get("/api/drives").json()
    assert state["hours"] == {"working": {"8": 2.0}} and len(state["drives"]) == 1
    assert len(app.get("/api/jams", params={"day": "working", "hour": 8}).json()["roads"]) == 5
    assert app.get("/api/jams", params={"day": "someday", "hour": 8}).status_code == 400
    # Someone else on Tailscale sees nothing of it, and the owner's own phone sees all of it.
    friend = {"Tailscale-User-Login": "friend@example.com"}
    assert app.get("/api/drives", headers=friend).json()["drives"] == []
    phone = page(one, owners={"boss@example.com"}).get("/api/drives", headers={"Tailscale-User-Login": "Boss@example.com"})
    assert len(phone.json()["drives"]) == 1
    assert app.delete("/api/drives").json()["drives"] == []


def test_owntracks(tmp_path):
    one = history(tmp_path)
    one.turn("me", True)
    app = page(one)
    fix = {"_type": "location", "lat": 41.7, "lon": 44.8, "tst": int(MONDAY), "acc": 9, "vel": 40}
    for body in (json.dumps(fix), "", '{"_type": "lwt", "tst": 1}', "[]"):
        answer = app.post("/api/owntracks", content=body)
        assert answer.status_code == 200 and answer.json() == []
    assert one.waiting("me") == 1


def test_when_to_learn(tmp_path):
    drives, traffic, built = tmp_path / "drives.db", tmp_path / "learned_speeds", tmp_path / "file_hashes.txt"
    built.write_text("x")
    assert not learn.needed(drives, traffic, built)  # nobody records
    one = history(tmp_path)
    one.turn("me", True)
    assert not learn.needed(drives, traffic, built)
    one.add("me", drive())
    one.settle()
    assert learn.needed(drives, traffic, built)
    traffic.mkdir()
    later = drives.stat().st_mtime + 10
    os.utime(traffic, (later, later))
    assert not learn.needed(drives, traffic, built)
    one.forget("me")
    os.utime(drives, (later + 10, later + 10))
    assert learn.needed(drives, traffic, built)  # what they taught must go too
