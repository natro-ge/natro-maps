"""The map engine: Valhalla on OpenStreetMap roads, a program of its own (deploy/compose.yaml). Its times have no
traffic in them, but for route(when=...), which counts what recorded drives have shown (speeds.py). https://valhalla.github.io/valhalla/api/matrix/api-reference/"""
import os
from concurrent.futures import ThreadPoolExecutor

import httpx

from natro_navigation.errors import Unavailable

DEFAULT_URL = "http://127.0.0.1:8002"
# The limit for one matrix (scripts/build_data.py sets it). Bigger ones go in parts.
MOST_PAIRS = 20000
# It searches from each source in turn, so many sources go side by side, on the engine's threads.
SIDE_BY_SIDE = 4
# The same limit on foot is Valhalla's own.
MOST_PAIRS_ON_FOOT = 2500


class Valhalla:
    def __init__(self, url=None, client=None):
        self.url = (url or os.environ.get("VALHALLA_URL") or DEFAULT_URL).rstrip("/")
        self.client = client or httpx.Client(timeout=30)

    def matrix(self, sources, targets):
        """Driving seconds from each source to each target; None where there's no way."""
        wide = min(len(targets), MOST_PAIRS)
        tall = max(MOST_PAIRS // max(wide, 1), 1)
        # One target is searched back from, in one go. More are searched for from each source.
        if len(targets) > 1:
            tall = min(tall, max(-(-len(sources) // SIDE_BY_SIDE), 1))
        blocks = [(sources[top:top + tall], targets[left:left + wide])
                  for top in range(0, len(sources), tall) for left in range(0, len(targets), wide)]
        with ThreadPoolExecutor(SIDE_BY_SIDE) as side:
            parts = list(side.map(lambda block: self._part(*block), blocks))
        across = -(-len(targets) // wide) if targets else 1
        return [[seconds for row in together for seconds in row]
                for first in range(0, len(parts), across) for together in zip(*parts[first:first + across])]

    def _part(self, sources, targets):
        body = {"sources": [_location(p) for p in sources], "targets": [_location(p) for p in targets],
                "costing": "auto", "verbose": False}
        return self._ask("sources_to_targets", body)["sources_to_targets"]["durations"]

    def walk(self, point, others):
        """Walking seconds from a point to each of the others; None where there's no way."""
        found = []
        for first in range(0, len(others), MOST_PAIRS_ON_FOOT):
            body = {"sources": [_location(point)], "costing": "pedestrian", "verbose": False,
                    "targets": [_location(p) for p in others[first:first + MOST_PAIRS_ON_FOOT]]}
            found += self._ask("sources_to_targets", body)["sources_to_targets"]["durations"][0]
        return found

    def route(self, points, when=None, on_foot=False):
        """(seconds for each leg, the line as (lng, lat)) through the points in order; None where there's no way.
        when: leaving then, a local time, with the speeds recorded drives have shown for it."""
        body = {"locations": [_location(p) for p in points], "costing": "pedestrian" if on_foot else "auto",
                "directions_type": "none"}
        if when:
            body["date_time"] = {"type": 1, "value": when.strftime("%Y-%m-%dT%H:%M")}
        trip = self._ask("route", body, none_for=(442, 171))
        if trip is None:
            return None
        legs = trip["trip"]["legs"]
        return [leg["summary"]["time"] for leg in legs], [spot for leg in legs for spot in unpack(leg["shape"])]

    def roads(self, start, end, without=None):
        """Lines from one point to another by different roads, the quickest on empty roads first. without: a ring of
        (lng, lat) not to go through."""
        body = {"locations": [_location(start), _location(end)], "costing": "auto", "directions_type": "none", "alternates": 2}
        if without:
            body["exclude_polygons"] = [without]
        found = self._ask("route", body, none_for=(442, 171))
        trips = [found["trip"], *(one["trip"] for one in found.get("alternates") or ())] if found else []
        return [[spot for leg in trip["legs"] for spot in unpack(leg["shape"])] for trip in trips]

    def reach(self, point, minutes=(10, 20, 30)):
        """How far a car gets on empty roads: {minutes: GeoJSON geometry}, the furthest first."""
        body = {"locations": [_location(point)], "costing": "auto", "polygons": True, "denoise": 0.5, "generalize": 60,
                "contours": [{"time": one} for one in minutes]}
        found = self._ask("isochrone", body, none_for=(171, 442))
        return {one["properties"]["contour"]: one["geometry"] for one in found["features"]} if found else {}

    def along(self, line):
        """What the street is called at each piece of a line along roads, "" where it has no name; None when the line
        fits no roads."""
        body = {"shape": [{"lat": lat, "lon": lng} for lng, lat in line], "costing": "auto", "shape_match": "map_snap",
                "filters": {"action": "include", "attributes": ["edge.names", "matched.edge_index"]}}
        found = self._ask("trace_attributes", body, none_for=(442, 443, 444, 445, 154, 171, 172))
        if not found or len(found["matched_points"]) != len(line):
            return None
        names = [(edge.get("names") or [""])[0] for edge in found["edges"]]
        return [names[n] if (n := point.get("edge_index", len(names))) < len(names) else ""
                for point in found["matched_points"][1:]]

    def match(self, track):
        """The roads a recorded drive went by: Valhalla's own answer, or None when it fits none. track:
        [(lat, lng, epoch seconds)]."""
        body = {"shape": [{"lat": lat, "lon": lng, "time": at} for lat, lng, at in track], "costing": "auto",
                "shape_match": "map_snap", "trace_options": {"gps_accuracy": 10, "search_radius": 40},
                "filters": {"action": "include", "attributes": [
                    "edge.way_id", "edge.forward", "edge.length", "edge.speed", "edge.names", "edge.road_class",
                    "edge.begin_shape_index", "edge.end_shape_index", "matched.edge_index", "matched.type",
                    "matched.distance_along_edge", "shape"]}}
        return self._ask("trace_attributes", body, none_for=(442, 443, 444, 445, 171, 172))

    def _ask(self, action, body, none_for=()):
        """none_for: Valhalla's error codes that mean there's no answer, not that something's wrong."""
        try:
            answer = self.client.post(f"{self.url}/{action}", json=body)
        except httpx.TransportError as e:
            raise Unavailable("The map engine isn't answering. Is Valhalla running?") from e
        if answer.status_code == 200:
            return answer.json()
        try:
            code = answer.json().get("error_code")
        except ValueError:
            code = None
        if code in none_for:
            return None
        raise Unavailable(f"The map engine refused ({answer.status_code}): {answer.text[:200]}")


def unpack(shape):
    """Valhalla's encoded line, as [(lng, lat)]."""
    spots, lat, lng, at = [], 0, 0, 0
    while at < len(shape):
        steps = []
        for _ in range(2):
            value = shift = 0
            while True:
                byte = ord(shape[at]) - 63
                at += 1
                value |= (byte & 31) << shift
                shift += 5
                if byte < 32:
                    break
            steps.append(~(value >> 1) if value & 1 else value >> 1)
        lat, lng = lat + steps[0], lng + steps[1]
        spots.append((lng / 1e6, lat / 1e6))
    return spots


def _location(point):
    return {"lat": point.lat, "lon": point.lng}
