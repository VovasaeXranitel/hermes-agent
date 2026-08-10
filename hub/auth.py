from __future__ import annotations

import asyncio
import logging
import time
from typing import Annotated, Any

import httpx
import jwt
from fastapi import Depends, Header, HTTPException, Request, status
from jwt import PyJWK

from hub.config import Settings
from hub.context import Principal

logger = logging.getLogger(__name__)


class OIDCVerifier:
    def __init__(self, settings: Settings):
        self.settings = settings
        self._keys: dict[str, PyJWK] = {}
        self._expires = 0.0
        self._lock = asyncio.Lock()

    async def _refresh(self) -> None:
        async with self._lock:
            if self._keys and time.monotonic() < self._expires:
                return
            url = f"{self.settings.oidc_issuer}/protocol/openid-connect/certs"
            async with httpx.AsyncClient(timeout=10) as client:
                response = await client.get(url)
                response.raise_for_status()
            self._keys = {
                item["kid"]: PyJWK.from_dict(item)
                for item in response.json()["keys"]
                if item.get("use") == "sig"
                and item.get("alg") in {"RS256", "PS256", "ES256"}
            }
            self._expires = time.monotonic() + 300

    async def verify(self, token: str) -> dict[str, Any]:
        try:
            header = jwt.get_unverified_header(token)
            await self._refresh()
            key = self._keys.get(header.get("kid"))
            if key is None:
                self._expires = 0
                await self._refresh()
                key = self._keys.get(header.get("kid"))
            if key is None:
                raise jwt.InvalidTokenError("unknown signing key")
            return jwt.decode(
                token,
                key.key,
                algorithms=["RS256", "PS256", "ES256"],
                audience=self.settings.oidc_audience,
                issuer=self.settings.oidc_public_issuer,
                options={"require": ["exp", "iat", "sub", "iss"]},
            )
        except (jwt.PyJWTError, httpx.HTTPError, KeyError) as exc:
            logger.warning("OIDC token verification failed: %s", type(exc).__name__)
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED, detail="invalid access token"
            ) from exc


def _verifier(request: Request) -> OIDCVerifier:
    return request.app.state.oidc


async def authenticated(
    verifier: Annotated[OIDCVerifier, Depends(_verifier)],
    authorization: Annotated[str | None, Header()] = None,
) -> Principal:
    if not authorization or not authorization.startswith("Bearer "):
        raise HTTPException(status_code=401, detail="Bearer token required")
    claims = await verifier.verify(authorization[7:].strip())
    roles = frozenset(claims.get("realm_access", {}).get("roles", []))
    return Principal(
        subject=claims["sub"],
        username=claims.get("preferred_username", claims["sub"]),
        email=claims.get("email"),
        roles=roles,
    )


def require_realm_roles(*required: str):
    async def dependency(
        principal: Annotated[Principal, Depends(authenticated)],
    ) -> Principal:
        if not principal.has_realm_role(*required):
            raise HTTPException(status_code=403, detail="insufficient realm role")
        return principal

    return dependency
