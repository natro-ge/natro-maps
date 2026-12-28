"""Rustavi's buses as Natro asks for them (docs/CONNECT.md): the next ones by a place or at a stop, and where a line's
buses are now. The page has a map and lists for that; this is the same in a few words."""
from datetime import datetime, timedelta

from pydantic import Field

from natro_navigation.ask import COORDINATES, Given, point
from natro_navigation.buses import GONE, order
from natro_navigation.days import TBILISI
from natro_navigation.errors import TrafficError, Unavailable
from natro_navigation.query import Point
from natro_navigation.track import flat

NEAR = 700  # metres to a stop, as the crow flies
MOST = 4  # stops told of: each is a question to the city's server, which is asked once a second at most


class AskedBuses(Given):
    near: str | Point | None = None
    line: str = Field("", max_length=20)


def told(buses, places, asked):
    """The answer as the contract has it. Only ever add to it. buses: buses.Buses, or None without its key."""
    if not buses:
        raise Unavailable("Rustavi's buses are switched off here: there's no RUSTAVI_BUS_KEY.")
    if not asked.near and not asked.line.strip():
        raise TrafficError("Say a place, a stop or a bus's number.")
    line, (day, _) = asked.line.strip() and line_of(buses, asked.line), buses.today()
    midnight = datetime(day.year, day.month, day.day, tzinfo=TBILISI)

    def clock(minute):
        return None if minute is None else (midnight + timedelta(minutes=minute)).isoformat(timespec="minutes")

    near, stops, more = around(buses, places, asked.near, line) if asked.near else (None, [], 0)
    answer = {"near": near, "line": line.number if line else None, "stops": [], "more_stops": more,
              "directions": [], "buses": None, "timetable_from": None}
    for id, metres in stops:
        one = buses.stop(id, line.id if line else None)
        answer["stops"].append({
            "name": one["name"], "lat": one["lat"], "lng": one["lng"], "metres": metres, "lines": one["lines"],
            "next": [{"line": bus["number"], "to": bus["to"], "town": bus["town"], "minutes": bus["minutes"],
                      "at": clock(bus["at"]), "live": bus["live"], "last": bus["last"]} for bus in one["next"]],
            "first_tomorrow": clock(one["tomorrow"] and one["tomorrow"] + 24 * 60)})
        answer["timetable_from"] = answer["timetable_from"] or one["old"]
    if line:
        up_close = buses.line(line.id)
        answer["timetable_from"] = up_close["old"]
        answer["directions"] = [{"to": one["to"], "town": one["town"], "first": clock(one["first"]),
                                 "last": clock(one["last"]), "every": one["every"]} for one in up_close["directions"]]
        answer["buses"] = where(buses, line, up_close["directions"], {id for id, _ in stops})
    return answer


def line_of(buses, text):
    found = buses.find(text)["lines"]
    if not found:
        known = sorted((one.number for one in buses.guide.lines.values() if one.patterns), key=order)
        raise TrafficError(f"Rustavi has no bus \"{text.strip()}\". Tbilisi's own buses have no times here.", known)
    line = buses.guide.lines[found[0]["id"]]
    if not line.patterns:
        raise TrafficError(f"The city's server has no stops or times for bus {line.number}.")
    return line


def around(buses, places, near, line):
    """(what the place was taken for, [(a stop's id, metres to it)], how many more stops have that name)"""
    guide = buses.guide

    def leaving(id):
        """The lines, each with its direction, that one can get on there."""
        return {(one.id, pattern.id) for one, pattern, _ in guide.boarding(id) if not line or one is line}

    if isinstance(near, str) and not COORDINATES.fullmatch(near):
        named = [one for one in buses.find(near[:100], len(guide.stops))["stops"] if leaving(one["id"])]
        if named:
            return named[0]["name"], [(one["id"], None) for one in named[:MOST]], len(named[MOST:])
    here = point(places, near)
    x, y = flat(here.lng, here.lat)
    away = []
    for id in guide.at:
        across, up = flat(guide.stops[id]["lng"], guide.stops[id]["lat"])
        away.append((((across - x) ** 2 + (up - y) ** 2) ** 0.5, id))
    # The nearest stop of each line and direction. None is near: the nearest of all.
    found, have = [], set()
    for metres, id in sorted(away):
        if len(found) == MOST or found and metres > NEAR:
            break
        if not leaving(id) <= have:
            have |= leaving(id)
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
