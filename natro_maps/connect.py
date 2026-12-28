"""Natro's way in (docs/CONNECT.md): a port only this computer can reach, with a token. It asks for the owner."""
import secrets
from datetime import datetime, timedelta

from fastapi import Depends, FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import ValidationError

from natro_maps import ask, bus_ask
from natro_maps.cli import maps_link, way_link
from natro_maps.errors import TrafficError, Unavailable
from natro_maps.people import OWNER
from natro_maps.watch import NewCommute

PORT = 8092


class Refused(Exception):
    pass


def create(planner, token, watch=None, now=lambda: datetime.now(ask.TBILISI), buses=None, usage=None):
    """planner: planner.Planner. watch: watch.Watch, or None without commutes. buses: buses.Buses, or None without its
    key. usage: usage.Usage, to count what she asks as the owner's."""
    if not token:
        raise ValueError("The connector needs a token.")
    app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)

    def allowed(request: Request):
        given = request.headers.get("authorization", "")
        if not secrets.compare_digest(given.encode(), f"Bearer {token}".encode()):
            raise Refused

    @app.exception_handler(Refused)
    def refused(request, e):
        return problem(401, "unauthorized", "The token is missing or wrong.")

    say_problems(app)

    @app.get("/connect/v1/kinds", dependencies=[Depends(allowed)])
    def kinds():
        return {"kinds": planner.places.categories}

    @app.post("/connect/v1/route", dependencies=[Depends(allowed)])
    def route(asked: ask.Asked):
        query, moment = ask.query(planner.places, asked), now()
        mine = usage.planner(planner, OWNER) if usage else planner
        return told_as(query, mine.find(query, moment), moment)

    @app.post("/connect/v1/buses", dependencies=[Depends(allowed)])
    def city_buses(asked: bus_ask.AskedBuses):
        return bus_ask.told(buses, planner.places, asked)

    if watch:
        @app.get("/connect/v1/commutes", dependencies=[Depends(allowed)])
        def commutes():
            return {"commutes": [commute(one) for one in watch.commutes.of(OWNER)]}

        @app.post("/connect/v1/commutes", dependencies=[Depends(allowed)])
        def add(new: NewCommute):
            return commute(watch.commutes.add(OWNER, new, planner.places))

        @app.delete("/connect/v1/commutes/{id}", dependencies=[Depends(allowed)])
        def remove(id: str):
            watch.commutes.remove(OWNER, id)
            return {"commutes": [commute(one) for one in watch.commutes.of(OWNER)]}

        @app.get("/connect/v1/events", dependencies=[Depends(allowed)])
        def events(since: int = 0):
            return watch.since(OWNER, since)

    return app


def commute(one):
    """A saved commute as the contract has it. Only ever add to it."""
    return {"id": one.id, "name": one.name, "origin": one.origin.name, "destination": one.destination.name,
            "stops": [" or ".join(choice.place.name if isinstance(choice, ask.Named) else choice.category
                                  for choice in stop.any_of) for stop in one.stops],
            "at": one.at, "at_is": one.at_is, "days": one.days, "worse_by_minutes": one.worse_by_minutes, "on": one.on}


def say_problems(app):
    """What went wrong, as {"error", "message", "choices"}."""
    @app.exception_handler(TrafficError)
    def told(request, e):
        if isinstance(e, Unavailable):
            return problem(503, "unavailable", str(e))
        return problem(400, "bad_request", str(e), e.choices)

    @app.exception_handler(RequestValidationError)
    @app.exception_handler(ValidationError)
    def invalid(request, e):
        # Where and what only: pydantic's own error holds the whole question.
        said = "; ".join(f"{'.'.join(str(part) for part in one['loc'] if part != 'body')}: {one['msg']}".lstrip(": ")
                         for one in e.errors())
        return problem(400, "bad_request", said)


def problem(status, error, message, choices=()):
    return JSONResponse({"error": error, "message": message, "choices": list(choices)}, status)


def told_as(query, found, now):
    """The answer as the contract has it. Only ever add to it. found: planner.Found."""
    answer = found.car
    stays = sum(stop.stay_minutes for stop in query.stops)

    def option(one):
        typical = one.live.typical if one.live else None
        return {
            "drive_minutes": round(one.seconds / 60),
            "extra_minutes": None if one.extra is None else max(round(one.extra / 60), 0),
            "usual_minutes": None if typical is None else round(typical / 60),
            **between(one.seconds + answer.stay_seconds),
            "stops": [stop(place) for place in one.plan.stops],
            "map": maps_link(query, one),
        }

    def way(one):
        return {
            "kind": one.kind,
            "minutes": round(one.seconds / 60),
            "drive_minutes": round(one.spent("drive") / 60),
            "walk_minutes": round(one.spent("walk") / 60),
            # The metro, and buses without a timetable, go by how often they run.
            "estimated": any(leg.ride and not leg.leaves for leg in one.legs),
            "traffic": None if one.kind != "park_ride" else "none" if not one.live
            else "predicted" if query.arrive_by else "live",
            **between(one.seconds, one.starts),
            "legs": [{"kind": leg.kind, "minutes": round(leg.seconds / 60), "from": leg.start.name, "to": leg.end.name,
                      "lines": list(leg.lines), "towards": leg.towards, "stops": leg.stops,
                      "leave_at": leg.leaves and leg.leaves.isoformat(timespec="minutes")} for leg in one.legs],
            "stops": [stop(leg.place) for leg in one.legs if leg.place],
            "map": way_link(query, one),
        }

    def between(seconds, leave=None):
        whole = timedelta(seconds=seconds)
        leave = leave or (query.arrive_by - whole if query.arrive_by else query.depart_at or now)
        return {"leave_at": leave.astimezone(ask.TBILISI).isoformat(timespec="minutes"),
                "arrive_at": (leave + whole).astimezone(ask.TBILISI).isoformat(timespec="minutes")}

    def stop(place):
        return {"name": place.name, "kind": place.category, "line": place.line, "opening_hours": place.hours,
                "lat": place.lat, "lng": place.lng}

    return {
        "origin": query.origin.name, "destination": query.destination.name,
        "stay_minutes": round(stays),
        "traffic": "none" if not answer or not answer.calls else "predicted" if query.arrive_by else "live",
        "sure": answer.sure if answer else True,
        "options": [option(one) for one in answer.options] if answer else [],
        "ways": [way(one) for one in found.ways],
    }
