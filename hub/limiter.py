from __future__ import annotations

import time
from contextlib import asynccontextmanager

from fastapi import HTTPException
from redis.asyncio import Redis
from redis.exceptions import LockError


class DistributedLimits:
    def __init__(self, redis: Redis, per_minute: int, concurrent: int):
        self.redis = redis
        self.per_minute = per_minute
        self.concurrent = concurrent

    async def rate_limit(self, subject: str) -> None:
        bucket = int(time.time() // 60)
        key = f"hub:rate:{subject}:{bucket}"
        async with self.redis.pipeline(transaction=True) as pipe:
            pipe.incr(key)
            pipe.expire(key, 75)
            count, _ = await pipe.execute()
        if int(count) > self.per_minute:
            raise HTTPException(status_code=429, detail="user rate limit exceeded")

    @asynccontextmanager
    async def run_slot(self, subject: str, conversation_id: str):
        counter = f"hub:runs:{subject}"
        count = await self.redis.incr(counter)
        await self.redis.expire(counter, 3600)
        if count > self.concurrent:
            await self.redis.decr(counter)
            raise HTTPException(status_code=429, detail="concurrent run limit exceeded")
        lock = self.redis.lock(
            f"hub:conversation:{conversation_id}", timeout=1800, blocking_timeout=2
        )
        acquired = await lock.acquire()
        if not acquired:
            await self.redis.decr(counter)
            raise HTTPException(
                status_code=409, detail="conversation already has an active turn"
            )
        try:
            yield
        finally:
            try:
                try:
                    await lock.release()
                except LockError:
                    pass
            finally:
                await self.redis.decr(counter)
