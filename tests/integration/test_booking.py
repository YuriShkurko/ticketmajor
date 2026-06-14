from sqlalchemy import func, select, text

import pytest

from ticketmajor.booking import PostgresBookingService
from ticketmajor.db.models import ReservationRecord
from ticketmajor.errors import ExpiredHoldError, SoldOutError
from ticketmajor.events import Event
from ticketmajor.reservations import HOLD_DURATION, ReservationStatus

pytestmark = pytest.mark.integration


def test_persistence_across_service_instances(session_factory) -> None:
    service_a = PostgresBookingService(session_factory=session_factory)
    service_b = PostgresBookingService(session_factory=session_factory)

    _create_event(service_a, capacity=5)

    snapshot = service_b.get_event("event-1")

    assert snapshot.capacity == 5
    assert snapshot.base_price_cents == 10_000
    assert snapshot.sold_count == 0
    assert snapshot.active_hold_count == 0
    assert snapshot.availability == 5
    assert snapshot.live_price_cents == 10_000


def test_list_events_returns_canonical_snapshots(session_factory) -> None:
    service = PostgresBookingService(session_factory=session_factory)
    _create_event(
        service,
        event_id="alpha-night",
        capacity=10,
        base_price_cents=10_000,
    )
    _create_event(
        service,
        event_id="beta-night",
        capacity=10,
        base_price_cents=8_000,
    )
    alpha_hold = service.reserve_ticket("alpha-night")
    beta_hold = service.reserve_ticket("beta-night")
    service.checkout_reservation(beta_hold.id)

    snapshots = service.list_events()

    assert [snapshot.id for snapshot in snapshots] == ["alpha-night", "beta-night"]
    assert snapshots[0] == service.get_event("alpha-night")
    assert snapshots[1] == service.get_event("beta-night")
    assert snapshots[0].active_hold_count == 1
    assert snapshots[1].sold_count == 1
    assert snapshots[1].live_price_cents == 8_400
    assert alpha_hold.status == ReservationStatus.HELD


def test_successful_reservation(session_factory) -> None:
    service = PostgresBookingService(session_factory=session_factory)
    event = _create_event(service)

    reservation = service.reserve_ticket(event_id=event.id)
    snapshot = service.get_event(event.id)

    assert reservation.status == ReservationStatus.HELD
    assert reservation.locked_price_cents == 10_000
    assert reservation.expires_at - reservation.created_at == HOLD_DURATION
    assert snapshot.sold_count == 0
    assert snapshot.active_hold_count == 1
    assert snapshot.availability == 0


def test_sold_out_reservation_commits_no_extra_hold(session_factory) -> None:
    service = PostgresBookingService(session_factory=session_factory)
    event = _create_event(service)
    service.reserve_ticket(event_id=event.id)
    before = service.get_event(event.id)

    with pytest.raises(SoldOutError):
        service.reserve_ticket(event_id=event.id)

    after = service.get_event(event.id)
    assert after.sold_count == before.sold_count
    assert after.active_hold_count == before.active_hold_count
    assert after.availability == before.availability
    assert _reservation_count(session_factory, event.id) == 1


def test_successful_checkout(session_factory) -> None:
    service = PostgresBookingService(session_factory=session_factory)
    event = _create_event(service)
    reservation = service.reserve_ticket(event_id=event.id)

    purchase = service.checkout_reservation(reservation_id=reservation.id)
    snapshot = service.get_event(event.id)

    assert purchase.reservation.status == ReservationStatus.PURCHASED
    assert purchase.was_newly_purchased is True
    assert purchase.charged_price_cents == reservation.locked_price_cents
    assert snapshot.sold_count == 1
    assert snapshot.active_hold_count == 0
    assert snapshot.availability == 0


def test_idempotent_checkout(session_factory) -> None:
    service = PostgresBookingService(session_factory=session_factory)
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
    assert snapshot.availability == 0


def test_expired_hold_releases_capacity_without_cleanup(session_factory) -> None:
    service = PostgresBookingService(session_factory=session_factory)
    event = _create_event(service)
    first_hold = service.reserve_ticket(event_id=event.id)
    _expire_reservation(session_factory, first_hold.id)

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


def test_surge_pricing(session_factory) -> None:
    service = PostgresBookingService(session_factory=session_factory)
    event = _create_event(service, capacity=10)

    user_a_hold = service.reserve_ticket(event_id=event.id)
    assert user_a_hold.locked_price_cents == 10_000

    user_b_hold = service.reserve_ticket(event_id=event.id)
    service.checkout_reservation(reservation_id=user_b_hold.id)

    repriced_event = service.get_event(event.id)
    assert repriced_event.sold_count == 1
    assert repriced_event.live_price_cents == 10_500

    user_c_hold = service.reserve_ticket(event_id=event.id)
    assert user_c_hold.locked_price_cents == 10_500
    assert user_a_hold.locked_price_cents == 10_000

    user_a_purchase = service.checkout_reservation(reservation_id=user_a_hold.id)

    assert user_a_purchase.charged_price_cents == 10_000
    assert user_a_purchase.reservation.locked_price_cents == 10_000


def _create_event(
    service: PostgresBookingService,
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


def _reservation_count(session_factory, event_id: str) -> int:
    with session_factory() as session:
        return session.execute(
            select(func.count())
            .select_from(ReservationRecord)
            .where(ReservationRecord.event_id == event_id)
        ).scalar_one()


def _expire_reservation(session_factory, reservation_id: str) -> None:
    """Backdate a real Postgres hold so the next service read sees it expired."""
    with session_factory.begin() as session:
        session.execute(
            text(
                "update reservations "
                "set created_at = clock_timestamp() - interval '10 minutes', "
                "expires_at = clock_timestamp() - interval '1 second' "
                "where id = :reservation_id"
            ),
            {"reservation_id": reservation_id},
        )
