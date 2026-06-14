from datetime import datetime

from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, sessionmaker

from ticketmajor.db.models import EventRecord, ReservationRecord
from ticketmajor.errors import SoldOutError
from ticketmajor.events import Event, EventSnapshot, validate_event
from ticketmajor.inventory import calculate_availability
from ticketmajor.pricing import calculate_live_price
from ticketmajor.reservations import (
    CheckoutResult,
    Reservation,
    ReservationStatus,
    checkout_reservation,
    create_reservation,
)

UNIQUE_VIOLATION_SQLSTATE = "23505"


class PostgresBookingService:
    """PostgreSQL-backed booking service; this is the concurrency boundary."""

    def __init__(self, session_factory: sessionmaker[Session]):
        self._session_factory = session_factory

    def create_event(
        self,
        event_id: str,
        capacity: int,
        base_price_cents: int,
    ) -> Event:
        validate_event(event_id, capacity, base_price_cents)
        try:
            with self._session_factory.begin() as session:
                record = EventRecord(
                    id=event_id,
                    capacity=capacity,
                    base_price_cents=base_price_cents,
                    sold_count=0,
                )
                session.add(record)
                session.flush()
                return _event_record_to_domain(record)
        except IntegrityError as exc:
            if _is_unique_violation(exc):
                raise ValueError("event_id already exists") from exc
            raise

    def get_event(self, event_id: str) -> EventSnapshot:
        with self._session_factory() as session:
            statement_now = func.statement_timestamp()
            # Use one statement timestamp so sold tickets and active holds are
            # counted against the same database read instant.
            active_hold_count = _active_hold_count_for_event(statement_now)
            row = session.execute(
                select(
                    EventRecord.id,
                    EventRecord.capacity,
                    EventRecord.base_price_cents,
                    EventRecord.sold_count,
                    active_hold_count.label("active_hold_count"),
                ).where(EventRecord.id == event_id)
            ).one_or_none()
            if row is None:
                raise KeyError(event_id)

            return _event_snapshot(
                event_id=row.id,
                capacity=row.capacity,
                base_price_cents=row.base_price_cents,
                sold_count=row.sold_count,
                active_hold_count=row.active_hold_count,
            )

    def list_events(self) -> list[EventSnapshot]:
        with self._session_factory() as session:
            statement_now = func.statement_timestamp()
            # Catalog rows use the same statement-consistent active-hold filter
            # as get_event(), so list and detail snapshots cannot disagree.
            active_hold_count = _active_hold_count_for_event(statement_now)
            rows = session.execute(
                select(
                    EventRecord.id,
                    EventRecord.capacity,
                    EventRecord.base_price_cents,
                    EventRecord.sold_count,
                    active_hold_count.label("active_hold_count"),
                ).order_by(EventRecord.id)
            ).all()

            return [
                _event_snapshot(
                    event_id=row.id,
                    capacity=row.capacity,
                    base_price_cents=row.base_price_cents,
                    sold_count=row.sold_count,
                    active_hold_count=row.active_hold_count,
                )
                for row in rows
            ]

    def reserve_ticket(self, event_id: str) -> Reservation:
        with self._session_factory.begin() as session:
            event = _lock_event(session, event_id)
            database_now = _database_now(session)
            # The event row is the inventory mutex: active holds are derived,
            # so the count and availability check must happen under this lock.
            active_hold_count = _active_hold_count(session, event.id, database_now)
            availability = calculate_availability(
                capacity=event.capacity,
                sold_count=event.sold_count,
                active_hold_count=active_hold_count,
            )
            if availability == 0:
                raise SoldOutError("no ticket is currently available to reserve")

            live_price_cents = calculate_live_price(
                base_price_cents=event.base_price_cents,
                sold_count=event.sold_count,
                capacity=event.capacity,
            )
            reservation = create_reservation(
                event_id=event.id,
                locked_price_cents=live_price_cents,
                created_at=database_now,
            )
            session.add(_reservation_domain_to_record(reservation))
            return reservation

    def checkout_reservation(
        self,
        reservation_id: str,
    ) -> CheckoutResult:
        with self._session_factory.begin() as session:
            event_id = session.execute(
                select(ReservationRecord.event_id).where(
                    ReservationRecord.id == reservation_id
                )
            ).scalar_one_or_none()
            if event_id is None:
                raise KeyError(reservation_id)

            # Lock the event before the reservation so reserve and checkout
            # paths acquire locks in one order and cannot double-spend inventory.
            event = _lock_event(session, event_id)
            reservation_record = session.execute(
                select(ReservationRecord)
                .where(ReservationRecord.id == reservation_id)
                .with_for_update()
            ).scalar_one_or_none()
            if reservation_record is None:
                raise KeyError(reservation_id)

            database_now = _database_now(session)
            reservation = _reservation_record_to_domain(reservation_record)
            result = checkout_reservation(reservation, database_now)

            if result.was_newly_purchased:
                # Repeat checkout is idempotent and must not increment sold_count again.
                reservation_record.status = result.reservation.status.value
                event.sold_count += 1

            return result


def _lock_event(session: Session, event_id: str) -> EventRecord:
    event = session.execute(
        select(EventRecord)
        .where(EventRecord.id == event_id)
        .with_for_update()
    ).scalar_one_or_none()
    if event is None:
        raise KeyError(event_id)
    return event


def _database_now(session: Session) -> datetime:
    # clock_timestamp() advances during a transaction; reserve/checkout expiry
    # checks should use the time at the mutation point, not transaction start.
    return session.execute(select(func.clock_timestamp())).scalar_one()


def _active_hold_count(
    session: Session,
    event_id: str,
    database_now: datetime,
) -> int:
    # Expired rows stay held; inventory ignores them through expires_at instead
    # of relying on a cleanup job or status flip.
    return session.execute(
        select(func.count())
        .select_from(ReservationRecord)
        .where(
            ReservationRecord.event_id == event_id,
            ReservationRecord.status == ReservationStatus.HELD.value,
            ReservationRecord.expires_at > database_now,
        )
    ).scalar_one()


def _active_hold_count_for_event(statement_now):
    return (
        select(func.count())
        .select_from(ReservationRecord)
        .where(
            ReservationRecord.event_id == EventRecord.id,
            ReservationRecord.status == ReservationStatus.HELD.value,
            ReservationRecord.expires_at > statement_now,
        )
        .correlate(EventRecord)
        .scalar_subquery()
    )


def _event_snapshot(
    event_id: str,
    capacity: int,
    base_price_cents: int,
    sold_count: int,
    active_hold_count: int,
) -> EventSnapshot:
    return EventSnapshot(
        id=event_id,
        capacity=capacity,
        base_price_cents=base_price_cents,
        sold_count=sold_count,
        active_hold_count=active_hold_count,
        availability=calculate_availability(
            capacity=capacity,
            sold_count=sold_count,
            active_hold_count=active_hold_count,
        ),
        live_price_cents=calculate_live_price(
            base_price_cents=base_price_cents,
            sold_count=sold_count,
            capacity=capacity,
        ),
    )


def _event_record_to_domain(record: EventRecord) -> Event:
    return Event(
        id=record.id,
        capacity=record.capacity,
        base_price_cents=record.base_price_cents,
        sold_count=record.sold_count,
    )


def _reservation_record_to_domain(record: ReservationRecord) -> Reservation:
    return Reservation(
        id=record.id,
        event_id=record.event_id,
        status=ReservationStatus(record.status),
        locked_price_cents=record.locked_price_cents,
        created_at=record.created_at,
        expires_at=record.expires_at,
    )


def _reservation_domain_to_record(reservation: Reservation) -> ReservationRecord:
    return ReservationRecord(
        id=reservation.id,
        event_id=reservation.event_id,
        status=reservation.status.value,
        locked_price_cents=reservation.locked_price_cents,
        created_at=reservation.created_at,
        expires_at=reservation.expires_at,
    )


def _is_unique_violation(exc: IntegrityError) -> bool:
    return getattr(exc.orig, "sqlstate", None) == UNIQUE_VIOLATION_SQLSTATE
