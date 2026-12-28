"""Everything at once: the page, Natro's connector, the commutes' watch and the recorded drives.

    uv run python -m natro_maps

One program, because the heads-ups are only in memory and both the page and Natro ask for them.
"""
import asyncio
import os
import socket
import sys
import threading
from pathlib import Path

import uvicorn

from natro_maps import connect, web
from natro_maps.access import PORT as access_port, Access
from natro_maps.bus_history import BusHistory
from natro_maps.bus_times import joined
from natro_maps.buses import RUSTAVI, TBILISI_CITY, Buses
from natro_maps.cities import Cities
from natro_maps.cli import load_env
from natro_maps.engine import Valhalla
from natro_maps.errors import TrafficError
from natro_maps.history import History
from natro_maps.live import Mapbox
from natro_maps.metro import Metro
from natro_maps.people import owners
from natro_maps.places import Places
from natro_maps.planner import Planner
from natro_maps.read import reader_from_env
from natro_maps.saved import Saved
from natro_maps.transit import Transit
from natro_maps.usage import Usage
from natro_maps.watch import Commutes, Watch


def main():
    load_env(Path(__file__).parent.parent / ".env")
    page = int(os.environ.get("NATRO_MAPS_WEB_PORT") or web.PORT)
    connector = int(os.environ.get("NATRO_MAPS_PORT") or connect.PORT)
    access = Access.from_env()
    for port in (page, connector) + ((access_port,) if access else ()):
        if taken(port):
            sys.exit(f"Something is on port {port} already. If it's Natro Maps, it's at http://127.0.0.1:{page}")
    try:
        places, engine, transit = Places.load(), Valhalla(), Transit.load()
    except TrafficError as e:
        sys.exit(str(e))
    if transit is None:
        print("No metro and bus network yet (scripts/build_transit.py): trips are by car only.")
    cities = [one for city in (RUSTAVI, TBILISI_CITY) if (one := Buses.from_env(city))]
    metro = Metro(api=next((one.api for one in cities if one.city is TBILISI_CITY), None)) if transit else None
    if metro:
        metro.join(transit)
    # The page draws the roads. Natro and the commutes only need the times.
    planner = Planner(places, engine, Mapbox.from_env(), transit)
    drawing = Planner(places, engine, Mapbox.from_env(draw=True), transit, shown=web.SHOWN)
    usage = Usage()
    watch, history = Watch(planner, Commutes(), usage=usage), History(engine, places)
    public = os.environ.get("MAPBOX_TOKEN", "")
    parts = (drawing, reader_from_env(), public if public.startswith("pk.") else None, watch, history, owners())
    # One for both pages, so whatever's looked at is fetched once.
    saved, buses = Saved(), Cities(*cities) if cities else None
    rustavi = next((one for one in cities if one.city is RUSTAVI), None)
    if passes := BusHistory.from_env(rustavi):
        rustavi.history = passes
    if transit:
        turn = threading.Lock()

        def with_times(_):
            """Trips go by the cities' own lines and timetables, as they are now."""
            with turn:
                whole = transit
                for one in cities:
                    whole = joined(whole, one.guide, one.city)
                planner.transit = drawing.transit = whole
        for one in cities:
            one.changed = with_times
        with_times(None)
    apps = [(web.create(*parts, saved=saved, buses=buses, metro=metro, usage=usage), page)]
    if access:
        apps.append((web.create(*parts, access, os.environ.get("NATRO_MAPS_OWNTRACKS"), saved,
                                buses, metro, usage), access_port))
    if token := os.environ.get("NATRO_MAPS_TOKEN"):
        apps.append((connect.create(planner, token, watch, buses=buses, usage=usage), connector))
    else:
        print("No NATRO_MAPS_TOKEN in .env: Natro can't ask.")
    stop = threading.Event()
    for work in ([watch] if planner.provider else []) + [history, usage] + [one for one in (*cities, passes, metro) if one]:
        threading.Thread(target=work.run, args=(stop,), daemon=True).start()
    print(f"Natro Maps is at http://127.0.0.1:{page}", flush=True)
    try:
        asyncio.run(serve(apps))
    except KeyboardInterrupt:
        pass
    finally:
        stop.set()
        usage.save()


def taken(port):
    with socket.socket() as one:
        one.settimeout(1)
        return one.connect_ex(("127.0.0.1", port)) == 0


async def serve(apps):
    """All of them, until one stops: half of it working would only hide that."""
    servers = [uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=port, log_level="warning")) for app, port in apps]
    running = [asyncio.create_task(server.serve()) for server in servers]
    await asyncio.wait(running, return_when=asyncio.FIRST_COMPLETED)
    for server in servers:
        server.should_exit = True
    await asyncio.gather(*running)


if __name__ == "__main__":
    main()
