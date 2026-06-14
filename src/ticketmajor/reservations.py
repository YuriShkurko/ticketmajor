from dataclasses import dataclass, replace
from datetime import datetime, timedelta
from enum import Enum
from uuid import uuid4

from ticketmajor.errors import ExpiredHoldError

HOLD_DURATION = timedelta(minutes=5)


class ReservationStatus(str, Enum):
    HELD = "held"
    PURCHASED = "purchased"


@dataclass(frozen=True)
class Reservation:
    id: str
    event_id: str
    status: ReservationStatus
    locked_price_cents: int
    created_at: datetime
    expires_at: datetime

    def is_hold_active(self, now: datetime) -> bool:
        """Return whether this reservation currently blocks inventory."""
        _ensure_timezone_aware("expires_at", self.expires_at)
        _ensure_timezone_aware("now", now)

        return self.status == ReservationStatus.HELD and now < self.expires_at


@dataclass(frozen=True)
class CheckoutResult:
    reservation: Reservation
    charged_price_cents: int
    was_newly_purchased: bool


def create_reservation(
    event_id: str,
    locked_price_cents: int,
    created_at: datetime,
) -> Reservation:
    _validate_event_id(event_id)
    _validate_locked_price(locked_price_cents)
    _ensure_timezone_aware("created_at", created_at)

    return Reservation(
        id=str(uuid4()),
        event_id=event_id,
        status=ReservationStatus.HELD,
        locked_price_cents=locked_price_cents,
        created_at=created_at,
        expires_at=created_at + HOLD_DURATION,
    )


def checkout_reservation(
    reservation: Reservation,
    now: datetime,
) -> CheckoutResult:
    _ensure_timezone_aware("now", now)

    if reservation.status == ReservationStatus.PURCHASED:
        # Already-purchased reservations are the idempotency key; repeat
        # checkout returns the same charge even after the original hold expires.
        return CheckoutResult(
            reservation=reservation,
            charged_price_cents=reservation.locked_price_cents,
            was_newly_purchased=False,
        )

    if not reservation.is_hold_active(now):
        raise ExpiredHoldError("reservation hold has expired")

    purchased_reservation = replace(reservation, status=ReservationStatus.PURCHASED)
    return CheckoutResult(
        reservation=purchased_reservation,
        charged_price_cents=reservation.locked_price_cents,
        was_newly_purchased=True,
    )


def _ensure_timezone_aware(name: str, value: datetime) -> None:
    if value.tzinfo is None or value.utcoffset() is None:
        raise ValueError(f"{name} must be timezone-aware")


def _validate_event_id(event_id: str) -> None:
    if not isinstance(event_id, str) or not event_id:
        raise ValueError("event_id must be a non-empty string")


def _validate_locked_price(locked_price_cents: int) -> None:
    if isinstance(locked_price_cents, bool):
        raise ValueError("locked_price_cents cannot be a boolean")

    if not isinstance(locked_price_cents, int):
        raise ValueError("locked_price_cents must be an integer")

    if locked_price_cents <= 0:
        raise ValueError("locked_price_cents must be greater than zero")
