from __future__ import annotations

import base64
from functools import lru_cache

from pydantic import Field, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="HUB_", case_sensitive=False)

    database_url: str
    redis_url: str = "redis://redis:6379/0"
    oidc_issuer: str = "http://keycloak:8080/realms/hermes"
    oidc_public_issuer: str = "http://localhost:8080/realms/hermes"
    oidc_audience: str = "hermes-hub-api"
    keycloak_admin_url: str = "http://keycloak:8080"
    keycloak_realm: str = "hermes"
    keycloak_admin_client_id: str = "hermes-hub-admin"
    keycloak_admin_client_secret: str
    master_key: str = Field(description="Base64 encoded 32-byte AES-256 key")
    workspace_root: str = "/var/lib/hermes-hub/workspaces"
    allowed_toolsets: str = "web"
    max_history_messages: int = 100
    max_message_chars: int = 100_000
    requests_per_minute: int = 60
    max_concurrent_runs_per_user: int = 2
    model: str | None = None
    inference_provider: str | None = None
    inference_base_url: str | None = None
    inference_api_key: str | None = None
    log_level: str = "INFO"

    @field_validator("master_key")
    @classmethod
    def validate_master_key(cls, value: str) -> str:
        try:
            raw = base64.urlsafe_b64decode(value.encode())
        except Exception as exc:
            raise ValueError("must be URL-safe base64") from exc
        if len(raw) != 32:
            raise ValueError("must decode to exactly 32 bytes")
        return value

    @property
    def master_key_bytes(self) -> bytes:
        return base64.urlsafe_b64decode(self.master_key.encode())

    @property
    def toolsets(self) -> list[str]:
        return [
            item.strip() for item in self.allowed_toolsets.split(",") if item.strip()
        ]


@lru_cache
def get_settings() -> Settings:
    return Settings()  # type: ignore[call-arg]
