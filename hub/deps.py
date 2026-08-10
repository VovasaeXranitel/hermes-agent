from __future__ import annotations

from dataclasses import replace
from typing import Annotated

from fastapi import Depends, Header, HTTPException, Request

from hub.auth import authenticated
from hub.context import Principal


async def tenant_principal(
    request: Request,
    principal: Annotated[Principal, Depends(authenticated)],
    x_tenant_id: Annotated[str | None, Header()] = None,
) -> Principal:
    if not x_tenant_id:
        raise HTTPException(status_code=400, detail="X-Tenant-ID header required")
    row = await request.app.state.db.membership(
        subject=principal.subject, tenant_id=x_tenant_id
    )
    if not row or row["status"] != "active":
        raise HTTPException(status_code=403, detail="no active membership in tenant")
    return replace(principal, tenant_id=x_tenant_id, tenant_role=row["role"])


def require_tenant_roles(*roles: str):
    async def dependency(
        principal: Annotated[Principal, Depends(tenant_principal)],
    ) -> Principal:
        if principal.tenant_role not in roles:
            raise HTTPException(status_code=403, detail="insufficient tenant role")
        return principal

    return dependency
