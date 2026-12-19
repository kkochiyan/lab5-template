from fastapi import APIRouter, Response

from rsoi_auth import CurrentUser

from app.routers.dependencies import BookingDependency, ReservationUid
from app.schemas.errors import ErrorResponse, ValidationErrorResponse
from app.schemas.reservations import (
    CreateReservationRequest,
    CreateReservationResponse,
    ReservationResponse,
)

router = APIRouter(prefix="/reservations", tags=["Reservations"])


@router.get("", response_model=list[ReservationResponse])
async def list_reservations(
    principal: CurrentUser, service: BookingDependency,
) -> list[ReservationResponse]:
    return await service.list_reservations(principal)


@router.post(
    "",
    response_model=CreateReservationResponse,
    responses={400: {"model": ValidationErrorResponse}},
)
async def create_reservation(
    request: CreateReservationRequest, principal: CurrentUser, service: BookingDependency,
) -> CreateReservationResponse:
    return await service.create_reservation(principal, request)


@router.get(
    "/{reservationUid}",
    response_model=ReservationResponse,
    responses={404: {"model": ErrorResponse}},
)
async def get_reservation(
    reservation_uid: ReservationUid, principal: CurrentUser, service: BookingDependency,
) -> ReservationResponse:
    return await service.get_reservation(principal, reservation_uid)


@router.delete("/{reservationUid}", status_code=204, responses={404: {"model": ErrorResponse}})
async def cancel_reservation(
    reservation_uid: ReservationUid, principal: CurrentUser, service: BookingDependency,
) -> Response:
    await service.cancel_reservation(principal, reservation_uid)
    return Response(status_code=204)
