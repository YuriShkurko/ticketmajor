import json
from collections.abc import Iterator

from fastapi import Depends, FastAPI, status
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import StreamingResponse
from sqlalchemy.orm import Session, sessionmaker

from ticketmajor.api.dependencies import (
    create_app_session_factory,
    get_booking_service,
    get_event_notifier,
    get_session_factory,
)
from ticketmajor.api.errors import (
    expired_hold,
    map_create_event_error,
    not_found,
    sold_out,
)
from ticketmajor.api.notifier import EventChangeNotifier
from ticketmajor.api.schemas import (
    CheckoutResponse,
    CreateEventRequest,
    EventResponse,
    HealthResponse,
    ReservationResponse,
)
from ticketmajor.errors import ExpiredHoldError, SoldOutError
from ticketmajor.events import EventSnapshot
from ticketmajor.booking import PostgresBookingService
from ticketmajor.reservations import CheckoutResult, Reservation

# Streams wake on local publishes, but this bounds correction time for hold
# expiry because time passing does not publish a notification.
SSE_CORRECTION_INTERVAL_SECONDS = 5.0
EVENT_CATALOG_STREAM_ID = "__event_catalog__"


def create_app(session_factory: sessionmaker[Session] | None = None) -> FastAPI:
    app = FastAPI(title="TicketMajor API")
    app.state.session_factory = session_factory or create_app_session_factory()
    app.state.event_notifier = EventChangeNotifier()
    app.add_middleware(
        CORSMiddleware,
        allow_origins=[
            "http://localhost:5173",
            "http://127.0.0.1:5173",
        ],
        allow_origin_regex=(
            r"^http://"
            r"(10\.\d{1,3}\.\d{1,3}\.\d{1,3}|"
            r"172\.(1[6-9]|2\d|3[0-1])\.\d{1,3}\.\d{1,3}|"
            r"192\.168\.\d{1,3}\.\d{1,3})"
            r":5173$"
        ),
        allow_methods=["GET", "POST", "OPTIONS"],
        allow_headers=["*"],
    )

    @app.get("/health", response_model=HealthResponse)
    def health() -> HealthResponse:
        return HealthResponse(status="ok")

    @app.post(
        "/events",
        response_model=EventResponse,
        status_code=status.HTTP_201_CREATED,
    )
    def create_event(
        request: CreateEventRequest,
        service: PostgresBookingService = Depends(get_booking_service),
        notifier: EventChangeNotifier = Depends(get_event_notifier),
    ) -> EventResponse:
        try:
            event = service.create_event(
                event_id=request.id,
                capacity=request.capacity,
                base_price_cents=request.base_price_cents,
            )
        except ValueError as exc:
            raise map_create_event_error(exc) from exc

        try:
            snapshot = service.get_event(event.id)
        except KeyError as exc:
            raise not_found(event.id) from exc
        response = _event_snapshot_to_response(snapshot)
        notifier.publish(event.id)
        notifier.publish(EVENT_CATALOG_STREAM_ID)
        return response

    @app.get("/events", response_model=list[EventResponse])
    def list_events(
        service: PostgresBookingService = Depends(get_booking_service),
    ) -> list[EventResponse]:
        snapshots = service.list_events()
        return [_event_snapshot_to_response(snapshot) for snapshot in snapshots]

    @app.get("/events/stream")
    def stream_event_catalog(
        session_factory: sessionmaker[Session] = Depends(get_session_factory),
        service: PostgresBookingService = Depends(get_booking_service),
        notifier: EventChangeNotifier = Depends(get_event_notifier),
    ) -> StreamingResponse:
        snapshots = service.list_events()

        return StreamingResponse(
            _event_catalog_stream(
                session_factory=session_factory,
                notifier=notifier,
                initial_catalog=[
                    _event_snapshot_to_response(snapshot) for snapshot in snapshots
                ],
            ),
            media_type="text/event-stream",
            headers={
                "Cache-Control": "no-cache",
                "X-Accel-Buffering": "no",
            },
        )

    @app.get("/events/{event_id}", response_model=EventResponse)
    def get_event(
        event_id: str,
        service: PostgresBookingService = Depends(get_booking_service),
    ) -> EventResponse:
        try:
            snapshot = service.get_event(event_id)
        except KeyError as exc:
            raise not_found(event_id) from exc
        return _event_snapshot_to_response(snapshot)

    @app.get("/events/{event_id}/stream")
    def stream_event(
        event_id: str,
        session_factory: sessionmaker[Session] = Depends(get_session_factory),
        service: PostgresBookingService = Depends(get_booking_service),
        notifier: EventChangeNotifier = Depends(get_event_notifier),
    ) -> StreamingResponse:
        try:
            snapshot = service.get_event(event_id)
        except KeyError as exc:
            raise not_found(event_id) from exc

        return StreamingResponse(
            _event_snapshot_stream(
                event_id=event_id,
                session_factory=session_factory,
                notifier=notifier,
                initial_snapshot=_event_snapshot_to_response(snapshot),
            ),
            media_type="text/event-stream",
            headers={
                "Cache-Control": "no-cache",
                "X-Accel-Buffering": "no",
            },
        )

    @app.post(
        "/events/{event_id}/reserve",
        response_model=ReservationResponse,
        status_code=status.HTTP_201_CREATED,
    )
    def reserve_ticket(
        event_id: str,
        service: PostgresBookingService = Depends(get_booking_service),
        notifier: EventChangeNotifier = Depends(get_event_notifier),
    ) -> ReservationResponse:
        try:
            reservation = service.reserve_ticket(event_id)
        except KeyError as exc:
            raise not_found(event_id) from exc
        except SoldOutError as exc:
            raise sold_out(exc) from exc
        response = _reservation_to_response(reservation)
        notifier.publish(reservation.event_id)
        notifier.publish(EVENT_CATALOG_STREAM_ID)
        return response

    @app.post(
        "/reservations/{reservation_id}/checkout",
        response_model=CheckoutResponse,
    )
    def checkout_reservation(
        reservation_id: str,
        service: PostgresBookingService = Depends(get_booking_service),
        notifier: EventChangeNotifier = Depends(get_event_notifier),
    ) -> CheckoutResponse:
        try:
            result = service.checkout_reservation(reservation_id)
        except KeyError as exc:
            raise not_found(reservation_id) from exc
        except ExpiredHoldError as exc:
            raise expired_hold(exc) from exc
        response = _checkout_result_to_response(result)
        if result.was_newly_purchased:
            # Idempotent repeat checkout does not publish; inventory is unchanged.
            notifier.publish(result.reservation.event_id)
            notifier.publish(EVENT_CATALOG_STREAM_ID)
        return response

    return app


def _event_snapshot_to_response(snapshot: EventSnapshot) -> EventResponse:
    return EventResponse.model_validate(snapshot)


def _event_snapshot_stream(
    *,
    event_id: str,
    session_factory: sessionmaker[Session],
    notifier: EventChangeNotifier,
    initial_snapshot: EventResponse,
    correction_interval_seconds: float = SSE_CORRECTION_INTERVAL_SECONDS,
) -> Iterator[str]:
    """Emit canonical event snapshots over SSE.

    Each loop re-reads PostgreSQL through get_event, so the stream cannot drift
    from the same snapshot shape used by GET /events/{event_id}. The notifier
    wakes streams after local writes; the timeout catches hold expiry and missed
    notifications. Payload comparison suppresses duplicate snapshots.
    """
    last_seen_version = notifier.current_version(event_id)
    last_payload = _event_snapshot_payload(initial_snapshot)
    yield _format_sse_event("snapshot", last_payload)

    while True:
        last_seen_version = notifier.wait_for_change(
            event_id=event_id,
            last_seen_version=last_seen_version,
            timeout_seconds=correction_interval_seconds,
        )
        service = PostgresBookingService(session_factory=session_factory)
        snapshot = service.get_event(event_id)
        payload = _event_snapshot_payload(_event_snapshot_to_response(snapshot))

        if payload != last_payload:
            yield _format_sse_event("snapshot", payload)
            last_payload = payload


def _event_catalog_stream(
    *,
    session_factory: sessionmaker[Session],
    notifier: EventChangeNotifier,
    initial_catalog: list[EventResponse],
    correction_interval_seconds: float = SSE_CORRECTION_INTERVAL_SECONDS,
) -> Iterator[str]:
    """Emit the event catalog so new events appear in other open clients."""
    last_seen_version = notifier.current_version(EVENT_CATALOG_STREAM_ID)
    last_payload = _event_catalog_payload(initial_catalog)
    yield _format_sse_event("catalog", last_payload)

    while True:
        last_seen_version = notifier.wait_for_change(
            event_id=EVENT_CATALOG_STREAM_ID,
            last_seen_version=last_seen_version,
            timeout_seconds=correction_interval_seconds,
        )
        service = PostgresBookingService(session_factory=session_factory)
        catalog = [
            _event_snapshot_to_response(snapshot) for snapshot in service.list_events()
        ]
        payload = _event_catalog_payload(catalog)

        if payload != last_payload:
            yield _format_sse_event("catalog", payload)
            last_payload = payload


def _event_snapshot_payload(snapshot: EventResponse) -> str:
    return snapshot.model_dump_json()


def _event_catalog_payload(catalog: list[EventResponse]) -> str:
    return json.dumps(
        [event.model_dump() for event in catalog],
        separators=(",", ":"),
    )


def _format_sse_event(event_name: str, payload: str) -> str:
    return f"event: {event_name}\ndata: {payload}\n\n"


def _reservation_to_response(reservation: Reservation) -> ReservationResponse:
    return ReservationResponse(
        id=reservation.id,
        event_id=reservation.event_id,
        status=reservation.status.value,
        locked_price_cents=reservation.locked_price_cents,
        created_at=reservation.created_at,
        expires_at=reservation.expires_at,
    )


def _checkout_result_to_response(result: CheckoutResult) -> CheckoutResponse:
    return CheckoutResponse(
        reservation=_reservation_to_response(result.reservation),
        charged_price_cents=result.charged_price_cents,
        was_newly_purchased=result.was_newly_purchased,
    )
