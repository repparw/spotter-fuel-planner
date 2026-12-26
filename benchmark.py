"""Measure a real OSRM response replayed locally, never a public load test."""
import argparse
from decimal import Decimal, ROUND_HALF_UP
from io import BytesIO
import os
from pathlib import Path
from statistics import median
from time import perf_counter
from unittest.mock import patch

import django
from django.test import Client


def check(body):
    fuel = Decimal(str(body["initial_gallons"]))
    prev = cost = Decimal(0)
    for stop in [body["origin_purchase"], *body["stops"]]:
        mile = Decimal(str(stop.get("mile", 0)))
        fuel -= (mile - prev) / 10
        assert fuel >= 0 and mile >= prev
        bought = Decimal(str(stop["gallons"]))
        cost += bought * Decimal(stop["usd_per_gallon"])
        fuel += bought
        assert fuel <= 50
        prev = mile
    assert fuel - (Decimal(str(body["distance_miles"])) - prev) / 10 == Decimal(str(body["remaining_gallons"]))
    assert cost.quantize(Decimal(".01"), rounding=ROUND_HALF_UP) == Decimal(body["total_cost_usd"])
    assert len(body["map"]["features"]) == len(body["stops"]) + 1


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("response", type=Path)
    parser.add_argument("start")
    parser.add_argument("finish")
    args = parser.parse_args()
    raw = args.response.read_bytes()
    os.environ.setdefault("DJANGO_SETTINGS_MODULE", "planner.settings")
    django.setup()
    from planner import plan, routing
    from planner.places import catalog
    client = Client(HTTP_HOST="localhost")
    query = {"start": args.start, "finish": args.finish}
    t = perf_counter()
    catalog()
    print(f"Catalog load {(perf_counter()-t)*1000:.1f} ms")
    times = {"route replay": [], "cached JSON": [], "cached HTML map": []}
    with patch.object(routing, "urlopen", side_effect=lambda *a, **kw: BytesIO(raw)) as router:
        for i in range(8):
            plan.corridor.cache_clear()
            routing._fetch.cache_clear()
            routing._next_request = 0  # mocked transport only
            for mode, samples in times.items():
                t = perf_counter()
                response = client.get("/api/route", {**query, "format": "map" if "HTML" in mode else "json"})
                elapsed = (perf_counter() - t) * 1000
                assert response.status_code == 200, response.content[:200]
                if "HTML" in mode:
                    assert b"<svg" in response.content and body["total_cost_usd"].encode() in response.content
                else:
                    body = response.json()
                    check(body)
                if i:
                    samples.append(elapsed)
            assert router.call_count == i + 1
    print("Verified", body["distance_miles"], "mi,", len(body["stops"]), "stops, USD", body["total_cost_usd"])
    for name, times_ms in times.items():
        print(f"{name}: n={len(times_ms)}, median {median(times_ms):.2f} ms, range {min(times_ms):.2f}–{max(times_ms):.2f} ms")


if __name__ == "__main__":
    main()
