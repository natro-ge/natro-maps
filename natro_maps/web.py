"""The page: a map to look places up on, with trips, saved places, commutes and recorded drives in it.

Only this computer can reach it. Tailscale can pass it on to your own devices, and says who each one is (people.py).
On a public address, Cloudflare Access signs people in first (access.py).
Mapbox's times are shown and forgotten here too: answers are marked not to be kept, and nothing is logged.
"""
import mimetypes
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta
from functools import lru_cache
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field
from starlette.middleware.gzip import GZipMiddleware

from natro_maps import ask, days, hours, roads
from natro_maps.access import HEADER as access_header
from natro_maps.buses import order
from natro_maps.connect import commute, problem, say_problems, told_as
from natro_maps.errors import TrafficError, Unavailable
from natro_maps.history import MOST_POINTS, Fix
from natro_maps.people import OWNER, who
from natro_maps.places import CENTRE, plain
from natro_maps.saved import NewPlace, NewTrip
from natro_maps.usage import Limit
from natro_maps.watch import NewCommute

PORT = 8093
PAGE = Path(__file__).parent / "page"
MAPBOX = "https://api.mapbox.com"
SHOWN = 5  # ways by car: the map has room for more choices than a voice has
QUARTER = timedelta(minutes=15)
LEAVINGS = 9  # times to leave that are compared
OWN = {"here", "home", "work", "my location"}  # the page knows these, not the map
mimetypes.add_type("application/manifest+json", ".webmanifest")
# Windows can have another idea of this one, and a browser won't run a script by any other name.
mimetypes.add_type("text/javascript", ".js")
mimetypes.add_type("font/woff2", ".woff2")
POLICY = "; ".join([
    # The map unpacks its 3D landmarks with WebAssembly. That allows nothing else: a script still can't be made from text.
    "default-src 'self'", f"script-src 'self' 'wasm-unsafe-eval' {MAPBOX}", f"style-src 'self' 'unsafe-inline' {MAPBOX}",
    "worker-src blob:", f"img-src 'self' data: blob: {MAPBOX}",
    f"connect-src 'self' {MAPBOX} https://*.tiles.mapbox.com https://events.mapbox.com",
    "base-uri 'none'", "form-action 'self'", "frame-ancestors 'none'"])


class Said(BaseModel):
    text: str = Field(min_length=1, max_length=500)


class Block(BaseModel):
    person: str = Field(min_length=1, max_length=320)
    blocked: bool


class Switch(BaseModel):
    on: bool


class Drive(BaseModel):
    """One way by car that was found. leave_at: none for now."""
    points: list[ask.Point] = Field(min_length=2, max_length=ask.MOST_STOPS + 2)
    leave_at: datetime | None = None
    arrive_by: datetime | None = None
    stay_minutes: float = Field(0, ge=0, le=24 * 60)


class Passed(ask.Point):
    """A spot the road was pulled to. after: how many of the drive's points come before it."""
    after: int = Field(ge=1, le=ask.MOST_STOPS + 1)


class Pulled(Drive):
    by: list[Passed] = Field([], max_length=10)


class Fixes(BaseModel):
    points: list[Fix] = Field([], max_length=MOST_POINTS)
    done: bool = False


def create(planner, reader=None, map_token=None, watch=None, history=None, owners=frozenset(), access=None, owntracks=None,
           saved=None, buses=None, metro=None, usage=None, now=lambda: datetime.now(ask.TBILISI)):
    """planner: planner.Planner. watch: watch.Watch. history: history.History. owners: the owner's logins.
    access: access.Access, on the public address: nobody gets anything without its word. owntracks: the address for the
    OwnTracks app when it isn't the page's own, as the app can't sign in there. saved: saved.Saved. buses: buses.Buses,
    or cities.Cities. metro: metro.Metro. usage: usage.Usage; without it nothing's counted and nobody's limited."""
    places, streets = planner.places, roads.Streets(planner.places, planner.engine)
    app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)
    say_problems(app)

    @app.middleware("http")
    async def guarded(request: Request, call_next):
        if request.url.path == "/privacy":  # Google links to it from its sign-in: the one thing anyone may read
            return answered(FileResponse(PAGE / "privacy.html"), "no-cache")
        if access:
            request.state.login = await run_in_threadpool(access.login, request.headers.get(access_header))
            if not request.state.login:
                return problem(403, "forbidden", "Sign in first.")
        person = who(request, owners)
        if usage and usage.is_blocked(person):
            return problem(403, "blocked", "This account can't use Natro Maps.")
        # The browser says who it is by itself, so another site open in it mustn't be able to ask.
        if request.url.path.startswith("/api/") and request.headers.get("sec-fetch-site") in ("cross-site", "same-site"):
            return problem(403, "forbidden", "Only this page can ask.")
        if usage and request.url.path.startswith("/api/") and usage.hurried(person):
            return problem(429, "too_many", "That's a lot at once. Wait a minute and try again.")
        api = request.url.path.startswith("/api/")
        # Private: or else Cloudflare keeps the page's files, and tells browsers to keep them for four hours.
        return answered(await call_next(request), "no-store" if api else "private, no-cache")

    def answered(answer, kept):
        answer.headers["Cache-Control"] = kept
        answer.headers["Content-Security-Policy"] = POLICY
        answer.headers["X-Content-Type-Options"] = "nosniff"
        # Mapbox needs the origin when its token is limited to some addresses.
        answer.headers["Referrer-Policy"] = "strict-origin-when-cross-origin"
        return answer

    @app.get("/")
    def page():
        return FileResponse(PAGE / "index.html")

    @app.get("/api/setup")
    def setup(request: Request):
        person = who(request, owners)
        if usage:
            usage.take(person, "opens")
        lines = sorted({place.line for place in places.all if place.category == "metro" and place.line})
        return {"kinds": places.categories, "metro_lines": lines, "reads": reads(person),
                "map_token": map_token, "transit": planner.transit is not None, "commutes": watch is not None,
                "drives": history is not None, "people": usage is not None and person == OWNER,
                "owntracks": owntracks if person == OWNER or not owntracks else "", "saves": saved is not None,
                "buses": buses is not None, "trains": bool(metro and planner.transit and metro.fresh())}

    def reads(person):
        """A Claude plan is its owner's only. With an API key, everyone's sentences are read."""
        return reader is not None and (person == OWNER or not getattr(reader, "owners_only", False))

    def planner_of(request):
        return usage.planner(planner, who(request, owners)) if usage else planner

    @app.get("/api/places")
    def find(q: str = "", lat: float = CENTRE[0], lng: float = CENTRE[1]):
        moment = now()
        return {"places": [card(place, moment) for place in places.find(q[:100], most=7, near=(lat, lng))]}

    def card(place, moment):
        """A place as the page shows it. ka: its Georgian name, when that isn't the one shown."""
        return {"id": place.id, "name": place.name, "ka": "" if place.name_ka == place.name else place.name_ka,
                "kind": place.category, "line": place.line, "lat": place.lat, "lng": place.lng,
                "area": places.area(place.lat, place.lng) if place.category != "area" else "",
                "hours": place.hours, "open": hours.state(place.hours, moment)}

    @app.get("/api/around")
    def around(kind: str, south: float, west: float, north: float, east: float):
        if kind not in places.categories:
            raise TrafficError(f"I don't know the kind of place \"{kind}\".", places.categories)
        moment = now()
        return {"places": [card(place, moment) for place in places.inside(kind, south, west, north, east)]}

    @app.get("/api/place")
    def one_place(id: str):
        place = places.by_id.get(id)
        if not place:
            raise TrafficError("That place isn't on the map any more.")
        return about(place, now())

    def about(place, moment):
        """Everything known of a place."""
        house = places.near(place.lat, place.lng, 45, houses=True) if place.category not in ("area", "street", "address") else ()
        told = {**card(place, moment), "address": house[0][1].name if house else "", "buses": [], "every": None,
                "trains": []}
        if planner.transit:
            told["buses"], lines = planner.transit.lines_at(place.lat, place.lng, 200 if place.category == "metro" else 300)
            if place.category == "metro" and (line := lines.get(place.line.split(" (")[0])):
                told["every"] = round(planner.transit.every(line, days.part(moment)) / 30) / 2
                if metro:
                    told["trains"] = metro.coming(planner.transit, line.name, place.lat, place.lng, moment)
        told["buses"] = with_city(told["buses"], place.lat, place.lng, 300)
        return told

    def with_city(numbers, lat, lng, metres):
        """The buses near a point, with those that OpenStreetMap doesn't know."""
        more = buses.near(lat, lng, metres) - set(numbers) if buses else ()
        return sorted([*numbers, *more], key=order) if more else numbers

    @app.get("/api/spot")
    def spot(lat: float, lng: float, name: str = "", stop: bool = False):
        """What's at a point of the map. name: what the map calls it, to find the same place here. stop: it's a bus stop."""
        said, moment = plain(name[:100]), now()
        close = places.near(lat, lng, 250 if said else 400)
        known = [place for _, place in close if place.category != "area"]
        place = next((one for one in known if said and said in (plain(one.name), plain(one.name_ka), plain(one.name_en))), None) \
            or next((one for one in known if said and set(said.split()) & set(plain(f"{one.name} {one.name_ka}").split())), None)
        house = places.near(lat, lng, 60, houses=True)
        named = next((one.name for one in known if one.name != one.category), "") or places.area(lat, lng)
        label = house[0][1].name if house else f"Near {named}" if named else f"{lat:.5f}, {lng:.5f}"
        far = 30 if stop else 300
        stopping = with_city(planner.transit.lines_at(lat, lng, far)[0] if planner.transit else [], lat, lng, far)
        return {"label": label, "area": places.area(lat, lng), "buses": stopping, "place": about(place, moment) if place else None}

    @app.get("/api/reach")
    def reach(lat: float, lng: float):
        found = planner.engine.reach(ask.Point(lat=lat, lng=lng))
        if not found:
            raise TrafficError("No road starts there. Pick a spot nearer to one.")
        return {"reach": [{"minutes": round(minutes), "area": found[minutes]} for minutes in sorted(found, reverse=True)]}

    @lru_cache(1)
    def network(transit):
        return transit.network()

    @app.get("/api/lines")
    def lines():
        if not planner.transit:
            raise Unavailable("The metro and bus network isn't built yet: run scripts/build_transit.py.")
        return network(planner.transit)

    @app.get("/api/metro")
    def trains():
        if not metro or not planner.transit or not metro.fresh():
            raise Unavailable("The metro's timetable isn't here yet. Try again in a few minutes.")
        return metro.moving(planner.transit, now())

    @app.post("/api/read")
    def read(said: Said, request: Request):
        if not reads(who(request, owners)):
            raise Unavailable("Reading sentences needs Claude set up (README.md). Fill in the trip below.")
        if usage:
            usage.take(who(request, owners), "sentences")
        read = reader.read(said.text, places.categories, now())

        def looked_up(text):
            """The place a name means, for the page to show. What isn't known stays as it was said."""
            try:
                return ask.point(places, text).model_dump() if text and text.lower() not in OWN else None
            except TrafficError:
                return None
        for stop in read["stops"]:
            stop["any_of"] = [{"place": looked_up(one["place"]) or one["place"]} if "place" in one else one
                              for one in stop["any_of"]]
        return {**read, "places": {end: looked_up(read[end]) for end in ("origin", "destination")}}

    @app.post("/api/route")
    def route(asked: ask.Asked, request: Request):
        query, moment, mine = ask.query(places, asked), now(), planner_of(request)
        found, shut = mine.find(query, moment), hours.Shut(query, moment)
        body = told_as(query, found, moment)
        body["limited"] = mine.provider is None and planner.provider is not None
        body["ends"] = [[p.lng, p.lat] for p in (query.origin, query.destination)]
        options = found.car.options if found.car else ()
        with ThreadPoolExecutor(4) as side:
            drives = list(side.map(lambda one: roads.drawn(one.live, streets), (*found.ways, *options)))
        for shown, way, drive in zip(body["ways"], found.ways, drives):
            for leg, one in zip(shown["legs"], way.legs):
                leg["seconds"] = round(one.seconds)
                leg["line"] = () if way.live and one.kind == "drive" else planner.transit.line_of(one, planner.engine)
            shown |= drive
            for told, visit in zip(shown["stops"], shut.times_on(way)):
                told["open"] = hours.then(*visit)
        passing = None
        for shown, option, drive in zip(body["options"], options, drives[len(found.ways):]):
            shown["legs"] = [seconds / 60 for seconds in (option.live or option.plan).legs]
            shown["stays"] = [query.stops[slot].stay_minutes for slot in option.plan.slots]
            shown |= drive
            visits = shut.times(option.plan.stops, option.plan.slots, (option.live or option.plan).legs)
            for told, visit, slot in zip(shown["stops"], visits, option.plan.slots):
                told |= {"open": hours.then(*visit), "slot": slot}
            passing = passing or (visits[0][1] if visits else None)
        # Closed ones are told of as they'll be about when they'd be passed.
        body["shut"] = [card(place, passing or moment) for place in found.car.shut] if found.car else []
        return body

    @app.post("/api/drive")
    def drive(asked: Drive, request: Request):
        """More of one way by car: other roads for it, and how long it takes if one leaves earlier or later."""
        provider, moment = planner_of(request).provider, now()
        if provider is None:
            return {"others": [], "times": []}
        leave, arrive_by = ask.local(asked.leave_at), ask.local(asked.arrive_by)
        first = max(leave - 2 * QUARTER, moment) if leave else moment
        starts = [first] if first == moment else []
        first += (datetime.min.replace(tzinfo=first.tzinfo) - first) % QUARTER
        starts += [first + n * QUARTER for n in range(LEAVINGS - len(starts))]

        def quietly(ask_it):  # an extra: without it the page is only a little poorer
            try:
                return ask_it()
            except TrafficError:
                return None
        with ThreadPoolExecutor(6) as side:
            others = side.submit(quietly, lambda: roads.other_roads(
                asked.points, provider, planner.engine, depart_at=None if arrive_by else leave, arrive_by=arrive_by))
            lives = list(side.map(lambda at: quietly(lambda: provider.time(asked.points, depart_at=at)), starts))
            others = others.result() or []
        times = [{"at": at.astimezone(ask.TBILISI).isoformat(timespec="minutes"), "now": at == moment,
                  "minutes": round(live.seconds / 60),
                  "late": bool(arrive_by) and at + timedelta(seconds=live.seconds, minutes=asked.stay_minutes) > arrive_by}
                 for at, live in zip(starts, lives) if live]
        return {"others": [road_told(road) for road in others], "times": times}

    def road_told(road):
        return {"seconds": road.seconds, "legs": [leg / 60 for leg in road.legs], **roads.drawn(road, streets)}

    @app.post("/api/road")
    def road(asked: Pulled, request: Request):
        """A drive by the road it was pulled to, or as it is now."""
        if planner.provider is None:
            raise Unavailable("Roads can't be chosen without live traffic: it needs a Mapbox token.")
        provider = planner_of(request).provider
        if provider is None:
            raise Limit("That's all the live traffic for today. There's more after midnight.")
        arrive_by = ask.local(asked.arrive_by)
        found = provider.road(asked.points, [(one.after, one) for one in asked.by if one.after < len(asked.points)],
                                      depart_at=None if arrive_by else ask.local(asked.leave_at), arrive_by=arrive_by)
        if not found:
            raise TrafficError("There's no road through there. Try a spot nearer to one.")
        return road_told(found)

    if watch:
        commutes_of(app, planner, watch, owners)
    if history:
        drives_of(app, history, owners, usage)
    if saved:
        saved_of(app, saved, owners)
    if buses:
        buses_of(app, buses, planner)
    if usage:
        people_of(app, usage, owners)
    app.mount("/", StaticFiles(directory=PAGE))
    app.add_middleware(GZipMiddleware, minimum_size=2000)  # the lines on the map are long
    return app


def people_of(app, usage, owners):
    """Who's been here, for the owner only."""
    def owner(request):
        if who(request, owners) != OWNER:
            raise TrafficError("Only the owner can see that.")

    @app.get("/api/people")
    def people(request: Request):
        owner(request)
        return usage.people()

    @app.post("/api/people")
    def block(asked: Block, request: Request):
        owner(request)
        usage.block(asked.person, asked.blocked)
        return usage.people()


def saved_of(app, saved, owners):
    @app.get("/api/saved")
    def all_saved(request: Request):
        return saved.of(who(request, owners))

    @app.post("/api/saved/places")
    def save_place(new: NewPlace, request: Request):
        return saved.add_place(who(request, owners), new)

    @app.post("/api/saved/trips")
    def save_trip(new: NewTrip, request: Request):
        return saved.add_trip(who(request, owners), new)

    @app.delete("/api/saved/{id}")
    def unsave(id: str, request: Request):
        return saved.remove(who(request, owners), id)


def buses_of(app, buses, planner):
    @app.get("/api/buses")
    def all_buses():
        return buses.overview()

    @app.get("/api/buses/find")
    def find_buses(q: str = ""):
        return buses.find(q[:100])

    @app.get("/api/buses/line")
    def bus_line(id: str):
        return buses.line(id)

    @app.get("/api/buses/stop")
    def bus_stop(id: str):
        told = buses.stop(id)
        # Other buses of Tbilisi may stop there, by OpenStreetMap. Nothing is known of their times.
        others = planner.transit.others_at(told["lat"], told["lng"], 30) if planner.transit else []
        told["others"] = [one for one in others if one not in told["lines"]]
        return told

    @app.get("/api/buses/live")
    def live_buses(line: str = "", everything: bool = False):
        return buses.live(line or None, everything)


def commutes_of(app, planner, watch, owners):
    def told(one):
        """With the trip itself, for the page to open it."""
        return {**commute(one), "trip": one.model_dump(mode="json", include={"origin", "destination", "stops", "order"})}

    @app.get("/api/commutes")
    def all_of_them(request: Request):
        return {"commutes": [told(one) for one in watch.commutes.of(who(request, owners))]}

    @app.post("/api/commutes")
    def add(new: NewCommute, request: Request):
        return told(watch.commutes.add(who(request, owners), new, planner.places))

    @app.post("/api/commutes/{id}")
    def turn(id: str, switch: Switch, request: Request):
        return told(watch.commutes.turn(who(request, owners), id, switch.on))

    @app.delete("/api/commutes/{id}")
    def remove(id: str, request: Request):
        watch.commutes.remove(who(request, owners), id)
        return {}

    @app.get("/api/commutes/{id}/now")
    def how_is_it(id: str, request: Request):
        return watch.now_for(who(request, owners), id)

    @app.get("/api/events")
    def events(request: Request, since: int = 0):
        return watch.since(who(request, owners), since)


def drives_of(app, history, owners, usage=None):
    def state(person):
        return {"on": history.is_on(person), "drives": history.drives(person), "hours": history.hours(person),
                "waiting": history.waiting(person)}

    @app.get("/api/drives")
    def drives(request: Request):
        return state(who(request, owners))

    @app.post("/api/drives")
    def turn(switch: Switch, request: Request):
        person = who(request, owners)
        history.turn(person, switch.on)
        return state(person)

    @app.delete("/api/drives")
    def forget(request: Request):
        person = who(request, owners)
        history.forget(person)
        return state(person)

    @app.delete("/api/drives/{id}")
    def forget_one(id: int, request: Request):
        person = who(request, owners)
        history.forget_drive(person, id)
        return state(person)

    @app.post("/api/drives/points")
    def points(fixes: Fixes, request: Request):
        person = who(request, owners)
        if usage and fixes.points:
            usage.take(person, "points", len(fixes.points))
        kept = history.add(person, fixes.points)
        return {"kept": kept, "drives": history.settle(person, finished=True) if fixes.done else 0}

    @app.get("/api/jams")
    def jams(request: Request, day: str, hour: int):
        if day not in days.KINDS or not 0 <= hour < 24:
            raise TrafficError("Give a day and an hour from 0 to 23.", days.KINDS)
        return {"roads": history.jams(who(request, owners), day, hour)}

    @app.post("/api/owntracks")
    async def owntracks(request: Request):
        """The OwnTracks app's HTTP mode (https://owntracks.org/booklet/tech/http/): it takes a list of nothing."""
        try:
            said = await request.json()
            fix = Fix(at=said["tst"], lat=said["lat"], lng=said["lon"], accuracy=said.get("acc")) \
                if said.get("_type") == "location" else None
        except (ValueError, KeyError, AttributeError, TypeError):
            fix = None  # an empty body, or one of its other messages: taken, or it would be sent again and again
        if fix:
            await run_in_threadpool(history.add, who(request, owners), [fix])
        return []
