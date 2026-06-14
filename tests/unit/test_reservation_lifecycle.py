from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest

from ticketmajor.errors import ExpiredHoldError
from ticketmajor.reservations import (
    CheckoutResult,
    HOLD_DURATION,
    Reservation,
    ReservationStatus,
    checkout_reservation,
    create_reservation,
)


def _now() -> datetime:
    return datetime(2026, 1, 1, 12, 0, 0, tzinfo=timezone.utc)


def _held_reservation(
    *,
    event_id: str = "event-1",
    locked_price_cents: int = 10_000,
    created_at: datetime | None = None,
) -> Reservation:
    return create_reservation(
        event_id=event_id,
        locked_price_cents=locked_price_cents,
        created_at=created_at or _now(),
    )


def test_new_reservation_is_created_in_held_state() -> None:
    reservation = _held_reservation()

    assert reservation.status == ReservationStatus.HELD


def test_reservation_uses_authoritative_creation_time_and_expires_five_minutes_later() -> None:
    authoritative_created_at = _now()

    reservation = _held_reservation(created_at=authoritative_created_at)

    assert reservation.created_at == authoritative_created_at
    assert reservation.expires_at == authoritative_created_at + HOLD_DURATION


def test_reservation_stores_live_price_as_locked_price() -> None:
    reservation = _held_reservation(locked_price_cents=12_345)

    assert reservation.locked_price_cents == 12_345


def test_valid_held_reservation_can_become_purchased() -> None:
    now = _now()
    reservation = _held_reservation(created_at=now)

    result = checkout_reservation(reservation, now=now + timedelta(minutes=1))

    assert isinstance(result, CheckoutResult)
    assert result.reservation.status == ReservationStatus.PURCHASED
    assert result.was_newly_purchased is True
    assert result.charged_price_cents == 10_000


def test_expired_reservation_cannot_become_purchased() -> None:
    now = _now()
    reservation = _held_reservation(created_at=now)

    with pytest.raises(ExpiredHoldError):
        checkout_reservation(reservation, now=reservation.expires_at)


def test_repeated_checkout_reports_no_new_purchase() -> None:
    now = _now()
    reservation = _held_reservation(created_at=now)

    first = checkout_reservation(reservation, now=now)
    second = checkout_reservation(first.reservation, now=now)

    assert first.was_newly_purchased is True
    assert second.was_newly_purchased is False
    assert second.reservation.status == ReservationStatus.PURCHASED
    assert second.charged_price_cents == first.charged_price_cents


def test_purchased_reservation_stays_idempotent_after_original_hold_expiry() -> None:
    now = _now()
    reservation = _held_reservation(created_at=now)
    first = checkout_reservation(reservation, now=now)

    second = checkout_reservation(
        first.reservation,
        now=reservation.expires_at + timedelta(seconds=1),
    )

    assert second.was_newly_purchased is False
    assert second.reservation == first.reservation
    assert second.charged_price_cents == first.charged_price_cents


def test_checkout_preserves_locked_price() -> None:
    now = _now()
    reservation = _held_reservation(locked_price_cents=12_345, created_at=now)

    result = checkout_reservation(reservation, now=now)

    assert result.reservation.locked_price_cents == 12_345
    assert result.charged_price_cents == 12_345


def test_reservation_creation_rejects_naive_timestamp() -> None:
    with pytest.raises(ValueError, match="timezone|aware|naive"):
        create_reservation(
            event_id="event-1",
            locked_price_cents=10_000,
            created_at=datetime(2026, 1, 1, 12, 0, 0),
        )


def test_checkout_rejects_naive_timestamp() -> None:
    reservation = _held_reservation()

    with pytest.raises(ValueError, match="timezone|aware|naive"):
        checkout_reservation(reservation, now=datetime(2026, 1, 1, 12, 0, 0))


def test_reservation_creation_rejects_empty_event_id() -> None:
    with pytest.raises(ValueError):
        create_reservation(event_id="", locked_price_cents=10_000, created_at=_now())


def test_reservation_creation_rejects_non_string_event_id() -> None:
    with pytest.raises(ValueError):
        create_reservation(event_id=123, locked_price_cents=10_000, created_at=_now())


@pytest.mark.parametrize("locked_price_cents", [0, -1])
def test_reservation_creation_rejects_non_positive_locked_price(
    locked_price_cents: int,
) -> None:
    with pytest.raises(ValueError):
        create_reservation(
            event_id="event-1",
            locked_price_cents=locked_price_cents,
            created_at=_now(),
        )


@pytest.mark.parametrize("locked_price_cents", [True, 10_000.0])
def test_reservation_creation_rejects_non_integer_locked_price(
    locked_price_cents: int,
) -> None:
    with pytest.raises(ValueError):
        create_reservation(
            event_id="event-1",
            locked_price_cents=locked_price_cents,
            created_at=_now(),
        )
