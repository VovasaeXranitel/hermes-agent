from __future__ import annotations

import argparse
import json
import os
import sys

import httpx


def login(args) -> str:
    response = httpx.post(
        f"{args.keycloak}/realms/hermes/protocol/openid-connect/token",
        data={
            "grant_type": "password",
            "client_id": "hermes-hub-cli",
            "username": args.username,
            "password": args.password or os.environ.get("HUB_PASSWORD", ""),
            "scope": "openid profile email",
        },
        timeout=15,
    )
    response.raise_for_status()
    return response.json()["access_token"]


def request(args, method: str, path: str, body=None):
    token = args.token or os.environ.get("HUB_TOKEN") or login(args)
    headers = {"Authorization": f"Bearer {token}"}
    if getattr(args, "tenant", None):
        headers["X-Tenant-ID"] = args.tenant
    response = httpx.request(
        method, f"{args.api}{path}", headers=headers, json=body, timeout=30
    )
    if response.is_error:
        print(response.text, file=sys.stderr)
        response.raise_for_status()
    print(json.dumps(response.json(), ensure_ascii=False, indent=2, default=str))


def parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="hermes-hub", description="Hermes Hub owner/admin CLI"
    )
    p.add_argument("--api", default="http://localhost:8090")
    p.add_argument("--keycloak", default="http://localhost:8080")
    p.add_argument("--username", default="owner")
    p.add_argument("--password")
    p.add_argument("--token")
    sub = p.add_subparsers(dest="command", required=True)

    sub.add_parser("me")
    t = sub.add_parser("tenant-create")
    t.add_argument("slug")
    t.add_argument("display_name")
    for name in ("users", "audit"):
        q = sub.add_parser(name)
        q.add_argument("--tenant", required=True)
    u = sub.add_parser("user-create")
    u.add_argument("--tenant", required=True)
    u.add_argument("username")
    u.add_argument("email")
    u.add_argument("temporary_password")
    u.add_argument(
        "--role", choices=["owner", "admin", "member", "service"], default="member"
    )
    d = sub.add_parser("user-remove")
    d.add_argument("--tenant", required=True)
    d.add_argument("user_id")
    d.add_argument("--purge-identity", action="store_true")
    u = sub.add_parser("user-update")
    u.add_argument("--tenant", required=True)
    u.add_argument("user_id")
    u.add_argument("--role", choices=["owner", "admin", "member", "service"])
    u.add_argument("--status", choices=["active", "suspended"])
    u.add_argument("--enabled", choices=["true", "false"])
    r = sub.add_parser("password-reset")
    r.add_argument("--tenant", required=True)
    r.add_argument("user_id")
    r.add_argument("temporary_password")
    return p


def main() -> None:
    args = parser().parse_args()
    if args.command == "me":
        request(args, "GET", "/v1/me")
    elif args.command == "tenant-create":
        request(
            args,
            "POST",
            "/v1/tenants",
            {"slug": args.slug, "display_name": args.display_name},
        )
    elif args.command == "users":
        request(args, "GET", "/admin/users")
    elif args.command == "audit":
        request(args, "GET", "/admin/audit")
    elif args.command == "user-create":
        request(
            args,
            "POST",
            "/admin/users",
            {
                "username": args.username,
                "email": args.email,
                "temporary_password": args.temporary_password,
                "tenant_role": args.role,
            },
        )
    elif args.command == "user-remove":
        suffix = "?purge_identity=true" if args.purge_identity else ""
        request(args, "DELETE", f"/admin/users/{args.user_id}{suffix}")
    elif args.command == "user-update":
        body = {}
        if args.role:
            body["tenant_role"] = args.role
        if args.status:
            body["membership_status"] = args.status
        if args.enabled:
            body["enabled"] = args.enabled == "true"
        request(args, "PATCH", f"/admin/users/{args.user_id}", body)
    elif args.command == "password-reset":
        request(
            args,
            "POST",
            f"/admin/users/{args.user_id}/reset-password",
            {"temporary_password": args.temporary_password},
        )


if __name__ == "__main__":
    main()
