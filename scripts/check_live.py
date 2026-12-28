"""Is Mapbox's traffic any good here? One look at trips across Tbilisi and Rustavi (about 20 requests):

    uv run scripts/check_live.py

Run it at rush hour and again late at night, and compare with what you know and what Google Maps shows. It prints and
stores nothing, as Mapbox's terms ask.

- Traffic that's really there moves "now" away from "usual", and both away from 03:30.
- "night/engine" says how far below the engine's time a trip can be: solver.OPTIMISM must be under the lowest seen.
"""
import sys
from datetime import datetime, timedelta
from pathlib import Path

from natro_navigation.ask import TBILISI, point
from natro_navigation.cli import load_env
from natro_navigation.engine import Valhalla
from natro_navigation.live import Mapbox
from natro_navigation.places import Places

TRIPS = [("Rustavi", "Vake"), ("Vake", "Rustavi"), ("Rustavi", "Samgori"), ("Isani", "Didube"), ("Didube", "Isani"),
         ("Varketili", "Rustaveli"), ("Gldani", "Liberty Square"), ("Liberty Square", "Gldani"),
         ("Delisi", "Avlabari"), ("Station Square-1", "State University")]

if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    load_env(Path(__file__).parent.parent / ".env")
    live = Mapbox.from_env() or sys.exit("Put MAPBOX_TOKEN in .env first.")
    places, engine = Places.load(), Valhalla()
    late = datetime.now(TBILISI).replace(hour=3, minute=30, second=0, microsecond=0)
    if late < datetime.now(TBILISI):
        late += timedelta(days=1)
    print(f"{datetime.now(TBILISI):%A %H:%M}, minutes\n{'':34}   now usual 03:30 engine night/engine")
    for start, end in TRIPS:
        a, b = point(places, start), point(places, end)
        now, night = live.route([a, b]), live.route([a, b], depart_at=late)
        empty = engine.matrix([a], [b])[0][0]
        if not now or not night or not empty:
            print(f"{start} to {end}: no way")
            continue
        usual = "?" if now.typical is None else f"{now.typical / 60:.0f}"
        print(f"{start + ' to ' + end:34} {now.seconds / 60:5.0f} {usual:>5} {night.seconds / 60:5.0f} {empty / 60:6.0f} "
              f"{min(now.seconds, night.seconds) / empty:12.2f}")
