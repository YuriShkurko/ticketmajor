from __future__ import annotations

import pytest

from ticketmajor.errors import ExpiredHoldError, SoldOutError
from ticketmajor.events import Event
from ticketmajor.in_memory_booking import InMemoryBookingService
from ticketmajor.reservations import HOLD_DURATION, ReservationStatus


def test_successful_reservation_holds_one_ticket_at_locked_live_price(
    service: InMemoryBookingService,
    clock,
) -> None:
    event = _create_event(service)

    reservation = service.reserve_ticket(event_id=event.id)
    held_snapshot = service.get_event(event.id)

    assert held_snapshot.sold_count == 0
    assert held_snapshot.active_hold_count == 1
    assert held_snapshot.availability == 0
    assert reservation.status == ReservationStatus.HELD
    assert reservation.locked_price_cents == 10_000
    assert reservation.expires_at == clock.now() + HOLD_DURATION


def test_second_reservation_receives_sold_out_when_only_ticket_is_held(
    service: InMemoryBookingService,
) -> None:
    event = _create_event(service)
    service.reserve_ticket(event_id=event.id)
    held_snapshot_before = service.get_event(event.id)

    with pytest.raises(SoldOutError):
        service.reserve_ticket(event_id=event.id)

    held_snapshot_after = service.get_event(event.id)
    assert held_snapshot_after.sold_count == held_snapshot_before.sold_count
    assert held_snapshot_after.active_hold_count == held_snapshot_before.active_hold_count
    assert held_snapshot_after.availability == held_snapshot_before.availability


def test_successful_checkout_purchases_valid_hold_at_locked_price(
    service: InMemoryBookingService,
) -> None:
    event = _create_event(service)
    reservation = service.reserve_ticket(event_id=event.id)

    purchase = service.checkout_reservation(reservation_id=reservation.id)
    purchased_snapshot = service.get_event(event.id)

    assert purchase.was_newly_purchased is True
    assert purchase.charged_price_cents == reservation.locked_price_cents
    assert purchased_snapshot.sold_count == 1
    assert purchased_snapshot.active_hold_count == 0
    assert purchased_snapshot.availability == 0


def test_expired_hold_cannot_checkout_and_capacity_can_be_reserved_again(
    service: InMemoryBookingService,
    clock,
) -> None:
    event = _create_event(service)
    first_hold = service.reserve_ticket(event_id=event.id)

    clock.advance(HOLD_DURATION)

    before_checkout = service.get_event(event.id)
    assert before_checkout.sold_count == 0
    assert before_checkout.active_hold_count == 0
    assert before_checkout.availability == 1

    with pytest.raises(ExpiredHoldError):
        service.checkout_reservation(reservation_id=first_hold.id)

    after_checkout = service.get_event(event.id)
    assert after_checkout == before_checkout

    second_hold = service.reserve_ticket(event_id=event.id)
    held_again_snapshot = service.get_event(event.id)

    assert second_hold.status == ReservationStatus.HELD
    assert held_again_snapshot.sold_count == 0
    assert held_again_snapshot.active_hold_count == 1
    assert held_again_snapshot.availability == 0


def test_repeated_checkout_is_idempotent(service: InMemoryBookingService) -> None:
    event = _create_event(service)
    reservation = service.reserve_ticket(event_id=event.id)

    first_purchase = service.checkout_reservation(reservation_id=reservation.id)
    second_purchase = service.checkout_reservation(reservation_id=reservation.id)
    snapshot = service.get_event(event.id)

    assert first_purchase.was_newly_purchased is True
    assert second_purchase.was_newly_purchased is False
    assert second_purchase.charged_price_cents == first_purchase.charged_price_cents
    assert snapshot.sold_count == 1
    assert snapshot.active_hold_count == 0


def test_old_hold_keeps_old_price_while_new_hold_gets_surged_price(
    service: InMemoryBookingService,
) -> None:
    event = _create_event(service, capacity=10)

    user_a_hold = service.reserve_ticket(event_id=event.id)
    assert user_a_hold.locked_price_cents == 10_000
    assert service.get_event(event.id).live_price_cents == 10_000

    user_b_hold = service.reserve_ticket(event_id=event.id)
    service.checkout_reservation(reservation_id=user_b_hold.id)

    repriced_event = service.get_event(event.id)
    assert repriced_event.live_price_cents == 10_500

    user_c_hold = service.reserve_ticket(event_id=event.id)
    assert user_c_hold.locked_price_cents == 10_500
    assert user_a_hold.locked_price_cents == 10_000

    user_a_purchase = service.checkout_reservation(reservation_id=user_a_hold.id)

    assert user_a_purchase.charged_price_cents == 10_000
    assert user_a_purchase.reservation.locked_price_cents == 10_000


@pytest.mark.parametrize(
    ("event_id", "capacity", "base_price_cents"),
    [
        ("", 1, 10_000),
        (123, 1, 10_000),
        ("event-1", 0, 10_000),
        ("event-1", -1, 10_000),
        ("event-1", True, 10_000),
        ("event-1", 1.5, 10_000),
        ("event-1", 1, 0),
        ("event-1", 1, -1),
        ("event-1", 1, True),
        ("event-1", 1, 10_000.0),
    ],
)
def test_event_creation_rejects_invalid_inputs(
    service: InMemoryBookingService,
    event_id: str,
    capacity: int,
    base_price_cents: int,
) -> None:
    with pytest.raises(ValueError):
        service.create_event(
            event_id=event_id,
            capacity=capacity,
            base_price_cents=base_price_cents,
        )


def test_unknown_identifiers_raise_key_error(service: InMemoryBookingService) -> None:
    with pytest.raises(KeyError):
        service.get_event("missing-event")
    with pytest.raises(KeyError):
        service.reserve_ticket(event_id="missing-event")
    with pytest.raises(KeyError):
        service.checkout_reservation(reservation_id="missing-reservation")


def test_duplicate_event_id_is_rejected(service: InMemoryBookingService) -> None:
    _create_event(service)

    with pytest.raises(ValueError):
        service.create_event(event_id="event-1", capacity=1, base_price_cents=10_000)


def _create_event(
    service: InMemoryBookingService,
    *,
    event_id: str = "event-1",
    capacity: int = 1,
    base_price_cents: int = 10_000,
) -> Event:
    return service.create_event(
        event_id=event_id,
        capacity=capacity,
        base_price_cents=base_price_cents,
    )
