"""Who uses Natro Maps and how much, each person's limits for a day, and whom the owner has blocked.

Anyone with a Google account can sign in, so the limits are what keeps strangers from using up what's free of Mapbox
(100,000 route requests and 50,000 map loads a month) or the credit of Claude's key. Only counts are kept, by day: never
where anyone went.
"""
import json
import os
import threading
import time
from collections import defaultdict, deque
from copy import copy
from datetime import datetime, timedelta
from pathlib import Path

from natro_maps.days import TBILISI
from natro_maps.errors import TrafficError
from natro_maps.people import OWNER

DEFAULT_PATH = Path(__file__).parent.parent / "data" / "private" / "usage.json"
KEPT = 60  # days
A_MINUTE = 240  # questions of one person: typing and live buses ask often
# A day's most: for each person, and for everyone together. A trip by car is 13 to 31 requests to Mapbox. The owner has
# no limit but the last one, and what's between the two is only theirs.
EACH = {"traffic": 500, "sentences": 30, "opens": 100, "points": 50_000}
TOGETHER = {"traffic": 2500, "sentences": 300, "opens": 1400}
AT_ALL = {"traffic": 3000}  # 93,000 a month
WORDS = {"traffic": "live traffic", "sentences": "sentences", "opens": "visits", "points": "recording"}


class Limit(TrafficError):
    """Enough for today."""


class Counted:
    """A live.Provider that counts what it's asked: each of its methods is one request."""

    def __init__(self, provider, count):
        self._provider, self._count = provider, count

    def __getattr__(self, name):
        method = getattr(self._provider, name)

        def asked(*args, **more):
            self._count()
            return method(*args, **more)
        return asked


class Usage:
    def __init__(self, path=None, now=lambda: datetime.now(TBILISI), clock=time.monotonic):
        self.path = Path(path or os.environ.get("NATRO_MAPS_USAGE") or DEFAULT_PATH)
        self.now, self.clock, self.lock = now, clock, threading.RLock()
        kept = json.loads(self.path.read_text(encoding="utf-8")) if self.path.exists() else {}
        self.days, self.seen = kept.get("days", {}), kept.get("seen", {})  # {day: {person: {what: how many}}}
        self.blocked, self.changed, self.recent = set(kept.get("blocked", ())), False, defaultdict(deque)

    # --- counting

    def _today(self):
        return self.days.setdefault(self.now().astimezone(TBILISI).date().isoformat(), {})

    def count(self, person, what, many=1):
        with self.lock:
            mine = self._today().setdefault(person, {})
            mine[what] = mine.get(what, 0) + many
            self.seen[person] = self.now().astimezone(TBILISI).isoformat(timespec="minutes")
            self.changed = True

    def left(self, person, what):
        """Whether they may have more of it today."""
        with self.lock:
            today = self._today()
            whole = sum(one.get(what, 0) for one in today.values())
            if whole >= AT_ALL.get(what, float("inf")):
                return False
            return person == OWNER or (today.get(person, {}).get(what, 0) < EACH[what]
                                       and whole < TOGETHER.get(what, float("inf")))

    def take(self, person, what, many=1):
        """Counts it, or says that it's enough for today."""
        with self.lock:
            if not self.left(person, what):
                raise Limit(f"That's all the {WORDS[what]} for today. There's more after midnight.")
            self.count(person, what, many)

    def hurried(self, person):
        """Whether they've asked too much in the last minute."""
        if person == OWNER:
            return False
        with self.lock:
            now, mine = self.clock(), self.recent[person]
            while mine and mine[0] <= now - 60:
                mine.popleft()
            if len(mine) >= A_MINUTE:
                return True
            mine.append(now)
            return False

    def planner(self, planner, person):
        """The planner for one person: its traffic is counted, and there's none when their share is used up. Trips then
        go by empty roads, and the metro and buses as ever."""
        if planner.provider is None:
            return planner
        mine = copy(planner)
        mine.provider = Counted(planner.provider, lambda: self.count(person, "traffic")) \
            if self.left(person, "traffic") else None
        return mine

    # --- people

    def is_blocked(self, person):
        return person in self.blocked

    def block(self, person, to=True):
        with self.lock:
            if person == OWNER:
                raise TrafficError("That's you.")
            if to and person not in self.seen:
                raise TrafficError("Nobody by that name has been here.")
            (self.blocked.add if to else self.blocked.discard)(person)
            self.save(True)

    def people(self):
        """Everyone who's been here, the last one first, and what they used today and in 30 days."""
        with self.lock:
            today = self._today()
            since = (self.now().astimezone(TBILISI).date() - timedelta(days=29)).isoformat()
            month = defaultdict(lambda: defaultdict(int))
            for day, everyone in self.days.items():
                if day >= since:
                    for person, used in everyone.items():
                        for what, many in used.items():
                            month[person][what] += many
            return {"people": [{"person": person, "you": person == OWNER, "seen": self.seen[person],
                                "blocked": person in self.blocked, "today": dict(today.get(person, {})),
                                "month": dict(month[person])}
                               for person in sorted(self.seen, key=self.seen.get, reverse=True)],
                    "today": {what: sum(one.get(what, 0) for one in today.values()) for what in WORDS},
                    "each": EACH, "most": {**TOGETHER, **AT_ALL}}

    # --- keeping it

    def run(self, stop):
        """In a thread of its own, until stop (an Event) is set: not a write for each question."""
        while not stop.wait(20):
            try:
                self.save()
            except OSError as e:  # a full disk: the counts go on in memory
                print(f"Who used what couldn't be kept: {type(e).__name__}", flush=True)

    def save(self, now=False):
        with self.lock:
            if not self.changed and not now:
                return
            first = (self.now().astimezone(TBILISI).date() - timedelta(days=KEPT)).isoformat()
            self.days = {day: used for day, used in self.days.items() if day > first}
            self.path.parent.mkdir(parents=True, exist_ok=True)
            part = self.path.with_suffix(".part")
            part.write_text(json.dumps({"blocked": sorted(self.blocked), "seen": self.seen, "days": self.days},
                                       ensure_ascii=False, indent=1), encoding="utf-8")
            part.replace(self.path)
            self.changed = False
