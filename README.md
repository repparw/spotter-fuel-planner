# Spotter fuel planner

A Django API that finds the lowest fuel purchase cost along a driving route. It can also compare routes from one OSRM request. See [the design notes](DESIGN.md) for the algorithm, assumptions and a worked example.

## Quick start

Use Python 3.12 or newer compatible with Django 6.1.4. Tested with Python 3.14.10. From the repository root on Linux or macOS, run the offline suite with no data files or API keys.

```sh
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
.venv/bin/python manage.py check
.venv/bin/python manage.py test
```

The 16 tests include 500 seeded comparisons against an independent dynamic programming solver. API tests mock the router and use synthetic fixtures.

## Run the API

Create the data directory and download US postal coordinates and optional state outlines.

```sh
mkdir -p data
curl -fSL https://download.geonames.org/export/zip/US.zip -o data/US.zip
curl -fSL https://raw.githubusercontent.com/nvkelso/natural-earth-vector/v5.1.2/geojson/ne_110m_admin_1_states_provinces.geojson -o data/states.geojson
```

Save the original assessment CSV as `data/fuel-prices-for-be-assessment.csv` without changing the headers or encoding. The attachment is excluded from Git. Without the CSV or US.zip, route requests return HTTP 503. Restart the server after changing data.

```sh
.venv/bin/python manage.py runserver 127.0.0.1:8000 --noreload
```

In a second terminal, or using the Params tab in Postman, send a GET request.

```sh
curl -G http://127.0.0.1:8000/api/route \
  --data-urlencode 'start=Dallas, TX' --data-urlencode 'finish=Houston, TX'
```

Open [the same trip as a map](http://127.0.0.1:8000/api/route?start=Dallas%2C%20TX&finish=Houston%2C%20TX&format=map) in a browser. The HTML includes its own SVG, with no tiles, JavaScript or third-party requests. A and B are the endpoints. Numbers correspond to purchases on the road. Keep at least a second between different trips.

## Request and response

| Query parameter | Meaning |
| --- | --- |
| `start`, `finish` | Required US `City, ST` or five-digit ZIP. No street addresses. |
| `initial_gallons` | Prepaid fuel already aboard, 0–50, up to four decimals. Defaults to 0. |
| `origin_price` | Optional positive USD/gallon quote for buying at departure, up to eight decimals. Defaults to a proxy from the nearest matched city. |
| `format` | `json` by default. Use `map` for a self-contained HTML view. |
| `alternatives` | Defaults to `false`. Set to `true` to compare up to three feasible routes. |

Try [Chicago to Nashville](http://127.0.0.1:8000/api/route?start=Chicago%2C+IL&finish=Nashville%2C+TN&alternatives=true&format=map). Select a route to see its purchases in USD, or hide markers to compare paths. One OSRM request with `alternatives=true` supplies the candidates. The same optimizer prices each path independently. Comparison JSON contains `start`, `finish`, `map_url` and a `routes` list of distinct feasible plans with GeoJSON, sorted by unrounded fuel cost. OSRM can return just one route. The cheapest result only applies to the returned candidates. If none are feasible the API returns 422.

The default JSON includes the total purchase cost, fuel used, bought and remaining, origin purchase, ordered stops, a relative `map_url`, and a GeoJSON FeatureCollection in `map`. The first feature is the full road LineString. Stop coordinates are **projected route points**, in longitude/latitude order. The CSV station address and distance from the estimated city center to the route are in each stop. Individual costs are rounded for display. The total rounds once, so the displayed lines may differ by a cent or two.

The recorded Dallas–Houston example returns `"distance_miles": 231.723` and `"total_cost_usd": "64.00"`. Buy 1.3307 gallons at departure and 21.8416 gallons in Wilmer at mile 13.307. A different road graph or postal file can change the result.

HTTP 400 covers invalid input, 405 unsupported methods, 422 unreachable routes or fuel gaps, 429 rate limiting, 502 invalid or unavailable upstream responses, 503 missing local data, and 504 timeouts. Infeasibility is specific to the modeled corridor. City centroids, estimated starting prices, omitted detours and zero safety margin make this unsuitable for navigation or dispatch.

## Data and network use

- [GeoNames US postal codes](https://download.geonames.org/export/zip/readme.txt) under [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/) supply local lookup coordinates. City coordinates are medians of ZIP points. [Natural Earth](https://www.naturalearthdata.com/about/terms-of-use/) provides the public-domain state outlines.
- Driving geometry comes from [OSRM](https://project-osrm.org/docs/v5.24.0/api/) via [FOSSGIS](https://routing.openstreetmap.de/about.html). Data © [OpenStreetMap contributors](https://www.openstreetmap.org/copyright), [ODbL](https://opendatacommons.org/licenses/odbl/index.html). [Fix the map](https://www.openstreetmap.org/fixthemap).
- Only the estimated endpoint coordinates go to the router, which logs requests. No price rows go out. The default is for light, private, single-process use. The client identifies itself and rate limits requests. One in-memory cache holds routes, projected stops and price estimates for 12 combinations of endpoints and comparison mode. JSON and map views share the same entry. A slow cache miss can block other requests in this single-process demo. No automatic retry. Follow the [usage policy](https://www.fossgis.de/arbeitsgruppen/osm-server/nutzungsbedingungen/). Do not load-test the public service. For broader use, set `OSRM_URL` to your own OSRM base URL and address process-wide throttling, data freshness and contact requirements.

For offline timing with your own saved OSRM response, run `.venv/bin/python benchmark.py path/to/route.json 'Dallas, TX' 'Houston, TX'` with the matching endpoints and local data.

This implementation was developed with AI assistance.
