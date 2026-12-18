from contextlib import asynccontextmanager
from typing import Annotated

import httpx
from fastapi import APIRouter, Depends, FastAPI, Request
from fastapi.openapi.models import HTTPBearer
from fastapi.responses import JSONResponse
from fastapi.security.base import SecurityBase
from pydantic import BaseModel
from pydantic_settings import BaseSettings

from .tokens import KeysUnavailable, Principal, TokenVerifier, Unauthorized


class AuthSettings(BaseSettings):
    jwt_issuer: str = "http://localhost:8090/realms/rsoi"
    jwt_audience: str = "hotel-booking"
    jwks_url: str = "http://localhost:8090/realms/rsoi/protocol/openid-connect/certs"


class AuthError(BaseModel):
    message: str


class BearerAuth(SecurityBase):
    """Expose the identity verified by middleware and document it in OpenAPI."""

    scheme_name = "bearerAuth"
    model = HTTPBearer(bearerFormat="JWT")

    async def __call__(self, request: Request) -> Principal:
        return request.state.principal


_bearer = BearerAuth()
CurrentUser = Annotated[Principal, Depends(_bearer)]


async def _authenticate(request: Request, call_next):
    # Authenticate before parsing a possibly invalid JSON body or path parameter.
    path = request.scope["path"]
    if path.startswith(("/api/", "/internal/")) and path not in {"/api/v1/authorize", "/api/v1/callback"}:
        try:
            values = request.headers.getlist("authorization")
            if len(values) != 1:
                raise Unauthorized()
            scheme, _, token = values[0].partition(" ")
            if scheme.lower() != "bearer" or not token:
                raise Unauthorized()
            request.state.principal = await request.app.state.token_verifier.verify(token)
        except Unauthorized:
            return JSONResponse(
                status_code=401, headers={"WWW-Authenticate": "Bearer"},
                content={"message": "Требуется действительный токен доступа"},
            )
        except KeysUnavailable:
            return JSONResponse(status_code=503, content={"message": "Недоступны ключи проверки JWT"})
    return await call_next(request)


def register_api(
    app: FastAPI, settings: AuthSettings, *routers: APIRouter, prefix: str,
) -> None:
    """Attach the protected routers and one independent verifier per application."""
    @asynccontextmanager
    async def lifespan(app: FastAPI):
        async with httpx.AsyncClient(timeout=3.0) as client:
            app.state.token_verifier = TokenVerifier(
                client, issuer=settings.jwt_issuer, audience=settings.jwt_audience,
                jwks_url=settings.jwks_url,
            )
            yield

    app.middleware("http")(_authenticate)
    api = APIRouter(
        prefix=prefix, lifespan=lifespan, dependencies=[Depends(_bearer)],
        responses={401: {"model": AuthError, "description": "Ошибка авторизации"}},
    )
    for router in routers:
        api.include_router(router)
    app.include_router(api)
