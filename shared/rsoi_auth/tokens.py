import asyncio
import re
from dataclasses import dataclass, field
from time import monotonic

import httpx
import jwt

JWKS_TTL = 300
REFRESH_COOLDOWN = 5


class Unauthorized(Exception):
    pass


class KeysUnavailable(Exception):
    pass


@dataclass(frozen=True)
class Principal:
    subject: str
    expires_at: int
    token: str = field(repr=False)


class TokenVerifier:
    """Verify Keycloak access tokens locally. Only the public key set is cached."""

    def __init__(
        self, client: httpx.AsyncClient, *, issuer: str, audience: str, jwks_url: str,
    ) -> None:
        self._client = client
        self._issuer = issuer
        self._audience = audience
        self._jwks_url = jwks_url
        self._keys: dict[str, jwt.PyJWK] = {}
        self._expires_at = 0.0
        self._next_refresh = 0.0
        self._retry_after = 0.0
        self._lock = asyncio.Lock()

    async def _fetch_keys(self) -> dict[str, jwt.PyJWK]:
        try:
            response = await self._client.get(self._jwks_url)
            response.raise_for_status()
            data = response.json()
            if not isinstance(data, dict):
                raise ValueError("Invalid JWKS")
            keys: dict[str, jwt.PyJWK] = {}
            for key in jwt.PyJWKSet.from_dict(data).keys:
                if key.key_type != "RSA" or key.algorithm_name != "RS256":
                    continue
                if key.public_key_use not in ("sig", None) or not key.key_id:
                    continue
                if not isinstance(key.key_id, str) or key.key_id in keys:
                    raise ValueError("Invalid or ambiguous signing key ID")
                keys[key.key_id] = key
            if not keys:
                raise ValueError("No signing keys")
            return keys
        except (httpx.HTTPError, jwt.PyJWTError, ValueError, TypeError) as exc:
            raise KeysUnavailable() from exc

    async def _signing_key(self, kid: str) -> jwt.PyJWK:
        # A refresh for another kid must not block hits on the current key set.
        if monotonic() < self._expires_at and kid in self._keys:
            return self._keys[kid]

        async with self._lock:
            now = monotonic()
            expired = now >= self._expires_at
            if not expired and kid in self._keys:
                return self._keys[kid]
            if now < self._retry_after:
                raise KeysUnavailable()
            if not expired and now < self._next_refresh:
                raise Unauthorized()

            try:
                self._keys = await self._fetch_keys()
            except KeysUnavailable:
                self._retry_after = monotonic() + REFRESH_COOLDOWN
                raise
            self._expires_at = monotonic() + JWKS_TTL
            # Allow one immediate refresh for rotation, then limit unknown kids.
            if not expired or kid not in self._keys:
                self._next_refresh = monotonic() + REFRESH_COOLDOWN
            if kid not in self._keys:
                raise Unauthorized()
            return self._keys[kid]

    async def verify(self, token: str) -> Principal:
        if not re.fullmatch(r"[\w-]+\.[\w-]+\.[\w-]+", token, re.ASCII):
            raise Unauthorized()
        try:
            header = jwt.get_unverified_header(token)
            kid = header.get("kid")
            if header.get("alg") != "RS256" or not isinstance(kid, str) or not kid:
                raise Unauthorized()
            key = await self._signing_key(kid)
            claims = jwt.decode(
                token, key, algorithms=["RS256"], issuer=self._issuer, audience=self._audience,
                options={"require": ["iss", "aud", "exp", "sub", "typ"]},
            )
        except (jwt.InvalidTokenError, TypeError, ValueError, OverflowError, RecursionError):
            raise Unauthorized() from None

        # Keycloak ID tokens can have the same audience as access tokens.
        if claims["typ"] != "Bearer" or not isinstance(claims["exp"], int):
            raise Unauthorized()
        # All three services persist the subject in a column of up to 80 characters.
        subject = claims["sub"]
        if (not isinstance(subject, str) or not 1 <= len(subject) <= 80
                or not subject.isprintable() or subject.strip() != subject):
            raise Unauthorized()
        return Principal(subject=subject, expires_at=claims["exp"], token=token)
