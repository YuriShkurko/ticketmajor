import json
from collections.abc import Generator

from fastapi.testclient import TestClient
import pytest

from ticketmajor.api.app import _event_catalog_stream, _event_snapshot_stream
from ticketmajor.api.notifier import EventChangeNotifier
from ticketmajor.api.schemas import EventResponse

pytestmark = pytest.mark.integration


def test_unknown_event_stream_returns_not_found(client: TestClient) -> None:
    response = client.get("/events/missing/stream")

    assert response.status_code == 404
    assert response.json() == {"detail": "missing not found"}


def test_notifier_tracks_independent_versions_per_event() -> None:
    notifier = EventChangeNotifier()

    assert notifier.current_version("event-1") == 0

    notifier.publish("event-1")
    notifier.publish("event-1")
    notifier.publish("event-2")

    assert notifier.current_version("event-1") == 2
    assert notifier.current_version("event-2") == 1


def test_stream_emits_initial_snapshot(
    client: TestClient,
    session_factory,
) -> None:
    _create_event_ok(client, event_id="event-1", capacity=2, base_price_cents=10_000)
    snapshot = EventResponse.model_validate(client.get("/events/event-1").json())
    stream = _stream_for_client(client, session_factory, snapshot)

    try:
        event_name, payload = _parse_sse_event(next(stream))
    finally:
        stream.close()

    assert event_name == "snapshot"
    assert payload == {
        "id": "event-1",
        "capacity": 2,
        "base_price_cents": 10_000,
        "sold_count": 0,
        "active_hold_count": 0,
        "availability": 2,
        "live_price_cents": 10_000,
    }


def test_stream_reflects_reserve_notification(
    client: TestClient,
    session_factory,
) -> None:
    _create_event_ok(client, event_id="event-1", capacity=2, base_price_cents=10_000)
    snapshot = EventResponse.model_validate(client.get("/events/event-1").json())
    stream = _stream_for_client(client, session_factory, snapshot)

    try:
        next(stream)
        reserve_response = client.post("/events/event-1/reserve")
        event_name, payload = _parse_sse_event(next(stream))
    finally:
        stream.close()

    assert reserve_response.status_code == 201
    assert event_name == "snapshot"
    assert payload == {
        "id": "event-1",
        "capacity": 2,
        "base_price_cents": 10_000,
        "sold_count": 0,
        "active_hold_count": 1,
        "availability": 1,
        "live_price_cents": 10_000,
    }


def test_stream_reflects_checkout_notification_and_live_price_change(
    client: TestClient,
    session_factory,
) -> None:
    _create_event_ok(client, event_id="event-1", capacity=10, base_price_cents=10_000)
    reservation = _reserve_ticket_ok(client, "event-1")
    snapshot = EventResponse.model_validate(client.get("/events/event-1").json())
    stream = _stream_for_client(client, session_factory, snapshot)

    try:
        next(stream)
        checkout_response = client.post(f"/reservations/{reservation['id']}/checkout")
        event_name, payload = _parse_sse_event(next(stream))
    finally:
        stream.close()

    assert checkout_response.status_code == 200
    assert event_name == "snapshot"
    assert payload == {
        "id": "event-1",
        "capacity": 10,
        "base_price_cents": 10_000,
        "sold_count": 1,
        "active_hold_count": 0,
        "availability": 9,
        "live_price_cents": 10_500,
    }


def test_catalog_stream_reflects_create_notification(
    client: TestClient,
    session_factory,
) -> None:
    _create_event_ok(client, event_id="event-1", capacity=2, base_price_cents=10_000)
    initial_catalog = [
        EventResponse.model_validate(event) for event in client.get("/events").json()
    ]
    stream = _catalog_stream_for_client(client, session_factory, initial_catalog)

    try:
        next(stream)
        create_response = _create_event(
            client,
            event_id="event-2",
            capacity=5,
            base_price_cents=7_500,
        )
        event_name, payload = _parse_sse_event(next(stream))
    finally:
        stream.close()

    assert create_response.status_code == 201
    assert event_name == "catalog"
    assert payload == [
        {
            "id": "event-1",
            "capacity": 2,
            "base_price_cents": 10_000,
            "sold_count": 0,
            "active_hold_count": 0,
            "availability": 2,
            "live_price_cents": 10_000,
        },
        {
            "id": "event-2",
            "capacity": 5,
            "base_price_cents": 7_500,
            "sold_count": 0,
            "active_hold_count": 0,
            "availability": 5,
            "live_price_cents": 7_500,
        },
    ]


def _create_event(
    client: TestClient,
    *,
    event_id: str,
    capacity: int,
    base_price_cents: int,
):
    return client.post(
        "/events",
        json={
            "id": event_id,
            "capacity": capacity,
            "base_price_cents": base_price_cents,
        },
    )


def _create_event_ok(
    client: TestClient,
    *,
    event_id: str,
    capacity: int,
    base_price_cents: int,
) -> dict[str, object]:
    response = _create_event(
        client,
        event_id=event_id,
        capacity=capacity,
        base_price_cents=base_price_cents,
    )
    assert response.status_code == 201
    return response.json()


def _reserve_ticket_ok(client: TestClient, event_id: str) -> dict[str, object]:
    response = client.post(f"/events/{event_id}/reserve")
    assert response.status_code == 201
    return response.json()


def _stream_for_client(
    client: TestClient,
    session_factory,
    initial_snapshot: EventResponse,
) -> Generator[str, None, None]:
    """Drive the snapshot generator directly with a short correction interval."""
    return _event_snapshot_stream(
        event_id=initial_snapshot.id,
        session_factory=session_factory,
        notifier=client.app.state.event_notifier,
        initial_snapshot=initial_snapshot,
        correction_interval_seconds=0.01,
    )


def _catalog_stream_for_client(
    client: TestClient,
    session_factory,
    initial_catalog: list[EventResponse],
) -> Generator[str, None, None]:
    """Drive the catalog generator directly with a short correction interval."""
    return _event_catalog_stream(
        session_factory=session_factory,
        notifier=client.app.state.event_notifier,
        initial_catalog=initial_catalog,
        correction_interval_seconds=0.01,
    )


def _parse_sse_event(raw_event: str) -> tuple[str, object]:
    """Parse one SSE frame emitted as event/data lines."""
    lines = raw_event.strip().splitlines()
    event_name = lines[0].removeprefix("event: ")
    data = lines[1].removeprefix("data: ")
    return event_name, json.loads(data)
