from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from threading import Barrier

import pytest
from sqlalchemy import func, select

from ticketmajor.booking import PostgresBookingService
from ticketmajor.db.models import ReservationRecord
from ticketmajor.errors import SoldOutError
from ticketmajor.reservations import ReservationStatus

pytestmark = [pytest.mark.integration, pytest.mark.concurrency]

CONCURRENT_ATTEMPTS = 100
EVENT_CAPACITY = 5


@dataclass(frozen=True)
class AttemptOutcome:
    """Normalized result from one concurrent worker."""

    kind: str
    detail: str | None = None


def test_simultaneous_reservations_create_exactly_capacity_holds(
    session_factory,
) -> None:
    service = PostgresBookingService(session_factory=session_factory)
    event = service.create_event(
        event_id="event-1",
        capacity=EVENT_CAPACITY,
        base_price_cents=10_000,
    )

    outcomes = _run_concurrently(
        session_factory,
        lambda worker_service: _reserve_ticket(worker_service, event.id)
    )

    assert _count(outcomes, "held") == EVENT_CAPACITY
    assert _count(outcomes, "sold_out") == CONCURRENT_ATTEMPTS - EVENT_CAPACITY
    assert _unexpected(outcomes) == []

    snapshot = service.get_event(event.id)
    assert snapshot.sold_count == 0
    assert snapshot.active_hold_count == EVENT_CAPACITY
    assert snapshot.availability == 0
    assert snapshot.sold_count + snapshot.active_hold_count <= snapshot.capacity
    assert _reservation_count(session_factory, event.id) == EVENT_CAPACITY
    assert _reservation_status_count(
        session_factory,
        event.id,
        ReservationStatus.HELD,
    ) == EVENT_CAPACITY
    assert _reservation_status_count(
        session_factory,
        event.id,
        ReservationStatus.PURCHASED,
    ) == 0


def test_simultaneous_complete_booking_flows_create_exactly_capacity_purchases(
    session_factory,
) -> None:
    service = PostgresBookingService(session_factory=session_factory)
    event = service.create_event(
        event_id="event-1",
        capacity=EVENT_CAPACITY,
        base_price_cents=10_000,
    )

    outcomes = _run_concurrently(
        session_factory,
        lambda worker_service: _reserve_and_checkout(worker_service, event.id)
    )

    assert _count(outcomes, "purchased") == EVENT_CAPACITY
    assert _count(outcomes, "sold_out") == CONCURRENT_ATTEMPTS - EVENT_CAPACITY
    assert _unexpected(outcomes) == []

    snapshot = service.get_event(event.id)
    assert snapshot.sold_count == EVENT_CAPACITY
    assert snapshot.active_hold_count == 0
    assert snapshot.availability == 0
    assert snapshot.sold_count + snapshot.active_hold_count <= snapshot.capacity
    assert _reservation_count(session_factory, event.id) == EVENT_CAPACITY
    assert _reservation_status_count(
        session_factory,
        event.id,
        ReservationStatus.HELD,
    ) == 0
    assert _reservation_status_count(
        session_factory,
        event.id,
        ReservationStatus.PURCHASED,
    ) == EVENT_CAPACITY


def test_simultaneous_checkouts_of_one_reservation_increment_sold_count_once(
    session_factory,
) -> None:
    capacity = 1
    service = PostgresBookingService(session_factory=session_factory)
    event = service.create_event(
        event_id="event-1",
        capacity=capacity,
        base_price_cents=10_000,
    )
    reservation = service.reserve_ticket(event_id=event.id)

    outcomes = _run_concurrently(
        session_factory,
        lambda worker_service: _checkout_reservation(worker_service, reservation.id)
    )

    assert _count(outcomes, "purchase_created") == 1
    assert _count(outcomes, "idempotent_purchase") == CONCURRENT_ATTEMPTS - 1
    assert _unexpected(outcomes) == []

    snapshot = service.get_event(event.id)
    assert snapshot.sold_count == 1
    assert snapshot.active_hold_count == 0
    assert snapshot.availability == 0
    assert snapshot.sold_count + snapshot.active_hold_count <= snapshot.capacity
    assert _reservation_status_count(
        session_factory,
        event.id,
        ReservationStatus.PURCHASED,
    ) == 1


def _run_concurrently(session_factory, operation) -> list[AttemptOutcome]:
    """Run operation from threads that start together against separate sessions.

    Worker exceptions are returned as AttemptOutcome values so the test can
    assert no unexpected database or application errors occurred.
    """
    barrier = Barrier(CONCURRENT_ATTEMPTS)

    def run_one() -> AttemptOutcome:
        try:
            service = PostgresBookingService(session_factory=session_factory)
            barrier.wait(timeout=10)
            return operation(service)
        except Exception as exc:
            return _unexpected_outcome(exc)

    with ThreadPoolExecutor(max_workers=CONCURRENT_ATTEMPTS) as executor:
        return list(executor.map(lambda _: run_one(), range(CONCURRENT_ATTEMPTS)))


def _reserve_ticket(
    service: PostgresBookingService,
    event_id: str,
) -> AttemptOutcome:
    try:
        service.reserve_ticket(event_id=event_id)
    except SoldOutError:
        return AttemptOutcome("sold_out")
    except Exception as exc:
        return _unexpected_outcome(exc)
    return AttemptOutcome("held")


def _reserve_and_checkout(
    service: PostgresBookingService,
    event_id: str,
) -> AttemptOutcome:
    try:
        reservation = service.reserve_ticket(event_id=event_id)
        result = service.checkout_reservation(reservation_id=reservation.id)
    except SoldOutError:
        return AttemptOutcome("sold_out")
    except Exception as exc:
        return _unexpected_outcome(exc)
    if result.was_newly_purchased:
        return AttemptOutcome("purchased")
    return AttemptOutcome("idempotent_purchase")


def _checkout_reservation(
    service: PostgresBookingService,
    reservation_id: str,
) -> AttemptOutcome:
    try:
        result = service.checkout_reservation(reservation_id=reservation_id)
    except Exception as exc:
        return _unexpected_outcome(exc)
    if result.was_newly_purchased:
        return AttemptOutcome("purchase_created")
    return AttemptOutcome("idempotent_purchase")


def _reservation_count(session_factory, event_id: str) -> int:
    with session_factory() as session:
        return session.execute(
            select(func.count())
            .select_from(ReservationRecord)
            .where(ReservationRecord.event_id == event_id)
        ).scalar_one()


def _reservation_status_count(
    session_factory,
    event_id: str,
    status: ReservationStatus,
) -> int:
    with session_factory() as session:
        return session.execute(
            select(func.count())
            .select_from(ReservationRecord)
            .where(
                ReservationRecord.event_id == event_id,
                ReservationRecord.status == status.value,
            )
        ).scalar_one()


def _count(outcomes: list[AttemptOutcome], kind: str) -> int:
    return sum(outcome.kind == kind for outcome in outcomes)


def _unexpected(outcomes: list[AttemptOutcome]) -> list[str]:
    return [
        outcome.detail or outcome.kind
        for outcome in outcomes
        if outcome.kind == "unexpected_error"
    ]


def _unexpected_outcome(exc: Exception) -> AttemptOutcome:
    return AttemptOutcome(
        kind="unexpected_error",
        detail=f"{type(exc).__name__}: {exc}",
    )
