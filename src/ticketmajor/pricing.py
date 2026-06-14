SURGE_PERCENT_PER_TIER = 5
PERCENT_DENOMINATOR = 100


def calculate_live_price(
    base_price_cents: int,
    sold_count: int,
    capacity: int,
) -> int:
    """Return the live price with additive 5% surge tiers.

    Every completed 10% of capacity sold adds 5% of the original base price.
    Active holds do not move the tier until checkout increments sold_count.
    Money is calculated with integer arithmetic and rounded half-up to cents.
    """
    _validate_inputs(
        base_price_cents=base_price_cents,
        sold_count=sold_count,
        capacity=capacity,
    )

    completed_tiers = sold_count * 10 // capacity
    increase_numerator = (
        base_price_cents
        * completed_tiers
        * SURGE_PERCENT_PER_TIER
    )
    price_increase_cents = _round_half_up_divide(
        numerator=increase_numerator,
        denominator=PERCENT_DENOMINATOR,
    )

    return base_price_cents + price_increase_cents


def _validate_inputs(
    base_price_cents: int,
    sold_count: int,
    capacity: int,
) -> None:
    if any(isinstance(value, bool) for value in (base_price_cents, sold_count, capacity)):
        raise ValueError("pricing inputs cannot be booleans")

    if any(not isinstance(value, int) for value in (base_price_cents, sold_count, capacity)):
        raise ValueError("pricing inputs must be integers")

    if base_price_cents <= 0:
        raise ValueError("base_price_cents must be greater than zero")

    if capacity <= 0:
        raise ValueError("capacity must be greater than zero")

    if sold_count < 0:
        raise ValueError("sold_count cannot be negative")

    if sold_count > capacity:
        raise ValueError("sold_count cannot exceed capacity")


def _round_half_up_divide(numerator: int, denominator: int) -> int:
    return (numerator + denominator // 2) // denominator
