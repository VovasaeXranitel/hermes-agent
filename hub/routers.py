from __future__ import annotations

import json
import logging
import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Request

from hub.auth import authenticated, require_realm_roles
from hub.context import Principal
from hub.crypto import Ciphertext
from hub.deps import tenant_principal
from hub.schemas import (
    ChatIn,
    ChatOut,
    ConversationCreate,
    ConversationOut,
    MessageOut,
    TaskCreate,
    TaskOut,
    TenantCreate,
    TenantOut,
)

router = APIRouter()
logger = logging.getLogger(__name__)


def _title_aad(tenant_id: str, conversation_id: str) -> str:
    return f"hermes-hub:title:v1:{tenant_id}:{conversation_id}"


def _message_aad(tenant_id: str, conversation_id: str, role: str) -> str:
    return f"hermes-hub:message:v1:{tenant_id}:{conversation_id}:{role}"


def _task_aad(tenant_id: str, task_id: str, field: str) -> str:
    return f"hermes-hub:task:v1:{tenant_id}:{task_id}:{field}"


def _conversation_out(row, title: str) -> dict:
    return {
        "id": row["id"],
        "title": title,
        "status": row["status"],
        "owner_subject": row["owner_subject"],
        "created_at": row["created_at"],
        "updated_at": row["updated_at"],
    }


def _task_out(row, result: str | None = None) -> dict:
    return {
        "id": row["id"],
        "status": row["status"],
        "result": result,
        "error_code": row["error_code"],
        "created_at": row["created_at"],
        "started_at": row["started_at"],
        "finished_at": row["finished_at"],
    }


@router.get("/health/live")
async def live():
    return {"status": "ok"}


@router.get("/health/ready")
async def ready(request: Request):
    async with request.app.state.db.pool.acquire() as conn:
        await conn.fetchval("SELECT 1")
    await request.app.state.redis.ping()
    return {"status": "ready"}


@router.get("/v1/me")
async def me(request: Request, principal: Annotated[Principal, Depends(authenticated)]):
    rows = await request.app.state.db.tenants_for(principal.subject)
    return {
        "subject": principal.subject,
        "username": principal.username,
        "email": principal.email,
        "realm_roles": sorted(principal.roles),
        "tenants": [dict(row) for row in rows],
    }


@router.post("/v1/tenants", response_model=TenantOut, status_code=201)
async def create_tenant(
    body: TenantCreate,
    request: Request,
    principal: Annotated[
        Principal, Depends(require_realm_roles("platform-owner", "platform-admin"))
    ],
):
    tenant_id = str(uuid.uuid4())
    _, wrapped = request.app.state.crypto.new_tenant_key(tenant_id)
    try:
        async with request.app.state.db.transaction(
            subject=principal.subject, tenant_id=tenant_id
        ) as conn:
            row = await conn.fetchrow(
                """INSERT INTO tenants(id,slug,display_name,encrypted_dek,dek_nonce)
                VALUES($1::uuid,$2,$3,$4,$5) RETURNING id,slug,display_name,status,created_at""",
                tenant_id,
                body.slug,
                body.display_name,
                wrapped.value,
                wrapped.nonce,
            )
            await conn.execute(
                """INSERT INTO memberships(tenant_id,user_subject,username,email,role)
                VALUES($1::uuid,$2,$3,$4,'owner')""",
                tenant_id,
                principal.subject,
                principal.username,
                principal.email,
            )
            await request.app.state.db.audit(
                conn,
                tenant_id=tenant_id,
                actor=principal.subject,
                action="tenant.create",
                resource_type="tenant",
                resource_id=tenant_id,
            )
        return dict(row)
    except Exception as exc:
        if "unique" in str(exc).lower():
            raise HTTPException(
                status_code=409, detail="tenant slug already exists"
            ) from exc
        raise


@router.get("/v1/conversations", response_model=list[ConversationOut])
async def list_conversations(
    request: Request, principal: Annotated[Principal, Depends(tenant_principal)]
):
    async with request.app.state.db.transaction(
        subject=principal.subject, tenant_id=principal.tenant_id
    ) as conn:
        key = await request.app.state.db.tenant_key(conn, principal.tenant_id)
        if principal.tenant_role in {"owner", "admin"}:
            rows = await conn.fetch(
                "SELECT * FROM conversations ORDER BY updated_at DESC LIMIT 200"
            )
        else:
            rows = await conn.fetch(
                "SELECT * FROM conversations WHERE owner_subject=$1 ORDER BY updated_at DESC LIMIT 200",
                principal.subject,
            )
        result = []
        for row in rows:
            title = request.app.state.crypto.decrypt(
                key.dek,
                Ciphertext(bytes(row["title_nonce"]), bytes(row["title_ciphertext"])),
                aad=_title_aad(principal.tenant_id, str(row["id"])),
            )
            result.append(_conversation_out(row, title))
        return result


@router.post("/v1/conversations", response_model=ConversationOut, status_code=201)
async def create_conversation(
    body: ConversationCreate,
    request: Request,
    principal: Annotated[Principal, Depends(tenant_principal)],
):
    conversation_id = str(uuid.uuid4())
    async with request.app.state.db.transaction(
        subject=principal.subject, tenant_id=principal.tenant_id
    ) as conn:
        key = await request.app.state.db.tenant_key(conn, principal.tenant_id)
        title = request.app.state.crypto.encrypt(
            key.dek, body.title, aad=_title_aad(principal.tenant_id, conversation_id)
        )
        row = await conn.fetchrow(
            """INSERT INTO conversations(id,tenant_id,owner_subject,title_ciphertext,title_nonce)
            VALUES($1::uuid,$2::uuid,$3,$4,$5) RETURNING *""",
            conversation_id,
            principal.tenant_id,
            principal.subject,
            title.value,
            title.nonce,
        )
        await request.app.state.db.audit(
            conn,
            tenant_id=principal.tenant_id,
            actor=principal.subject,
            action="conversation.create",
            resource_type="conversation",
            resource_id=conversation_id,
        )
    return _conversation_out(row, body.title)


@router.get(
    "/v1/conversations/{conversation_id}/messages", response_model=list[MessageOut]
)
async def conversation_messages(
    conversation_id: str,
    request: Request,
    principal: Annotated[Principal, Depends(tenant_principal)],
):
    async with request.app.state.db.transaction(
        subject=principal.subject, tenant_id=principal.tenant_id
    ) as conn:
        conv = await conn.fetchrow(
            "SELECT owner_subject FROM conversations WHERE id=$1::uuid", conversation_id
        )
        if not conv:
            raise HTTPException(status_code=404, detail="conversation not found")
        if conv["owner_subject"] != principal.subject and principal.tenant_role not in {
            "owner",
            "admin",
        }:
            raise HTTPException(
                status_code=403, detail="conversation belongs to another user"
            )
        key = await request.app.state.db.tenant_key(conn, principal.tenant_id)
        rows = await conn.fetch(
            """SELECT id,role,author_subject,content_ciphertext,content_nonce,created_at
            FROM messages WHERE conversation_id=$1::uuid ORDER BY id""",
            conversation_id,
        )
        return [
            {
                "id": row["id"],
                "role": row["role"],
                "author_subject": row["author_subject"],
                "created_at": row["created_at"],
                "content": request.app.state.crypto.decrypt(
                    key.dek,
                    Ciphertext(
                        bytes(row["content_nonce"]), bytes(row["content_ciphertext"])
                    ),
                    aad=_message_aad(principal.tenant_id, conversation_id, row["role"]),
                ),
            }
            for row in rows
        ]


@router.delete("/v1/conversations/{conversation_id}")
async def delete_conversation(
    conversation_id: str,
    request: Request,
    principal: Annotated[Principal, Depends(tenant_principal)],
):
    async with request.app.state.db.transaction(
        subject=principal.subject, tenant_id=principal.tenant_id
    ) as conn:
        owner = await conn.fetchval(
            "SELECT owner_subject FROM conversations WHERE id=$1::uuid", conversation_id
        )
        if not owner:
            raise HTTPException(status_code=404, detail="conversation not found")
        if owner != principal.subject and principal.tenant_role not in {
            "owner",
            "admin",
        }:
            raise HTTPException(
                status_code=403, detail="conversation belongs to another user"
            )
        await conn.execute(
            "DELETE FROM conversations WHERE id=$1::uuid", conversation_id
        )
        await request.app.state.db.audit(
            conn,
            tenant_id=principal.tenant_id,
            actor=principal.subject,
            action="conversation.delete",
            resource_type="conversation",
            resource_id=conversation_id,
        )
    return {"deleted": True, "id": conversation_id}


@router.post("/v1/conversations/{conversation_id}/chat", response_model=ChatOut)
async def chat(
    conversation_id: str,
    body: ChatIn,
    request: Request,
    principal: Annotated[Principal, Depends(tenant_principal)],
):
    await request.app.state.limits.rate_limit(principal.subject)
    async with request.app.state.limits.run_slot(principal.subject, conversation_id):
        async with request.app.state.db.transaction(
            subject=principal.subject, tenant_id=principal.tenant_id
        ) as conn:
            conv = await conn.fetchrow(
                "SELECT * FROM conversations WHERE id=$1::uuid", conversation_id
            )
            if not conv:
                raise HTTPException(status_code=404, detail="conversation not found")
            if conv[
                "owner_subject"
            ] != principal.subject and principal.tenant_role not in {"owner", "admin"}:
                raise HTTPException(
                    status_code=403, detail="conversation belongs to another user"
                )
            key = await request.app.state.db.tenant_key(conn, principal.tenant_id)
            rows = await conn.fetch(
                """SELECT role,content_ciphertext,content_nonce FROM messages
                WHERE conversation_id=$1::uuid ORDER BY id DESC LIMIT $2""",
                conversation_id,
                request.app.state.settings.max_history_messages,
            )
            history = [
                {
                    "role": row["role"],
                    "content": request.app.state.crypto.decrypt(
                        key.dek,
                        Ciphertext(
                            bytes(row["content_nonce"]),
                            bytes(row["content_ciphertext"]),
                        ),
                        aad=_message_aad(
                            principal.tenant_id, conversation_id, row["role"]
                        ),
                    ),
                }
                for row in reversed(rows)
            ]

        try:
            result = await request.app.state.runtime.run(
                tenant_id=principal.tenant_id,
                subject=principal.subject,
                session_id=conversation_id,
                user_message=body.message,
                history=history,
                system_prompt=body.system_prompt,
            )
        except Exception as exc:
            logger.exception(
                "Hermes runtime failed tenant=%s conversation=%s actor=%s",
                principal.tenant_id,
                conversation_id,
                principal.subject,
            )
            async with request.app.state.db.transaction(
                subject=principal.subject, tenant_id=principal.tenant_id
            ) as conn:
                await request.app.state.db.audit(
                    conn,
                    tenant_id=principal.tenant_id,
                    actor=principal.subject,
                    action="conversation.turn",
                    resource_type="conversation",
                    resource_id=conversation_id,
                    outcome="failure",
                    details=json.dumps({"error_type": type(exc).__name__}),
                )
            raise HTTPException(status_code=502, detail="agent runtime failed") from exc

        async with request.app.state.db.transaction(
            subject=principal.subject, tenant_id=principal.tenant_id
        ) as conn:
            key = await request.app.state.db.tenant_key(conn, principal.tenant_id)
            user_ct = request.app.state.crypto.encrypt(
                key.dek,
                body.message,
                aad=_message_aad(principal.tenant_id, conversation_id, "user"),
            )
            assistant_ct = request.app.state.crypto.encrypt(
                key.dek,
                result.text,
                aad=_message_aad(principal.tenant_id, conversation_id, "assistant"),
            )
            await conn.executemany(
                """INSERT INTO messages
                (tenant_id,conversation_id,author_subject,role,content_ciphertext,content_nonce,key_version)
                VALUES($1::uuid,$2::uuid,$3,$4,$5,$6,$7)""",
                [
                    (
                        principal.tenant_id,
                        conversation_id,
                        principal.subject,
                        "user",
                        user_ct.value,
                        user_ct.nonce,
                        key.version,
                    ),
                    (
                        principal.tenant_id,
                        conversation_id,
                        None,
                        "assistant",
                        assistant_ct.value,
                        assistant_ct.nonce,
                        key.version,
                    ),
                ],
            )
            await conn.execute(
                "UPDATE conversations SET updated_at=now() WHERE id=$1::uuid",
                conversation_id,
            )
            await request.app.state.db.audit(
                conn,
                tenant_id=principal.tenant_id,
                actor=principal.subject,
                action="conversation.turn",
                resource_type="conversation",
                resource_id=conversation_id,
                details=json.dumps({"usage": result.usage}),
            )
        return ChatOut(
            conversation_id=uuid.UUID(conversation_id),
            response=result.text,
            usage=result.usage,
        )


@router.post("/v1/tasks", response_model=TaskOut, status_code=202)
async def create_task(
    body: TaskCreate,
    request: Request,
    principal: Annotated[Principal, Depends(tenant_principal)],
):
    task_id = str(uuid.uuid4())
    async with request.app.state.db.transaction(
        subject=principal.subject, tenant_id=principal.tenant_id
    ) as conn:
        key = await request.app.state.db.tenant_key(conn, principal.tenant_id)
        prompt = request.app.state.crypto.encrypt(
            key.dek, body.prompt, aad=_task_aad(principal.tenant_id, task_id, "prompt")
        )
        row = await conn.fetchrow(
            """INSERT INTO tasks(id,tenant_id,owner_subject,conversation_id,prompt_ciphertext,prompt_nonce)
            VALUES($1::uuid,$2::uuid,$3,$4,$5,$6) RETURNING *""",
            task_id,
            principal.tenant_id,
            principal.subject,
            body.conversation_id,
            prompt.value,
            prompt.nonce,
        )
    await request.app.state.redis.rpush(
        "hub:task-queue",
        json.dumps({
            "tenant_id": principal.tenant_id,
            "subject": principal.subject,
            "task_id": task_id,
        }),
    )
    return _task_out(row)


@router.get("/v1/tasks/{task_id}", response_model=TaskOut)
async def get_task(
    task_id: str,
    request: Request,
    principal: Annotated[Principal, Depends(tenant_principal)],
):
    async with request.app.state.db.transaction(
        subject=principal.subject, tenant_id=principal.tenant_id
    ) as conn:
        row = await conn.fetchrow("SELECT * FROM tasks WHERE id=$1::uuid", task_id)
        if not row:
            raise HTTPException(status_code=404, detail="task not found")
        if row["owner_subject"] != principal.subject and principal.tenant_role not in {
            "owner",
            "admin",
        }:
            raise HTTPException(status_code=403, detail="task belongs to another user")
        result = None
        if row["result_ciphertext"]:
            key = await request.app.state.db.tenant_key(conn, principal.tenant_id)
            result = request.app.state.crypto.decrypt(
                key.dek,
                Ciphertext(bytes(row["result_nonce"]), bytes(row["result_ciphertext"])),
                aad=_task_aad(principal.tenant_id, task_id, "result"),
            )
        return _task_out(row, result)


@router.get("/v1/tasks", response_model=list[TaskOut])
async def list_tasks(
    request: Request,
    principal: Annotated[Principal, Depends(tenant_principal)],
):
    async with request.app.state.db.transaction(
        subject=principal.subject, tenant_id=principal.tenant_id
    ) as conn:
        if principal.tenant_role in {"owner", "admin"}:
            rows = await conn.fetch(
                "SELECT * FROM tasks ORDER BY created_at DESC LIMIT 200"
            )
        else:
            rows = await conn.fetch(
                "SELECT * FROM tasks WHERE owner_subject=$1 ORDER BY created_at DESC LIMIT 200",
                principal.subject,
            )
        key = await request.app.state.db.tenant_key(conn, principal.tenant_id)
        result = []
        for row in rows:
            plaintext = None
            if row["result_ciphertext"]:
                plaintext = request.app.state.crypto.decrypt(
                    key.dek,
                    Ciphertext(
                        bytes(row["result_nonce"]), bytes(row["result_ciphertext"])
                    ),
                    aad=_task_aad(principal.tenant_id, str(row["id"]), "result"),
                )
            result.append(_task_out(row, plaintext))
        return result


@router.post("/v1/tasks/{task_id}/cancel")
async def cancel_task(
    task_id: str,
    request: Request,
    principal: Annotated[Principal, Depends(tenant_principal)],
):
    async with request.app.state.db.transaction(
        subject=principal.subject, tenant_id=principal.tenant_id
    ) as conn:
        row = await conn.fetchrow("SELECT * FROM tasks WHERE id=$1::uuid", task_id)
        if not row:
            raise HTTPException(status_code=404, detail="task not found")
        if row["owner_subject"] != principal.subject and principal.tenant_role not in {
            "owner",
            "admin",
        }:
            raise HTTPException(status_code=403, detail="task belongs to another user")
        changed = await conn.fetchval(
            """UPDATE tasks SET status='cancelled',finished_at=now()
            WHERE id=$1::uuid AND status='queued' RETURNING id""",
            task_id,
        )
        if not changed:
            raise HTTPException(
                status_code=409, detail="only queued tasks can be cancelled"
            )
    return {"cancelled": True, "id": task_id}
