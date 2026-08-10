from __future__ import annotations

from urllib.parse import quote

import httpx

from hub.config import Settings


class KeycloakAdmin:
    def __init__(self, settings: Settings):
        self.settings = settings

    async def _token(self) -> str:
        url = f"{self.settings.keycloak_admin_url}/realms/{self.settings.keycloak_realm}/protocol/openid-connect/token"
        async with httpx.AsyncClient(timeout=15) as client:
            response = await client.post(
                url,
                data={
                    "grant_type": "client_credentials",
                    "client_id": self.settings.keycloak_admin_client_id,
                    "client_secret": self.settings.keycloak_admin_client_secret,
                },
            )
            response.raise_for_status()
            return response.json()["access_token"]

    async def request(
        self, method: str, path: str, *, json=None, params=None
    ) -> httpx.Response:
        token = await self._token()
        url = f"{self.settings.keycloak_admin_url}/admin/realms/{self.settings.keycloak_realm}{path}"
        async with httpx.AsyncClient(timeout=20) as client:
            response = await client.request(
                method,
                url,
                json=json,
                params=params,
                headers={"Authorization": f"Bearer {token}"},
            )
        response.raise_for_status()
        return response

    async def get_user(self, user_id: str) -> dict:
        response = await self.request("GET", f"/users/{quote(user_id)}")
        return response.json()

    async def create_user(self, payload: dict, password: str) -> str:
        response = await self.request("POST", "/users", json=payload)
        user_id = response.headers["Location"].rstrip("/").rsplit("/", 1)[-1]
        await self.request(
            "PUT",
            f"/users/{quote(user_id)}/reset-password",
            json={
                "type": "password",
                "value": password,
                "temporary": True,
            },
        )
        return user_id

    async def update_user(self, user_id: str, payload: dict) -> None:
        await self.request("PUT", f"/users/{quote(user_id)}", json=payload)

    async def reset_password(self, user_id: str, password: str) -> None:
        await self.request(
            "PUT",
            f"/users/{quote(user_id)}/reset-password",
            json={"type": "password", "value": password, "temporary": True},
        )

    async def delete_user(self, user_id: str) -> None:
        await self.request("DELETE", f"/users/{quote(user_id)}")
