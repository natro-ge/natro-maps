"""The metro's timetable: read from a small GTFS file, used for waits, and drawn as trains."""
import csv
import io
import threading
import zipfile
from datetime import datetime, timedelta

import pytest
from test_page_api import TOWN, client
from test_transit import METRO, NUMBER, STOPS, TIMES, at, ways

from natro_navigation import days
from natro_navigation.errors import Unavailable
from natro_navigation.metro import AGAIN, TOO_OLD, Metro, read
from natro_navigation.places import Place, Places
from natro_navigation.transit import Line, Transit

TUESDAY = datetime(2026, 12, 29, 9, 0, tzinfo=days.TBILISI)
WEEK = ("monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday")
RIDE = (0, 6, 12)
# Every 2.5 minutes until noon on working days, every 10 otherwise.
WORKING = [int(360 + 2.5 * n) for n in range(144)] + list(range(720, 1440, 10))
WEEKEND = list(range(360, 1440, 10))


def table(rows):
    text = io.StringIO()
    out = csv.DictWriter(text, rows[0])
    out.writeheader()
    out.writerows(rows)
    return text.getvalue()


def feed(both_ways=False, **instead):
    """As the real one: the "return" trips are copies, unless both_ways."""
    stops = [{"stop_id": id, "stop_lat": STOPS[NUMBER[id]][4], "stop_lon": STOPS[NUMBER[id]][5]} for id in ("sA", "sB", "sC")]
    trips, calls = [], [{"trip_id": "bus", "stop_sequence": 1, "stop_id": "b1", "departure_time": "08:00:00"}]
    for service, leaves in (("work", WORKING), ("rest", WEEKEND)):
        for way in (0, 1):
            order = ("sC", "sB", "sA") if way and both_ways else ("sA", "sB", "sC")
            for left in leaves:
                id = f"{service} {way} {left}"
                trips.append({"trip_id": id, "route_id": "M1", "service_id": service, "direction_id": way})
                calls += [{"trip_id": id, "stop_sequence": n, "stop_id": stop,
                           "departure_time": f"{(left + ride) // 60:02}:{(left + ride) % 60:02}:00"}
                          for n, (stop, ride) in enumerate(zip(order, RIDE))]
    files = {"routes.txt": [{"route_id": "M1", "route_short_name": "1", "route_type": "1"},
                            {"route_id": "B", "route_short_name": "1", "route_type": "3"}],
             "trips.txt": trips, "stop_times.txt": calls, "stops.txt": stops,
             "calendar.txt": [{"service_id": "work", **{day: int(n < 5) for n, day in enumerate(WEEK)}},
                              {"service_id": "rest", **{day: int(n >= 5) for n, day in enumerate(WEEK)}}]} | instead
    data = io.BytesIO()
    with zipfile.ZipFile(data, "w") as file:
        for name, rows in files.items():
            file.writestr(name, table(rows))
    return data.getvalue()


BACK = Line(6, "metro", "1", "Red", "sA", "metro", None, "",
            [(NUMBER[id], metres, True, True) for id, metres in (("sC", 0), ("sB", 4000), ("sA", 8000))])


@pytest.fixture
def town(tmp_path):
    clock = [TUESDAY.timestamp()]
    metro = Metro(tmp_path / "metro.json", fetch=feed, clock=lambda: clock[0])
    metro.refresh()
    there = Line(1, "metro", "1", "Red", "sC", "metro", None, "", METRO.calls)
    back = Line(6, "metro", "1", "Red", "sA", "metro", None, "", BACK.calls)
    transit = Transit(STOPS, [there, back], TIMES)
    metro.join(transit)
    return metro, transit, there, back, clock


def test_it_reads_the_metro_alone():
    line, = read(feed())
    assert line["ref"] == "1" and line["ride"] == [0, 6, 12]
    assert line["days"][0] == sorted(set(WORKING)) and line["days"][6] == WEEKEND


def test_a_real_return_is_used_when_there_is_one(tmp_path):
    assert len(read(feed(both_ways=True))) == 2
    metro = Metro(tmp_path / "m.json", fetch=lambda: feed(both_ways=True), clock=TUESDAY.timestamp)
    metro.refresh()
    back = Line(6, "metro", "1", "Red", "sA", "metro", None, "", BACK.calls)
    metro.join(Transit(STOPS, [back], TIMES))
    assert back.trains.guessed is False and back.trains.ride() == [0, 360, 720]


def test_how_often_by_the_hour_and_the_day(town):
    _, transit, there, back, _ = town
    for line in (there, back):
        assert transit.every(line, days.part(TUESDAY)) == 150
        assert transit.every(line, days.part(TUESDAY.replace(hour=15))) == 600
        assert transit.every(line, days.part(TUESDAY + timedelta(days=4))) == 600  # a Saturday
        assert transit.every(line, days.part(datetime(2027, 1, 7, 9, tzinfo=days.TBILISI))) == 600  # Christmas, a Thursday
    assert back.trains.guessed and not there.trains.guessed
    wait = next(way for way in ways(transit, at(1000, 100), at(9000, 100), now=TUESDAY) if way.rides).legs[1]
    assert wait.kind == "wait" and wait.seconds == pytest.approx(75)


def test_the_first_and_last_trains_of_a_day(town):
    _, transit, there, *_ = town
    for hour, minute in ((0, 5), (5, 0), (6, 0), (23, 59)):
        assert transit.every(there, days.part(TUESDAY.replace(hour=hour, minute=minute))) > 0


def test_numbers_put_in_by_hand_win(town):
    _, _, there, *_ = town
    transit = Transit(STOPS, [there], TIMES | {"lines": {"Red": {"every": 7}}})
    assert transit.every(there, days.part(TUESDAY)) == 420


def test_an_old_one_is_not_gone_by(town):
    metro, transit, there, _, clock = town
    clock[0] += TOO_OLD + 1
    assert transit.every(there, days.part(TUESDAY)) == TIMES["metro"]["every"]["peak"] * 60
    assert metro.moving(transit, TUESDAY)["lines"] == [] and there.trains.leaves(TUESDAY, TUESDAY) == []


def test_it_is_kept_and_a_bad_one_does_not_replace_it(town):
    metro, *_, clock = town
    again = Metro(metro.path, fetch=lambda: b"not a zip", clock=lambda: clock[0])
    assert again.lines == metro.lines
    for bad in (b"not a zip", feed(**{"calendar.txt": [{"service_id": "work", **dict.fromkeys(WEEK, 0)}]}),
                feed(**{"stop_times.txt": [{"trip_id": "x"}]})):
        with pytest.raises(Unavailable):
            read(bad)
    with pytest.raises(Unavailable):
        again.refresh()
    assert again.lines == metro.lines and Metro(metro.path).lines == metro.lines


def test_it_is_fetched_once_a_week(tmp_path):
    clock, asked = [TUESDAY.timestamp()], []

    class Stop(threading.Event):
        def wait(self, timeout=None):
            clock[0] += 3600
            if clock[0] > TUESDAY.timestamp() + 2 * AGAIN - 7200:
                self.set()
    metro = Metro(tmp_path / "m.json", fetch=lambda: asked.append(clock[0]) or feed(), clock=lambda: clock[0])
    metro.run(Stop())
    assert len(asked) == 2 and asked[1] - asked[0] >= AGAIN


def test_the_trains_on_the_map(town):
    metro, transit, *_ = town
    told = metro.moving(transit, TUESDAY)
    there, back = told["lines"]
    assert there["towards"] == "sC" and there["stations"] == ["sA", "sB", "sC"] and not there["guessed"] and back["guessed"]
    assert there["along"] == pytest.approx([0, 0.5, 1], abs=0.001) and there["ride"] == [0, 360, 720]
    # All that are on their way now, and those of the next hour and a half.
    assert min(there["leaves"]) >= TUESDAY.timestamp() - 720 and max(there["leaves"]) <= TUESDAY.timestamp() + 5400
    assert sum(left <= TUESDAY.timestamp() for left in there["leaves"]) == 5
    late = TUESDAY.replace(hour=0, minute=1)  # yesterday's last ones are still going
    assert [left - late.timestamp() for left in metro.moving(transit, late)["lines"][0]["leaves"]] == [-660]


def test_the_next_ones_at_a_station(town):
    metro, transit, *_ = town
    b, c = at(5000), at(9000)
    assert metro.coming(transit, "Red", b.lat, b.lng, TUESDAY) == [{"towards": "sC", "times": ["09:01", "09:03", "09:06"]}]
    assert metro.coming(transit, "Red", c.lat, c.lng, TUESDAY) == []  # they end there, and the way back is a guess


def test_what_the_page_gets(town):
    metro, transit, *_ = town
    a = at(1000)
    places = Places([*TOWN.all, Place("m", "metro", "sA", a.lat, a.lng, "sA", line="Red")])
    app = client(places, transit=transit, metro=metro)
    assert app.get("/api/setup").json()["trains"] is True and len(app.get("/api/metro").json()["lines"]) == 2
    told = app.get("/api/place", params={"id": "m"}).json()
    assert told["every"] and told["trains"][0]["towards"] == "sC"
    without = client(places, transit=transit)
    assert without.get("/api/setup").json()["trains"] is False and without.get("/api/metro").status_code == 503
    assert without.get("/api/place", params={"id": "m"}).json()["trains"] == []
