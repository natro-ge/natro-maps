"""The buses of Rustavi and Tbilisi as Natro asks for them (docs/CONNECT.md): the next ones by a place or at a stop, and where a line's
buses are now. The page has a map and lists for that; this is the same in a few words."""
import math
from datetime import datetime, timedelta

from pydantic import Field

from natro_navigation.ask import COORDINATES, Given, point
from natro_navigation.buses import GONE, RUSTAVI, TBILISI_CITY, order
from natro_navigation.days import TBILISI
from natro_navigation.errors import TrafficError, Unavailable
from natro_navigation.query import Point
from natro_navigation.track import flat

NEAR = 700  # metres to a stop, as the crow flies
MOST = 4  # stops told of: each is a question to the city's server, which is asked once a second at most
NAMED = {word: city for city, words in ((RUSTAVI, ("rustavi", "რუსთავი", "რუსთავის")),
                                        (TBILISI_CITY, ("tbilisi", "თბილისი", "თბილისის"))) for word in words}
CHOICES = 40


class AskedBuses(Given):
    near: str | Point | None = None
    line: str = Field("", max_length=20)


def told(buses, places, asked):
    """The answer as the contract has it. Only ever add to it. buses: cities.Cities, one city's buses.Buses, or None
    without a key."""
    if not buses:
        raise Unavailable("Buses are switched off here: there's no RUSTAVI_BUS_KEY or TBILISI_BUS_KEY.")
    if not asked.near and not asked.line.strip():
        raise TrafficError("Say a place, a stop or a bus's number.")
    cities = getattr(buses, "all", (buses,))
    twins = buses.twins() if len(cities) > 1 else {}
    found = asked.line.strip() and lines_of(cities, asked.line)
    # Both cities may have that number: the one that stops nearer is meant, or else Rustavi's.
    looks = [(whose, line, *around(cities, twins, places, asked.near, line)) for whose, line in found] if found and asked.near \
        else [(None, None, *around(cities, twins, places, asked.near, None))] if asked.near else \
        [(whose, line, None, [], 0) for whose, line in found]
    whose, line, near, stops, more = min(looks, key=lambda look: look[3][0][1] or 0 if look[3] else math.inf)
    day, _ = (whose or cities[0]).today()
    midnight = datetime(day.year, day.month, day.day, tzinfo=TBILISI)

    def clock(minute):
        return None if minute is None else (midnight + timedelta(minutes=minute)).isoformat(timespec="minutes")

    answer = {"near": near, "line": line.number if line else None, "city": whose.city.name if whose else None,
              "also_in": [one.city.name for one, _ in found if one is not whose] if found else [],
              "stops": [], "more_stops": more, "directions": [], "buses": None, "timetable_from": None}
    for id, metres in stops:
        one = buses.stop(id, line.id if line else None)
        answer["stops"].append({
            "name": one["name"], "lat": one["lat"], "lng": one["lng"], "metres": metres, "lines": one["lines"],
            "next": [{"line": bus["number"], "to": bus["to"], "town": bus["town"], "minutes": bus["minutes"],
                      "at": clock(bus["at"]), "live": bus["live"], "last": bus["last"]} for bus in one["next"]],
            "first_tomorrow": clock(one["tomorrow"] and one["tomorrow"] + 24 * 60)})
        answer["timetable_from"] = answer["timetable_from"] or one["old"]
    if line:
        up_close = whose.line(line.id)
        answer["timetable_from"] = up_close["old"]
        answer["directions"] = [{"to": one["to"], "town": one["town"], "first": clock(one["first"]),
                                 "last": clock(one["last"]), "every": one["every"]} for one in up_close["directions"]]
        answer["buses"] = where(whose, line, up_close["directions"], {id for id, _ in stops})
    return answer


def lines_of(cities, text):
    """[(the city's buses, its line)] with that number. "5 Tbilisi" is Tbilisi's only."""
    words = text.split()
    named = {NAMED[word.lower()] for word in words if word.lower() in NAMED}
    asked = [one for one in cities if not named or one.city in named]
    number = " ".join(word for word in words if word.lower() not in NAMED)
    found = [(one, one.guide.lines[line["id"]]) for one in asked for line in one.find(number)["lines"]]
    if not found:
        known = sorted({one.number for city in asked for one in city.guide.lines.values() if one.patterns}, key=order)
        if len(known) > CHOICES:
            known = [one for one in known if one[0] == number[:1]][:CHOICES]
        raise TrafficError(f"{' and '.join(one.city.name for one in asked) or 'This page'} has no bus \"{number}\".", known)
    if not any(line.patterns for _, line in found):
        raise TrafficError(f"The city's server has no stops or times for bus {found[0][1].number}.")
    return [(whose, line) for whose, line in found if line.patterns]


def around(cities, twins, places, near, line):
    """twins: {a stop: the same pole in the other city's words}, which is told of once.

    Gives (what the place was taken for, [(a stop's id, metres to it)], how many more stops have that name)"""
    def leaving(city, id):
        """The lines, each with its direction, that one can get on there."""
        return {(one.id, pattern.id) for one, pattern, _ in city.guide.boarding(id) if not line or one is line}

    if isinstance(near, str) and not COORDINATES.fullmatch(near):
        named = [one for city in cities for one in city.find(near[:100], len(city.guide.stops))["stops"]
                 if leaving(city, one["id"])]
        ids = [one["id"] for one in named]
        named = [one for n, one in enumerate(named) if twins.get(one["id"]) not in ids[:n]]
        if named:
            return named[0]["name"], [(one["id"], None) for one in named[:MOST]], len(named[MOST:])
    here = point(places, near)
    x, y = flat(here.lng, here.lat)
    away = []
    for city in cities:
        for id in city.guide.at:
            across, up = flat(city.guide.stops[id]["lng"], city.guide.stops[id]["lat"])
            away.append((((across - x) ** 2 + (up - y) ** 2) ** 0.5, id, city))
    # The nearest stop of each line and direction. None is near: the nearest of all.
    found, have = [], set()
    for metres, id, city in sorted(away, key=lambda one: one[:2]):
        if len(found) == MOST or found and metres > NEAR:
            break
        if twins.get(id) not in {one for one, _ in found} and not leaving(city, id) <= have:
            have |= leaving(city, id)
            found.append((id, round(metres)))
    return here.name, found, 0


def where(buses, line, directions, stops):
    """The line's buses, or None when the city's server doesn't say."""
    said = buses.live(line.id)["lines"][line.id]
    if said["age"] is None or said["age"] > GONE:
        return None
    patterns, found = {one.id: one for one in line.patterns}, []
    ends = {one["id"]: {"to": one["to"], "town": one["town"]} for one in directions}
    for bus in said["buses"]:
        calls, next = patterns[bus["pattern"]].stops, bus["next"]
        ahead = [n - next for n, id in enumerate(calls) if id in stops and n >= next] if next is not None else []
        found.append({**ends[bus["pattern"]], "lat": bus["lat"], "lng": bus["lng"],
                      "next_stop": None if next is None else buses.guide.stops[calls[next]]["name"],
                      "stops_away": min(ahead, default=None), "standing_minutes": bus["still"] // 60})
    return sorted(found, key=lambda one: (one["stops_away"] is None, one["stops_away"] or 0))
