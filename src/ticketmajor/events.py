from dataclasses import dataclass


@dataclass(frozen=True)
class Event:
    id: str
    capacity: int
    base_price_cents: int
    sold_count: int = 0


@dataclass(frozen=True)
class EventSnapshot:
    id: str
    capacity: int
    base_price_cents: int
    sold_count: int
    active_hold_count: int
    availability: int
    live_price_cents: int


def validate_event(
    event_id: str,
    capacity: int,
    base_price_cents: int,
) -> None:
    if not isinstance(event_id, str) or not event_id:
        raise ValueError("event_id must be a non-empty string")

    if any(isinstance(value, bool) for value in (capacity, base_price_cents)):
        raise ValueError("event numeric inputs cannot be booleans")

    if any(not isinstance(value, int) for value in (capacity, base_price_cents)):
        raise ValueError("event numeric inputs must be integers")

    if capacity <= 0:
        raise ValueError("capacity must be greater than zero")

    if base_price_cents <= 0:
        raise ValueError("base_price_cents must be greater than zero")
