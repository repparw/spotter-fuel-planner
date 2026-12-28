"""Render a north-up overview with no tile server or client-side scripts."""
import json
import math
from functools import lru_cache

from .places import DATA


@lru_cache(maxsize=1)
def outlines():
    shapes = []
    path = DATA / "states.geojson"
    if not path.exists():
        return shapes
    for feature in json.loads(path.read_text())["features"]:
        geometry = feature["geometry"]
        polygons = geometry["coordinates"]
        if geometry["type"] == "Polygon":
            polygons = [polygons]
        for polygon in polygons:
            shapes.append((feature["properties"]["postal"], polygon[0]))
    return shapes


def badges(markers):
    """Offset crowded labels, keeping a leader back to the true projection."""
    placed = []
    for label, x, y in markers:
        candidates = [(x, y)]
        for radius in (40, 60, 80, 100):
            for i in range(12):
                angle = i * math.pi / 6
                candidates.append((round(x + radius * math.sin(angle)), round(y - radius * math.cos(angle))))
        for a, b in candidates:
            if 20 < a < 900 and 20 < b < 540 and all(math.hypot(a-u, b-v) >= 37 for u, v in placed):
                break
        else:
            a, b = x, y
        placed.append((a, b))
        yield label, x, y, a, b


def canvas(points):
    xs, ys = zip(*points)
    cx, cy = (min(xs) + max(xs)) / 2, (min(ys) + max(ys)) / 2
    cosine = math.cos(math.radians(cy))
    scale = min(796 / max(.01, (max(xs) - min(xs)) * cosine), 420 / max(.01, max(ys) - min(ys)))

    def pixel(point):
        return round(460 + (point[0] - cx) * scale * cosine, 1), round(280 - (point[1] - cy) * scale, 1)

    borders, labels = [], []
    for code, ring in outlines():
        pixels = list(map(pixel, ring))
        xx, yy = zip(*pixels)
        if max(xx) < 0 or min(xx) > 920 or max(yy) < 0 or min(yy) > 560:
            continue
        borders.append(line(pixels))
        x, y = (min(xx) + max(xx)) / 2, (min(yy) + max(yy)) / 2
        if 20 < x < 900 and 20 < y < 540 and max(xx) - min(xx) > 65 and max(yy) - min(yy) > 40:
            labels.append((code, int(x), int(y)))

    return pixel, dict(borders=borders, labels=labels)


def line(points):
    return " ".join(f"{x},{y}" for x, y in points)


def polyline(road, pixel):
    # Discard subpixel steps for display only, keeping all vertices for routing.
    visible = [pixel(road.points[0])]
    for point in road.points[1:]:
        p = pixel(point)
        if math.dist(p, visible[-1]) >= .8:
            visible.append(p)
    visible.append(pixel(road.points[-1]))
    return line(visible)


def drawing(road, stops):
    pixel, background = canvas(road.points)
    markers = [("A", *pixel(road.points[0])), ("B", *pixel(road.points[-1]))]
    markers.extend((str(i), *pixel(s["route_point"])) for i, s in enumerate(stops, 1))
    return dict(**background, route_line=polyline(road, pixel), markers=list(badges(markers)))


def amounts(markers):
    """Place dollar labels beside the actual points, nearest free slot first."""
    used = []
    for label, x, y in markers:
        slots = ((a, b) for a in (x + 72, x - 72, x + 196, x - 196) if 62 <= a <= 858
                 for b in range(24, 541, 36))
        free = ((a, b) for a, b in slots if all(abs(a-u) >= 120 or b != v for u, v in used)
                and all(abs(a-u) >= 65 or abs(b-v) >= 24 for _, u, v in markers))
        a, b = min(free, key=lambda p: math.dist(p, (x, y)), default=(None, None))
        if a is not None:
            used.append((a, b))
        yield label, x, y, a, b


def comparison(options):
    pixel, background = canvas(point for _, road in options for point in road.points)
    routes = []
    for color, (plan, road) in zip(("#006b64", "#c34a12", "#6544be"), options):
        markers = [("A  $" + plan["origin_purchase"]["cost_usd"], *pixel(road.points[0])),
                   ("B  Finish", *pixel(road.points[-1]))]
        markers.extend((f"{i}  ${s['cost_usd']}", *pixel(s["route_point"]))
                       for i, s in enumerate(plan["stops"], 1))
        routes.append(dict(**plan, color=color, path=polyline(road, pixel), markers=list(amounts(markers))))
    return dict(**background, routes=routes)
