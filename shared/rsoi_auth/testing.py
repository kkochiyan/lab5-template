"""Offline test support. Use an ephemeral RSA key and mock only the JWKS endpoint."""
import json
from time import time
from unittest import IsolatedAsyncioTestCase
from unittest.mock import Mock, patch
from uuid import uuid4

import httpx
import jwt
from cryptography.hazmat.primitives.asymmetric import rsa
from fastapi import FastAPI

from .tokens import TokenVerifier

ISSUER = "https://idp.test/realms/hotels"
JWKS_URL = f"{ISSUER}/protocol/openid-connect/certs"
SUBJECT = str(uuid4())
SIGNING_KEY = rsa.generate_private_key(public_exponent=65537, key_size=2048)
PUBLIC_JWK = json.loads(jwt.algorithms.RSAAlgorithm.to_jwk(SIGNING_KEY.public_key()))
PUBLIC_JWK.update(kid="test-key", alg="RS256", use="sig")


def issue_token(*, key=SIGNING_KEY, alg="RS256", kid="test-key", **claims):
    now = int(time())
    payload = {
        "iss": ISSUER, "aud": "hotel-booking", "typ": "Bearer", "sub": SUBJECT,
        "preferred_username": "test.user", "iat": now, "exp": now + 300,
    } | claims
    payload = {name: value for name, value in payload.items() if value is not None}
    return jwt.encode(payload, key, algorithm=alg, headers={"kid": kid})


def auth_headers(subject: str, **claims) -> dict[str, str]:
    return {"Authorization": f"Bearer {issue_token(sub=subject, **claims)}"}


def setup_auth(test: IsolatedAsyncioTestCase, app: FastAPI) -> Mock:
    jwks = Mock(return_value=httpx.Response(200, json={"keys": [PUBLIC_JWK]}))
    client = httpx.AsyncClient(transport=httpx.MockTransport(jwks))
    test.addAsyncCleanup(client.aclose)
    verifier = TokenVerifier(client, issuer=ISSUER, audience="hotel-booking", jwks_url=JWKS_URL)
    state = patch.object(app.state, "token_verifier", verifier, create=True)
    state.start()
    test.addCleanup(state.stop)
    return jwks
