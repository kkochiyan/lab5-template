from fastapi import APIRouter

from rsoi_auth import CurrentUser

from app.routers.dependencies import BookingDependency
from app.schemas.loyalty import LoyaltyInfoResponse
from app.schemas.reservations import UserInfoResponse

router = APIRouter(tags=["Users"])


@router.get("/me", response_model=UserInfoResponse)
async def get_me(principal: CurrentUser, service: BookingDependency) -> UserInfoResponse:
    return await service.get_user_info(principal)


@router.get("/loyalty", response_model=LoyaltyInfoResponse)
async def get_loyalty(
    principal: CurrentUser, service: BookingDependency,
) -> LoyaltyInfoResponse:
    return await service.get_loyalty(principal)
