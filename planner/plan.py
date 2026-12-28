"""Compose the road geometry, price estimates and exact fixed-route solution."""
from decimal import Decimal, ROUND_HALF_UP
from functools import lru_cache
from threading import Lock

from .fuel import PER_GALLON, Unreachable, optimize
from .places import CORRIDOR, catalog, nearest, project
from .routing import routes

_lock = Lock()


def usd(amount):
    return str(amount.quantize(Decimal(".01"), rounding=ROUND_HALF_UP))


@lru_cache(maxsize=12)
def corridor(start, finish, alternatives=False):
    roads = routes(start, finish, alternatives)
    data = catalog()
    candidates = [(road, project(road, data, (start, finish))) for road in roads]
    return candidates, nearest(start, data.stations)


def plans(start, finish, initial=0, origin_price=None, alternatives=False):
    # Simultaneous requests for the same pair share one cache miss.
    with _lock:
        candidates, origin = corridor(start, finish, alternatives)
    feasible = []
    for road, stations in candidates:
        try:
            result, cost = price_route(road, stations, origin, initial, origin_price)
        except Unreachable as exc:
            gap = exc
            continue
        if not any(road.points == other.points for _, _, other in feasible):
            feasible.append((cost, result, road))
    if not feasible:
        raise gap
    # Rank before cent rounding. Retain OSRM order on ties.
    feasible.sort(key=lambda item: item[0])
    return [(result, road) for _, result, road in feasible[:3]]


def price_route(road, stations, origin_estimate, initial, origin_price):
    proxy, gap = origin_estimate
    distance = round(road.miles[-1] * 1000)
    origin = {"source": "user"}
    if origin_price is None:
        origin_price = proxy.price
        origin = {"source": "estimated from nearest listed city", "proxy_city": f"{proxy.city}, {proxy.state}",
                  "proxy_opis": proxy.opis, "proxy_miles": round(gap, 2)}
    origin["usd_per_gallon"] = str(origin_price)
    prices = {pos: s.price for pos, (s, _, _) in stations.items()}
    prices[0] = origin_price
    purchases = optimize(distance, prices.items(), initial)

    stops = []
    cost = Decimal(0)
    reach = initial
    for pos, buy in purchases:
        price = prices[pos]
        gallons = Decimal(buy) / PER_GALLON
        amount = gallons * price
        cost += amount
        entry = {
            "mile": pos / 1000, "usd_per_gallon": str(price), "gallons": float(gallons),
            "cost_usd": usd(amount), "arrival_gallons": (reach - pos) / PER_GALLON,
            "departure_gallons": (reach + buy - pos) / PER_GALLON,
        }
        reach += buy
        if pos == 0:
            origin.update(entry)
            continue
        station, xy, offset = stations[pos]
        stops.append(dict(entry, opis=station.opis, name=station.name, address=station.address,
                          city=station.city, state=station.state, route_point=xy,
                          city_offset_miles=round(offset, 3)))
    origin.setdefault("gallons", 0)
    origin.setdefault("cost_usd", "0.00")
    return {
        "distance_miles": distance / 1000, "total_cost_usd": usd(cost),
        "gallons_used": distance / PER_GALLON, "gallons_bought": (reach - initial) / PER_GALLON,
        "initial_gallons": initial / PER_GALLON, "remaining_gallons": (reach - distance) / PER_GALLON,
        "origin_purchase": origin, "stops": stops, "candidate_count": len(stations),
        "model": {"mpg": 10, "tank_gallons": 50, "corridor_miles": CORRIDOR,
                  "limits": "Fixed driving route. City estimates projected onto road, no detours. "
                            "Prepaid initial fuel excluded. Origin estimate is a price proxy, not a station."},
        "attribution": {"routing": "OSRM / FOSSGIS", "data": "© OpenStreetMap contributors (ODbL)",
                        "copyright": "https://www.openstreetmap.org/copyright",
                        "fix_map": "https://www.openstreetmap.org/fixthemap",
                        "locations": "GeoNames (CC BY 4.0) https://www.geonames.org/"},
    }, cost
