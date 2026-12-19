from uuid import UUID

import httpx
from pydantic import TypeAdapter

from rsoi_auth import Principal
from app.clients.http import ServiceClient
from app.schemas.loyalty import LoyaltyInfoResponse

_loyalty = TypeAdapter(LoyaltyInfoResponse)


class LoyaltyClient(ServiceClient):
    def __init__(self, client: httpx.AsyncClient) -> None:
        super().__init__(client, "Loyalty")

    async def get_loyalty(self, principal: Principal) -> LoyaltyInfoResponse:
        return await self._read(principal, "/internal/v1/loyalty", _loyalty)

    async def register_reservation(self, principal: Principal, uid: UUID) -> None:
        await self._request(
            principal, "PUT", f"/internal/v1/loyalty/reservations/{uid}",
        )

    async def cancel_reservation(self, principal: Principal, uid: UUID) -> None:
        await self._request(
            principal, "DELETE", f"/internal/v1/loyalty/reservations/{uid}",
        )
