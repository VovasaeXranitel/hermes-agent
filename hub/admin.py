from __future__ import annotations

import asyncio
import json
from typing import Annotated

import httpx
from fastapi import APIRouter, Depends, HTTPException, Query, Request

from hub.context import Principal
from hub.deps import require_tenant_roles
from hub.schemas import PasswordReset, UserCreate, UserPatch

router = APIRouter(prefix="/admin", tags=["administration"])


@router.get("/users")
async def list_users(
    request: Request,
    principal: Annotated[Principal, Depends(require_tenant_roles("owner", "admin"))],
    limit: int = Query(100, ge=1, le=200),
    offset: int = Query(0, ge=0),
):
    async with request.app.state.db.transaction(
        subject=principal.subject, tenant_id=principal.tenant_id
    ) as conn:
        memberships = await conn.fetch(
            """SELECT user_subject,username,email,role,status,created_at
            FROM memberships ORDER BY created_at LIMIT $1 OFFSET $2""",
            limit,
            offset,
        )
    fetched = await asyncio.gather(
        *(request.app.state.keycloak.get_user(m["user_subject"]) for m in memberships),
        return_exceptions=True,
    )
    identities = {
        membership["user_subject"]: identity
        for membership, identity in zip(memberships, fetched)
        if isinstance(identity, dict)
    }
    return [
        {**dict(m), "identity": identities.get(m["user_subject"], {})}
        for m in memberships
    ]


@router.post("/users", status_code=201)
async def create_user(
    body: UserCreate,
    request: Request,
    principal: Annotated[Principal, Depends(require_tenant_roles("owner", "admin"))],
):
    try:
        user_id = await request.app.state.keycloak.create_user(
            {
                "username": body.username,
                "email": str(body.email),
                "firstName": body.first_name or body.username,
                "lastName": body.last_name or "User",
                "enabled": True,
                "emailVerified": False,
                "requiredActions": ["UPDATE_PASSWORD", "VERIFY_EMAIL"],
            },
            body.temporary_password,
        )
    except httpx.HTTPStatusError as exc:
        if exc.response.status_code == 409:
            raise HTTPException(
                status_code=409, detail="identity already exists"
            ) from exc
        raise HTTPException(
            status_code=502, detail="identity provider unavailable"
        ) from exc
    try:
        async with request.app.state.db.transaction(
            subject=principal.subject, tenant_id=principal.tenant_id
        ) as conn:
            await conn.execute(
                """INSERT INTO memberships(tenant_id,user_subject,username,email,role)
                VALUES($1::uuid,$2,$3,$4,$5)""",
                principal.tenant_id,
                user_id,
                body.username,
                str(body.email),
                body.tenant_role,
            )
            await request.app.state.db.audit(
                conn,
                tenant_id=principal.tenant_id,
                actor=principal.subject,
                action="user.create",
                resource_type="user",
                resource_id=user_id,
                details=json.dumps({"role": body.tenant_role}),
            )
    except Exception:
        await request.app.state.keycloak.delete_user(user_id)
        raise
    return {
        "id": user_id,
        "username": body.username,
        "email": body.email,
        "tenant_role": body.tenant_role,
    }


@router.patch("/users/{user_id}")
async def update_user(
    user_id: str,
    body: UserPatch,
    request: Request,
    principal: Annotated[Principal, Depends(require_tenant_roles("owner", "admin"))],
):
    if (
        user_id == principal.subject
        and body.tenant_role
        and body.tenant_role != "owner"
    ):
        raise HTTPException(
            status_code=409, detail="cannot demote your own owner membership"
        )
    if body.enabled is not None and not principal.has_realm_role("platform-admin"):
        raise HTTPException(
            status_code=403, detail="only platform-admin may disable a global identity"
        )
    kc_patch = {}
    if body.enabled is not None:
        kc_patch["enabled"] = body.enabled
    if body.email is not None:
        kc_patch["email"] = str(body.email)
    if kc_patch:
        await request.app.state.keycloak.update_user(user_id, kc_patch)
    async with request.app.state.db.transaction(
        subject=principal.subject, tenant_id=principal.tenant_id
    ) as conn:
        exists = await conn.fetchval(
            "SELECT 1 FROM memberships WHERE tenant_id=$1::uuid AND user_subject=$2",
            principal.tenant_id,
            user_id,
        )
        if not exists:
            raise HTTPException(status_code=404, detail="membership not found")
        if body.tenant_role is not None:
            await conn.execute(
                "UPDATE memberships SET role=$1 WHERE tenant_id=$2::uuid AND user_subject=$3",
                body.tenant_role,
                principal.tenant_id,
                user_id,
            )
        if body.email is not None:
            await conn.execute(
                "UPDATE memberships SET email=$1 WHERE tenant_id=$2::uuid AND user_subject=$3",
                str(body.email),
                principal.tenant_id,
                user_id,
            )
        if body.membership_status is not None:
            await conn.execute(
                "UPDATE memberships SET status=$1 WHERE tenant_id=$2::uuid AND user_subject=$3",
                body.membership_status,
                principal.tenant_id,
                user_id,
            )
        await request.app.state.db.audit(
            conn,
            tenant_id=principal.tenant_id,
            actor=principal.subject,
            action="user.update",
            resource_type="user",
            resource_id=user_id,
            details=body.model_dump_json(exclude_none=True),
        )
    return {"updated": True}


@router.post("/users/{user_id}/reset-password")
async def reset_password(
    user_id: str,
    body: PasswordReset,
    request: Request,
    principal: Annotated[Principal, Depends(require_tenant_roles("owner", "admin"))],
):
    async with request.app.state.db.transaction(
        subject=principal.subject, tenant_id=principal.tenant_id
    ) as conn:
        exists = await conn.fetchval(
            "SELECT 1 FROM memberships WHERE tenant_id=$1::uuid AND user_subject=$2",
            principal.tenant_id,
            user_id,
        )
        if not exists:
            raise HTTPException(status_code=404, detail="membership not found")
    await request.app.state.keycloak.reset_password(user_id, body.temporary_password)
    async with request.app.state.db.transaction(
        subject=principal.subject, tenant_id=principal.tenant_id
    ) as conn:
        await request.app.state.db.audit(
            conn,
            tenant_id=principal.tenant_id,
            actor=principal.subject,
            action="user.password_reset",
            resource_type="user",
            resource_id=user_id,
        )
    return {"reset": True, "temporary": True}


@router.delete("/users/{user_id}")
async def remove_user(
    user_id: str,
    request: Request,
    principal: Annotated[Principal, Depends(require_tenant_roles("owner"))],
    purge_identity: bool = Query(False),
):
    if user_id == principal.subject:
        raise HTTPException(
            status_code=409, detail="cannot remove your own owner membership"
        )
    if purge_identity and not principal.has_realm_role("platform-admin"):
        raise HTTPException(
            status_code=403, detail="only platform-admin may purge an identity"
        )
    async with request.app.state.db.transaction(
        subject=principal.subject, tenant_id=principal.tenant_id
    ) as conn:
        deleted = await conn.execute(
            "DELETE FROM memberships WHERE tenant_id=$1::uuid AND user_subject=$2",
            principal.tenant_id,
            user_id,
        )
        await request.app.state.db.audit(
            conn,
            tenant_id=principal.tenant_id,
            actor=principal.subject,
            action="user.remove",
            resource_type="user",
            resource_id=user_id,
            details=json.dumps({"purge_identity": purge_identity}),
        )
    if purge_identity:
        await request.app.state.keycloak.delete_user(user_id)
    return {"removed": deleted.endswith("1"), "identity_purged": purge_identity}


@router.get("/audit")
async def audit_log(
    request: Request,
    principal: Annotated[Principal, Depends(require_tenant_roles("owner", "admin"))],
    limit: int = Query(100, ge=1, le=1000),
):
    async with request.app.state.db.transaction(
        subject=principal.subject, tenant_id=principal.tenant_id
    ) as conn:
        rows = await conn.fetch(
            "SELECT * FROM audit_events ORDER BY created_at DESC LIMIT $1", limit
        )
        return [dict(row) for row in rows]
