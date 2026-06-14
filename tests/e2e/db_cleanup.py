from __future__ import annotations

import argparse
import os
from collections.abc import Sequence

from sqlalchemy import delete, or_
from sqlalchemy.engine import make_url

from ticketmajor.db.models import EventRecord, ReservationRecord
from ticketmajor.db.session import create_session_factory


def cleanup_events(
    database_url: str,
    *,
    event_ids: Sequence[str] = (),
    event_id_prefixes: Sequence[str] = (),
) -> None:
    """Remove e2e-created events from a test database."""
    _assert_test_database(database_url)
    event_filter = _event_filter(EventRecord.id, event_ids, event_id_prefixes)
    reservation_filter = _event_filter(
        ReservationRecord.event_id,
        event_ids,
        event_id_prefixes,
    )
    if event_filter is None or reservation_filter is None:
        return

    session_factory = create_session_factory(database_url)
    engine = session_factory.kw["bind"]
    try:
        with session_factory.begin() as session:
            session.execute(delete(ReservationRecord).where(reservation_filter))
            session.execute(delete(EventRecord).where(event_filter))
    finally:
        engine.dispose()


def _event_filter(column, event_ids: Sequence[str], event_id_prefixes: Sequence[str]):
    filters = []
    if event_ids:
        filters.append(column.in_(event_ids))
    filters.extend(column.like(f"{prefix}%") for prefix in event_id_prefixes)
    if not filters:
        return None
    return or_(*filters)


def _assert_test_database(database_url: str) -> None:
    parsed_url = make_url(database_url)
    if "test" not in (parsed_url.database or ""):
        raise RuntimeError("Refusing to clean e2e data outside a test database")


def main() -> None:
    parser = argparse.ArgumentParser(description="Clean e2e-created TicketMajor rows.")
    parser.add_argument("--database-url", default=None)
    parser.add_argument("--event-id", action="append", default=[])
    parser.add_argument("--event-prefix", action="append", default=[])
    args = parser.parse_args()

    database_url = (
        args.database_url
        or os.environ.get("DATABASE_URL")
        or os.environ.get("TEST_DATABASE_URL")
    )
    if not database_url:
        raise RuntimeError("DATABASE_URL or TEST_DATABASE_URL is required")
    if not args.event_id and not args.event_prefix:
        raise RuntimeError("At least one --event-id or --event-prefix is required")

    cleanup_events(
        database_url,
        event_ids=args.event_id,
        event_id_prefixes=args.event_prefix,
    )


if __name__ == "__main__":
    main()
