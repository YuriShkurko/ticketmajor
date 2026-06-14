from dataclasses import replace
from datetime import datetime

from ticketmajor.errors import SoldOutError
from ticketmajor.events import Event, EventSnapshot, validate_event
from ticketmajor.inventory import calculate_availability
from ticketmajor.pricing import calculate_live_price
from ticketmajor.reservations import (
    CheckoutResult,
    Reservation,
    checkout_reservation,
    create_reservation,
)


class InMemoryBookingService:
    """In-memory executable domain model, not the production concurrency boundary."""

    def __init__(self, clock):
        self._clock = clock
        self._events: dict[str, Event] = {}
        self._reservations: dict[str, Reservation] = {}

    def create_event(
        self,
        event_id: str,
        capacity: int,
        base_price_cents: int,
    ) -> Event:
        validate_event(event_id, capacity, base_price_cents)
        if event_id in self._events:
            raise ValueError("event_id already exists")

        event = Event(
            id=event_id,
            capacity=capacity,
            base_price_cents=base_price_cents,
        )
        self._events[event.id] = event
        return event

    def get_event(self, event_id: str) -> EventSnapshot:
        now = self._clock.now()
        event = self._get_event(event_id)
        return self._event_snapshot(event, now)

    def reserve_ticket(self, event_id: str) -> Reservation:
        now = self._clock.now()
        event = self._get_event(event_id)
        active_hold_count = self._active_hold_count(event.id, now)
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
            created_at=now,
        )
        self._reservations[reservation.id] = reservation
        return reservation

    def checkout_reservation(
        self,
        reservation_id: str,
    ) -> CheckoutResult:
        now = self._clock.now()
        reservation = self._reservations[reservation_id]
        result = checkout_reservation(reservation, now)

        if result.was_newly_purchased:
            event = self._get_event(result.reservation.event_id)
            self._events[event.id] = replace(event, sold_count=event.sold_count + 1)
            self._reservations[result.reservation.id] = result.reservation

        return result

    def _get_event(self, event_id: str) -> Event:
        return self._events[event_id]

    def _active_hold_count(self, event_id: str, now: datetime) -> int:
        return sum(
            1
            for reservation in self._reservations.values()
            if reservation.event_id == event_id and reservation.is_hold_active(now)
        )

    def _event_snapshot(self, event: Event, now: datetime) -> EventSnapshot:
        active_hold_count = self._active_hold_count(event.id, now)
        return EventSnapshot(
            id=event.id,
            capacity=event.capacity,
            base_price_cents=event.base_price_cents,
            sold_count=event.sold_count,
            active_hold_count=active_hold_count,
            availability=calculate_availability(
                capacity=event.capacity,
                sold_count=event.sold_count,
                active_hold_count=active_hold_count,
            ),
            live_price_cents=calculate_live_price(
                base_price_cents=event.base_price_cents,
                sold_count=event.sold_count,
                capacity=event.capacity,
            ),
        )
