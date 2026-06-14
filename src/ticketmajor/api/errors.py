from fastapi import HTTPException, status

from ticketmajor.errors import ExpiredHoldError, SoldOutError

DUPLICATE_EVENT_MESSAGE = "event_id already exists"


def map_create_event_error(exc: ValueError) -> HTTPException:
    if str(exc) == DUPLICATE_EVENT_MESSAGE:
        return HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=DUPLICATE_EVENT_MESSAGE,
        )
    return HTTPException(
        status_code=status.HTTP_400_BAD_REQUEST,
        detail=str(exc),
    )


def not_found(identifier: str) -> HTTPException:
    return HTTPException(
        status_code=status.HTTP_404_NOT_FOUND,
        detail=f"{identifier} not found",
    )


def sold_out(exc: SoldOutError) -> HTTPException:
    return HTTPException(
        status_code=status.HTTP_409_CONFLICT,
        detail=str(exc),
    )


def expired_hold(exc: ExpiredHoldError) -> HTTPException:
    return HTTPException(
        status_code=status.HTTP_409_CONFLICT,
        detail=str(exc),
    )
