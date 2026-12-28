import json
from io import BytesIO, StringIO
from unittest.mock import patch
from urllib.error import HTTPError
from xml.etree import ElementTree

from django.test import SimpleTestCase

from planner import plan, routing
from planner.places import Catalog, project
from planner.routing import METERS_PER_MILE, Route

POSTAL = """US	12345	Alpha	Test	TX	county	0			30	-100	4
US	23456	Beta	Test	TX	county	0			30	-95	4
US	34567	Gamma	Test	TX	county	0			30	-90	4
US	45678	Far	Test	TX	county	0			31	-95	4
US	56789	Saint Paul	Test	MN	county	0			44	-93	4
"""
PRICES = """OPIS Truckstop ID,Truckstop Name,Address,City,State,Rack ID,Retail Price
1,Start,Road,Alpha,TX,10,4.00
2,Costly,Road,Beta,TX,11,3.98
2,Save & Go,Road,Beta  ,TX,12,3.005
3,Different,Road,Beta,TX,13,3.5
4,Too far,Road,Far,TX,15,1.0
5,Foreign,Road,Alpha,ON,18,0.01
6,Unknown,Road,NoSuchTown,TX,19,0.5
"""
ARGS = {"start": "Alpha, TX", "finish": "34567"}


def payload(miles=600):
    return {"code": "Ok", "routes": [{
        "geometry": {"coordinates": [[-100, 30], [-90, 30]]},
        "legs": [{"annotation": {"distance": [miles * METERS_PER_MILE]}}],
        "distance": miles * METERS_PER_MILE,
    }]}


class ApiTests(SimpleTestCase):
    def setUp(self):
        self.catalog = Catalog(StringIO(POSTAL), StringIO(PRICES))
        self.enterContext(patch("planner.views.catalog", return_value=self.catalog))
        self.enterContext(patch("planner.plan.catalog", return_value=self.catalog))
        self.fetch = self.enterContext(patch("planner.routing.urlopen"))
        self.fetch.return_value = BytesIO(json.dumps(payload()).encode())
        self.enterContext(patch("planner.routing._next_request", 0))
        plan.corridor.cache_clear()
        self.addCleanup(plan.corridor.cache_clear)

    def get(self, **overrides):
        return self.client.get("/api/route", {**ARGS, **overrides})

    def test_default_empty_buy_only_to_cheaper_then_finish(self):
        response = self.get()
        self.assertEqual(response.status_code, 200)
        p = response.json()
        self.assertEqual(p["distance_miles"], 600)
        self.assertEqual(p["total_cost_usd"], "210.15")
        self.assertEqual(p["origin_purchase"]["gallons"], 30)
        self.assertEqual(p["candidate_count"], 1)
        stop, = p["stops"]
        self.assertEqual((stop["mile"], stop["opis"], stop["gallons"]), (300, "2", 30))
        self.assertEqual(p["remaining_gallons"], 0)
        self.assertEqual(p["map"]["features"][1]["geometry"]["coordinates"], [-95, 30])
        page = self.client.get(p["map_url"])
        self.assertContains(page, "Save &amp; Go")
        self.assertContains(page, "fixthemap")
        svg = b"<svg" + page.content.split(b"<svg")[1].split(b"</svg>")[0] + b"</svg>"
        ElementTree.fromstring(svg)
        self.assertEqual(self.get(initial_gallons="50").json()["total_cost_usd"], "30.05")
        self.assertEqual(self.get(origin_price="2.50").json()["total_cost_usd"], "155.05")
        self.fetch.assert_called_once()
        request = self.fetch.call_args.args[0]
        self.assertIn("-100.000000,30.000000;-90.000000,30.000000", request.full_url)
        self.assertIn("annotations=distance", request.full_url)
        self.assertNotIn("alternatives", request.full_url)
        self.assertNotIn("routes", p)

    def test_compare_one_route_map_and_fuel_changes_share_one_call(self):
        p = self.get(alternatives="true").json()
        route, = p["routes"]
        self.assertEqual(route["total_cost_usd"], "210.15")
        page = self.client.get(p["map_url"])
        self.assertContains(page, "Lowest cost")
        svg = b"<svg" + page.content.split(b"<svg")[1].split(b"</svg>")[0] + b"</svg>"
        labels = list(ElementTree.fromstring(svg).itertext())
        self.assertIn("1  $90.15", labels)
        self.assertIn("A  $120.00", labels)
        prepaid = self.get(alternatives="true", initial_gallons="50").json()
        self.assertEqual(prepaid["routes"][0]["total_cost_usd"], "30.05")
        self.fetch.assert_called_once()
        self.assertIn("&alternatives=true", self.fetch.call_args.args[0].full_url)

    def test_compare_ranks_distinct_feasible_routes_by_spend_before_limiting(self):
        def via(miles, latitude):
            road = payload(miles)["routes"][0]
            road["geometry"]["coordinates"].insert(1, [-95, latitude])
            road["legs"][0]["annotation"]["distance"] = [miles * METERS_PER_MILE / 2] * 2
            return road

        # The 450 mile route via Far has cheaper fuel than the 400 mile route.
        options = [via(800, 28), via(400, 27), via(450, 31), via(450, 31),
                   via(410, 26), via(300, 29)]
        self.fetch.return_value = BytesIO(json.dumps({"code": "Ok", "routes": options}).encode())
        p = self.get(alternatives="true").json()
        self.assertEqual([(r["distance_miles"], r["total_cost_usd"]) for r in p["routes"]],
                         [(450, "112.50"), (300, "120.00"), (400, "160.00")])
        self.assertEqual(p["routes"][0]["map"]["features"][1]["geometry"]["coordinates"], [-95, 31])
        page = self.client.get(p["map_url"])
        self.assertContains(page, 'type="radio"', count=3)
        self.assertContains(page, "Lowest cost", count=1)
        self.fetch.assert_called_once()

    def test_compare_no_feasible_route(self):
        self.fetch.return_value = BytesIO(json.dumps(payload(1100)).encode())
        self.assertEqual(self.get(alternatives="true").status_code, 422)

    def test_prepaid_short_trip(self):
        self.fetch.return_value = BytesIO(json.dumps(payload(201.123)).encode())
        p = self.get(initial_gallons="25").json()
        self.assertEqual((p["total_cost_usd"], p["remaining_gallons"], p["stops"]), ("0.00", 4.8877, []))

    def test_fractional_gallons_round_once_half_up(self):
        self.fetch.return_value = BytesIO(json.dumps(payload(10)).encode())
        p = self.get(origin_price="1.005").json()
        self.assertEqual(p["total_cost_usd"], "1.01")

    def test_unreachable_reports_bad_leg(self):
        self.fetch.return_value = BytesIO(json.dumps(payload(1000.004)).encode())
        r = self.get()
        self.assertEqual(r.status_code, 422)
        self.assertEqual(r.json()["to_mile"], 500.002)
        self.assertEqual((r.json()["from_mile"], r.json()["available_miles"]), (0, 500))

    def test_bad_input_never_calls_router(self):
        for changes in [{"alternatives": "3"}, {"start": ""}, {"start": "Toronto, ON"}, {"finish": "12345"},
                        {"finish": "00000"}, {"start": "Alpha, TX, US"}, {"finish": "Beta"},
                        {"initial_gallons": "NaN"}, {"initial_gallons": "50.0001"},
                        {"initial_gallons": "-1"}, {"origin_price": "0"}, {"origin_price": "1e10"},
                        {"format": "csv"}, {"mpg": "15"}, {"finish": ["12345", "34567"]}]:
            with self.subTest(changes=changes):
                self.assertEqual(self.get(**changes).status_code, 400)
        self.assertEqual(self.client.post("/api/route", ARGS).status_code, 405)
        self.fetch.assert_not_called()

    def test_local_limit_and_cached_pair(self):
        self.assertEqual(self.get().status_code, 200)
        self.assertEqual(self.get(start="34567", finish="12345").status_code, 429)
        self.assertEqual(self.get(start="12345").status_code, 200)
        self.fetch.assert_called_once()

    def test_router_errors_are_not_cached(self):
        for error, expected in [
            (TimeoutError(), 504),
            (HTTPError("local", 429, "Busy", {}, BytesIO()), 429),
            (HTTPError("local", 400, "NoRoute", {}, BytesIO(b'{"code":"NoRoute"}')), 422),
            (BytesIO(b'{"code":"NoSegment"}'), 422),
            (BytesIO(b'not JSON'), 502),
            (BytesIO(b'{"code":"Ok","routes":[]}'), 502),
        ]:
            with self.subTest(expected=expected), patch("planner.routing._next_request", 0):
                self.fetch.side_effect = [error]
                self.assertEqual(self.get().status_code, expected)

    def test_bad_annotation_lengths(self):
        p = payload()
        p["routes"][0]["legs"][0]["annotation"]["distance"].append(5)
        self.fetch.return_value = BytesIO(json.dumps(p).encode())
        self.assertEqual(self.get().status_code, 502)

    def test_snapped_origin_cannot_hide_another_offer_at_the_same_mile(self):
        postal = POSTAL + "US\t12346\tTwin\tTest\tTX\tcounty\t0\t\t\t30.01\t-100\t4\n"
        prices = PRICES + "7,Twin pump,Road,Twin,TX,20,5.00\n"
        data = Catalog(StringIO(postal), StringIO(prices))
        road = Route([[-100.01, 30], [-99.01, 30]], [0, 60])
        offers = project(road, data, (data.locate("12345"),))
        self.assertEqual(offers[600][0].opis, "7")

    def test_catalog_and_nearest_segment(self):
        c = self.catalog
        self.assertEqual((c.foreign, c.unmatched, c.matched, len(c.stations)), (1, 1, 4, 3))
        self.assertEqual(c.locate("st. PAUL, mn"), (-93, 44))
        # The route passes Beta twice. The second segment is closer.
        road = Route([[-100, 30.02], [-90, 30.02], [-90, 30], [-90, 30], [-100, 30]],
                     [0, 600, 602, 602, 1202])
        offers = project(road, c)
        self.assertEqual(list(offers), [902000])
        self.assertEqual(offers[902000][0].name, "Save & Go")
