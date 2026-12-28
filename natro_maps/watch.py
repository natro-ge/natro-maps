"""Saved commutes, and a heads-up before one that's worse than usual.

What's compared comes in one answer from Mapbox: the time now and the usual time. Its terms forbid keeping either, so
the commutes are on disk and the heads-ups are only in memory, until it's time to have left. Each heads-up has a line
fit to be kept by whoever shows it (it says no time of Mapbox's, only the limit the person set), and the detail with
the minutes, which must not be.
"""
import json
import os
import secrets
import threading
from datetime import datetime, timedelta
from pathlib import Path
from typing import Literal

from pydantic import Field

from natro_maps import ask, days
from natro_maps.errors import TrafficError, Unavailable

DEFAULT_PATH = Path(__file__).parent.parent / "data" / "private" / "commutes.json"
MOST = 20  # for each person
AHEAD = timedelta(minutes=40)  # how long before leaving it starts looking
AGAIN = timedelta(minutes=12)  # and how often from then on
AFTER_FAILING = timedelta(minutes=3)
WEEK = ("mon", "tue", "wed", "thu", "fri", "sat", "sun")
Day = Literal["mon", "tue", "wed", "thu", "fri", "sat", "sun"]


class NewCommute(ask.Given):
    """at: the time to leave, or to be there (at_is). days: "working" is Monday to Friday without holidays."""
    name: str = Field("", max_length=60)
    origin: str | ask.Point
    destination: str | ask.Point
    stops: list[ask.AskedStop] = Field([], max_length=ask.MOST_STOPS)
    order: Literal["any", "fixed"] = "any"
    at: str = Field(pattern=r"^([01]\d|2[0-3]):[0-5]\d$")
    at_is: Literal["leave", "arrive"] = "arrive"
    days: Literal["working"] | list[Day] = "working"
    worse_by_minutes: int = Field(10, ge=1, le=120)


class Commute(NewCommute):
    id: str
    person: str
    on: bool = True

    def goes_on(self, day):
        return days.kind(day) == "working" if self.days == "working" else WEEK[day.weekday()] in self.days

    def moment(self, day):
        hour, minute = map(int, self.at.split(":"))
        return datetime(day.year, day.month, day.day, hour, minute, tzinfo=days.TBILISI)


class Commutes:
    """On disk, as JSON: a handful of them."""

    def __init__(self, path=None):
        self.path = Path(path or os.environ.get("NATRO_MAPS_COMMUTES") or DEFAULT_PATH)
        self.lock = threading.RLock()
        self.all = [Commute(**one) for one in json.loads(self.path.read_text(encoding="utf-8"))] \
            if self.path.exists() else []

    def of(self, person):
        return [one for one in self.all if one.person == person]

    def get(self, person, id):
        found = next((one for one in self.of(person) if one.id == id), None)
        if not found:
            raise TrafficError("There's no such commute.", [f"{one.id}: {one.name}" for one in self.of(person)])
        return found

    def add(self, person, new, places):
        """Its places are looked up now, so a wrong one is heard of now."""
        with self.lock:
            if len(self.of(person)) >= MOST:
                raise TrafficError(f"{MOST} commutes is the most. Remove one first.")
            origin, destination = ask.point(places, new.origin), ask.point(places, new.destination)
            query = ask.query(places, ask.Asked(origin=origin, destination=destination, stops=new.stops))
            for stop in query.stops:
                places.candidates(stop)
            stops = [ask.AskedStop(any_of=[ask.Named(place=one) if isinstance(one, ask.Point) else one
                                           for one in stop.any_of], stay_minutes=stop.stay_minutes)
                     for stop in query.stops]
            one = Commute(**new.model_dump(exclude={"origin", "destination", "stops", "name"}), origin=origin,
                          destination=destination, stops=stops, person=person, id=secrets.token_hex(4),
                          name=new.name.strip() or f"{origin.name} to {destination.name}"[:60])
            self._save([*self.all, one])
            return one

    def remove(self, person, id):
        with self.lock:
            gone = self.get(person, id)
            self._save([one for one in self.all if one is not gone])

    def turn(self, person, id, on):
        with self.lock:
            old = self.get(person, id)
            new = old.model_copy(update={"on": on})
            self._save([new if one is old else one for one in self.all])
            return new

    def _save(self, commutes):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        part = self.path.with_suffix(".part")
        part.write_text(json.dumps([one.model_dump(mode="json") for one in commutes], ensure_ascii=False, indent=1),
                        encoding="utf-8")
        part.replace(self.path)
        self.all = commutes


class Watch:
    """Looks at each commute before it's time to leave. told: the heads-ups, in memory only."""

    def __init__(self, planner, commutes, now=lambda: datetime.now(days.TBILISI), usage=None):
        self.usage, self.planner, self.commutes, self.now = usage, planner, commutes, now
        self.heads_ups, self.lock = [], threading.Lock()
        self.next, self.done = {}, {}  # by commute: when to look again; the day it was told on
        self.engine_seconds = {}

    # --- each minute

    def run(self, stop):
        """In a thread of its own, until stop (an Event) is set."""
        while not stop.wait(60):
            self.tick()

    def tick(self):
        now = self.now()
        for one in list(self.commutes.all):
            if self.usage and self.usage.is_blocked(one.person):
                continue
            if not one.on or not one.goes_on(now.date()) or self.done.get(one.id) == now.date():
                continue
            if self.next.get(one.id, now) > now:
                continue
            try:
                if not self._soon(one, now):
                    continue
                self.next[one.id] = now + AGAIN
                self._look(one, now)
            except TrafficError:  # the engine or Mapbox is down: soon again
                self.next[one.id] = now + AFTER_FAILING
            except Exception as e:  # one commute mustn't stop the others. Only the kind: the rest could be private
                self.next[one.id] = now + AGAIN
                print(f"A commute couldn't be checked: {type(e).__name__}", flush=True)

    def _soon(self, one, now):
        """Whether it's within AHEAD of leaving. For a time to be there, the engine says about when that is: its roads
        are empty, so twice its time is early enough, and Mapbox isn't asked before that."""
        moment = one.moment(now.date())
        if one.at_is == "leave":
            return moment - AHEAD <= now <= moment
        if one.id not in self.engine_seconds:
            query = self._query(one, moment, now, live=False)
            found = self.planner.engine.matrix([query.origin], [query.destination])[0][0]
            self.engine_seconds[one.id] = found or 0
        drive = timedelta(seconds=self.engine_seconds[one.id])
        stays = timedelta(minutes=sum(stop.stay_minutes for stop in one.stops))
        return moment - stays - 2 * drive - AHEAD <= now <= moment - stays - drive * 0.8

    def _query(self, one, moment, now, live=True, modes=("car",)):
        leaving = moment if one.at_is == "leave" and moment > now else None
        return ask.query(self.planner.places, ask.Asked(
            origin=one.origin, destination=one.destination, stops=one.stops, order=one.order, modes=list(modes),
            depart_at=leaving if live else None))

    def _look(self, one, now):
        moment = one.moment(now.date())
        car = self.compare(one, moment, now)
        if car is None:
            return
        leave_by = moment if one.at_is == "leave" else moment - timedelta(seconds=car["seconds"] + car["stays"])
        early = leave_by - AHEAD - now
        if early > timedelta(0):  # too soon to say; halfway there it's looked at again
            self.next[one.id] = now + max(early / 2, AGAIN / 2)
            return
        if car["late"] < one.worse_by_minutes * 60:
            return
        self._tell(one, car, leave_by, now, until=max(leave_by, now) + timedelta(minutes=15))
        self.done[one.id] = now.date()

    def compare(self, one, moment, now):
        """The drive now against the usual one, and what's quicker; None when Mapbox doesn't say what's usual."""
        planner = self.usage.planner(self.planner, one.person) if self.usage else self.planner
        found = planner.find(self._query(one, moment, now), now).car
        best = found.options[0]
        if not best.live or best.live.typical is None:
            return None
        late = best.live.seconds - best.live.typical
        quicker = None
        if late >= one.worse_by_minutes * 60 and self.planner.transit:
            try:
                ways = planner.find(self._query(one, moment, now, modes=("transit", "park_ride")), now).ways
                quicker = next((way for way in ways if way.seconds + 120 < best.seconds + found.stay_seconds), None)
            except TrafficError:
                pass
        return {"seconds": best.seconds, "usual": best.live.typical, "late": late, "stays": found.stay_seconds,
                "quicker": quicker}

    def _tell(self, one, car, leave_by, now, until):
        line = f"{one.name}: the drive is at least {one.worse_by_minutes} minutes worse than usual."
        minutes = f"{round(car['seconds'] / 60)} min now instead of {round(car['usual'] / 60)}."
        if quicker := car["quicker"]:
            line += f" {by(quicker)} is quicker."
            detail = f"{minutes} {by(quicker)}: {round(quicker.seconds / 60)} min."
        else:
            line += " Leave early if you can."
            detail = minutes
        if one.at_is == "arrive":
            detail += f" To be there by {one.at}, leave by {leave_by.astimezone(days.TBILISI):%H:%M}."
        with self.lock:
            last = self.heads_ups[-1]["id"] if self.heads_ups else 0
            self.heads_ups = [*(old for old in self.heads_ups if old["until"] > now), {
                "id": max(last + 1, int(now.timestamp() * 1000)), "kind": "traffic", "commute": one.id,
                "line": line, "detail": detail, "until": until, "person": one.person}]

    # --- what was told

    def since(self, person, cursor=0):
        """What's new for a person, and the cursor to ask with next time. Ids are times, so they go up over a
        restart too, which forgets the heads-ups."""
        now = self.now()
        with self.lock:
            fresh = [one for one in self.heads_ups if one["person"] == person and one["until"] > now]
        latest = max([cursor, *(one["id"] for one in fresh)])
        return {"events": [{**{key: one[key] for key in ("id", "kind", "commute", "line", "detail")},
                            "until": one["until"].isoformat(timespec="minutes")}
                           for one in fresh if one["id"] > cursor],
                "cursor": latest or int(now.timestamp() * 1000)}

    def now_for(self, person, id):
        """A commute looked at on request, in words."""
        one, now = self.commutes.get(person, id), self.now()
        car = self.compare(one, now, now)
        if car is None:
            raise Unavailable("There's no live traffic to compare with now.")
        late = round(car["late"] / 60)
        told = {"minutes": round(car["seconds"] / 60), "usual_minutes": round(car["usual"] / 60), "late_minutes": late,
                "worse": car["late"] >= one.worse_by_minutes * 60, "quicker": None}
        if car["quicker"]:
            told["quicker"] = {"by": by(car["quicker"]), "minutes": round(car["quicker"].seconds / 60)}
        return told


def by(way):
    """A way in a few words: "The metro and bus 309"."""
    if way.kind == "walk":
        return "Walking"
    rides = [leg for leg in way.legs if leg.ride]
    names = list(dict.fromkeys("the metro" if leg.kind == "metro" else f"bus {leg.lines[0]}" for leg in rides))
    said = " and ".join(names) or "walking"
    if way.kind == "park_ride":
        parked = next(leg for leg in way.legs if leg.kind == "park")
        said = f"parking at {parked.start.name} for {said}"
    return said[0].upper() + said[1:]
