from ticketmajor.errors import InventoryInvariantError


def calculate_availability(
    capacity: int,
    sold_count: int,
    active_hold_count: int,
) -> int:
    """Return remaining inventory after sold tickets and active holds."""
    _validate_inputs(
        capacity=capacity,
        sold_count=sold_count,
        active_hold_count=active_hold_count,
    )

    occupied_count = sold_count + active_hold_count
    if occupied_count > capacity:
        raise InventoryInvariantError(
            "sold tickets and active holds cannot exceed capacity"
        )

    return capacity - occupied_count


def _validate_inputs(
    capacity: int,
    sold_count: int,
    active_hold_count: int,
) -> None:
    if any(isinstance(value, bool) for value in (capacity, sold_count, active_hold_count)):
        raise ValueError("inventory inputs cannot be booleans")

    if any(not isinstance(value, int) for value in (capacity, sold_count, active_hold_count)):
        raise ValueError("inventory inputs must be integers")

    if capacity < 0:
        raise ValueError("capacity cannot be negative")

    if sold_count < 0:
        raise ValueError("sold_count cannot be negative")

    if active_hold_count < 0:
        raise ValueError("active_hold_count cannot be negative")
