import os

from ticketmajor.db import models as _models
from ticketmajor.db.base import Base
from ticketmajor.db.session import create_session_factory


def init_schema(database_url: str | None = None) -> None:
    resolved_database_url = database_url or os.environ.get("DATABASE_URL")
    if not resolved_database_url:
        raise RuntimeError("DATABASE_URL is required")

    session_factory = create_session_factory(resolved_database_url)
    engine = session_factory.kw["bind"]
    try:
        Base.metadata.create_all(engine)
    finally:
        engine.dispose()


if __name__ == "__main__":
    init_schema()
