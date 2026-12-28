"""A question answered with everything there is: the solver for the car, transit for the rest, side by side."""
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass

from natro_navigation.errors import TrafficError, Unavailable
from natro_navigation.solver import Answer, solve
from natro_navigation.transit import Way

# Park and ride is for leaving the car early: one that drives nearly as long as going all the way is no use.
MOST_DRIVING = 0.8


@dataclass(frozen=True)
class Found:
    car: Answer | None  # None: not asked for, or there's no way by car
    ways: tuple[Way, ...] = ()


class Planner:
    """engine: engine.Valhalla. provider: live.Provider or None. transit: transit.Transit or None."""

    def __init__(self, places, engine, provider=None, transit=None):
        self.places, self.engine, self.provider, self.transit = places, engine, provider, transit

    def find(self, query, now):
        candidates = [self.places.candidates(stop) for stop in query.stops]
        others = set(query.modes) != {"car"} and self.transit is not None
        if "car" not in query.modes and not others:
            raise Unavailable("The metro and bus network isn't built yet: run scripts/build_transit.py.")
        car = refused = None
        with ThreadPoolExecutor(1) as side:
            ways = side.submit(self.transit.ways, query, candidates, self.engine, now, self.provider) if others else None
            if "car" in query.modes:
                try:
                    car = solve(query, candidates, self.engine.matrix, self.provider)
                except Unavailable:
                    raise
                except TrafficError as e:
                    refused = e
            ways = ways.result() if ways else []
        if car:
            ways = _useful(ways, car.options[0].seconds)
        if not car and not ways:
            raise refused or TrafficError("I found no way there by metro, bus or on foot at that time.")
        return Found(car, tuple(ways))


def _useful(ways, drive):
    """Without park and ride that hardly saves any driving, unless that's the only one: it was asked for."""
    parked = [way for way in ways if way.kind == "park_ride"]
    less = [way for way in parked if way.spent("drive") <= drive * MOST_DRIVING] or parked[:1]
    return [way for way in ways if way.kind != "park_ride" or way in less]
