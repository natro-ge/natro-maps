"""Live and expected traffic, asked for the finalists only.

Mapbox's terms (2.10.1) forbid storing its results: they are shown and forgotten. Nothing here writes to disk or logs,
and nothing should be added that does."""
import logging
import os
from bisect import bisect_left
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from itertools import accumulate
from typing import Protocol

import httpx

from natro_navigation.engine import unpack
from natro_navigation.errors import Unavailable

# httpx logs each address it asks for, and Mapbox's hold the token and the trip.
logging.getLogger("httpx").setLevel(logging.WARNING)


# How much of its speed a road has lost, when Mapbox gives only a word for it.
LOST = {"moderate": 0.5, "heavy": 0.7, "severe": 0.85}


@dataclass(frozen=True)
class Step:
    """Something to do at the wheel. start: which place on the line it's at. street, words: as Mapbox has them, so
    mostly in Georgian."""
    leg: int
    start: int
    street: str
    words: str
    seconds: float
    metres: float


@dataclass(frozen=True)
class Live:
    seconds: float
    # What the same road usually takes at this time; None when the provider doesn't say.
    typical: float | None
    legs: tuple[float, ...]
    # For drawing it: (lng, lat) all the way, and how jammed each piece between two of them is ("low" to "severe").
    line: tuple[tuple[float, float], ...] = ()
    jams: tuple[str, ...] = ()
    # For the same pieces: how long each is, and the seconds its jam costs.
    metres: tuple[float, ...] = ()
    lost: tuple[float, ...] = ()
    steps: tuple[Step, ...] = ()


class Provider(Protocol):
    def route(self, points, depart_at: datetime | None = None, arrive_by: datetime | None = None) -> Live | None:
        """Driving through the points in order; None where there's no way."""


class Mapbox:
    """https://docs.mapbox.com/api/navigation/directions/"""
    URL = "https://api.mapbox.com/directions/v5/mapbox"

    def __init__(self, token, client=None, draw=False):
        self.token, self.draw = token, draw
        self.client = client or httpx.Client(timeout=15)

    @classmethod
    def from_env(cls, draw=False):
        token = os.environ.get("MAPBOX_TOKEN")
        return cls(token, draw=draw) if token else None

    def route(self, points, depart_at=None, arrive_by=None):
        return next(iter(self._ask(points, depart_at, arrive_by)), None)

    def roads(self, points, depart_at=None, arrive_by=None):
        """The same trip by different roads, up to three, the one Mapbox would take first."""
        return self._ask(points, depart_at, arrive_by, alternatives="true")

    def road(self, points, by, depart_at=None, arrive_by=None):
        """The trip by a road of one's own choosing. by: [(how many of the points come first, a Point to pass)], in
        order. Nobody stops at those."""
        spots = [(n, 0, point) for n, point in enumerate(points)] + [(n - 1, 1, point) for n, point in by]
        spots.sort(key=lambda one: one[:2])
        real = ";".join(str(n) for n, (_, passed, _) in enumerate(spots) if not passed)
        return next(iter(self._ask([point for *_, point in spots], depart_at, arrive_by, waypoints=real)), None)

    def time(self, points, depart_at=None):
        """Only how long it takes, for when many are asked for at once."""
        return next(iter(self._ask(points, depart_at, None, draw=False)), None)

    def _ask(self, points, depart_at, arrive_by, draw=None, **more):
        draw = self.draw if draw is None else draw
        # Only the profile without live traffic takes an arrival time: it goes by what past traffic predicts.
        profile = "driving" if arrive_by else "driving-traffic"
        params = {"access_token": self.token, "overview": "false", **more}
        if draw:
            params |= {"overview": "full", "geometries": "polyline6", "steps": "true", "language": "en",
                       "annotations": "congestion,congestion_numeric,duration,distance"}
        if arrive_by:
            params["arrive_by"] = _iso(arrive_by)
        elif depart_at and depart_at > datetime.now(timezone.utc) + timedelta(minutes=1):
            params["depart_at"] = _iso(depart_at)
        path = ";".join(f"{p.lng:.6f},{p.lat:.6f}" for p in points)
        # "from None" throughout: httpx's errors carry the address, token included.
        try:
            answer = self.client.get(f"{self.URL}/{profile}/{path}", params=params)
        except httpx.TransportError:
            raise Unavailable("Mapbox isn't answering.") from None
        try:
            body = answer.json()
        except ValueError:
            body = {}
        if body.get("code") in ("NoRoute", "NoSegment"):
            return []
        if answer.status_code != 200 or not body.get("routes"):
            raise Unavailable(f"Mapbox refused ({answer.status_code}): {body.get('message', 'no reason given')}")
        return [_live(route) for route in body["routes"]]


def _live(route):
    whole = route["duration"], route.get("duration_typical"), tuple(leg["duration"] for leg in route["legs"])
    line = tuple(unpack(route.get("geometry") or ""))
    said = [leg.get("annotation") or {} for leg in route["legs"]]
    jams, numbers, seconds, metres = ([one for leg in said for one in leg.get(name) or ()]
                                      for name in ("congestion", "congestion_numeric", "duration", "distance"))
    if not line or not len(jams) == len(metres) == len(seconds) == len(line) - 1:
        return Live(*whole, line)
    if len(numbers) != len(jams):
        numbers = [None] * len(jams)
    # The number is the share of the speed on an empty road that's gone, so that share of the time is the jam's.
    lost = tuple(time * (LOST[jam] if share is None else share / 100) if jam in LOST else 0.0
                 for jam, share, time in zip(jams, numbers, seconds))
    return Live(*whole, line, tuple(jams), tuple(metres), lost, tuple(_steps(route, metres)))


def _steps(route, metres):
    """Without the arrivals: what's at the end of a leg is known better here."""
    so_far, gone = [0.0, *accumulate(metres)], 0.0
    for n, leg in enumerate(route["legs"]):
        for step in leg.get("steps") or ():
            if step["maneuver"]["type"] != "arrive":
                at = bisect_left(so_far, gone - 1)
                yield Step(n, min(at, len(metres)), step.get("name") or step.get("ref") or "",
                           step["maneuver"].get("instruction", ""),
                           step["duration"], step["distance"])
            gone += step["distance"]


def _iso(moment):
    return moment.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
