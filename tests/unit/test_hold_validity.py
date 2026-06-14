from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest

from ticketmajor.reservations import Reservation, ReservationStatus


def _reservation(
    *,
    expires_at: datetime,
    status: ReservationStatus = ReservationStatus.HELD,
) -> Reservation:
    return Reservation(
        id="reservation-1",
        event_id="event-1",
        status=status,
        locked_price_cents=10_000,
        created_at=datetime(2026, 1, 1, 12, 0, 0, tzinfo=timezone.utc),
        expires_at=expires_at,
    )


def _utc_now() -> datetime:
    return datetime(2026, 1, 1, 12, 0, 0, tzinfo=timezone.utc)


def test_held_reservation_is_active_one_second_before_expiry() -> None:
    now = _utc_now()
    reservation = _reservation(expires_at=now + timedelta(seconds=1))

    assert reservation.is_hold_active(now)


def test_held_reservation_is_inactive_exactly_at_expiry() -> None:
    now = _utc_now()
    reservation = _reservation(expires_at=now)

    assert not reservation.is_hold_active(now)


def test_held_reservation_is_inactive_after_expiry() -> None:
    now = _utc_now()
    reservation = _reservation(expires_at=now - timedelta(seconds=1))

    assert not reservation.is_hold_active(now)


def test_purchased_reservation_is_not_held() -> None:
    now = _utc_now()
    reservation = _reservation(
        status=ReservationStatus.PURCHASED,
        expires_at=now + timedelta(minutes=5),
    )

    assert not reservation.is_hold_active(now)


def test_hold_validity_rejects_naive_now() -> None:
    aware_now = _utc_now()
    naive_now = aware_now.replace(tzinfo=None)
    reservation = _reservation(expires_at=aware_now + timedelta(minutes=5))

    with pytest.raises(ValueError, match="timezone|aware|naive"):
        reservation.is_hold_active(naive_now)


def test_hold_validity_rejects_naive_expires_at() -> None:
    now = _utc_now()
    reservation = _reservation(
        expires_at=(now + timedelta(minutes=5)).replace(tzinfo=None)
    )

    with pytest.raises(ValueError, match="timezone|aware|naive"):
        reservation.is_hold_active(now)
