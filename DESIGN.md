# Fuel planner design

**The router chooses the road. We choose where to buy fuel.** Given two US locations, return a map, purchases and total cost. A 500-mile range at 10 mpg means a 50-gallon tank.

## One trip by hand

Try `GET /api/route?start=Dallas%2C%20TX&finish=Houston%2C%20TX`. In the recorded 231.723-mile trip, departure fuel costs $2.864/gal. Wilmer costs $2.75566666/gal and is 13.307 miles away. Buy **1.3307 gallons** to reach it, then **21.8416** to finish. The bill is **$64.00** instead of $66.37 for buying everything at departure.

## Model and proof

Start empty by default. Buy at mile zero using the supplied origin price or a clearly labeled estimate from the nearest matched city. That city can be far away. We never ask the driver to visit it. Initial fuel is prepaid, so a 200-mile trip starting with 50 gallons costs $0 in new purchases and leaves 30 gallons. No terminal reserve or resale.

[The solver](planner/fuel.py) tracks **reach**, the farthest mile already paid for. At mile 120 with reach 200, you have 80 miles of range left. Driving changes your position, buying changes your reach. If the next position exceeds reach, report the gap. Otherwise buy only enough to extend reach to the target, never beyond the tank limit.

1. **A strictly cheaper station is reachable.** Target the first one. Any purchase needed before reaching it can be moved back to the current station without raising cost. Any extra purchase here can be deferred until that cheaper station. Keep fuel already aboard.
2. **None is reachable.** Fill up. All of that fuel is needed before a cheaper price can help, so replacing later purchases in this interval cannot raise cost. Treat the finish as a free station to prevent overbuying.

Each exchange preserves feasibility and gives an optimal choice for this leg. Equal prices favor buying earlier. We measure range in thousandths of a mile, so 10,000 units equal one gallon. Decimal arithmetic keeps fractional prices. Round the total once to cents, half up.

**Why a stack?** Scan right to left. Pop prices at least as high as the current one. For every earlier buyer, the nearer offer dominates those popped. The top is the first strictly cheaper stop. Cap that target at the current mile plus 500. Each position enters once and leaves at most once. Sorting takes O(n log n), the two passes O(n), and storage O(n).

**Where Dijkstra fits.** A node can be (position, remaining fuel). Buy one unit for a price or drive a feasible leg at zero purchase cost. Keeping just one arrival cost per position loses valuable fuel state. At our resolution a graph could have 500,001 tank levels per position. Branching roads, real detours or a penalty per stop would justify revisiting a graph or dynamic program.

## Walk the code

- [views.py](planner/views.py) validates city/state or ZIP inputs. [routing.py](planner/routing.py) fetches route candidates in one OSRM request and accumulates segment distances. [plan.py](planner/plan.py) caches the geometry, matched offers and origin estimate together for 12 endpoint and comparison-mode combinations. A new price or initial fuel quantity reuses them. The single-process lock prevents duplicate calls but a slow miss can delay other requests.
- [places.py](planner/places.py) drops 620 non-US rows from 8,151 quotes. All remaining rows matched US postal keys. Merge 6,626 distinct US IDs into 3,808 modeled points at city medians, keeping the cheapest untimestamped quote. That is optimistic.
- For each road segment, two standard-library binary searches select a longitude strip. Check latitude, project onto the segment in a local flat plane and interpolate road mileage. Keep each station's nearest projection within three miles. Exclude endpoint cities before merging equal mileages. For S segments, M modeled stations and K strip hits, matching costs O(S log M + K). A dense north–south route can cause many hits.
- [drawing.py](planner/drawing.py) draws an SVG with legible stop labels and no tile requests. Pins are route projections. No pump-level accuracy, detour miles, truck restrictions or safety margin are assumed. Verify these before real driving.
