import os

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import delete
from sqlalchemy.engine import make_url

from ticketmajor.api.app import create_app
from ticketmajor.db.base import Base
from ticketmajor.db.models import EventRecord, ReservationRecord
from ticketmajor.db.session import create_session_factory


@pytest.fixture(scope="session")
def session_factory():
    database_url = os.environ.get("TEST_DATABASE_URL")
    if not database_url:
        pytest.skip("TEST_DATABASE_URL is required for API tests")

    parsed_url = make_url(database_url)
    if "test" not in (parsed_url.database or ""):
        pytest.fail("Refusing to run destructive schema setup outside a test database")

    factory = create_session_factory(database_url)
    engine = factory.kw["bind"]

    # TODO: replace test-only create_all/drop_all with migrations after schema is proven.
    Base.metadata.drop_all(engine)
    Base.metadata.create_all(engine)
    try:
        yield factory
    finally:
        Base.metadata.drop_all(engine)
        engine.dispose()


@pytest.fixture(autouse=True)
def clear_tables(session_factory):
    with session_factory.begin() as session:
        session.execute(delete(ReservationRecord))
        session.execute(delete(EventRecord))


@pytest.fixture
def client(session_factory):
    app = create_app(session_factory=session_factory)
    return TestClient(app)
