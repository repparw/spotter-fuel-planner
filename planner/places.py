"""Load local data once. A postal centroid is a city estimate, never a pump pin."""
import csv
import math
import re
from collections import defaultdict
from dataclasses import dataclass
from decimal import Decimal
from functools import lru_cache
from io import TextIOWrapper
from pathlib import Path
from statistics import median
from zipfile import ZipFile

DATA = Path(__file__).resolve().parent.parent / "data"
STATES = set("AL AK AZ AR CA CO CT DE DC FL GA HI ID IL IN IA KS KY LA ME MD MA MI MN MS MO MT NE NV NH NJ NM NY NC ND OH OK OR PA RI SC SD TN TX UT VT VA WA WV WI WY".split())
CELL = .25
CORRIDOR = 3  # miles either side of the route
DEGREE = 69.093


def key(city, state):
    name = re.sub(r"^ST\.?\s+", "SAINT ", city.strip().upper())
    return re.sub(r"[^A-Z0-9]", "", name), state.strip().upper()


@dataclass(frozen=True)
class Station:
    opis: str
    name: str
    address: str
    city: str
    state: str
    xy: tuple
    price: Decimal


class Catalog:
    def __init__(self, postal, prices):
        towns = defaultdict(list)
        self.zips = {}
        for row in csv.reader(postal, delimiter="\t"):
            if row[0] == "US" and row[4] in STATES:
                xy = float(row[10]), float(row[9])
                towns[key(row[2], row[4])].append(xy)
                self.zips[row[1]] = xy
        self.cities = {k: tuple(map(median, zip(*coords))) for k, coords in towns.items()}

        # Repeated rack quotes have no timestamp. Use the lowest listed offer.
        by_id = {}
        self.rows = self.foreign = self.unmatched = 0
        for row in csv.DictReader(prices):
            self.rows += 1
            state = row["State"].strip().upper()
            if state not in STATES:
                self.foreign += 1
                continue
            city = row["City"].strip()
            xy = self.cities.get(key(city, state))
            if not xy:
                self.unmatched += 1
                continue
            price = Decimal(row["Retail Price"])
            if not price.is_finite() or price <= 0:
                raise ValueError("Invalid CSV price")
            code = row["OPIS Truckstop ID"].strip()
            if code not in by_id or price < by_id[code].price:
                by_id[code] = Station(code, row["Truckstop Name"].strip(), row["Address"].strip(),
                                      city, state, xy, price)
        self.matched = len(by_id)
        # No point paying more at an identical modeled location.
        cheapest = {}
        for station in sorted(by_id.values(), key=lambda s: (s.price, s.opis)):
            cheapest.setdefault(station.xy, station)
        if not cheapest:
            raise ValueError("No matching US stations")
        self.stations = list(cheapest.values())
        self.grid = defaultdict(list)
        for s in self.stations:
            x, y = s.xy
            self.grid[math.floor(x / CELL), math.floor(y / CELL)].append(s)

    def locate(self, value):
        if re.fullmatch(r"[0-9]{5}", value):
            xy = self.zips.get(value)
        elif value.count(",") == 1 and re.fullmatch(r"[\w .’'\-]+,\s*[a-zA-Z]{2}", value):
            xy = self.cities.get(key(*value.split(",")))
        else:
            xy = None
        if not xy:
            raise ValueError("Use a known US City, ST or five-digit ZIP code")
        return xy


@lru_cache(maxsize=1)
def catalog():
    with (ZipFile(DATA / "US.zip") as archive,
          TextIOWrapper(archive.open("US.txt"), encoding="utf-8") as postal,
          (DATA / "fuel-prices-for-be-assessment.csv").open(encoding="utf-8-sig", newline="") as prices):
        return Catalog(postal, prices)


def nearest(start, stations):
    x, y = start
    scale = math.cos(math.radians(y))
    def distance(s):
        return DEGREE * math.hypot((s.xy[0] - x) * scale, s.xy[1] - y)
    station = min(stations, key=distance)
    return station, distance(station)


def project(route, grid):
    """Return nearest point per station, then cheapest price per millimile."""
    best = {}
    pad_y = CORRIDOR / DEGREE
    for i, ((x, y), (u, v)) in enumerate(zip(route.points, route.points[1:])):
        cosine = math.cos(math.radians((y + v) / 2))
        pad_x = pad_y / cosine
        left, right = min(x, u) - pad_x, max(x, u) + pad_x
        bottom, top = min(y, v) - pad_y, max(y, v) + pad_y
        dx, dy = (u - x) * cosine, v - y
        norm = dx * dx + dy * dy
        if not norm:
            continue
        for gx in range(math.floor(left / CELL), math.floor(right / CELL) + 1):
            for gy in range(math.floor(bottom / CELL), math.floor(top / CELL) + 1):
                for station in grid.get((gx, gy), ()):
                    sx, sy = station.xy
                    if not (left <= sx <= right and bottom <= sy <= top):
                        continue
                    ax, ay = (sx - x) * cosine, sy - y
                    t = min(1, max(0, (ax * dx + ay * dy) / norm))
                    offset = DEGREE * math.hypot(ax - t * dx, ay - t * dy)
                    if offset > CORRIDOR or (station.opis in best and offset >= best[station.opis][0]):
                        continue
                    along = route.miles[i] + t * (route.miles[i+1] - route.miles[i])
                    point = [x + t * (u - x), y + t * dy]
                    best[station.opis] = offset, round(along * 1000), point, station

    offers = {}
    for offset, pos, point, station in best.values():
        if 0 < pos < round(route.miles[-1] * 1000):
            if pos not in offers or station.price < offers[pos][0].price:
                offers[pos] = station, point, offset
    return offers
