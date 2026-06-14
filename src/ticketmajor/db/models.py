from datetime import datetime

from sqlalchemy import CheckConstraint, DateTime, ForeignKey, Index, Integer, String
from sqlalchemy.orm import Mapped, mapped_column

from ticketmajor.db.base import Base


class EventRecord(Base):
    __tablename__ = "events"
    __table_args__ = (
        CheckConstraint("capacity > 0", name="ck_events_capacity_positive"),
        CheckConstraint(
            "base_price_cents > 0",
            name="ck_events_base_price_cents_positive",
        ),
        CheckConstraint("sold_count >= 0", name="ck_events_sold_count_non_negative"),
        CheckConstraint(
            "sold_count <= capacity",
            name="ck_events_sold_count_not_above_capacity",
        ),
    )

    id: Mapped[str] = mapped_column(String, primary_key=True)
    capacity: Mapped[int] = mapped_column(Integer, nullable=False)
    base_price_cents: Mapped[int] = mapped_column(Integer, nullable=False)
    sold_count: Mapped[int] = mapped_column(
        Integer,
        nullable=False,
        default=0,
        server_default="0",
    )


class ReservationRecord(Base):
    __tablename__ = "reservations"
    __table_args__ = (
        CheckConstraint(
            "status in ('held', 'purchased')",
            name="ck_reservations_status_known",
        ),
        CheckConstraint(
            "locked_price_cents > 0",
            name="ck_reservations_locked_price_cents_positive",
        ),
        CheckConstraint(
            "expires_at > created_at",
            name="ck_reservations_expires_after_created",
        ),
        # Supports active-hold counts by event (held reservations with future expiry).
        Index(
            "ix_reservations_event_status_expires",
            "event_id",
            "status",
            "expires_at",
        ),
    )

    id: Mapped[str] = mapped_column(String, primary_key=True)
    event_id: Mapped[str] = mapped_column(
        ForeignKey("events.id", ondelete="RESTRICT"),
        nullable=False,
    )
    status: Mapped[str] = mapped_column(String, nullable=False)
    locked_price_cents: Mapped[int] = mapped_column(Integer, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
