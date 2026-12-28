import re
from decimal import Decimal
from urllib.parse import urlencode

from django.http import JsonResponse
from django.shortcuts import render
from django.urls import path
from django.views.decorators.http import require_GET

from .fuel import PER_GALLON, Unreachable
from .places import catalog
from .plan import plans
from .routing import RoutingError
from .drawing import comparison, drawing


def number(raw, places, field):
    if not re.fullmatch(rf"[0-9]{{1,3}}(?:\.[0-9]{{1,{places}}})?", raw):
        raise ValueError(f"Invalid {field}")
    return Decimal(raw)


def inputs(query):
    allowed = {"start", "finish", "initial_gallons", "origin_price", "format", "alternatives"}
    if any(k not in allowed or len(v) != 1 for k, v in query.lists()):
        raise ValueError("Unknown or repeated parameter")
    if query.get("format", "json") not in ("json", "map"):
        raise ValueError("format must be json or map")
    if query.get("alternatives", "false") not in ("true", "false"):
        raise ValueError("alternatives must be true or false")
    locations = [query.get(k, "").strip() for k in ("start", "finish")]
    if not all(0 < len(s) <= 100 for s in locations):
        raise ValueError("Both start and finish are required (US City, ST or ZIP)")
    initial = number(query.get("initial_gallons", "0"), 4, "initial_gallons")
    price = number(query["origin_price"], 8, "origin_price") if "origin_price" in query else None
    if initial > 50 or (price is not None and price <= 0):
        raise ValueError("Use 0–50 initial gallons and a positive origin price")
    start, finish = map(catalog().locate, locations)
    if start == finish:
        raise ValueError("Choose distinct locations")
    return start, finish, int(initial * PER_GALLON), price


@require_GET
def trip(request):
    q = request.GET
    compare = q.get("alternatives") == "true"
    try:
        args = inputs(q)
    except ValueError as exc:
        return JsonResponse({"error": str(exc)}, status=400)
    except FileNotFoundError:
        return JsonResponse({"error": "Local postal or fuel data missing. See README."}, status=503)
    try:
        options = plans(*args, alternatives=compare)
    except Unreachable as exc:
        return JsonResponse({"error": "No feasible plan in the modeled corridor",
                             "from_mile": exc.start / 1000, "to_mile": exc.end / 1000,
                             "available_miles": exc.available / 1000}, status=422)
    except RoutingError as exc:
        response = JsonResponse({"error": str(exc)}, status=exc.status)
        if exc.status == 429:
            response["Retry-After"] = "2"
        return response

    endpoints = dict(start=q["start"].strip(), finish=q["finish"].strip())
    if q.get("format") == "map":
        context = {**endpoints, "json_url": "?" + urlencode({**q.dict(), "format": "json"})}
        if compare:
            return render(request, "compare.html", {**context, **comparison(options)})
        result, road = options[0]
        return render(request, "map.html", {**context, **result, **drawing(road, result["stops"])})

    map_url = request.path + "?" + urlencode({**q.dict(), "format": "map"})
    if compare:
        body = {**endpoints, "map_url": map_url, "routes": [
            {**result, "map": geojson(result, road)} for result, road in options
        ]}
    else:
        result, road = options[0]
        body = {**result, **endpoints, "map_url": map_url, "map": geojson(result, road)}
    return JsonResponse(body, json_dumps_params={"separators": (",", ":")})


def geojson(result, road):
    features = [{"type": "Feature", "geometry": {"type": "LineString", "coordinates": road.points},
                 "properties": {"miles": result["distance_miles"]}}]
    for idx, stop in enumerate(result["stops"], 1):
        features.append({"type": "Feature", "geometry": {"type": "Point", "coordinates": stop["route_point"]},
                         "properties": {"stop": idx, "opis": stop["opis"], "gallons": stop["gallons"]}})
    return {"type": "FeatureCollection", "features": features}


urlpatterns = [path("api/route", trip)]
