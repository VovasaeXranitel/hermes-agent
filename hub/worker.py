from __future__ import annotations

import asyncio
import json
import logging

from redis.asyncio import Redis

from hub.config import get_settings
from hub.crypto import Ciphertext, EnvelopeCrypto
from hub.db import Database
from hub.routers import _task_aad
from hub.runtime import HermesRuntime

log = logging.getLogger("hermes-hub-worker")


async def execute_task(db: Database, runtime: HermesRuntime, payload: dict) -> None:
    tenant_id, subject, task_id = (
        payload["tenant_id"],
        payload["subject"],
        payload["task_id"],
    )
    async with db.transaction(subject=subject, tenant_id=tenant_id) as conn:
        row = await conn.fetchrow(
            """UPDATE tasks SET status='running',started_at=now()
            WHERE id=$1::uuid AND status='queued' RETURNING *""",
            task_id,
        )
        if not row:
            return
        key = await db.tenant_key(conn, tenant_id)
        prompt = db.crypto.decrypt(
            key.dek,
            Ciphertext(bytes(row["prompt_nonce"]), bytes(row["prompt_ciphertext"])),
            aad=_task_aad(tenant_id, task_id, "prompt"),
        )
    try:
        result = await runtime.run(
            tenant_id=tenant_id,
            subject=subject,
            session_id=f"task-{task_id}",
            user_message=prompt,
            history=[],
        )
        async with db.transaction(subject=subject, tenant_id=tenant_id) as conn:
            key = await db.tenant_key(conn, tenant_id)
            encrypted = db.crypto.encrypt(
                key.dek, result.text, aad=_task_aad(tenant_id, task_id, "result")
            )
            await conn.execute(
                """UPDATE tasks SET status='succeeded',result_ciphertext=$1,result_nonce=$2,
                finished_at=now() WHERE id=$3::uuid""",
                encrypted.value,
                encrypted.nonce,
                task_id,
            )
    except Exception as exc:
        log.exception("task %s failed", task_id)
        async with db.transaction(subject=subject, tenant_id=tenant_id) as conn:
            await conn.execute(
                "UPDATE tasks SET status='failed',error_code='runtime_error',finished_at=now() WHERE id=$1::uuid",
                task_id,
            )


async def main() -> None:
    settings = get_settings()
    logging.basicConfig(level=settings.log_level)
    db = Database(settings.database_url, EnvelopeCrypto(settings.master_key_bytes))
    await db.open()
    redis = Redis.from_url(settings.redis_url, decode_responses=True)
    runtime = HermesRuntime(settings)
    try:
        while True:
            item = await redis.blpop("hub:task-queue", timeout=10)
            if item:
                await execute_task(db, runtime, json.loads(item[1]))
    finally:
        await redis.aclose()
        await db.close()


if __name__ == "__main__":
    asyncio.run(main())
