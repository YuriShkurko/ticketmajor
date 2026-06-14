from __future__ import annotations

import pytest

from ticketmajor.errors import InventoryInvariantError
from ticketmajor.inventory import calculate_availability


def test_full_capacity_is_available_when_nothing_is_sold_or_held() -> None:
    assert calculate_availability(capacity=10, sold_count=0, active_hold_count=0) == 10


def test_sold_and_active_holds_reduce_availability() -> None:
    assert calculate_availability(capacity=10, sold_count=3, active_hold_count=2) == 5


def test_exactly_full_inventory_has_zero_availability() -> None:
    assert calculate_availability(capacity=5, sold_count=2, active_hold_count=3) == 0


def test_oversold_inventory_raises_invariant_error() -> None:
    with pytest.raises(InventoryInvariantError):
        calculate_availability(capacity=5, sold_count=3, active_hold_count=3)


@pytest.mark.parametrize(
    ("capacity", "sold_count", "active_hold_count"),
    [
        (-1, 0, 0),
        (10, -1, 0),
        (10, 0, -1),
    ],
)
def test_negative_input_values_are_rejected(
    capacity: int,
    sold_count: int,
    active_hold_count: int,
) -> None:
    with pytest.raises(ValueError):
        calculate_availability(
            capacity=capacity,
            sold_count=sold_count,
            active_hold_count=active_hold_count,
        )


@pytest.mark.parametrize(
    ("capacity", "sold_count", "active_hold_count"),
    [
        (True, 0, 0),
        (10, True, 0),
        (10, 0, True),
    ],
)
def test_boolean_input_values_are_rejected(
    capacity: int,
    sold_count: int,
    active_hold_count: int,
) -> None:
    with pytest.raises(ValueError):
        calculate_availability(
            capacity=capacity,
            sold_count=sold_count,
            active_hold_count=active_hold_count,
        )


@pytest.mark.parametrize(
    ("capacity", "sold_count", "active_hold_count"),
    [
        (10.0, 0, 0),
        (10, 1.5, 0),
        (10, 0, 1.5),
    ],
)
def test_fractional_input_values_are_rejected(
    capacity: int,
    sold_count: int,
    active_hold_count: int,
) -> None:
    with pytest.raises(ValueError):
        calculate_availability(
            capacity=capacity,
            sold_count=sold_count,
            active_hold_count=active_hold_count,
        )
