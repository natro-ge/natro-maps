"""Places from OpenStreetMap, in the file scripts/build_data.py makes."""
import math
import os
import re
import sqlite3
import unicodedata
from collections import defaultdict
from dataclasses import dataclass
from pathlib import Path

from natro_navigation.errors import TrafficError
from natro_navigation.query import Kind, Point

DEFAULT_PATH = Path(__file__).parent.parent / "data" / "places.db"
# When a name fits several places, the kind more likely meant comes first.
LIKELY = {"airport": -1, "area": 0, "metro": 1, "street": 3}
CENTRE = (41.697, 44.799)  # Freedom Square
AIRPORT = {"airport", "აეროპორტი"}
# Streets off a street, which nobody means when they only say its name.
SMALL = {"lane", "dead", "exit", "ln", "შესახვევი", "ჩიხი", "გასასვლელი"}
NUMBER = re.compile(r"\d+[\w/]*")
GEORGIAN_LETTERS = str.maketrans("აბგდ", "abgd")  # after a house number
ACROSS = math.cos(math.radians(41.7))
SAME_AREA = 0.03  # degrees
TOWN = 0.12  # the same: about 10 km
CELL = 0.005  # degrees: the squares places are looked for in by where they are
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
    def __init__(self, places, addresses=()):
        """addresses: (number, the street's Georgian name, its English one or "", lat, lng)."""
        self.all = list(places)
        # Made ready once: there are 20,000, looked through at every letter typed.
        self.names = [[plain(name) for name in (place.name, place.name_ka, place.name_en) if name] for place in self.all]
        self.categories = sorted({place.category for place in self.all} - {"area", "street", "landmark", "airport"})
        self.by_id = {place.id: place for place in self.all}
        self.houses, self.house_words = defaultdict(list), {}
        self.squares, self.house_squares = defaultdict(list), defaultdict(list)
        for place in self.all:
            if place.category != "street":  # a street is known by its middle only, which says nothing of where it goes
                self.squares[_square(place.lat, place.lng)].append(place)
        for house in addresses:
            self.houses[house[1], house[2]].append(house)
            self.house_squares[_square(house[3], house[4])].append(house)
        for street in self.houses:
            self.house_words[street] = [plain(name).split() for name in street if name]

    @classmethod
    def load(cls, path=None):
        path = Path(path or os.environ.get("NATRO_NAVIGATION_PLACES") or DEFAULT_PATH)
        if not path.exists():
            raise TrafficError(f"No places file at {path}: run scripts/build_data.py first.")
        db = sqlite3.connect(f"{path.resolve().as_uri()}?mode=ro", uri=True)
        try:
            found = [Place(*row) for row in db.execute(
                "SELECT id, category, name, lat, lng, grp, name_ka, name_en, brand, line, hours FROM places")]
            has = db.execute("SELECT 1 FROM sqlite_master WHERE name = 'addresses'").fetchone()
            return cls(found, db.execute("SELECT number, street, street_en, lat, lng FROM addresses") if has else ())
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
            # An area is often mapped twice, as a spot and as an outline.
            twin = place.category == "area" and any(one.name == place.name and math.dist(
                (one.lat, one.lng), (place.lat, place.lng)) < SAME_AREA for one in found.values())
            if not twin:
                found.setdefault(place.group, place)
            if len(found) == most:
                break
        found = list(found.values())
        return found + self._addresses(text, most - len(found), near)

    def _addresses(self, text, most, near):
        """Houses: a number and a part of the street's name, in either order."""
        numbers = NUMBER.findall(text.casefold())
        words = [word for word in plain(text).split() if not word[0].isdigit() and len(word) > 1]
        if most <= 0 or not numbers or not words:
            return []
        wanted = _number(numbers[-1])
        scored = []
        for street, names in self.house_words.items():
            if not any(all(any(own.startswith(word) for own in name) for word in words) for name in names):
                continue
            small = any(own in SMALL for name in names for own in name) and not SMALL & set(words)
            for house in self.houses[street]:
                fits = [_number(one) for one in re.split(r"[;,]", house[0])]
                if wanted in fits or any(one.startswith(wanted) for one in fits):
                    away = math.dist((house[3], house[4]), near)
                    # Within a town the longer street is meant sooner than the nearer one.
                    scored.append((wanted not in fits, small, away > TOWN, -len(self.houses[street]), away, house))
        found = {}
        for *_, house in sorted(scored, key=lambda one: one[:5]):
            found.setdefault((*house[:2], round(house[3], 2), round(house[4], 2)), _house(house))  # one for about a km
        return list(found.values())[:most]

    def inside(self, category, south, west, north, east, most=100):
        """Those of a kind in a part of the map, from its middle outwards, one for each group."""
        middle, found = ((south + north) / 2, (west + east) / 2), {}
        for place in sorted((place for place in self.all if place.category == category and south <= place.lat <= north
                             and west <= place.lng <= east), key=lambda place: math.dist((place.lat, place.lng), middle)):
            found.setdefault(place.group, place)
        return list(found.values())[:most]

    def near(self, lat, lng, metres, houses=False):
        """[(metres, place)] around a point, nearest first."""
        across, up = _square(lat, lng)
        reach = math.ceil(metres / (CELL * 111320 * ACROSS))
        squares = self.house_squares if houses else self.squares
        found = []
        for a in range(across - reach, across + reach + 1):
            for b in range(up - reach, up + reach + 1):
                for one in squares.get((a, b), ()):
                    at = one[3:5] if houses else (one.lat, one.lng)
                    away = math.hypot(at[0] - lat, (at[1] - lng) * ACROSS) * 111320
                    if away <= metres:
                        found.append((away, one))
        found.sort(key=lambda one: one[0])
        return [(away, _house(one)) for away, one in found] if houses else found

    def area(self, lat, lng):
        """The part of town a point is in, or "": the nearest one's name."""
        around = [(away, place) for away, place in self.near(lat, lng, 3000) if place.category == "area"]
        return around[0][1].name if around else ""


def _square(lat, lng):
    return int(lat // CELL), int(lng // CELL)


def _number(text):
    return text.strip().casefold().translate(GEORGIAN_LETTERS)


def _house(house):
    number, street, english, lat, lng = house
    spot = f"{lat:.6f},{lng:.6f}"
    english = english or (street if street.isascii() else "")
    return Place(f"a{spot}", "address", f"{number} {english}" if english else f"{street} {number}", lat, lng, spot,
                 f"{street} {number}", f"{number} {english}" if english else "")


def _has(place, text):
    return any(plain(text) in plain(name) for name in (place.name, place.name_ka, place.name_en, place.brand))


def plain(text):
    """For comparing: no case, accents, punctuation or doubled spaces, and street words in full."""
    bare = "".join(c for c in unicodedata.normalize("NFKD", text) if not unicodedata.combining(c))
    return " ".join(FULL.get(word, word) for word in re.findall(r"[^\W_]+", bare.casefold()))
