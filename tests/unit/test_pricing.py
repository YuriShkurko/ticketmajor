from __future__ import annotations

import pytest

from ticketmajor.pricing import calculate_live_price


def test_zero_sold_tickets_returns_base_price() -> None:
    assert calculate_live_price(base_price_cents=10_000, sold_count=0, capacity=100) == 10_000


def test_nine_of_one_hundred_sold_does_not_increase_price() -> None:
    assert calculate_live_price(base_price_cents=10_000, sold_count=9, capacity=100) == 10_000


def test_ten_of_one_hundred_sold_adds_five_percent() -> None:
    assert calculate_live_price(base_price_cents=10_000, sold_count=10, capacity=100) == 10_500


def test_twenty_of_one_hundred_sold_adds_ten_percent_from_base_price() -> None:
    assert calculate_live_price(base_price_cents=10_000, sold_count=20, capacity=100) == 11_000


def test_one_of_five_sold_represents_twenty_percent_sold() -> None:
    assert calculate_live_price(base_price_cents=10_000, sold_count=1, capacity=5) == 11_000


def test_capacity_not_divisible_by_ten_uses_completed_percentage_tiers() -> None:
    assert calculate_live_price(base_price_cents=10_000, sold_count=2, capacity=6) == 11_500


@pytest.mark.parametrize("base_price_cents", [0, -1])
def test_base_price_must_be_greater_than_zero(base_price_cents: int) -> None:
    with pytest.raises(ValueError):
        calculate_live_price(
            base_price_cents=base_price_cents,
            sold_count=0,
            capacity=100,
        )


@pytest.mark.parametrize("capacity", [0, -1])
def test_invalid_capacity_is_rejected(capacity: int) -> None:
    with pytest.raises(ValueError):
        calculate_live_price(base_price_cents=10_000, sold_count=0, capacity=capacity)


def test_sold_count_below_zero_is_rejected() -> None:
    with pytest.raises(ValueError):
        calculate_live_price(base_price_cents=10_000, sold_count=-1, capacity=100)


def test_sold_count_greater_than_capacity_is_rejected() -> None:
    with pytest.raises(ValueError):
        calculate_live_price(base_price_cents=10_000, sold_count=101, capacity=100)


@pytest.mark.parametrize(
    ("base_price_cents", "sold_count", "capacity"),
    [
        (True, 0, 100),
        (10_000, True, 100),
        (10_000, 0, True),
        (10_000.0, 0, 100),
        (10_000, 1.5, 100),
        (10_000, 0, 100.0),
    ],
)
def test_pricing_inputs_must_be_real_integers(
    base_price_cents: int,
    sold_count: int,
    capacity: int,
) -> None:
    with pytest.raises(ValueError):
        calculate_live_price(
            base_price_cents=base_price_cents,
            sold_count=sold_count,
            capacity=capacity,
        )


def test_fractional_minor_unit_price_rounds_half_up() -> None:
    assert calculate_live_price(base_price_cents=199, sold_count=10, capacity=100) == 209
