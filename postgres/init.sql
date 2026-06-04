-- claude-fleet-observability — Postgres OLTP schema (M1)
--
-- Single-org design: no tenant_id anywhere. Identity join key is
-- account_uuid (OAuth) OR enduser_id (non-OAuth). DESIGN §4 / §5.

CREATE TABLE IF NOT EXISTS users (
    id                  BIGSERIAL PRIMARY KEY,
    oidc_subject        TEXT UNIQUE,
    account_uuid        TEXT UNIQUE,
    enduser_id          TEXT UNIQUE,
    email               TEXT,
    email_normalized    TEXT,
    display_name        TEXT,
    team                TEXT,
    role                TEXT NOT NULL DEFAULT 'member' CHECK (role IN ('admin', 'member', 'viewer')),
    created_at          TIMESTAMPTZ NOT NULL DEFAULT now(),
    last_seen_at        TIMESTAMPTZ
);

CREATE INDEX IF NOT EXISTS users_email_normalized_idx ON users (email_normalized);
-- PR #3: list_by_team() resolves the dashboard team filter to the set of
-- users in that team. Partial index keeps it tiny — most rows are NULL.
CREATE INDEX IF NOT EXISTS users_team_idx ON users (team) WHERE team IS NOT NULL;

CREATE TABLE IF NOT EXISTS skills_registry (
    id                    BIGSERIAL PRIMARY KEY,
    name                  TEXT NOT NULL,
    version               TEXT NOT NULL,
    status                TEXT NOT NULL CHECK (status IN ('draft', 'review', 'approved', 'rejected', 'deprecated')),
    source                TEXT NOT NULL CHECK (source IN ('bundled', 'uploaded', 'git')),
    -- M5: mandatory = auto-deployed by reconciler; recommended = opt-in (§7).
    requirement           TEXT NOT NULL DEFAULT 'mandatory' CHECK (requirement IN ('mandatory', 'recommended')),
    owner_user_id         BIGINT REFERENCES users(id) ON DELETE SET NULL,
    description           TEXT,
    manifest_json         JSONB,
    signature             TEXT,
    created_at            TIMESTAMPTZ NOT NULL DEFAULT now(),
    -- M5: lifecycle audit columns for the §7 state machine.
    submitted_at          TIMESTAMPTZ,
    approved_at           TIMESTAMPTZ,
    approved_by_user_id   BIGINT REFERENCES users(id) ON DELETE SET NULL,
    rejected_at           TIMESTAMPTZ,
    rejected_by_user_id   BIGINT REFERENCES users(id) ON DELETE SET NULL,
    rejection_reason      TEXT,
    deprecated_at         TIMESTAMPTZ,
    deprecated_by_user_id BIGINT REFERENCES users(id) ON DELETE SET NULL,
    UNIQUE (name, version)
);

-- M5: per-user opt-in for `recommended` skills. Keyed by `skill_name` (not
-- skill_id) so opting in survives version bumps — the manifest endpoint
-- always serves the latest approved version of an opted-in name.
CREATE TABLE IF NOT EXISTS skill_optins (
    id                  BIGSERIAL PRIMARY KEY,
    user_id             BIGINT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    skill_name          TEXT NOT NULL,
    opted_in_at         TIMESTAMPTZ NOT NULL DEFAULT now(),
    UNIQUE (user_id, skill_name)
);

CREATE TABLE IF NOT EXISTS skill_deployments (
    id                  BIGSERIAL PRIMARY KEY,
    skill_id            BIGINT NOT NULL REFERENCES skills_registry(id) ON DELETE CASCADE,
    user_id             BIGINT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    deployed_at         TIMESTAMPTZ NOT NULL DEFAULT now(),
    deployed_version    TEXT NOT NULL,
    status              TEXT NOT NULL DEFAULT 'active' CHECK (status IN ('active', 'pending', 'removed'))
);

CREATE TABLE IF NOT EXISTS mcp_allowlist (
    id                  BIGSERIAL PRIMARY KEY,
    server_name         TEXT NOT NULL UNIQUE,
    allowed             BOOLEAN NOT NULL DEFAULT TRUE,
    added_at            TIMESTAMPTZ NOT NULL DEFAULT now(),
    added_by_user_id    BIGINT REFERENCES users(id) ON DELETE SET NULL,
    notes               TEXT
);

CREATE TABLE IF NOT EXISTS audit_log (
    id                  BIGSERIAL PRIMARY KEY,
    actor_user_id       BIGINT REFERENCES users(id) ON DELETE SET NULL,
    action              TEXT NOT NULL,
    target_type         TEXT,
    target_id           TEXT,
    before_json         JSONB,
    after_json          JSONB,
    at                  TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE INDEX IF NOT EXISTS audit_log_at_idx ON audit_log (at DESC);

-- Single-row org branding. M7 will populate; in M1 the env-var path is canonical.
CREATE TABLE IF NOT EXISTS brand (
    id                  INT PRIMARY KEY DEFAULT 1 CHECK (id = 1),
    org_name            TEXT,
    logo_url            TEXT,
    favicon_url         TEXT,
    primary_hex         TEXT,
    accent_hex          TEXT,
    custom_css          TEXT
);

CREATE TABLE IF NOT EXISTS cc_agent_tokens (
    id                  BIGSERIAL PRIMARY KEY,
    user_id             BIGINT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    token_hash          TEXT NOT NULL UNIQUE,
    machine_id          TEXT NOT NULL,
    machine_name        TEXT,
    issued_at           TIMESTAMPTZ NOT NULL DEFAULT now(),
    last_seen_at        TIMESTAMPTZ,
    revoked_at          TIMESTAMPTZ
);

-- M6: one-time-code claim flow for browser-OAuth-style "Connect this machine".
-- Dashboard mints an OTC for a logged-in user; agent on the target host POSTs
-- the OTC to /api/agent/claim with its machine_id; dashboard exchanges the OTC
-- for a per-user bearer stored in cc_agent_tokens. OTCs are single-use
-- (claimed_at set on consumption) and expire after a short TTL (default 10min).
CREATE TABLE IF NOT EXISTS cc_agent_claim_codes (
    id                  BIGSERIAL PRIMARY KEY,
    user_id             BIGINT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    code_hash           TEXT NOT NULL UNIQUE,
    expires_at          TIMESTAMPTZ NOT NULL,
    claimed_at          TIMESTAMPTZ,
    machine_id          TEXT,
    machine_name        TEXT,
    issued_at           TIMESTAMPTZ NOT NULL DEFAULT now()
);

-- M6: singleton-row release pointer the cc-agent daemon polls via
-- GET /api/agent/release. UI mutation is admin-only and audited. release_url_template
-- lets a customer point at their own mirror without code changes (forward hook for
-- DESIGN §15.8 Homebrew/apt/yum v1.1 deferral).
CREATE TABLE IF NOT EXISTS agent_release_config (
    id                      INT PRIMARY KEY DEFAULT 1 CHECK (id = 1),
    channel                 TEXT NOT NULL DEFAULT 'stable',
    current_version         TEXT,
    min_compatible_version  TEXT,
    release_url_template    TEXT,
    updated_at              TIMESTAMPTZ NOT NULL DEFAULT now()
);

-- M2: local-account bootstrap admin. Used only for the /auth/local fallback;
-- OIDC is the primary path. password_hash is bcrypt. The linked users.id has
-- role=admin and account_uuid/enduser_id NULL.
CREATE TABLE IF NOT EXISTS local_accounts (
    id                  BIGSERIAL PRIMARY KEY,
    email               TEXT NOT NULL UNIQUE,
    email_normalized    TEXT NOT NULL UNIQUE,
    password_hash       TEXT NOT NULL,
    user_id             BIGINT REFERENCES users(id) ON DELETE CASCADE,
    created_at          TIMESTAMPTZ NOT NULL DEFAULT now()
);

-- M2: session revocation table. Not consulted on the M2 hot path (stateless
-- signed cookie) but created so M8 can land revocation without a migration.
CREATE TABLE IF NOT EXISTS user_sessions (
    id                  BIGSERIAL PRIMARY KEY,
    user_id             BIGINT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    token_hash          TEXT NOT NULL UNIQUE,
    issued_at           TIMESTAMPTZ NOT NULL DEFAULT now(),
    expires_at          TIMESTAMPTZ NOT NULL,
    revoked_at          TIMESTAMPTZ
);

CREATE INDEX IF NOT EXISTS user_sessions_expires_at_idx ON user_sessions (expires_at);

-- M4: single-row source-of-truth for managed-settings.json generation.
-- The admin UI mutates this row; download / install-script / cc-agent-write
-- endpoints all render from it. RAW_API_BODIES is intentionally NOT a column
-- — that flag is compile-time gated per DESIGN §9 and must never become a
-- runtime toggle.
CREATE TABLE IF NOT EXISTS telemetry_settings (
    id                  INT PRIMARY KEY DEFAULT 1 CHECK (id = 1),
    log_user_prompts    BOOLEAN NOT NULL DEFAULT FALSE,
    log_tool_details    BOOLEAN NOT NULL DEFAULT FALSE,
    log_tool_content    BOOLEAN NOT NULL DEFAULT FALSE,
    -- Default deliberately empty; the application reads CFO_OTLP_ENDPOINT or
    -- falls back to CFO_PUBLIC_BASE_URL at row-construction time (GH #34).
    otlp_endpoint       TEXT NOT NULL DEFAULT '',
    otlp_protocol       TEXT NOT NULL DEFAULT 'http/json' CHECK (otlp_protocol IN ('grpc', 'http/json', 'http/protobuf')),
    otlp_headers        TEXT NOT NULL DEFAULT '',
    updated_at          TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_by_user_id  BIGINT REFERENCES users(id) ON DELETE SET NULL
);

-- M4: collector-redaction config-builder rules. Enumerated `surface` and
-- `action` keep user input out of the rendered YAML (renderer maps each
-- closed-set tuple to a hard-coded processor template). Every mutation
-- writes an audit_log row; the `redaction.apply` action writes a fingerprint.
CREATE TABLE IF NOT EXISTS redaction_rules (
    id                  BIGSERIAL PRIMARY KEY,
    surface             TEXT NOT NULL CHECK (surface IN ('cowork', 'claude_code', 'both')),
    action              TEXT NOT NULL CHECK (action IN ('drop', 'hash', 'redact', 'sample')),
    target_attr         TEXT NOT NULL,
    pattern             TEXT,
    active              BOOLEAN NOT NULL DEFAULT TRUE,
    created_by_user_id  BIGINT REFERENCES users(id) ON DELETE SET NULL,
    created_at          TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE INDEX IF NOT EXISTS redaction_rules_active_idx ON redaction_rules (active);
