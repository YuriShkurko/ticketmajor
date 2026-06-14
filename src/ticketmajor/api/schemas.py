from datetime import datetime
from typing import Annotated

from pydantic import BaseModel, ConfigDict, Field, StrictInt, StringConstraints

NonEmptyString = Annotated[str, StringConstraints(min_length=1)]
PositiveStrictInt = Annotated[StrictInt, Field(gt=0)]


class HealthResponse(BaseModel):
    status: str


class CreateEventRequest(BaseModel):
    id: NonEmptyString
    capacity: PositiveStrictInt
    base_price_cents: PositiveStrictInt


class EventResponse(BaseModel):
    id: str
    capacity: int
    base_price_cents: int
    sold_count: int
    active_hold_count: int
    availability: int
    live_price_cents: int

    model_config = ConfigDict(from_attributes=True)


class ReservationResponse(BaseModel):
    id: str
    event_id: str
    status: str
    locked_price_cents: int
    created_at: datetime
    expires_at: datetime


class CheckoutResponse(BaseModel):
    reservation: ReservationResponse
    charged_price_cents: int
    was_newly_purchased: bool
