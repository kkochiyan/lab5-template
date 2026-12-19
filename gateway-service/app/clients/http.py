from typing import TypeVar

import httpx
from pydantic import TypeAdapter, ValidationError

from rsoi_auth import Principal
from app.errors import ServiceUnavailable, UpstreamError
from app.resilience.circuit_breaker import CircuitBreaker

ResponseData = TypeVar("ResponseData")


class ServiceClient:
    def __init__(self, client: httpx.AsyncClient, service: str) -> None:
        self._client = client
        self._service = service
        self._circuit = CircuitBreaker(service)

    async def _read(
        self, principal: Principal, path: str, schema: TypeAdapter[ResponseData], *,
        params: dict[str, int] | None = None,
    ) -> ResponseData:
        async def read() -> ResponseData:
            response = await self._request(
                principal, "GET", path, params=params,
            )
            return self._decode(response, schema)

        return await self._circuit.call(read)

    async def _request(
        self,
        principal: Principal,
        method: str,
        path: str,
        *,
        params: dict[str, int] | None = None,
        json: dict[str, object] | None = None,
    ) -> httpx.Response:
        try:
            response = await self._client.request(
                method, path, headers={"Authorization": f"Bearer {principal.token}"},
                params=params, json=json,
            )
            return response.raise_for_status()
        except httpx.TimeoutException as exc:
            if method != "POST":
                raise ServiceUnavailable(self._service) from exc
            raise UpstreamError(self._service, timed_out=True) from exc
        except httpx.HTTPStatusError as exc:
            if exc.response.status_code >= 500:
                raise ServiceUnavailable(self._service) from exc
            raise UpstreamError(self._service, upstream_status=exc.response.status_code) from exc
        except httpx.RequestError as exc:
            raise ServiceUnavailable(self._service) from exc

    def _decode(
        self, response: httpx.Response, schema: TypeAdapter[ResponseData]
    ) -> ResponseData:
        try:
            return schema.validate_json(response.content)
        except ValidationError as exc:
            raise UpstreamError(self._service) from exc
