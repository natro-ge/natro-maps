"""The page: a trip in a sentence or in fields, the options side by side, a map, saved commutes and recorded drives.

Only this computer can reach it. Tailscale can pass it on to your own devices, and says who each one is (people.py).
On a public address, Cloudflare Access signs people in first (access.py).
Mapbox's times are shown and forgotten here too: answers are marked not to be kept, and nothing is logged.
"""
from datetime import datetime
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from natro_navigation import ask, days
from natro_navigation.access import HEADER as access_header
from natro_navigation.connect import commute, problem, say_problems, told_as
from natro_navigation.errors import TrafficError, Unavailable
from natro_navigation.history import MOST_POINTS, Fix
from natro_navigation.people import OWNER, who
from natro_navigation.watch import NewCommute

PORT = 8093
PAGE = Path(__file__).parent / "page"
MAPBOX = "https://api.mapbox.com"
POLICY = "; ".join([
    "default-src 'self'", f"script-src 'self' {MAPBOX}", f"style-src 'self' 'unsafe-inline' {MAPBOX}",
    "worker-src blob:", "img-src 'self' data: blob:",
    f"connect-src 'self' {MAPBOX} https://*.tiles.mapbox.com https://events.mapbox.com",
    "base-uri 'none'", "form-action 'self'", "frame-ancestors 'none'"])


class Said(BaseModel):
    text: str = Field(min_length=1, max_length=500)


class Switch(BaseModel):
    on: bool


class Fixes(BaseModel):
    points: list[Fix] = Field([], max_length=MOST_POINTS)
    done: bool = False


def create(planner, reader=None, map_token=None, watch=None, history=None, owners=frozenset(), access=None, owntracks=None,
           now=lambda: datetime.now(ask.TBILISI)):
    """planner: planner.Planner. watch: watch.Watch. history: history.History. owners: the owner's logins.
    access: access.Access, on the public address: nobody gets anything without its word. owntracks: the address for the
    OwnTracks app when it isn't the page's own, as the app can't sign in there."""
    places = planner.places
    app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)
    say_problems(app)

    @app.middleware("http")
    async def guarded(request: Request, call_next):
        if access:
            request.state.login = await run_in_threadpool(access.login, request.headers.get(access_header))
            if not request.state.login:
                return problem(403, "forbidden", "Sign in first.")
        # The browser says who it is by itself, so another site open in it mustn't be able to ask.
        if request.url.path.startswith("/api/") and request.headers.get("sec-fetch-site") in ("cross-site", "same-site"):
            return problem(403, "forbidden", "Only this page can ask.")
        answer = await call_next(request)
        api = request.url.path.startswith("/api/")
        answer.headers["Cache-Control"] = "no-store" if api else "no-cache"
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
        lines = sorted({place.line for place in places.all if place.category == "metro" and place.line})
        return {"kinds": places.categories, "metro_lines": lines, "reads": reads(who(request, owners)),
                "map_token": map_token, "transit": planner.transit is not None, "commutes": watch is not None,
                "drives": history is not None, "owntracks": owntracks}

    def reads(person):
        """A Claude plan is its owner's only. With an API key, everyone's sentences are read."""
        return reader is not None and (person == OWNER or not getattr(reader, "owners_only", False))

    @app.get("/api/places")
    def find(q: str = ""):
        return {"places": [{"name": place.name, "kind": place.category, "lat": place.lat, "lng": place.lng}
                           for place in places.find(q[:100], most=6)]}

    @app.post("/api/read")
    def read(said: Said, request: Request):
        if not reads(who(request, owners)):
            raise Unavailable("Reading sentences needs Claude set up (README.md). Fill in the trip below.")
        return reader.read(said.text, places.categories, now())

    @app.post("/api/route")
    def route(asked: ask.Asked):
        query, moment = ask.query(places, asked), now()
        found = planner.find(query, moment)
        body = told_as(query, found, moment)
        body["ends"] = [[p.lng, p.lat] for p in (query.origin, query.destination)]
        for shown, way in zip(body["ways"], found.ways):
            for leg, one in zip(shown["legs"], way.legs):
                leg["seconds"] = round(one.seconds)
                leg["line"] = () if way.live and one.kind == "drive" else planner.transit.line_of(one, planner.engine)
            shown["line"] = way.live.line if way.live else ()
            shown["jams"] = way.live.jams if way.live else ()
        for shown, option in zip(body["options"], found.car.options if found.car else ()):
            shown["legs"] = [seconds / 60 for seconds in (option.live or option.plan).legs]
            shown["stays"] = [query.stops[slot].stay_minutes for slot in option.plan.slots]
            shown["line"] = option.live.line if option.live else ()
            shown["jams"] = option.live.jams if option.live else ()
        return body

    if watch:
        commutes_of(app, planner, watch, owners)
    if history:
        drives_of(app, history, owners)
    app.mount("/", StaticFiles(directory=PAGE))
    return app


def commutes_of(app, planner, watch, owners):
    @app.get("/api/commutes")
    def all_of_them(request: Request):
        return {"commutes": [commute(one) for one in watch.commutes.of(who(request, owners))]}

    @app.post("/api/commutes")
    def add(new: NewCommute, request: Request):
        return commute(watch.commutes.add(who(request, owners), new, planner.places))

    @app.post("/api/commutes/{id}")
    def turn(id: str, switch: Switch, request: Request):
        return commute(watch.commutes.turn(who(request, owners), id, switch.on))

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


def drives_of(app, history, owners):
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
