"""Live and expected traffic, asked for the finalists only.

Mapbox's terms (2.10.1) forbid storing its results: they are shown and forgotten. Nothing here writes to disk or logs,
and nothing should be added that does."""
import logging
import os
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Protocol

import httpx

from natro_navigation.errors import Unavailable

# httpx logs each address it asks for, and Mapbox's hold the token and the trip.
logging.getLogger("httpx").setLevel(logging.WARNING)


@dataclass(frozen=True)
class Live:
    seconds: float
    # What the same road usually takes at this time; None when the provider doesn't say.
    typical: float | None
    legs: tuple[float, ...]
    # For drawing it: (lng, lat) all the way, and how jammed each piece between two of them is ("low" to "severe").
    line: tuple[tuple[float, float], ...] = ()
    jams: tuple[str, ...] = ()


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

    def _ask(self, points, depart_at, arrive_by, **more):
        # Only the profile without live traffic takes an arrival time: it goes by what past traffic predicts.
        profile = "driving" if arrive_by else "driving-traffic"
        params = {"access_token": self.token, "overview": "false", **more}
        if self.draw:
            params |= {"overview": "full", "geometries": "geojson", "annotations": "congestion"}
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
        return [self._live(route) for route in body["routes"]]

    def _live(self, route):
        line = tuple(map(tuple, route.get("geometry", {}).get("coordinates", ()))) if self.draw else ()
        jams = tuple(jam for leg in route["legs"] for jam in (leg.get("annotation") or {}).get("congestion") or ())
        return Live(route["duration"], route.get("duration_typical"), tuple(leg["duration"] for leg in route["legs"]),
                    line, jams if len(jams) == len(line) - 1 else ())


def _iso(moment):
    return moment.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
