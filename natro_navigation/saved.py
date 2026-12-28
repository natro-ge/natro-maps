"""Places and trips each person saved, on this computer's disk. Only the names and spots they were given: never a time
or anything else of Mapbox's."""
import json
import os
import secrets
import threading
from pathlib import Path
from typing import Literal

from pydantic import Field

from natro_navigation import ask
from natro_navigation.errors import TrafficError

DEFAULT_PATH = Path(__file__).parent.parent / "data" / "private" / "saved.json"
MOST = 200  # for each person


class NewPlace(ask.Given):
    """label: home and work are one each, so a new one takes the old one's place."""
    label: Literal["home", "work", "place"] = "place"
    name: str = Field(min_length=1, max_length=200)
    kind: str = Field("", max_length=40)
    lat: float = Field(ge=-90, le=90)
    lng: float = Field(ge=-180, le=180)


class NewTrip(ask.Given):
    """origin: none for wherever the person is then."""
    name: str = Field(min_length=1, max_length=200)
    origin: ask.Point | None = None
    destination: ask.Point
    stops: list[ask.AskedStop] = Field([], max_length=ask.MOST_STOPS)
    order: Literal["any", "fixed"] = "any"
    max_extra_minutes: float | None = Field(None, ge=0, le=240)


class Saved:
    def __init__(self, path=None):
        self.path = Path(path or os.environ.get("NATRO_NAVIGATION_SAVED") or DEFAULT_PATH)
        self.lock = threading.RLock()
        self.all = json.loads(self.path.read_text(encoding="utf-8")) if self.path.exists() else {}

    def of(self, person):
        mine = self.all.get(person, {})
        return {"places": mine.get("places", []), "trips": mine.get("trips", [])}

    def add_place(self, person, new):
        with self.lock:
            mine = self.of(person)
            same = [one for one in mine["places"] if (one["label"] == new.label if new.label != "place" else
                    one["label"] == "place" and (one["lat"], one["lng"]) == (new.lat, new.lng))]
            return self._keep(person, mine, "places", same, new)

    def add_trip(self, person, new):
        with self.lock:
            mine, trip = self.of(person), new.model_dump(mode="json")
            same = [one for one in mine["trips"] if {**one, "id": 0, "name": 0} == {**trip, "id": 0, "name": 0}]
            return self._keep(person, mine, "trips", same, new)

    def remove(self, person, id):
        with self.lock:
            mine = self.of(person)
            left = {kind: [one for one in found if one["id"] != id] for kind, found in mine.items()}
            if left == mine:
                raise TrafficError("That isn't saved any more.")
            self._write(person, left)
            return left

    def _keep(self, person, mine, kind, same, new):
        others = [one for one in mine[kind] if one not in same]
        if sum(map(len, mine.values())) - len(same) >= MOST:
            raise TrafficError(f"{MOST} saved places and trips is the most. Remove one first.")
        one = {"id": same[0]["id"] if same else secrets.token_hex(4), **new.model_dump(mode="json")}
        self._write(person, {**mine, kind: [*others, one]})
        return self.of(person)

    def _write(self, person, mine):
        everyone = {**self.all, person: mine}
        self.path.parent.mkdir(parents=True, exist_ok=True)
        part = self.path.with_suffix(".part")
        part.write_text(json.dumps(everyone, ensure_ascii=False, indent=1), encoding="utf-8")
        part.replace(self.path)
        self.all = everyone
