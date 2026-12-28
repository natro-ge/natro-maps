"""When each of Rustavi's buses passed each stop, kept to learn from later: usual delays by hour and day, slow streets.

    uv run python -m natro_navigation.bus_history

says what's been collected. Only the passes are kept, not where the buses were in between. A pass is worked out from two
looks about 30 seconds apart, so it's right to some 10 or 20 seconds. What wasn't seen isn't guessed: it's kept as a
gap, or else a bus nobody looked for would seem never to have come. The day's timetable is kept too, as the city only
gives the next 7 days.
"""
import hashlib
import json
import os
import sqlite3
import threading
from dataclasses import dataclass
from datetime import datetime, timedelta
from itertools import accumulate
from pathlib import Path

from natro_navigation.buses import DAY_ENDS, Buses
from natro_navigation.days import TBILISI
from natro_navigation.track import FASTEST

DEFAULT_PATH = Path(__file__).parent.parent / "data" / "bus_history.db"
SILENT = 100  # seconds between two looks, at most, to say when a stop between them was passed
LOST = 30 * 60  # seconds: seen again after this, it's another run
AT_STOP = 20  # metres before a stop: it's there
AT_END = 60  # the same for the last stop, and after the first for having left it: buses wait anywhere around those
EARLY, LATE = 20, 60  # minutes around a line's timetable in which its buses are looked for

TABLES = """
CREATE TABLE IF NOT EXISTS patterns (id INTEGER PRIMARY KEY, line TEXT, number TEXT, pattern TEXT, stops TEXT,
    UNIQUE (line, pattern, stops));
CREATE TABLE IF NOT EXISTS timetables (id TEXT PRIMARY KEY, times TEXT);
CREATE TABLE IF NOT EXISTS days (day TEXT, pattern INTEGER, timetable TEXT, PRIMARY KEY (day, pattern)) WITHOUT ROWID;
CREATE TABLE IF NOT EXISTS runs (id INTEGER PRIMARY KEY, day TEXT, pattern INTEGER, vehicle TEXT);
CREATE INDEX IF NOT EXISTS runs_when ON runs (day, pattern);
CREATE TABLE IF NOT EXISTS passes (run INTEGER, stop INTEGER, at INTEGER, PRIMARY KEY (run, stop)) WITHOUT ROWID;
CREATE TABLE IF NOT EXISTS looks (line TEXT PRIMARY KEY, at INTEGER) WITHOUT ROWID;
CREATE TABLE IF NOT EXISTS gaps (line TEXT, began INTEGER, ended INTEGER);
"""
# patterns: a direction of a line. stops: their ids in order; when the city changes them it's a new pattern.
# timetables: minutes from midnight at each of those stops. days: which one was on; none when no bus was to go.
# runs: one bus going along a pattern once. passes: stop is its number in the pattern's stops, at is seconds since 1970:
# getting there, but for the first stop, where it's leaving. gaps: when nobody could look.


@dataclass
class Run:
    """One bus on its way. id: none until it has passed a stop. blind: it was off its line since."""
    metres: float
    at: float
    id: int | None = None
    blind: bool = False


class BusHistory:
    def __init__(self, buses, path=None):
        """buses: buses.Buses, which tells it of every look (saw)."""
        self.buses, self.runs, self.day, self.wrong = buses, {}, None, None
        path = Path(path or os.environ.get("NATRO_NAVIGATION_BUS_HISTORY") or DEFAULT_PATH)
        path.parent.mkdir(parents=True, exist_ok=True)
        self.lock = threading.RLock()
        self.db = sqlite3.connect(path, check_same_thread=False)
        self.db.execute("PRAGMA journal_mode = WAL")
        self.db.execute("PRAGMA synchronous = NORMAL")  # it writes every few seconds: no waiting for the disk
        self.db.executescript(TABLES)

    @classmethod
    def from_env(cls, buses):
        """None unless it's asked for: two computers collecting the same would only ask the city twice."""
        return cls(buses) if buses and os.environ.get("RUSTAVI_BUS_HISTORY") else None

    # --- looking

    def run(self, stop):
        """In a thread of its own, until stop (an Event) is set."""
        while not stop.wait(1):
            try:
                self.look()
            except Exception as e:
                print(f"The buses couldn't be looked for: {type(e).__name__}", flush=True)
                stop.wait(60)

    def look(self):
        """At the line that wasn't looked at for longest, if it's time. They spread over the half minute by themselves."""
        day, minute = self.buses.today()
        self.buses.look([line.id for line in self.buses.guide.lines.values()
                         if line.patterns and (hours := running(line, day)) and hours[0] <= minute <= hours[1]])

    # --- what was seen

    def saw(self, line, buses, at):
        """line: buses.Line. buses: [(its pattern, the pattern's Track, vehicle, metres along or None)]. at: when, in
        seconds since 1970. Whatever goes wrong here mustn't take the live buses with it."""
        with self.lock:
            try:
                with self.db:
                    self._saw(line, buses, at)
                self.wrong = None
            except Exception as e:
                self.day, self.runs = None, {}  # what was being written is undone: these go by it
                if self.wrong != str(e):  # once, not every 2 seconds
                    print(f"The buses' passes couldn't be kept: {type(e).__name__}: {e}", flush=True)
                self.wrong = str(e)

    def _saw(self, line, buses, at):
        day, _ = self.buses.today()
        if day != self.day:
            self._keep_day(day)
        self._looked(line, day, at)
        for pattern, track, vehicle, metres in buses:
            key = line.id, pattern.id, vehicle
            run = self.runs.get(key)
            if metres is None:
                if run:
                    run.blind = True
                continue
            gone, passed = (track.ahead(run.metres, metres), at - run.at) if run else (0, 0)
            if not run or gone < 0 or gone > FASTEST * passed + 200 or passed > LOST:
                self.runs[key] = Run(metres, at)
                continue
            seen = passed <= SILENT and not run.blind
            over = run.metres + gone - track.long if track.closed else -1
            marks = marks_of(track)
            if over >= 0:  # round the loop, and off again
                if seen:
                    self._pass(run, day, line, pattern, vehicle, marks, run.metres, gone, run.at, passed)
                run, before = Run(metres, at), run
                if seen:
                    self._pass(run, day, line, pattern, vehicle, marks, before.metres - track.long, gone, before.at,
                               passed)
                self.runs[key] = run
                continue
            if seen and gone:
                self._pass(run, day, line, pattern, vehicle, marks, run.metres, gone, run.at, passed)
            run.metres, run.at, run.blind = metres, at, False

    def _pass(self, run, day, line, pattern, vehicle, marks, start, gone, began, passed):
        """Keeps the stops between two looks, each at its share of the time."""
        found = [(number, began + (mark - start) / gone * passed) for number, mark in enumerate(marks)
                 if start < mark <= start + gone]
        if found and run.id is None:
            run.id = self.db.execute("INSERT INTO runs (day, pattern, vehicle) VALUES (?, ?, ?)",
                                     (day.isoformat(), self._pattern(line, pattern), vehicle)).lastrowid
        self.db.executemany("INSERT OR IGNORE INTO passes VALUES (?, ?, ?)",
                            [(run.id, number, round(when)) for number, when in found])

    def _pattern(self, line, pattern):
        said = line.id, pattern.id, json.dumps(pattern.stops)
        self.db.execute("INSERT OR IGNORE INTO patterns (line, pattern, stops, number) VALUES (?, ?, ?, ?)",
                        (*said, line.number))
        return self.db.execute("SELECT id FROM patterns WHERE line = ? AND pattern = ? AND stops = ?", said).fetchone()[0]

    def _keep_day(self, day):
        """What was to go that day, of every line: a bus that never comes is worth knowing of too."""
        for line in self.buses.guide.lines.values():
            for pattern in line.patterns:
                times, name = pattern.on(day), None
                if times:
                    text = json.dumps([list(stop) for stop in times], separators=(",", ":"))
                    name = hashlib.sha1(text.encode()).hexdigest()[:16]
                    self.db.execute("INSERT OR IGNORE INTO timetables VALUES (?, ?)", (name, text))
                self.db.execute("INSERT OR IGNORE INTO days VALUES (?, ?, ?)",
                                (day.isoformat(), self._pattern(line, pattern), name))
        self.day = day

    def _looked(self, line, day, at):
        """A silence while its buses were running is kept, even one this program slept through."""
        before = self.db.execute("SELECT at FROM looks WHERE line = ?", (line.id,)).fetchone()
        hours = running(line, day)
        if hours:
            midnight = datetime(day.year, day.month, day.day, tzinfo=TBILISI).timestamp()
            began = max(before[0] if before else 0, midnight + hours[0] * 60)
            if at - began > SILENT and at <= midnight + hours[1] * 60:
                self.db.execute("INSERT INTO gaps VALUES (?, ?, ?)", (line.id, round(began), round(at)))
        self.db.execute("INSERT OR REPLACE INTO looks VALUES (?, ?)", (line.id, round(at)))

    # --- what there is

    def summary(self):
        """[{"day", "buses", "runs", "passes", "expected", "silent"}]. expected: the passes the timetable had by now.
        silent: minutes without a look, of all lines together."""
        now, told = self.buses.now().timestamp(), []
        with self.lock:
            found = self.db.execute("SELECT day, COUNT(DISTINCT vehicle), COUNT(DISTINCT runs.id), COUNT(passes.at) "
                                    "FROM runs JOIN passes ON run = runs.id GROUP BY day ORDER BY day").fetchall()
            for day, buses, runs, passes in found:
                began = datetime.fromisoformat(day).replace(tzinfo=TBILISI)
                minute = (now - began.timestamp()) / 60
                expected = sum(at <= minute for (times,) in self.db.execute(
                    "SELECT times FROM days JOIN timetables ON id = timetable WHERE day = ?", (day,))
                    for stop in json.loads(times) for at in stop)
                hours = [(began + timedelta(hours=one)).timestamp() for one in (DAY_ENDS, 24 + DAY_ENDS)]
                silent, = self.db.execute("SELECT COALESCE(SUM(ended - began), 0) FROM gaps "
                                          "WHERE began BETWEEN ? AND ?", hours).fetchone()
                told.append({"day": day, "buses": buses, "runs": runs, "passes": passes, "expected": expected,
                             "silent": round(silent / 60)})
        return told


def running(line, day):
    """The minutes of a day between which a line's buses may be about, or None when it doesn't go."""
    if not any(pattern.times for pattern in line.patterns):
        return 6 * 60, 25 * 60  # nothing's known of it
    times = [stop for pattern in line.patterns for stop in pattern.on(day) or () if stop]
    return (min(stop[0] for stop in times) - EARLY, max(stop[-1] for stop in times) + LATE) if times else None


def marks_of(track):
    """Where along the line a bus counts as being at each stop, or as having left the first."""
    stops = track.stops
    if len(stops) < 2:
        return []
    marks = [min(stops[0] + AT_END, (stops[0] + stops[1]) / 2), *(stop - AT_STOP for stop in stops[1:-1]),
             max(stops[-1] - AT_END, (stops[-2] + stops[-1]) / 2)]
    return list(accumulate(marks, max))


def main():
    told = BusHistory(Buses(None)).summary()  # it needs no key to only read
    if not told:
        print("Nothing's collected yet. It needs RUSTAVI_BUS_HISTORY=1 in .env, and buses on the road.")
    for one in told:
        share = f"{100 * one['passes'] / one['expected']:.0f}% of the timetable's" if one["expected"] else "none expected"
        print(f"{one['day']}: {one['passes']:,} passes ({share}) in {one['runs']} runs by {one['buses']} buses, "
              f"{one['silent']} line-minutes without a look")


if __name__ == "__main__":
    main()
