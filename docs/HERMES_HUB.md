# Hermes Hub

Hermes Hub is the multi-tenant deployment mode of Hermes. It runs the Hermes
agent core inside an authenticated control plane instead of exposing the
personal SQLite-backed gateway.

## Security boundaries

- Keycloak issues signed OIDC access tokens. The API never accepts a global
  user-facing API key.
- Every request selects a tenant with `X-Tenant-ID`; active membership is
  verified before tenant data is touched.
- PostgreSQL Row-Level Security is forced on every tenant table.
- Each tenant has an independent AES-256-GCM data-encryption key. Tenant keys
  are envelope-encrypted by the deployment master key.
- Message bodies, conversation titles, task prompts, and task results are
  ciphertext in PostgreSQL. Nonces are unique and the tenant/resource/field is
  authenticated as AEAD associated data.
- Hermes `SessionDB` and JSON snapshots are disabled for Hub runs. PostgreSQL
  is the canonical store.
- Long-term personal memory and project context files are disabled for Hub
  runs until they are backed by tenant-aware providers.
- The default Hub tool policy enables only `web`. Enabling terminal/file tools
  requires a dedicated sandbox backend; do not add them to
  `HUB_ALLOWED_TOOLSETS` on a shared worker without that isolation.

## Start

Hermes Hub has no Windows launcher, service, scheduled task, or host process.
Create `.env.hub` from `.env.hub.example`, fill every secret, and run the stack
only with Docker Compose:

```console
docker network create hermes-hub-edge
docker compose --env-file .env.hub -f docker-compose.hub.yml up -d postgres redis ollama keycloak
docker compose --env-file .env.hub -f docker-compose.hub.yml --profile init run --rm --name hermes-hub-migrate-prod hub-migrate
docker compose --env-file .env.hub -f docker-compose.hub.yml --profile init run --rm --name hermes-hub-seed-prod hub-seed
docker compose --env-file .env.hub -f docker-compose.hub.yml --profile init run --rm --name hermes-hub-ollama-pull-prod ollama-pull
docker compose --env-file .env.hub -f docker-compose.hub.yml up -d hub-api hub-worker
```

The web and outbound edge connector are started from the web deployment with
`docker compose up -d --build`. The default local model is `qwen3:4b`.

- Public application and identity endpoint: <https://app.thegreathermes.us>
- Local Keycloak diagnostic port: <http://localhost:8080>
- Local API diagnostic port: <http://localhost:8090/docs>
- Bootstrap identity: `owner`

The bootstrap password exists only in `.env.hub`. Rotate it after first use.
The Keycloak master-admin credential is separate and must not be used by the
Hub API; the API uses a service account limited to user-management roles.

## Owner/admin tools

Owners and administrators manage users, roles, memberships, password resets,
sessions, MFA, federation, and identity providers through the authenticated web
interface. The native Keycloak administration interface remains available
through the same public origin.

Administrators can list/create/update/remove tenant memberships through
`/admin/users`, inspect `/admin/audit`, and use the native Keycloak console for
credential, MFA, session, federation, and identity-provider administration.

## Data and recovery

Back up the `hub-postgres` volume and the deployment master key separately.
A database backup without `HUB_MASTER_KEY` cannot decrypt tenant data. Losing
the master key makes encrypted content unrecoverable. Redis is not canonical;
queued jobs can be reconstructed from PostgreSQL rows with `status='queued'`.

The production stack terminates TLS at Cloudflare, runs Keycloak with the
`prod` profile, trusts only forwarded proxy headers, and fixes the public OIDC
issuer to `https://app.thegreathermes.us/realms/hermes`.
