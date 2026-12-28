"""A trip in people's words (names of places, kinds of place, local times), made into a Query."""
import re
from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from natro_navigation.days import TBILISI
from natro_navigation.errors import TrafficError
from natro_navigation.places import plain
from natro_navigation.query import MOST_STOPS, Kind, Mode, Point, Query, Stop

COORDINATES = re.compile(r"\s*(-?\d{1,2}\.\d+)\s*,\s*(-?\d{1,3}\.\d+)\s*")
# Left out of an address when the rest finds nothing with them.
STREET_WORDS = {"street", "avenue", "road", "lane", "square", "tbilisi", "georgia", "ქუჩა", "გამზირი", "თბილისი"}


class Given(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Named(Given):
    place: str | Point


class AskedStop(Given):
    any_of: list[Named | Kind] = Field(min_length=1, max_length=10)
    stay_minutes: float = Field(0, ge=0, le=24 * 60)


class Asked(Given):
    origin: str | Point
    destination: str | Point
    stops: list[AskedStop] = Field([], max_length=MOST_STOPS)
    order: Literal["any", "fixed"] = "any"
    depart_at: datetime | None = None
    arrive_by: datetime | None = None
    modes: list[Mode] = Field(["car"], min_length=1)
    max_extra_minutes: float | None = Field(None, ge=0)


def query(places, asked):
    return Query(
        origin=point(places, asked.origin), destination=point(places, asked.destination),
        stops=[Stop(any_of=[point(places, one.place) if isinstance(one, Named) else one for one in stop.any_of],
                    stay_minutes=stop.stay_minutes) for stop in asked.stops],
        order=asked.order, depart_at=local(asked.depart_at), arrive_by=local(asked.arrive_by),
        modes=tuple(dict.fromkeys(asked.modes)), max_extra_minutes=asked.max_extra_minutes)


def local(moment):
    """A time with no zone is Tbilisi's."""
    return moment.replace(tzinfo=TBILISI) if moment and moment.tzinfo is None else moment


def point(places, given):
    if isinstance(given, Point):
        return given
    if found := COORDINATES.fullmatch(given):
        return Point(lat=float(found[1]), lng=float(found[2]), name=given.strip())
    # "12 Chavchavadze Ave, Rustavi": the street nearest Rustavi's middle.
    first, comma, town = given.rpartition(",")
    around = places.find(town)[:1] if comma else []
    near = {"near": (around[0].lat, around[0].lng)} if around else {}
    matches = (places.find(given) or around and places.find(first, **near)
               or places.find(bare(first if around else given), **near)
               or places.find(bare(first if around else given, STREET_WORDS), **near))
    if not matches:
        raise TrafficError(f"I don't know a place called \"{given}\". Give the area, a street or a known place by it, "
                           "or \"lat,lng\".")
    return Point(lat=matches[0].lat, lng=matches[0].lng, name=matches[0].name)


def bare(address, without=frozenset()):
    """An address without its house number (and without these words)."""
    return " ".join(word for word in plain(address).split() if word not in without and not word[0].isdigit())
