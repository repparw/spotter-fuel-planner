"""Exact purchases along one ordered route. Fuel is measured in millimiles of range."""
from collections.abc import Iterable
from decimal import Decimal

PER_GALLON = 10_000
CAPACITY = 50 * PER_GALLON


class Unreachable(ValueError):
    def __init__(self, start, end, available):
        self.start, self.end, self.available = start, end, available
        super().__init__(f"Cannot reach mile {end/1000:g} from mile {start/1000:g}")


def optimize(distance: int, offers: Iterable[tuple[int, Decimal]], initial: int = 0) -> list[tuple[int, int]]:
    """Return (position, range bought). Fuel already in the tank is prepaid."""
    if distance <= 0 or not 0 <= initial <= CAPACITY:
        raise ValueError("Invalid distance or initial fuel")
    prices = {}
    for mile, price in offers:
        if not 0 <= mile < distance or not price.is_finite() or price <= 0:
            raise ValueError("Invalid offer")
        prices[mile] = min(price, prices.get(mile, price))

    # A free destination is cheaper than every pump. The stack top is
    # the nearest strictly cheaper offer ahead, possibly beyond one tank.
    positions = sorted(prices, reverse=True)
    prices[distance] = Decimal(0)
    stack = [distance]
    targets = [(distance, distance)]
    for mile in positions:
        while prices[stack[-1]] >= prices[mile]:
            stack.pop()
        targets.append((mile, min(mile + CAPACITY, stack[-1])))
        stack.append(mile)

    purchases = []
    # Reach is the farthest mile already paid for. Driving doesn't change it.
    previous, reach = 0, initial
    for mile, target in reversed(targets):
        if mile > reach:
            raise Unreachable(previous, mile, reach - previous)
        if target > reach:
            purchases.append((mile, target - reach))
            reach = target
        previous = mile
    return purchases
