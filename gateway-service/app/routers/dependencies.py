from typing import Annotated
from uuid import UUID

from fastapi import Depends, Path, Request

from app.services.bookings import BookingService

ReservationUid = Annotated[UUID, Path(alias="reservationUid")]


async def get_booking_service(request: Request) -> BookingService:
    return request.app.state.booking_service


BookingDependency = Annotated[BookingService, Depends(get_booking_service)]
