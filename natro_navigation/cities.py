"""Rustavi's and Tbilisi's buses as one: the page and Natro ask here, and needn't know whose a line or a stop is.

Each city has its own buses.Buses, with its own server, pace and kept copy, so one goes on when the other doesn't. Their
ids can't be mixed up (buses.City.prefix). Rustavi's buses go into Tbilisi, so some of their stops are the same pole.
"""
from collections import defaultdict

from natro_navigation.buses import RUSTAVI, order
from natro_navigation.errors import TrafficError, Unavailable
from natro_navigation.track import flat

SAME_POLE = 25  # metres between the two cities' word for one stop


class Cities:
    def __init__(self, *cities):
        """cities: buses.Buses, Rustavi's first where it's there."""
        self.all, self._twins = cities, (None, {})

    def of(self, id):
        """Whose a line or a stop is."""
        for one in sorted(self.all, key=lambda one: -len(one.city.prefix)):
            if id.startswith(one.city.prefix):
                return one
        raise TrafficError("That isn't on the city's list any more.")

    @property
    def version(self):
        """Changes with anything that's fetched anew."""
        return " ".join(str(one.guide.version) for one in self.all)

    def twins(self):
        """{a stop: the same one in the other city's words}"""
        version, found = self._twins
        if version == self.version or len(self.all) < 2:
            return found
        version, found, squares = self.version, {}, defaultdict(list)
        first, second = (one.guide for one in self.all)
        for id in second.at:
            x, y = flat(second.stops[id]["lng"], second.stops[id]["lat"])
            squares[x // SAME_POLE, y // SAME_POLE].append((x, y, id))
        for id in first.at:
            x, y = flat(first.stops[id]["lng"], first.stops[id]["lat"])
            near = [((x - a) ** 2 + (y - b) ** 2, other) for i in (-1, 0, 1) for j in (-1, 0, 1)
                    for a, b, other in squares.get((x // SAME_POLE + i, y // SAME_POLE + j), ())]
            if near and min(near)[0] <= SAME_POLE ** 2 and min(near)[1] not in found:
                found[id], found[min(near)[1]] = min(near)[1], id
        self._twins = version, found
        return found

    # --- for the page: as in buses.Buses

    def overview(self):
        told, failed = [], None
        for one in self.all:
            try:
                told.append((one.city, one.overview()))
            except Unavailable as e:  # it's still being fetched: the other one is there
                failed = e
        if not told:
            raise failed
        twins, stops, lines = self.twins(), {}, []
        for city, said in reversed(told):
            for line in said["lines"]:
                # Tbilisi has too many to send all their shapes at once: each comes with its line.
                patterns = line["patterns"] if city is RUSTAVI else [{**one, "line": None} for one in line["patterns"]]
                lines.append({**line, "city": city.name, "patterns": patterns})
            for stop in said["stops"]:
                if twin := stops.get(twins.get(stop["id"])):
                    twin["lines"] = sorted({*twin["lines"], *stop["lines"]}, key=order)
                else:
                    stops[stop["id"]] = stop
        return {"version": self.version, "lines": lines, "stops": list(stops.values()),
                "old": min((said["old"] for _, said in told if said["old"]), default=None)}

    def line(self, id):
        return self.of(id).line(id)

    def find(self, text, most=3):
        lines, stops, twins = [], {}, self.twins()
        for one in self.all:
            said = one.find(text, most)
            lines += [{**line, "city": one.city.name} for line in said["lines"]]
            for stop in said["stops"]:
                if twins.get(stop["id"]) not in stops:
                    stops[stop["id"]] = {**stop, "lines": self.numbers_at(stop["id"])}
        return {"lines": lines, "stops": list(stops.values())}

    def numbers_at(self, stop):
        return sorted({number for id in (stop, self.twins().get(stop)) if id for number in self.of(id).guide.numbers_at(id)},
                      key=order)

    def near(self, lat, lng, metres):
        return set().union(*(one.near(lat, lng, metres) for one in self.all))

    def stop(self, id, line=None):
        """Everything that comes to that pole, whosever it is."""
        told, twin = self.of(id).stop(id, line), self.twins().get(id)
        if not twin:
            return told
        more = self.of(twin).stop(twin, line)
        coming = sorted([*told["next"], *more["next"]], key=lambda one: one["minutes"])
        return {**told, "lines": self.numbers_at(id), "next": coming, "live": told["live"] and more["live"],
                "tomorrow": None if coming else min((one["tomorrow"] for one in (told, more) if one["tomorrow"] is not None),
                                                    default=None),
                "old": min((one["old"] for one in (told, more) if one["old"]), default=None),
                "again": min(told["again"], more["again"])}

    def live(self, line=None, everything=False):
        """everything: all of Rustavi's. Tbilisi has 280 lines, and each is a question of its own."""
        whose = self.of(line) if line else None
        said = [whose.live(line, everything and whose.city is RUSTAVI)] if line else []
        if everything and not (whose and whose.city is RUSTAVI):
            said += [one.live(None, True) for one in self.all if one.city is RUSTAVI and (not line or one.guide.lines)]
        return {"version": self.version, "lines": {id: one for part in said for id, one in part["lines"].items()},
                "again": min((part["again"] for part in said), default=30)}
