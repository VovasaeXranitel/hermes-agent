from __future__ import annotations

from contextvars import ContextVar, Token
from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class Principal:
    subject: str
    username: str
    email: str | None
    roles: frozenset[str]
    tenant_id: str | None = None
    tenant_role: str | None = None

    def has_realm_role(self, *roles: str) -> bool:
        return bool(self.roles.intersection(roles))


_principal: ContextVar[Principal | None] = ContextVar("hub_principal", default=None)


def bind_principal(principal: Principal) -> Token:
    return _principal.set(principal)


def current_principal() -> Principal:
    value = _principal.get()
    if value is None:
        raise RuntimeError("principal is not bound")
    return value
