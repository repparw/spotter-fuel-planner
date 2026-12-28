"""One request per distinct pair and mode, with process-local limits for a private demo."""
import json
import math
import os
import time
from dataclasses import dataclass
from itertools import accumulate
from urllib.error import HTTPError
from urllib.request import Request, urlopen

BASE = os.getenv("OSRM_URL", "https://routing.openstreetmap.de/routed-car").rstrip("/")
METERS_PER_MILE = 1609.344


class RoutingError(Exception):
    def __init__(self, message, status=502):
        super().__init__(message)
        self.status = status


@dataclass(frozen=True)
class Route:
    points: list  # [longitude, latitude] at each vertex
    miles: list   # cumulative road mileage, one value per vertex


def decode(route):
    points = route["geometry"]["coordinates"]
    lengths = route["legs"][0]["annotation"]["distance"]
    if len(points) < 2 or len(lengths) != len(points) - 1:
        raise ValueError("Mismatched geometry")
    for lon, lat in points:
        if not -180 <= lon <= 180 or not -90 <= lat <= 90:
            raise ValueError("Invalid coordinates")
    if any(not math.isfinite(length) or length < 0 for length in lengths):
        raise ValueError("Invalid distance")
    miles = list(accumulate((length / METERS_PER_MILE for length in lengths), initial=0.0))
    total = route["distance"] / METERS_PER_MILE
    if total < .001:
        raise RoutingError("Endpoints map to the same road position", 422)
    if not math.isclose(miles[-1], total, rel_tol=.001, abs_tol=.001):
        raise ValueError("Inconsistent distance")
    return Route(points, [m * total / miles[-1] for m in miles])


_next_request = 0.0


def routes(start, finish, alternatives):
    global _next_request
    if time.monotonic() < _next_request:
        raise RoutingError("Please wait one second before another route", 429)
    coords = ";".join(f"{lon:.6f},{lat:.6f}" for lon, lat in (start, finish))
    url = f"{BASE}/route/v1/driving/{coords}?overview=full&geometries=geojson&annotations=distance&radiuses=8000;8000"
    if alternatives:
        url += "&alternatives=true"
    request = Request(url, headers={"User-Agent": "FuelRouteStudy/1.0 (private local Django demo)"})
    _next_request = time.monotonic() + 1.05
    try:
        try:
            response = urlopen(request, timeout=12)
        except HTTPError as error:
            if error.code == 429:
                raise RoutingError("Router busy. Retry later", 429) from error
            if error.code != 400:
                raise RoutingError("Routing service unavailable") from error
            response = error  # OSRM returns NoRoute/NoSegment in the 400 body.
        with response:
            payload = json.loads(response.read(16 * 1024 * 1024))
        if payload.get("code") in ("NoRoute", "NoSegment"):
            raise RoutingError("No driving route between these locations", 422)
        if payload.get("code") != "Ok":
            raise RoutingError("Routing provider rejected this route")
        options = payload["routes"]
        if not isinstance(options, list) or not options:
            raise ValueError("Missing routes")
        return [decode(item) for item in (options if alternatives else options[:1])]
    except TimeoutError as error:
        raise RoutingError("Router timed out", 504) from error
    except (OSError, ValueError, KeyError, IndexError, TypeError, AttributeError, ZeroDivisionError) as error:
        raise RoutingError("Routing service unavailable or invalid response") from error
