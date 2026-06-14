from datetime import datetime

from fastapi.testclient import TestClient
from sqlalchemy import text

import pytest

from ticketmajor.reservations import HOLD_DURATION

pytestmark = pytest.mark.integration


def test_health(client: TestClient) -> None:
    response = client.get("/health")

    assert response.status_code == 200
    assert response.json() == {"status": "ok"}


def test_create_event_returns_snapshot_and_can_be_read(
    client: TestClient,
) -> None:
    response = _create_event(
        client,
        event_id="event-1",
        capacity=5,
        base_price_cents=10_000,
    )

    assert response.status_code == 201
    snapshot = response.json()
    assert snapshot == {
        "id": "event-1",
        "capacity": 5,
        "base_price_cents": 10_000,
        "sold_count": 0,
        "active_hold_count": 0,
        "availability": 5,
        "live_price_cents": 10_000,
    }

    get_response = client.get("/events/event-1")
    assert get_response.status_code == 200
    assert get_response.json() == snapshot


def test_list_events_returns_empty_list(client: TestClient) -> None:
    response = client.get("/events")

    assert response.status_code == 200
    assert response.json() == []


def test_list_events_returns_created_event_snapshots(client: TestClient) -> None:
    first = _create_event_ok(
        client,
        event_id="alpha-night",
        capacity=5,
        base_price_cents=10_000,
    )
    second = _create_event_ok(
        client,
        event_id="beta-night",
        capacity=10,
        base_price_cents=8_000,
    )

    response = client.get("/events")

    assert response.status_code == 200
    assert response.json() == [first, second]


def test_list_events_reflects_active_holds_and_purchases(
    client: TestClient,
) -> None:
    _create_event_ok(
        client,
        event_id="event-1",
        capacity=10,
        base_price_cents=10_000,
    )
    held_reservation = _reserve_ticket_ok(client, "event-1")
    purchased_reservation = _reserve_ticket_ok(client, "event-1")
    _checkout_reservation_ok(client, purchased_reservation["id"])

    response = client.get("/events")

    assert response.status_code == 200
    assert response.json() == [
        {
            "id": "event-1",
            "capacity": 10,
            "base_price_cents": 10_000,
            "sold_count": 1,
            "active_hold_count": 1,
            "availability": 8,
            "live_price_cents": 10_500,
        }
    ]
    assert held_reservation["status"] == "held"


def test_duplicate_event_returns_conflict(client: TestClient) -> None:
    first = _create_event(
        client,
        event_id="event-1",
        capacity=5,
        base_price_cents=10_000,
    )
    second = _create_event(
        client,
        event_id="event-1",
        capacity=5,
        base_price_cents=10_000,
    )

    assert first.status_code == 201
    assert second.status_code == 409
    assert second.json() == {"detail": "event_id already exists"}


def test_unknown_event_returns_not_found(client: TestClient) -> None:
    get_response = client.get("/events/missing")
    reserve_response = client.post("/events/missing/reserve")

    assert get_response.status_code == 404
    assert get_response.json() == {"detail": "missing not found"}
    assert reserve_response.status_code == 404
    assert reserve_response.json() == {"detail": "missing not found"}


def test_reserve_ticket_holds_inventory(client: TestClient) -> None:
    _create_event_ok(
        client,
        event_id="event-1",
        capacity=1,
        base_price_cents=10_000,
    )

    reserve_response = client.post("/events/event-1/reserve")

    assert reserve_response.status_code == 201
    reservation = reserve_response.json()
    assert reservation["event_id"] == "event-1"
    assert reservation["status"] == "held"
    assert reservation["locked_price_cents"] == 10_000
    created_at = datetime.fromisoformat(reservation["created_at"])
    expires_at = datetime.fromisoformat(reservation["expires_at"])
    assert expires_at - created_at == HOLD_DURATION

    snapshot = client.get("/events/event-1").json()
    assert snapshot["sold_count"] == 0
    assert snapshot["active_hold_count"] == 1
    assert snapshot["availability"] == 0


def test_sold_out_returns_conflict_without_changing_snapshot(
    client: TestClient,
) -> None:
    _create_event_ok(
        client,
        event_id="event-1",
        capacity=1,
        base_price_cents=10_000,
    )
    first = client.post("/events/event-1/reserve")
    second = client.post("/events/event-1/reserve")

    assert first.status_code == 201
    assert second.status_code == 409
    assert second.json() == {"detail": "no ticket is currently available to reserve"}

    snapshot = client.get("/events/event-1").json()
    assert snapshot["sold_count"] == 0
    assert snapshot["active_hold_count"] == 1
    assert snapshot["availability"] == 0


def test_checkout_purchases_valid_hold(client: TestClient) -> None:
    _create_event_ok(
        client,
        event_id="event-1",
        capacity=1,
        base_price_cents=10_000,
    )
    reservation = _reserve_ticket_ok(client, "event-1")

    checkout_response = client.post(f"/reservations/{reservation['id']}/checkout")

    assert checkout_response.status_code == 200
    checkout = checkout_response.json()
    assert checkout["reservation"]["status"] == "purchased"
    assert checkout["charged_price_cents"] == reservation["locked_price_cents"]
    assert checkout["was_newly_purchased"] is True

    snapshot = client.get("/events/event-1").json()
    assert snapshot["sold_count"] == 1
    assert snapshot["active_hold_count"] == 0
    assert snapshot["availability"] == 0


def test_repeated_checkout_is_idempotent(client: TestClient) -> None:
    _create_event_ok(
        client,
        event_id="event-1",
        capacity=1,
        base_price_cents=10_000,
    )
    reservation = _reserve_ticket_ok(client, "event-1")

    first = client.post(f"/reservations/{reservation['id']}/checkout")
    second = client.post(f"/reservations/{reservation['id']}/checkout")

    assert first.status_code == 200
    assert second.status_code == 200
    first_purchase = first.json()
    second_purchase = second.json()
    assert first_purchase["was_newly_purchased"] is True
    assert second_purchase["was_newly_purchased"] is False
    assert second_purchase["charged_price_cents"] == first_purchase["charged_price_cents"]
    assert second_purchase["reservation"]["status"] == "purchased"

    snapshot = client.get("/events/event-1").json()
    assert snapshot["sold_count"] == 1
    assert snapshot["active_hold_count"] == 0
    assert snapshot["availability"] == 0


def test_expired_hold_checkout_returns_conflict_and_snapshot_shows_capacity(
    client: TestClient,
    session_factory,
) -> None:
    _create_event_ok(
        client,
        event_id="event-1",
        capacity=1,
        base_price_cents=10_000,
    )
    reservation = _reserve_ticket_ok(client, "event-1")
    _expire_reservation(session_factory, reservation["id"])

    checkout_response = client.post(f"/reservations/{reservation['id']}/checkout")

    assert checkout_response.status_code == 409
    assert checkout_response.json() == {"detail": "reservation hold has expired"}

    snapshot = client.get("/events/event-1").json()
    assert snapshot["sold_count"] == 0
    assert snapshot["active_hold_count"] == 0
    assert snapshot["availability"] == 1


def test_locked_price_is_preserved_through_api(client: TestClient) -> None:
    _create_event_ok(
        client,
        event_id="event-1",
        capacity=10,
        base_price_cents=10_000,
    )

    user_a_hold = _reserve_ticket_ok(client, "event-1")
    assert user_a_hold["locked_price_cents"] == 10_000

    user_b_hold = _reserve_ticket_ok(client, "event-1")
    _checkout_reservation_ok(client, user_b_hold["id"])

    repriced_event = client.get("/events/event-1").json()
    assert repriced_event["live_price_cents"] == 10_500

    user_c_hold = _reserve_ticket_ok(client, "event-1")
    assert user_c_hold["locked_price_cents"] == 10_500

    user_a_purchase = _checkout_reservation_ok(client, user_a_hold["id"])
    assert user_a_purchase["charged_price_cents"] == 10_000
    assert user_a_purchase["reservation"]["locked_price_cents"] == 10_000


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


def _checkout_reservation_ok(
    client: TestClient,
    reservation_id: str,
) -> dict[str, object]:
    response = client.post(f"/reservations/{reservation_id}/checkout")
    assert response.status_code == 200
    return response.json()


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
