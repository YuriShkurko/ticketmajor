from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta, timezone

import pytest

from ticketmajor.in_memory_booking import InMemoryBookingService


@dataclass
class FakeClock:
    """Controllable clock for hold-expiry tests without real sleeping."""

    current: datetime

    def now(self) -> datetime:
        return self.current

    def advance(self, delta: timedelta) -> None:
        self.current += delta


@pytest.fixture
def initial_time() -> datetime:
    return datetime(2026, 1, 1, 12, 0, 0, tzinfo=timezone.utc)


@pytest.fixture
def clock(initial_time: datetime) -> FakeClock:
    return FakeClock(initial_time)


@pytest.fixture
def service(clock: FakeClock) -> InMemoryBookingService:
    return InMemoryBookingService(clock=clock)
