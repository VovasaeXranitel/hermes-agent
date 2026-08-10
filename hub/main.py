from __future__ import annotations

from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from redis.asyncio import Redis

from hub.admin import router as admin_router
from hub.auth import OIDCVerifier
from hub.config import get_settings
from hub.crypto import EnvelopeCrypto
from hub.db import Database
from hub.keycloak import KeycloakAdmin
from hub.limiter import DistributedLimits
from hub.routers import router
from hub.runtime import HermesRuntime


@asynccontextmanager
async def lifespan(app: FastAPI):
    settings = get_settings()
    crypto = EnvelopeCrypto(settings.master_key_bytes)
    db = Database(settings.database_url, crypto)
    await db.open()
    redis = Redis.from_url(settings.redis_url, decode_responses=True)
    await redis.ping()
    app.state.settings = settings
    app.state.crypto = crypto
    app.state.db = db
    app.state.redis = redis
    app.state.oidc = OIDCVerifier(settings)
    app.state.keycloak = KeycloakAdmin(settings)
    app.state.limits = DistributedLimits(
        redis, settings.requests_per_minute, settings.max_concurrent_runs_per_user
    )
    app.state.runtime = HermesRuntime(settings)
    try:
        yield
    finally:
        await redis.aclose()
        await db.close()


app = FastAPI(
    title="Hermes Hub",
    version="0.1.0",
    description="Multi-tenant Hermes runtime with OIDC, RLS and encrypted persistence.",
    lifespan=lifespan,
    docs_url="/docs",
    redoc_url=None,
)
app.add_middleware(
    CORSMiddleware,
    allow_origins=[],
    allow_credentials=False,
    allow_methods=["GET", "POST", "PATCH", "DELETE"],
    allow_headers=["Authorization", "Content-Type", "X-Tenant-ID"],
)
app.include_router(router)
app.include_router(admin_router)
