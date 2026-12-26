"""Exact purchases along one ordered route. Fuel is measured in millimiles of range."""
from decimal import Decimal

PER_GALLON = 10_000
CAPACITY = 50 * PER_GALLON


class Unreachable(ValueError):
    def __init__(self, start, end, available):
        self.start, self.end, self.available = start, end, available
        super().__init__(f"Cannot reach mile {end/1000:g} from mile {start/1000:g}")


def optimize(distance: int, offers: list[tuple[int, Decimal]], initial: int = 0) -> list[tuple[int, int]]:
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
    positions = sorted(prices)
    prices[distance] = Decimal(0)
    stack = [distance]
    targets = {}
    for mile in reversed(positions):
        while prices[stack[-1]] >= prices[mile]:
            stack.pop()
        targets[mile] = min(CAPACITY, stack[-1] - mile)
        stack.append(mile)

    purchases = []
    previous, tank = 0, initial
    for mile in [*positions, distance]:
        leg = mile - previous
        if leg > tank:
            raise Unreachable(previous, mile, tank)
        tank -= leg
        buy = targets.get(mile, 0) - tank
        if buy > 0:
            purchases.append((mile, buy))
            tank += buy
        previous = mile
    return purchases
