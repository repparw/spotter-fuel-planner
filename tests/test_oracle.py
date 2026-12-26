import random
import unittest
from decimal import Decimal

from planner.fuel import Unreachable, optimize


CAPACITY = 500_000
PER_GALLON = 10_000


def oracle(distance, offers, initial, unit):
    """Enumerate every purchase in small range units, keeping cost by fuel left."""
    costs = {initial: Decimal(0)}
    previous = 0
    for position, price in sorted(offers) + [(distance, None)]:
        next_costs = {}
        for fuel, cost in costs.items():
            left = fuel - (position - previous)
            if left < 0:
                continue
            # Positive prices make buying more than the remaining trip unnecessary.
            limit = min(CAPACITY // unit, distance - position)
            for buy in range(max(0, limit - left) + 1):
                total = cost + price * buy if buy else cost
                after = left + buy
                if after not in next_costs or total < next_costs[after]:
                    next_costs[after] = total
        costs, previous = next_costs, position
    return min(costs.values()) * unit / PER_GALLON if costs else None


class FuelOracleTests(unittest.TestCase):
    def check_route(self, distance, offers, initial, expected):
        prices = {}
        for position, price in offers:
            prices[position] = min(price, prices.get(position, price))
        if expected is None:
            with self.assertRaises(Unreachable):
                optimize(distance, offers, initial)
            return

        plan = optimize(distance, offers, initial)
        self.assertIsInstance(plan, list)
        previous, reach, cost = -1, initial, Decimal(0)
        for position, buy in plan:
            self.assertIs(type(position), int)
            self.assertIs(type(buy), int)
            self.assertIn(position, prices)
            self.assertGreater(position, previous)
            self.assertGreater(buy, 0)
            self.assertGreaterEqual(reach, position)
            reach += buy
            self.assertLessEqual(reach - position, CAPACITY)
            cost += prices[position] * buy
            previous = position
        self.assertEqual(reach, max(distance, initial))
        self.assertEqual(cost / PER_GALLON, expected)

    def test_randomized(self):
        rng = random.Random(7241)
        for unit in (1, 50_000):
            for case in range(250):
                distance = rng.randint(1, 40)
                initial = rng.randint(0, 10)
                offers = [(rng.randrange(distance), Decimal(rng.randint(1, 8)) / 10)
                          for _ in range(rng.randrange(16))]
                if case % 2:
                    offers.append((0, Decimal("0.55")))
                with self.subTest(unit=unit, case=case):
                    expected = oracle(distance, offers, initial, unit)
                    self.check_route(distance * unit, [(p * unit, c) for p, c in offers],
                                     initial * unit, expected)

    def test_boundaries(self):
        cheap, high = Decimal("3.00000000000000001"), Decimal("3.00000000000000002")
        for distance, offers, initial, expected in [
            (1, [], CAPACITY, 0),
            (1, [], 0, None),
            (10_000, [(5_000, cheap), (0, cheap)], 0, cheap),
            (600_000, [(0, cheap), (200_000, high), (550_000, cheap)], 0,
             55 * cheap + 5 * high),
            (CAPACITY, [(0, high)], 0, high * 50),
            (CAPACITY + 1, [(0, cheap)], 0, None),
            (CAPACITY + 1, [(CAPACITY, cheap)], CAPACITY - 1, None),
            (CAPACITY + 1, [(CAPACITY, cheap)], CAPACITY, cheap / PER_GALLON),
            (2 * CAPACITY, [(CAPACITY, high), (0, cheap)], 0, (cheap + high) * 50),
            (2 * CAPACITY, [(0, cheap), (CAPACITY - 1, high)], 0, None),
            (3, [(1, high), (0, high), (1, cheap)], 0, (high + 2 * cheap) / PER_GALLON),
            (3, [(1, high), (0, cheap), (0, high)], 2, cheap / PER_GALLON),
        ]:
            with self.subTest(distance=distance, offers=offers, initial=initial):
                self.check_route(distance, offers, initial, expected)

    def test_dense_increasing_prices(self):
        # Each successive 10 millimiles beyond a full tank first fits at the next stop.
        n = 10_000
        offers = [(10 * i, Decimal(30_000 + i) / 10_000) for i in range(n + 1)]
        expected = 150 + sum(price for _, price in offers[1:]) * 10 / PER_GALLON
        self.check_route(CAPACITY + 10 * n, offers[::-1], 0, expected)
