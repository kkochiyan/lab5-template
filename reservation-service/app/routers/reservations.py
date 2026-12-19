from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Path, Response
from fastapi.responses import JSONResponse
from rsoi_auth import CurrentUser
from sqlalchemy.ext.asyncio import AsyncSession

from app.database import get_session
from app.services.reservations import ReservationService
from app.unit_of_work import ReservationUnitOfWork
from app.schemas.reservations import (
    InternalCreateReservationRequest,
    InternalReservationResponse,
)
from app.schemas.errors import ErrorResponse
from app.errors import HotelNotFound, ReservationNotFound

router = APIRouter(
    prefix="/reservations",
    tags=["Reservations"]
)

async def get_reservation_service(
        session: Annotated[AsyncSession, Depends(get_session)],
) -> ReservationService:
    return ReservationService(ReservationUnitOfWork(session))

@router.get(
    "",
    response_model=list[InternalReservationResponse]
)
async def get_reservations_by_username(
    principal: CurrentUser,
    reservation_service: Annotated[ReservationService, Depends(get_reservation_service)],
) -> list[InternalReservationResponse]:
    return await reservation_service.get_list_by_username(username=principal.subject)


@router.post(
    "",
    status_code=201,
    response_model=InternalReservationResponse,
    responses={404: {"model": ErrorResponse}},
)
async def create_reservation(
    request: InternalCreateReservationRequest,
    principal: CurrentUser,
    reservation_service: Annotated[ReservationService, Depends(get_reservation_service)],
) -> InternalReservationResponse | JSONResponse:
    try:
        return await reservation_service.create_reservation(
            username=principal.subject,
            request=request,
        )
    except HotelNotFound:
        error = ErrorResponse(message="Отель не найден")
        return JSONResponse(status_code=404, content=error.model_dump())


@router.get(
    "/{reservationUid}",
    response_model=InternalReservationResponse,
    responses={404: {"model": ErrorResponse}},
)
async def get_reservation_by_uid_and_username(
    reservation_uid: Annotated[UUID, Path(alias="reservationUid")],
    principal: CurrentUser,
    reservation_service: Annotated[ReservationService, Depends(get_reservation_service)]
) -> InternalReservationResponse | JSONResponse:
    try:
        return await reservation_service.get_reservation_by_uuid_username(
            username=principal.subject, reservation_uuid=reservation_uid,
        )
    except ReservationNotFound:
        error = ErrorResponse(message="Бронирование не найдено")
        return JSONResponse(
            status_code=404,
            content=error.model_dump(),
        )


@router.delete(
    "/{reservationUid}",
    status_code=204,
    responses={404: {"model": ErrorResponse}}
)
async def cancel_reservation(
    reservation_uid: Annotated[UUID, Path(alias="reservationUid")],
    principal: CurrentUser,
    reservation_service: Annotated[
        ReservationService, Depends(get_reservation_service)
    ],
) -> Response:
    try:
        await reservation_service.cancel_reservation(
            username=principal.subject,
            reservation_uuid=reservation_uid,
        )
    except ReservationNotFound:
        error = ErrorResponse(message="Бронирование не найдено")
        return JSONResponse(status_code=404, content=error.model_dump())

    return Response(status_code=204)
