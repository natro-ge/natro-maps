"""When buses passed their stops: a made-up bus on the real line 5, looked at as the program does it."""
import json
from datetime import datetime

import httpx
import pytest
from test_buses import FIVE, MONDAY, TWENTY, City, fetched, kept  # noqa: F401

from natro_navigation.bus_history import AT_END, AT_STOP, BusHistory, marks_of, running
from natro_navigation.days import TBILISI
from natro_navigation.transit import ACROSS, METRES

SPEED = 8  # metres a second
LINE = f"/v3/routes/{FIVE}/positions"


class Town(City):
    """A 5 that goes round and round from metre 0 at the start, standing where it's told to."""

    def __init__(self, path, folder, now=MONDAY):
        super().__init__(now)
        self.said[f"/v3/routes/{TWENTY}/positions"] = {}
        self.path, self.folder = path, folder
        self.start()
        self.line = self.bus.guide.lines[FIVE]
        self.track = self.bus.guide.track(self.line, self.line.patterns[0])
        self.gone, self.away = 0.0, False

    def start(self):
        self.bus = self.buses(self.path)
        self.history = self.bus.history = BusHistory(self.bus, self.folder / "history.db")

    def go(self, seconds, speed=SPEED):
        """Lets time pass a second at a time, as the collector's thread does."""
        for _ in range(int(seconds)):
            self.wait(1)
            self.gone += speed
            at = self.track.at(self.gone % self.track.long)
            i, share = int(at), at % 1
            (ax, ay), (bx, by) = self.track.flat[i], self.track.flat[i + 1]
            x, y = ax + share * (bx - ax), ay + share * (by - ay)
            lat = y / METRES + (0.02 if self.away else 0)
            self.said[LINE] = {"1:01": [{"vehicleId": "1:3", "lat": lat, "lon": x / METRES / ACROSS, "heading": None,
                                         "nextStopId": None}]}
            self.history.look()

    def passes(self, run=1):
        return dict(self.history.db.execute("SELECT stop, at FROM passes WHERE run = ?", (run,)).fetchall())

    def gaps(self, line=FIVE):
        began = self.began.timestamp()
        return [(round(a - began), round(b - began)) for a, b in self.history.db.execute(
            "SELECT began, ended FROM gaps WHERE line = ? ORDER BY began", (line,))]


@pytest.fixture
def town(kept, tmp_path):  # noqa: F811
    return Town(kept, tmp_path)


def test_every_stop_at_its_time(town):
    began = town.began.timestamp()
    town.go(town.track.long / SPEED + 120)  # once round, and off again
    first, marks = town.passes(1), marks_of(town.track)
    assert len(first) == 57 and list(first) == sorted(first)
    for number, mark in enumerate(marks):
        assert first[number] - began == pytest.approx(mark / SPEED, abs=5)
    assert marks[:2] == pytest.approx([town.track.stops[0] + AT_END, town.track.stops[1] - AT_STOP])
    # The next round is another run.
    again = town.passes(2)
    assert again and min(again) == 0 and again[0] > first[56]
    assert town.history.db.execute(
        "SELECT day, vehicle, stops FROM runs JOIN patterns ON patterns.id = runs.pattern").fetchall() == [
        ("2026-12-28", "1:3", json.dumps(town.line.patterns[0].stops))] * 2


def test_waiting_at_a_stop_counts_once(town):
    third = town.track.stops[3]
    town.go((third - 10) / SPEED)
    town.go(300, speed=0)
    there = town.passes()
    assert max(there) == 3 and there[3] - town.began.timestamp() == pytest.approx((third - 20) / SPEED, abs=8)
    town.go(120)
    assert town.passes()[3] == there[3] and max(town.passes()) > 3


def test_it_asks_no_more_than_the_page_would(town):
    town.go(300)
    assert 9 <= town.count(LINE) <= 11 and 9 <= town.count(f"{TWENTY}/positions") <= 11
    asked = town.count(LINE)
    town.bus.live(everything=True)  # someone with all the buses on: it's all there already
    assert town.count(LINE) == asked


def test_what_wasnt_seen_isnt_guessed(town):
    town.go(120)
    known = town.passes()
    town.wrong["positions"] = httpx.ConnectError("no")
    town.go(400)
    town.wrong.clear()
    town.go(700)  # it's asked again only after a while
    after = town.passes()
    missed = [n for n in range(max(after)) if n not in after]
    assert missed and set(known) < set(after) and town.history.db.execute("SELECT COUNT(*) FROM runs").fetchone() == (1,)
    # Its silence is kept, with the one of the day before anyone looked.
    before, silence = town.gaps()
    assert before[1] < 5 and silence[0] == pytest.approx(120, abs=35) and silence[1] - silence[0] > 380


def test_a_detour_isnt_guessed_either(town):
    town.go(60)
    town.away = True
    town.go(60)
    town.away = False
    town.go(60)
    marks = marks_of(town.track)
    for number in town.passes():
        assert not 62 < marks[number] / SPEED < 118, "a stop it went around"


def test_a_restart(town):
    town.go(200)
    known = town.passes()
    town.start()
    town.go(200)
    assert town.passes() == known and town.passes(2) and len(town.gaps()) == 1
    town.wait(600)
    town.start()
    town.go(5)
    assert town.gaps()[-1][1] - town.gaps()[-1][0] == pytest.approx(620, abs=30)


def test_the_days_timetable_is_kept(town):
    town.go(40)
    days = town.history.db.execute(
        "SELECT number, patterns.pattern, day, times FROM days JOIN patterns ON patterns.id = days.pattern "
        "JOIN timetables ON timetables.id = timetable ORDER BY number, 2").fetchall()
    assert [one[:3] for one in days] == [(number, way, "2026-12-28")
                                         for number, way in (("20", "0:01"), ("20", "1:01"), ("5", "1:01"))]
    assert json.loads(days[2][3])[0][0] == 6 * 60 + 35


def test_nobody_looks_at_night(kept, tmp_path):  # noqa: F811
    town = Town(kept, tmp_path, datetime(2026, 12, 29, 3, 30, tzinfo=TBILISI))
    town.go(60)
    assert town.asked == [] and running(town.line, town.bus.today()[0]) == (6 * 60 + 15, 21 * 60 + 53 + 60)
    town.wait(3 * 3600 - 60)  # 6:30: the 5 goes at 6:35, the 20 only at 7
    town.go(30)
    assert town.count(LINE) == 1 and town.count(TWENTY) == 0
    assert town.gaps() and town.gaps()[0][0] == (2 * 60 + 45) * 60


def test_a_full_disk_leaves_the_live_buses(town, capsys):
    town.go(100)
    known = town.passes()
    town.history.db.execute("ALTER TABLE looks RENAME TO away")
    town.go(200)
    assert town.bus.live(FIVE)["lines"][FIVE]["buses"] and capsys.readouterr().out.count("couldn't be kept") == 1
    # When there's room again it goes on, and nothing half written is left.
    town.history.db.execute("ALTER TABLE away RENAME TO looks")
    town.go(200)
    assert town.passes() == known and town.passes(2)
    assert town.history.db.execute("SELECT COUNT(*) FROM passes WHERE run NOT IN (SELECT id FROM runs)").fetchone() == (0,)


def test_what_there_is(town):
    town.go(300)
    one, = town.history.summary()
    assert one["day"] == "2026-12-28" and one["passes"] == len(town.passes()) and one["buses"] == one["runs"] == 1
    assert one["expected"] > 0 and one["silent"] > 60


def test_only_when_asked_for(town, monkeypatch, tmp_path):
    monkeypatch.delenv("RUSTAVI_BUS_HISTORY", raising=False)
    monkeypatch.setenv("NATRO_NAVIGATION_BUS_HISTORY", str(tmp_path / "other.db"))
    assert BusHistory.from_env(town.bus) is None and not (tmp_path / "other.db").exists()
    monkeypatch.setenv("RUSTAVI_BUS_HISTORY", "1")
    assert BusHistory.from_env(None) is None and BusHistory.from_env(town.bus)

