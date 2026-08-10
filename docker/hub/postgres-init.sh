#!/bin/sh
set -eu

psql -v ON_ERROR_STOP=1 \
  --username "$POSTGRES_USER" \
  --dbname "$POSTGRES_DB" \
  --set=hub_password="$HUB_DB_PASSWORD" \
  --set=keycloak_password="$KEYCLOAK_DB_PASSWORD" <<'SQL'
SELECT format('CREATE ROLE hermes_hub_app LOGIN PASSWORD %L NOSUPERUSER NOCREATEDB NOCREATEROLE NOINHERIT', :'hub_password')
WHERE NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname='hermes_hub_app') \gexec
SELECT format('CREATE ROLE keycloak_app LOGIN PASSWORD %L NOSUPERUSER NOCREATEDB NOCREATEROLE', :'keycloak_password')
WHERE NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname='keycloak_app') \gexec
SELECT 'CREATE DATABASE hermes_hub OWNER ' || quote_ident(current_user)
WHERE NOT EXISTS (SELECT 1 FROM pg_database WHERE datname='hermes_hub') \gexec
SELECT 'CREATE DATABASE keycloak OWNER keycloak_app'
WHERE NOT EXISTS (SELECT 1 FROM pg_database WHERE datname='keycloak') \gexec
SQL

psql -v ON_ERROR_STOP=1 --username "$POSTGRES_USER" --dbname hermes_hub -f /opt/hermes-hub/schema.sql
