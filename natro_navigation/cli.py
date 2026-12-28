"""Trying it from a terminal:

    uv run natro-navigation "Rustavi" "Vake" --stop metro
    uv run natro-navigation "Rustavi" "Vake" --stop "metro:line=Saburtalo" --stop "pharmacy:name=Aversi" --extra 10

A place is a name or "lat,lng". A stop is a kind of place, or a place; "a|b" is either. --by all compares the car with
metro and bus, and with parking at a metro station.
"""
import argparse
import os
import sys
from datetime import datetime, timedelta
from pathlib import Path
from urllib.parse import urlencode

from pydantic import ValidationError

from natro_navigation.ask import TBILISI, point
from natro_navigation.engine import Valhalla
from natro_navigation.errors import TrafficError
from natro_navigation.live import Mapbox
from natro_navigation.places import Places
from natro_navigation.query import Kind, Query, Stop
from natro_navigation.transit import Transit
from natro_navigation.planner import Planner


def main():
    sys.stdout.reconfigure(encoding="utf-8")
    ask = argparse.ArgumentParser(prog="natro-navigation", description="The best way there, with your stops on the way.")
    ask.add_argument("origin")
    ask.add_argument("destination")
    ask.add_argument("--stop", action="append", default=[], help="metro, pharmacy, metro:line=Saburtalo, a place, a|b")
    ask.add_argument("--fixed", action="store_true", help="keep the stops in this order")
    ask.add_argument("--leave", help="HH:MM")
    ask.add_argument("--arrive", help="HH:MM")
    ask.add_argument("--extra", type=float, help="the most extra minutes of driving")
    ask.add_argument("--by", choices=["car", "transit", "park_ride", "all"], default="car")
    args = ask.parse_args()
    load_env(Path(__file__).parent.parent / ".env")
    try:
        places = Places.load()
        query = Query(origin=point(places, args.origin), destination=point(places, args.destination),
                      stops=[stop(places, text) for text in args.stop], order="fixed" if args.fixed else "any",
                      depart_at=clock(args.leave), arrive_by=clock(args.arrive), max_extra_minutes=args.extra,
                      modes=("car", "transit", "park_ride") if args.by == "all" else (args.by,))
        found = Planner(places, Valhalla(), Mapbox.from_env(), Transit.load()).find(query, datetime.now(TBILISI))
    except ValidationError as e:
        sys.exit("; ".join(error["msg"] for error in e.errors()))
    except TrafficError as e:
        sys.exit(str(e))
    print("\n".join([*(words(query, found.car) if found.car else ()), *way_words(found.ways)]))


def load_env(path):
    if path.exists():
        for line in path.read_text(encoding="utf-8").splitlines():
            key, equals, value = line.partition("=")
            if equals and not key.startswith("#") and value.strip():
                os.environ.setdefault(key.strip(), value.strip())


def stop(places, text):
    choices = []
    for part in text.split("|"):
        category, _, filters = part.strip().partition(":")
        if category.lower() in places.categories:
            pairs = (one.partition("=") for one in filters.split(",") if one)
            choices.append(Kind(category=category.lower(), **{key.strip(): value.strip() for key, _, value in pairs}))
        else:
            choices.append(point(places, part))
    return Stop(any_of=choices)


def clock(text, now=None):
    """The next time it's HH:MM in Tbilisi."""
    if not text:
        return None
    now = now or datetime.now(TBILISI)
    try:
        hour, minute = map(int, text.split(":"))
        then = now.replace(hour=hour, minute=minute, second=0, microsecond=0)
    except ValueError:
        raise TrafficError(f"\"{text}\" isn't a time like 09:30.") from None
    return then if then > now else then + timedelta(days=1)


def words(query, answer):
    yield f"{query.origin.name} to {query.destination.name}"
    for number, option in enumerate(answer.options, 1):
        via = ", then ".join(f"{place.name} ({place.category})" for place in option.plan.stops)
        line = f"{number}. {minutes(option.seconds)}" + (f" via {via}" if via else "")
        if option.extra is not None:
            line += f", {minutes(max(option.extra, 0))} more than going straight"
        if option.live and option.live.typical:
            late = round((option.live.seconds - option.live.typical) / 60)
            line += f", {abs(late)} min {'slower' if late > 0 else 'quicker'} than usual" if late else ", as usual"
        yield line
        yield "   " + maps_link(query, option)
    if not answer.calls:
        yield "These are times on empty roads: there's no MAPBOX_TOKEN, so traffic isn't counted."
    elif not answer.sure:
        yield f"I stopped after {answer.calls} traffic checks, so a slightly quicker one may exist."


def way_words(ways):
    for way in ways:
        name = {"transit": "Metro and bus", "park_ride": "Park and ride", "walk": "On foot"}[way.kind]
        guessed = any(leg.ride and not leg.leaves for leg in way.legs)
        yield f"{name}: {minutes(way.seconds)}, leaving at {way.starts:%H:%M}" + (", estimated" if guessed else "")
        for leg in way.legs:
            line = "/".join(leg.lines[:4])
            yield "   " + {"walk": f"walk {minutes(leg.seconds)} to {leg.end.name}",
                           "wait": f"wait about {minutes(leg.seconds)} for {line}",
                           "metro": f"{line} towards {leg.towards}, {minutes(leg.seconds)} to {leg.end.name}",
                           "bus": f"bus {line}{f' at {leg.leaves:%H:%M}' if leg.leaves else ''}, {minutes(leg.seconds)} "
                                  f"to {leg.end.name}",
                           "drive": f"drive {minutes(leg.seconds)} to {leg.end.name}",
                           "park": f"park, {minutes(leg.seconds)}",
                           "stop": f"{leg.end.name}, {minutes(leg.seconds)}"}[leg.kind]


def minutes(seconds):
    return f"{round(seconds / 60)} min"


def maps_link(query, option):
    return _link([query.origin, *option.plan.stops, query.destination], "driving")


def way_link(query, way):
    """For park and ride, the drive to the station. By metro and bus Google Maps takes no stops on the way."""
    if way.kind == "park_ride":
        return _link([query.origin, *(leg.end for leg in way.legs if leg.kind == "drive")], "driving")
    return _link([query.origin, query.destination], "walking" if way.kind == "walk" else "transit")


def _link(points, mode):
    first, *between, last = (f"{p.lat:.6f},{p.lng:.6f}" for p in points)
    params = {"api": "1", "origin": first, "destination": last, "travelmode": mode}
    if between:
        params["waypoints"] = "|".join(between)
    return "https://www.google.com/maps/dir/?" + urlencode(params)


if __name__ == "__main__":
    main()
