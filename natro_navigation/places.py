"""Places from OpenStreetMap, in the file scripts/build_data.py makes."""
import math
import os
import re
import sqlite3
import unicodedata
from dataclasses import dataclass
from pathlib import Path

from natro_navigation.errors import TrafficError
from natro_navigation.query import Kind, Point

DEFAULT_PATH = Path(__file__).parent.parent / "data" / "places.db"
# When a name fits several places, the kind more likely meant comes first.
LIKELY = {"airport": -1, "area": 0, "metro": 1, "street": 3}
CENTRE = (41.697, 44.799)  # Freedom Square
AIRPORT = {"airport", "აეროპორტი"}
FULL = {"ave": "avenue", "st": "street", "str": "street", "rd": "road", "ln": "lane", "sq": "square"}


@dataclass(frozen=True)
class Place:
    id: str
    category: str
    name: str
    lat: float
    lng: float
    # Places that are one to a person: the entrances of a station.
    group: str
    name_ka: str = ""
    name_en: str = ""
    brand: str = ""
    line: str = ""
    hours: str = ""  # OSM's opening_hours; "" when unknown, which is most of them


class Places:
    def __init__(self, places):
        self.all = list(places)
        # Made ready once: there are 20,000, looked through at every letter typed.
        self.names = [[plain(name) for name in (place.name, place.name_ka, place.name_en) if name] for place in self.all]
        self.categories = sorted({place.category for place in self.all} - {"area", "street", "landmark", "airport"})

    @classmethod
    def load(cls, path=None):
        path = Path(path or os.environ.get("NATRO_NAVIGATION_PLACES") or DEFAULT_PATH)
        if not path.exists():
            raise TrafficError(f"No places file at {path}: run scripts/build_data.py first.")
        db = sqlite3.connect(f"{path.resolve().as_uri()}?mode=ro", uri=True)
        try:
            return cls(Place(*row) for row in db.execute(
                "SELECT id, category, name, lat, lng, grp, name_ka, name_en, brand, line, hours FROM places"))
        finally:
            db.close()

    def candidates(self, stop):
        """Every place that would do for a stop."""
        found = {}
        for choice in stop.any_of:
            for place in self._of(choice):
                found[place.id] = place
        return list(found.values())

    def _of(self, choice):
        if isinstance(choice, Point):
            spot = f"{choice.lat:.6f},{choice.lng:.6f}"
            return [Place(spot, "point", choice.name or spot, choice.lat, choice.lng, spot)]
        return self._kind(choice)

    def _kind(self, kind: Kind):
        if kind.category not in self.categories:
            raise TrafficError(f"I don't know the kind of place \"{kind.category}\".", self.categories)
        found = [place for place in self.all if place.category == kind.category
                 and (not kind.name or _has(place, kind.name))
                 and (not kind.line or plain(kind.line) in plain(place.line))]
        if not found:
            wanted = " ".join(filter(None, (kind.name, kind.line, kind.category)))
            raise TrafficError(f"I found no {wanted} in Tbilisi or Rustavi.")
        return found

    def find(self, text, most=5, near=CENTRE):
        """Places by name, best first, one for each group. near: (lat, lng), for names that several places have."""
        wanted, scored = plain(text), []
        words = set(wanted.split())
        if not words:
            return []
        for place, names in zip(self.all, self.names):
            whole = any(words <= set(name.split()) for name in names)
            # A street is known by a part of its name ("Kostava St" is Merab Kostava Street), and so is an airport.
            if wanted in names or whole and (place.category == "street" or
                                             place.category == "airport" and words & AIRPORT):
                fit = 0
            elif any(name.startswith(wanted) for name in names):
                fit = 1
            elif whole or any(wanted in name for name in names):
                fit = 2
            else:
                continue
            away = math.dist((place.lat, place.lng), near)
            scored.append((fit, LIKELY.get(place.category, 2), away, place.id, place))
        found = {}
        for *_, place in sorted(scored, key=lambda one: one[:4]):
            found.setdefault(place.group, place)
        return list(found.values())[:most]


def _has(place, text):
    return any(plain(text) in plain(name) for name in (place.name, place.name_ka, place.name_en, place.brand))


def plain(text):
    """For comparing: no case, accents, punctuation or doubled spaces, and street words in full."""
    bare = "".join(c for c in unicodedata.normalize("NFKD", text) if not unicodedata.combining(c))
    return " ".join(FULL.get(word, word) for word in re.findall(r"[^\W_]+", bare.casefold()))
