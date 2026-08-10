CREATE EXTENSION IF NOT EXISTS pgcrypto;

CREATE TABLE IF NOT EXISTS tenants (
    id uuid PRIMARY KEY,
    slug text NOT NULL UNIQUE CHECK (slug ~ '^[a-z0-9][a-z0-9-]{1,62}$'),
    display_name text NOT NULL CHECK (length(display_name) BETWEEN 1 AND 200),
    status text NOT NULL DEFAULT 'active' CHECK (status IN ('active','suspended','deleting')),
    encrypted_dek bytea NOT NULL,
    dek_nonce bytea NOT NULL CHECK (octet_length(dek_nonce) = 12),
    key_version integer NOT NULL DEFAULT 1,
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS memberships (
    tenant_id uuid NOT NULL REFERENCES tenants(id) ON DELETE CASCADE,
    user_subject text NOT NULL,
    username text NOT NULL,
    email text,
    role text NOT NULL CHECK (role IN ('owner','admin','member','service')),
    status text NOT NULL DEFAULT 'active' CHECK (status IN ('active','suspended')),
    created_at timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (tenant_id, user_subject)
);

CREATE TABLE IF NOT EXISTS conversations (
    id uuid PRIMARY KEY,
    tenant_id uuid NOT NULL REFERENCES tenants(id) ON DELETE CASCADE,
    owner_subject text NOT NULL,
    title_ciphertext bytea NOT NULL,
    title_nonce bytea NOT NULL CHECK (octet_length(title_nonce) = 12),
    status text NOT NULL DEFAULT 'active' CHECK (status IN ('active','archived')),
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS conversations_tenant_owner_idx
    ON conversations (tenant_id, owner_subject, updated_at DESC);

DO $$ BEGIN
    IF NOT EXISTS (SELECT 1 FROM pg_constraint WHERE conname='conversations_tenant_id_id_key') THEN
        ALTER TABLE conversations ADD CONSTRAINT conversations_tenant_id_id_key UNIQUE (tenant_id, id);
    END IF;
END $$;

CREATE TABLE IF NOT EXISTS messages (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    tenant_id uuid NOT NULL REFERENCES tenants(id) ON DELETE CASCADE,
    conversation_id uuid NOT NULL REFERENCES conversations(id) ON DELETE CASCADE,
    author_subject text,
    role text NOT NULL CHECK (role IN ('system','user','assistant','tool')),
    content_ciphertext bytea NOT NULL,
    content_nonce bytea NOT NULL CHECK (octet_length(content_nonce) = 12),
    key_version integer NOT NULL DEFAULT 1,
    token_count integer,
    created_at timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS messages_conversation_idx
    ON messages (tenant_id, conversation_id, id);

DO $$ BEGIN
    IF NOT EXISTS (SELECT 1 FROM pg_constraint WHERE conname='messages_tenant_conversation_fk') THEN
        ALTER TABLE messages ADD CONSTRAINT messages_tenant_conversation_fk
            FOREIGN KEY (tenant_id, conversation_id)
            REFERENCES conversations(tenant_id, id) ON DELETE CASCADE;
    END IF;
END $$;

CREATE TABLE IF NOT EXISTS tasks (
    id uuid PRIMARY KEY,
    tenant_id uuid NOT NULL REFERENCES tenants(id) ON DELETE CASCADE,
    owner_subject text NOT NULL,
    conversation_id uuid REFERENCES conversations(id) ON DELETE SET NULL,
    prompt_ciphertext bytea NOT NULL,
    prompt_nonce bytea NOT NULL CHECK (octet_length(prompt_nonce) = 12),
    result_ciphertext bytea,
    result_nonce bytea CHECK (result_nonce IS NULL OR octet_length(result_nonce) = 12),
    status text NOT NULL DEFAULT 'queued' CHECK (status IN ('queued','running','succeeded','failed','cancelled')),
    error_code text,
    created_at timestamptz NOT NULL DEFAULT now(),
    started_at timestamptz,
    finished_at timestamptz
);
CREATE INDEX IF NOT EXISTS tasks_tenant_owner_idx
    ON tasks (tenant_id, owner_subject, created_at DESC);

DO $$ BEGIN
    IF NOT EXISTS (SELECT 1 FROM pg_constraint WHERE conname='tasks_tenant_conversation_fk') THEN
        ALTER TABLE tasks ADD CONSTRAINT tasks_tenant_conversation_fk
            FOREIGN KEY (tenant_id, conversation_id)
            REFERENCES conversations(tenant_id, id) ON DELETE SET NULL;
    END IF;
END $$;

CREATE TABLE IF NOT EXISTS audit_events (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    tenant_id uuid NOT NULL REFERENCES tenants(id) ON DELETE CASCADE,
    actor_subject text NOT NULL,
    action text NOT NULL,
    resource_type text NOT NULL,
    resource_id text,
    outcome text NOT NULL CHECK (outcome IN ('success','denied','failure')),
    details jsonb NOT NULL DEFAULT '{}'::jsonb,
    created_at timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS audit_tenant_time_idx ON audit_events (tenant_id, created_at DESC);

CREATE OR REPLACE FUNCTION hub_tenants_for_subject(p_subject text)
RETURNS TABLE(id uuid, slug text, display_name text, status text, role text, created_at timestamptz)
LANGUAGE sql SECURITY DEFINER SET search_path = public AS $$
    SELECT t.id, t.slug, t.display_name, t.status, m.role, t.created_at
    FROM memberships m JOIN tenants t ON t.id = m.tenant_id
    WHERE m.user_subject = p_subject AND m.status = 'active'
    ORDER BY t.created_at;
$$;

ALTER TABLE tenants ENABLE ROW LEVEL SECURITY;
ALTER TABLE tenants FORCE ROW LEVEL SECURITY;
ALTER TABLE memberships ENABLE ROW LEVEL SECURITY;
ALTER TABLE memberships FORCE ROW LEVEL SECURITY;
ALTER TABLE conversations ENABLE ROW LEVEL SECURITY;
ALTER TABLE conversations FORCE ROW LEVEL SECURITY;
ALTER TABLE messages ENABLE ROW LEVEL SECURITY;
ALTER TABLE messages FORCE ROW LEVEL SECURITY;
ALTER TABLE tasks ENABLE ROW LEVEL SECURITY;
ALTER TABLE tasks FORCE ROW LEVEL SECURITY;
ALTER TABLE audit_events ENABLE ROW LEVEL SECURITY;
ALTER TABLE audit_events FORCE ROW LEVEL SECURITY;

DO $$ BEGIN
    CREATE POLICY tenants_scope ON tenants USING (
        id::text = current_setting('app.tenant_id', true)
    ) WITH CHECK (id::text = current_setting('app.tenant_id', true));
EXCEPTION WHEN duplicate_object THEN NULL; END $$;

DO $$ BEGIN
    CREATE POLICY memberships_scope ON memberships USING (
        tenant_id::text = current_setting('app.tenant_id', true)
    ) WITH CHECK (tenant_id::text = current_setting('app.tenant_id', true));
EXCEPTION WHEN duplicate_object THEN NULL; END $$;

DO $$ BEGIN
    CREATE POLICY conversations_scope ON conversations USING (
        tenant_id::text = current_setting('app.tenant_id', true)
    ) WITH CHECK (tenant_id::text = current_setting('app.tenant_id', true));
EXCEPTION WHEN duplicate_object THEN NULL; END $$;

DO $$ BEGIN
    CREATE POLICY messages_scope ON messages USING (
        tenant_id::text = current_setting('app.tenant_id', true)
    ) WITH CHECK (tenant_id::text = current_setting('app.tenant_id', true));
EXCEPTION WHEN duplicate_object THEN NULL; END $$;

DO $$ BEGIN
    CREATE POLICY tasks_scope ON tasks USING (
        tenant_id::text = current_setting('app.tenant_id', true)
    ) WITH CHECK (tenant_id::text = current_setting('app.tenant_id', true));
EXCEPTION WHEN duplicate_object THEN NULL; END $$;

DO $$ BEGIN
    CREATE POLICY audit_scope ON audit_events USING (
        tenant_id::text = current_setting('app.tenant_id', true)
    ) WITH CHECK (tenant_id::text = current_setting('app.tenant_id', true));
EXCEPTION WHEN duplicate_object THEN NULL; END $$;

REVOKE ALL ON ALL TABLES IN SCHEMA public FROM PUBLIC;
GRANT SELECT, INSERT, UPDATE, DELETE ON tenants, memberships, conversations, messages, tasks, audit_events TO hermes_hub_app;
GRANT USAGE, SELECT ON ALL SEQUENCES IN SCHEMA public TO hermes_hub_app;
GRANT EXECUTE ON FUNCTION hub_tenants_for_subject(text) TO hermes_hub_app;
