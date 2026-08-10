from __future__ import annotations

from contextlib import asynccontextmanager
from dataclasses import dataclass
from typing import AsyncIterator

import asyncpg

from hub.crypto import Ciphertext, EnvelopeCrypto


@dataclass(frozen=True, slots=True)
class TenantKey:
    tenant_id: str
    version: int
    dek: bytes


class Database:
    def __init__(self, url: str, crypto: EnvelopeCrypto):
        self.url = url
        self.crypto = crypto
        self.pool: asyncpg.Pool | None = None

    async def open(self) -> None:
        self.pool = await asyncpg.create_pool(
            self.url, min_size=2, max_size=20, command_timeout=30
        )

    async def close(self) -> None:
        if self.pool:
            await self.pool.close()

    @asynccontextmanager
    async def transaction(
        self, *, subject: str, tenant_id: str
    ) -> AsyncIterator[asyncpg.Connection]:
        if not self.pool:
            raise RuntimeError("database is not open")
        async with self.pool.acquire() as conn:
            async with conn.transaction():
                await conn.execute(
                    "SELECT set_config('app.user_id', $1, true)", subject
                )
                await conn.execute(
                    "SELECT set_config('app.tenant_id', $1, true)", tenant_id
                )
                yield conn

    async def tenant_key(self, conn: asyncpg.Connection, tenant_id: str) -> TenantKey:
        row = await conn.fetchrow(
            "SELECT encrypted_dek, dek_nonce, key_version FROM tenants WHERE id=$1::uuid",
            tenant_id,
        )
        if not row:
            raise LookupError("tenant not found")
        wrapped = Ciphertext(bytes(row["dek_nonce"]), bytes(row["encrypted_dek"]))
        return TenantKey(
            tenant_id,
            row["key_version"],
            self.crypto.unwrap_tenant_key(tenant_id, wrapped),
        )

    async def membership(self, *, subject: str, tenant_id: str):
        async with self.transaction(subject=subject, tenant_id=tenant_id) as conn:
            return await conn.fetchrow(
                "SELECT role,status,username,email FROM memberships WHERE tenant_id=$1::uuid AND user_subject=$2",
                tenant_id,
                subject,
            )

    async def tenants_for(self, subject: str):
        if not self.pool:
            raise RuntimeError("database is not open")
        async with self.pool.acquire() as conn:
            return await conn.fetch(
                "SELECT * FROM hub_tenants_for_subject($1)", subject
            )

    async def audit(
        self,
        conn: asyncpg.Connection,
        *,
        tenant_id: str,
        actor: str,
        action: str,
        resource_type: str,
        resource_id: str | None = None,
        outcome: str = "success",
        details: str = "{}",
    ) -> None:
        await conn.execute(
            """INSERT INTO audit_events
            (tenant_id,actor_subject,action,resource_type,resource_id,outcome,details)
            VALUES ($1::uuid,$2,$3,$4,$5,$6,$7::jsonb)""",
            tenant_id,
            actor,
            action,
            resource_type,
            resource_id,
            outcome,
            details,
        )
