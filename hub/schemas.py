from __future__ import annotations

from datetime import datetime
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, EmailStr, Field


class StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid")


class TenantCreate(StrictModel):
    slug: str = Field(pattern=r"^[a-z0-9][a-z0-9-]{1,62}$")
    display_name: str = Field(min_length=1, max_length=200)


class TenantOut(StrictModel):
    id: UUID
    slug: str
    display_name: str
    status: str
    created_at: datetime


class UserCreate(StrictModel):
    username: str = Field(min_length=3, max_length=100)
    email: EmailStr
    first_name: str = Field(default="", max_length=100)
    last_name: str = Field(default="", max_length=100)
    temporary_password: str = Field(min_length=12, max_length=200)
    tenant_role: Literal["owner", "admin", "member", "service"] = "member"


class UserPatch(StrictModel):
    enabled: bool | None = None
    email: EmailStr | None = None
    tenant_role: Literal["owner", "admin", "member", "service"] | None = None
    membership_status: Literal["active", "suspended"] | None = None


class PasswordReset(StrictModel):
    temporary_password: str = Field(min_length=12, max_length=200)


class ConversationCreate(StrictModel):
    title: str = Field(default="New conversation", min_length=1, max_length=500)


class ConversationOut(StrictModel):
    id: UUID
    title: str
    status: str
    owner_subject: str
    created_at: datetime
    updated_at: datetime


class ChatIn(StrictModel):
    message: str = Field(min_length=1, max_length=100_000)
    system_prompt: str | None = Field(default=None, max_length=20_000)


class ChatOut(StrictModel):
    conversation_id: UUID
    response: str
    usage: dict[str, int]


class MessageOut(StrictModel):
    id: int
    role: str
    content: str
    author_subject: str | None
    created_at: datetime


class TaskCreate(StrictModel):
    prompt: str = Field(min_length=1, max_length=100_000)
    conversation_id: UUID | None = None


class TaskOut(StrictModel):
    id: UUID
    status: str
    result: str | None = None
    error_code: str | None = None
    created_at: datetime
    started_at: datetime | None = None
    finished_at: datetime | None = None
