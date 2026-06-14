import os

from fastapi import Request
from sqlalchemy.orm import Session, sessionmaker

from ticketmajor.api.notifier import EventChangeNotifier
from ticketmajor.db.session import create_session_factory
from ticketmajor.booking import PostgresBookingService


def create_app_session_factory() -> sessionmaker[Session]:
    database_url = os.environ.get("DATABASE_URL")
    if not database_url:
        raise RuntimeError("DATABASE_URL is required")
    return create_session_factory(database_url)


def get_session_factory(request: Request) -> sessionmaker[Session]:
    return request.app.state.session_factory


def get_booking_service(
    request: Request,
) -> PostgresBookingService:
    session_factory = get_session_factory(request)
    return PostgresBookingService(session_factory=session_factory)


def get_event_notifier(request: Request) -> EventChangeNotifier:
    return request.app.state.event_notifier
