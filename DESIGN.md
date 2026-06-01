# Design — claude-cowork-observability

**Version:** 0.1 (design only)
**Author:** Mark + Claude
**Status:** awaiting independent review (see [`REVIEW_BRIEF.md`](./REVIEW_BRIEF.md))
**Date:** 2026-06-01
**Grounded by:** see [`REFERENCES.md`](./REFERENCES.md) for the source-of-truth citations.

---

## 1. Purpose & scope

An organization deploying Claude Code and/or Claude Desktop's Cowork mode to its developers needs a single place to see:

- **What is everyone doing right now?** Live sessions across the fleet, by user.
- **What is it costing us?** Per-user, per-team, per-model spend. Rolled up for finance.
- **What's going wrong?** API errors, retry exhaustion, doom-loops, rate-limit hits, hook failures.
- **Are our skills working?** Which skills get invoked, by whom, how often, with what success rate.
- **Are we governing tool use?** Tool-decision audit: accepts, rejects, hook-blocks, by source.
- **Are agents being well-supervised?** Cowork "Act without asking" mode usage, connector-tool auto-approvals.
- **Compliance:** A complete, queryable audit trail of every tool call, MCP invocation, and permission decision tied to the developer who triggered it.

This repo's design fills that need with **one Docker Compose stack** that an organization runs on-premise or in their cloud. No data leaves the org's perimeter. No multi-tenancy.

### Audience

A platform team in an org of 20–500 developers using Anthropic products. They want fleet-level observability without writing it themselves, and they want a governance layer on top of skills + MCP tools + permissions.

### Non-goals (explicit)

- **Multi-tenant SaaS.** One deployment serves one org. No tenant boundaries in the schema.
- **Replacing Anthropic's own admin console.** Billing, plan management, org-member CRUD stay in the Anthropic console; we read what they expose via OTEL.
- **A new auth surface.** We use OIDC against the org's existing IdP, or local accounts as fallback. No password resets, no MFA management.
- **Real-time collaboration features** on top of sessions. Sessions are individual; this tool observes, it doesn't add product features to Claude Code itself.
- **Mobile apps.** Web UI is responsive; that's the entire mobile story.

---

## 2. What it observes

Anthropic's official telemetry surface is **one OTEL pipeline shared by every Claude product** (see [`REFERENCES.md` §1](./REFERENCES.md#1-anthropic-claude-code-monitoring-page)). Every emitted event carries `service.name=claude-code` and the meter is `com.anthropic.claude_code` regardless of which UI launched the session. Surfaces are distinguished by event-level attributes:

| Attribute | Distinguishes |
|---|---|
| `app.entrypoint` | `cli` / `sdk-cli` / `sdk-ts` / `sdk-py` / `claude-vscode` |
| `terminal.type` | `iTerm.app` / `vscode` / `cursor` / `tmux` / … |
| `workspace.host_paths` | Set only when running through the desktop app (Cowork sessions) |

This means **Cowork doesn't need a separate ingest pipeline.** It is Claude Code running inside the desktop app, emitting through the Claude Agent SDK's OTEL exporter. The Cowork settings screen in the Anthropic admin console (see [`REFERENCES.md` §4](./REFERENCES.md#4-cowork-admin-console-screenshot-202606-01)) literally configures the OTLP endpoint we receive on.

### Surfaces in scope

| Surface | OTEL config push mechanism |
|---|---|
| Claude Code CLI | `managed-settings.json` pushed to user machines (MDM/GPO/config-mgmt) |
| Claude Code via VS Code extension | Same — `managed-settings.json` |
| Claude Code SDK (`sdk-py`, `sdk-ts`) | Inherited from `managed-settings.json` when run on a developer machine; env vars otherwise |
| Claude Desktop Cowork | **Server-side from Anthropic admin console.** Admin pastes our OTLP endpoint, protocol, headers, and resource attributes into the Cowork → Monitoring section. Anthropic forwards events to us. |
| Claude in Chrome (Beta), Claude in Slack, Office Agents | Likely the same admin-console pattern as Cowork (to be confirmed during build; design assumes admin-console config) |

### Backfill / historical paths (optional, secondary)

For deployments where OTEL is not enabled across the fleet on day one, or to ingest historical sessions written before the dashboard was deployed, JSONL backfill from `~/.claude/projects/*/*.jsonl` and Cowork session dirs is supported via an optional cross-platform `cc-agent` daemon. This is the same code path as our single-user `command-centre` and exists to bridge the cold-start gap. The primary path is OTEL.

---

## 3. Architecture

```mermaid
flowchart TB
  subgraph anthropic[Anthropic-managed]
    AC[Anthropic Org Admin Console<br/>Cowork OTLP config]
  end

  subgraph user_machines[User machines]
    CC[Claude Code session]
    MS[managed-settings.json<br/>OS-specific path]
    MDM[Org MDM / GPO / config-mgmt]
  end

  subgraph stack[Our Docker Compose stack]
    COL[OTel Collector contrib<br/>:4317 gRPC · :4318 HTTP]
    PROM[Prometheus<br/>metrics, 90d retention]
    CH[ClickHouse<br/>events + audit, 90d retention]
    TEMPO[Tempo<br/>traces, 30d retention]
    WEB[FastAPI backend<br/>+ React SPA]
    PG[Postgres<br/>users · skills · audit · brand]
    REDIS[Redis<br/>session, cache, queue, rate-limit]
    CADDY[Caddy<br/>TLS · OIDC ForwardAuth]
    GRAF[Grafana<br/>power-user escape hatch]
  end

  IDP[OIDC Identity Provider<br/>Okta / Azure AD / Google / Authentik]

  AC -->|server-side push<br/>Cowork events| COL
  WEB -->|admin generates<br/>managed-settings.json| MDM
  MDM -->|pushes file| MS
  MS --> CC
  CC -->|OTLP push| COL

  COL --> PROM
  COL --> CH
  COL --> TEMPO

  WEB --> PG
  WEB --> REDIS
  WEB -->|PromQL| PROM
  WEB -->|SQL| CH
  WEB -->|trace API| TEMPO

  GRAF -.->|read-only| PROM
  GRAF -.->|read-only| CH
  GRAF -.->|read-only| TEMPO

  CADDY -->|reverse-proxy| WEB
  CADDY -->|optional| GRAF
  CADDY <-->|auth| IDP

  USERS[Org users<br/>admins · members · viewers]
  USERS --> CADDY
```

### Container roster (compose)

| Service | Image | Role |
|---|---|---|
| `otel-collector` | `otel/opentelemetry-collector-contrib:latest` (pinned) | Receive OTLP, fan out to three stores. Identical config to Anthropic's reference compose, extended with logs+traces exporters. |
| `prometheus` | `prom/prometheus:latest` (pinned) | Metric storage. 90-day retention. |
| `clickhouse` | `clickhouse/clickhouse-server:latest` (pinned) | Events + audit log storage. Partitioned by month on `timestamp`. |
| `tempo` | `grafana/tempo:latest` (pinned) | Traces storage (Anthropic traces beta). Optional; can be disabled in `.env`. |
| `postgres` | `postgres:16` | OLTP: users, skills, settings snapshots, audit log of dashboard actions. |
| `redis` | `redis:7` | Dashboard sessions, query cache, rate-limit counters. |
| `web` | built from this repo | FastAPI backend + React SPA. Reads from all stores. |
| `caddy` | `caddy:2` | TLS termination, automatic ACME, OIDC ForwardAuth to IdP. |
| `grafana` | `grafana/grafana:latest` (optional, pinned) | Provisioned read-only against all three telemetry stores, for admins who want raw PromQL/SQL. |

Nine services. `tempo` and `grafana` are optional and can be disabled with `--profile minimal` for a six-service deployment.

---

## 4. Data model

### Telemetry stores (write-path: OTel Collector; read-path: web)

Three telemetry stores. None of them have a `tenant_id`. **User identity arrives on the events themselves** (`organization.id`, `user.account_uuid`, `user.account_id`, `user.email`, `user.id`, `enduser.id` — see [`REFERENCES.md` §2](./REFERENCES.md#2-standard-otel-attributes)). Query-time filtering is the entire access-control model.

#### Prometheus — metrics

Anthropic-defined metric names land verbatim. **Cardinality is the live risk here, not throughput** — see §16. `OTEL_METRICS_INCLUDE_SESSION_ID=true` is Anthropic's default, and `session.id` is unbounded over time. On the Claude Code surface an admin can flip the toggle via managed-settings; **on the Cowork surface there is no such toggle** (the admin console only exposes endpoint / protocol / headers / resource-attributes — see §6). The mitigation for Cowork is an OTel Collector `attributes` processor that drops `session.id` from metrics before write — events keep the label, metrics don't.

| Metric | Used by panels |
|---|---|
| `claude_code.session.count` | KPI tiles, daily session counts |
| `claude_code.cost.usage` | Cost rollups (by model, user, team) |
| `claude_code.token.usage` | Token-usage charts, cache efficiency |
| `claude_code.lines_of_code.count` | Productivity panel |
| `claude_code.pull_request.count` | Productivity panel |
| `claude_code.commit.count` | Productivity panel |
| `claude_code.code_edit_tool.decision` | Edit acceptance rate |
| `claude_code.active_time.total` | Active-time-per-user rollup |

#### ClickHouse — events

Single wide table `claude_events` keyed `(timestamp, user.id, session.id)`. One row per OTEL log record. Schema mirrors the union of every event-type the docs name, with all attributes flattened to columns. Cardinality of optional columns is fine in ClickHouse.

**Naming convention.** The canonical record name is the **prefixed** form (`claude_code.tool_result`, `claude_code.mcp_server_connection`, etc.). The Anthropic docs also expose an `event.name` *attribute* whose value is the unprefixed string (`tool_result`, `mcp_server_connection`). We store both: `event_name` is the canonical prefixed string used for queries; `event_name_short` mirrors the attribute value for convenience. **Querying for the unprefixed string against `event_name` silently returns zero rows** — every panel uses the prefixed form.

| Canonical event name | `event.name` attribute | Source |
|---|---|---|
| `claude_code.user_prompt` | `user_prompt` | Each user-typed prompt |
| `claude_code.tool_result` | `tool_result` | Every tool execution |
| `claude_code.tool_decision` | `tool_decision` | Every accept/reject of a tool call |
| `claude_code.api_request` | `api_request` | Every Messages-API call |
| `claude_code.api_error` | `api_error` | API failures |
| `claude_code.api_request_body` | `api_request_body` | Raw Messages-API request body (only when `OTEL_LOG_RAW_API_BODIES` is enabled — see §9; compile-time-gated in our build) |
| `claude_code.api_response_body` | `api_response_body` | Raw response body (same gate) |
| `claude_code.hook_execution_start` | `hook_execution_start` | Hook begins. Paired with `_complete` for duration |
| `claude_code.hook_execution_complete` | `hook_execution_complete` | Hook finishes |
| `claude_code.hook_plugin_metrics` | `hook_plugin_metrics` | Per-plugin hook performance counters |
| `claude_code.mcp_server_connection` | `mcp_server_connection` | MCP connect / disconnect / failure |
| `claude_code.permission_mode_changed` | `permission_mode_changed` | Permission-mode escalations |
| `claude_code.auth` | `auth` | Login / logout / auth failures |
| `claude_code.plugin_installed` | `plugin_installed` | Plugin install lifecycle |
| `claude_code.plugin_loaded` | `plugin_loaded` | Plugin load (distinct from install) |
| `claude_code.compaction` | `compaction` | Conversation compaction events |

#### Tempo — traces (optional)

Distributed spans from `CLAUDE_CODE_ENHANCED_TELEMETRY_BETA=1`. Span hierarchy: `claude_code.interaction` → `claude_code.llm_request` / `claude_code.tool` / `claude_code.hook`. Used by the "what's slow?" view; disabled by default.

### OLTP store (Postgres)

| Table | Purpose | Sample columns |
|---|---|---|
| `users` | One row per known user. Bound to OIDC subject. The immutable telemetry-join key is `account_uuid` (OAuth) OR `enduser_id` (non-OAuth: Bedrock / Vertex / API-key). Email is *display only* — mutable and case-variant. | `id, oidc_subject, account_uuid (UNIQUE, nullable), enduser_id (UNIQUE, nullable), email (display), email_normalized (lower, indexed), display_name, team, role (admin/member/viewer), created_at, last_seen_at` |
| `skills_registry` | Org-wide skill catalog with governance state. | `id, name, version, status (draft/review/approved/deprecated), source (bundled/uploaded/git), owner_user_id, description, manifest_json, signature, created_at, approved_at, approved_by_user_id` |
| `skill_deployments` | Which skill versions are pushed to which users. | `id, skill_id, user_id, deployed_at, deployed_version, status` |
| `mcp_allowlist` | Approved MCP servers for the org. | `id, server_name, allowed (bool), added_at, added_by_user_id, notes` |
| `audit_log` | Dashboard action audit (separate from OTEL audit of Claude Code activity). | `id, actor_user_id, action, target_type, target_id, before_json, after_json, at` |
| `brand` | Single-row org branding config (or env-var driven; this table is fallback). | `org_name, logo_url, favicon_url, primary_hex, accent_hex, custom_css` |
| `cc_agent_tokens` | Tokens issued to per-user `cc-agent` daemons. | `id, user_id, token_hash, issued_at, last_seen_at, revoked_at` |

No `tenant_id` anywhere. The schema explicitly assumes one org per deployment.

### Two paths for team attribution

`team` arrives via two different routes depending on the surface, because the Anthropic admin console for Cowork only accepts a **single org-wide** `OTEL_RESOURCE_ATTRIBUTES` string (REFERENCES §4) — you cannot set per-user or per-team values server-side.

| Surface | `team` source | Why |
|---|---|---|
| **Claude Code** (CLI / VS Code / SDK) | OTEL resource attribute on the event itself | `managed-settings.json` can vary per machine-group (e.g., the platform team's managed-settings sets `team=platform`). Most flexible. |
| **Cowork** | Postgres `users.team` join, keyed by `account_uuid` / `enduser_id` | Anthropic console pins one org-wide string for everybody. Per-user team must come from our own user record. |

The web layer's filter-by-team predicate transparently uses whichever path applies per query. The `team` column on `users` is the single source of truth when surfaces disagree.

---

## 5. Identity & auth

### Two distinct identity surfaces

1. **Telemetry ingest identity** — who emitted this event? Comes from OTEL attributes. **The immutable join key depends on auth mode**: `user.account_uuid` when Claude is OAuth-authenticated (Claude Pro / Max / Enterprise), `enduser.id` (from `OTEL_RESOURCE_ATTRIBUTES`) when authenticated via direct API key / Bedrock / Vertex / Microsoft Foundry. `user.email` is *not* the join key — it's mutable, case-variant, and absent under non-OAuth auth (REFERENCES §1). The collector accepts events on a bearer-token-authenticated endpoint per environment. **The bearer token is shared at the org level**; per-user attribution is by the OTEL attributes on the events themselves, not by which token uploaded them.
2. **Dashboard identity** — who is looking at this dashboard? Comes from OIDC against the org's IdP, terminating at Caddy via ForwardAuth.

These two surfaces are **decoupled.** A user can be emitting telemetry without ever logging in to the dashboard. The dashboard can show data for users who never log in.

### Resolving the OIDC subject to a telemetry identity

At first login, the dashboard resolves the OIDC subject to a stable telemetry-join key and stores it on `users`:

1. Read OIDC claims (`sub`, `email`, custom claims if the IdP exposes them).
2. If the org runs OAuth-authenticated Claude (the common case), the admin maps OIDC `email` → `user.account_uuid` via Anthropic's admin API at provisioning. Stored on `users.account_uuid`.
3. If the org runs non-OAuth Claude, the admin sets `enduser.id=<email>` in the managed `OTEL_RESOURCE_ATTRIBUTES`. The dashboard stores the same string on `users.enduser_id`.
4. `users.email` carries the *display* email; `users.email_normalized` (lowercase, indexed) is used only for fuzzy admin lookup, never for authz.

If neither `account_uuid` nor `enduser_id` resolves at first login, the user becomes an unattributed `member` (sees nothing of their own data — the dashboard surfaces a "Your account isn't linked to Claude telemetry yet — ask an admin to link it" empty state).

### OIDC

Anthropic doesn't ship an auth solution for the dashboard surface — every enterprise customer has an existing IdP. We support OIDC against:

- Okta
- Azure AD / Entra ID
- Google Workspace
- Authentik (self-hosted OSS, bundled optionally in compose)
- Any compliant OIDC provider

Group claim → role mapping: a configurable claim (default `groups`) maps to dashboard roles (`admin` / `member` / `viewer`). Local accounts are available as a fallback for tiny deployments or for the bootstrap admin.

### Roles

| Role | Sees | Can do |
|---|---|---|
| `viewer` | Own activity only. | Read-only on own panels. |
| `member` | Own activity only. | Read-only on own panels. (Reserved for future writeable actions.) |
| `admin` | All users' activity. | Approve/deprecate skills, manage MCP allowlist, edit brand, issue/revoke cc-agent tokens, edit any user's role. |

Authz is implemented as a single SQL where-clause injector. **No row-level-security, no view layer.** The predicate filters on the immutable telemetry-join key — never on email.

```python
def scope_to_user(query, ctx):
    if ctx.role == "admin":
        return query  # admins see everything; explicit filters narrow
    # ctx is hydrated at request time from users.{account_uuid, enduser_id}.
    # Exactly one of the two is set; the other is NULL.
    if ctx.account_uuid:
        return query.where(account_uuid=ctx.account_uuid)
    if ctx.enduser_id:
        return query.where(enduser_id=ctx.enduser_id)
    # No linked telemetry identity → see nothing.
    return query.where(False)
```

Non-admins cannot widen scope. The `email` column is never authz-bearing because Anthropic's docs explicitly note it is absent under non-OAuth auth, and it is mutable in all modes.

### `cc-agent` token

Per-user, machine-bound, opaque. Issued during the dashboard's "Connect this machine" flow (browser-OAuth-style: dashboard prints a one-time code, agent claims it). Used only for the optional historical JSONL backfill path; not used for live OTEL ingest (which uses the org-shared bearer).

---

## 6. Configuration delivery

The hardest enterprise question is "how does each user box get configured to point at the dashboard?" Anthropic's answer depends on the surface.

### Claude Code: `managed-settings.json`

Per [`REFERENCES.md` §3](./REFERENCES.md#3-anthropic-claude-code-settings-page), Anthropic publishes OS-specific paths for an enterprise-grade settings file that **users cannot override**:

| OS | Path |
|---|---|
| macOS | `/Library/Application Support/ClaudeCode/managed-settings.json` |
| Linux / WSL | `/etc/claude-code/managed-settings.json` |
| Windows | `C:\Program Files\ClaudeCode\managed-settings.json` |

Plus a `.d/` drop-in directory at the same root for modular policy. The dashboard's admin UI **generates this file** and gives the platform team three distribution options:

1. **Download a JSON blob** to push via the org's existing config-mgmt (Jamf, Kandji, Intune, GPO, Ansible).
2. **Generate a one-liner install script** that writes the file directly (for ad-hoc / dev machines).
3. **`cc-agent` writes it** (for small deployments where MDM isn't available).

The dashboard always generates the file from one source of truth: the dashboard's "Telemetry settings" admin page. Changes there propagate via whatever distribution mechanism the org chose.

### Cowork / Claude Desktop: Anthropic admin console

Per the screenshot in [`REFERENCES.md` §4](./REFERENCES.md#4-cowork-admin-console-screenshot-202606-01), the Anthropic admin pastes our OTLP endpoint + protocol + headers + resource attributes into the Cowork → Monitoring section. Anthropic then forwards Cowork session events to that endpoint server-side. **Zero touch on user machines.**

The dashboard's admin UI displays the exact strings to paste, with a "Copy to clipboard" button per field. The strings include a generated `OTEL_RESOURCE_ATTRIBUTES` value that tags every event with `deployment.environment=prod` (the `team` resource-attribute is intentionally omitted for Cowork — it's a single org-wide string and would lie; per-user team comes from the Postgres join, see §4).

**Important constraint:** the Cowork console exposes only four fields — endpoint, protocol, headers, resource-attributes. There is **no `OTEL_LOG_*` toggle** for prompt text, tool details, tool content, or raw API bodies. Whatever Anthropic chooses to send by default is what we receive. If the org's policy requires stricter content gating than Anthropic's defaults, the lever is **server-side redaction in our OTel Collector** (`transform` / `attributes` / `redaction` processor on the ingest pipeline), not user-side config — see §9.

### Future surfaces (Claude in Chrome / Slack / Office Agents)

Design assumption: they will follow the Cowork pattern (admin-console-server-side push). The admin UI will surface them when Anthropic ships their config screens; no on-machine work required.

---

## 7. Skills governance

The org needs a single source of truth for "what skills are blessed for our developers to use." Today, this is informal — individuals install whatever, and there's no review trail.

### Lifecycle

```mermaid
stateDiagram-v2
  [*] --> draft : submit / upload
  draft --> review : author submits
  review --> approved : admin approves
  review --> rejected : admin rejects
  approved --> deprecated : admin retires
  rejected --> draft : author revises
  deprecated --> [*]
```

| State | Who sees | Who edits |
|---|---|---|
| `draft` | Author | Author |
| `review` | Admins + author | Admins (approve/reject), author (withdraw) |
| `approved` | Everyone | Read-only |
| `rejected` | Author + admin (with reason) | Author can revise |
| `deprecated` | Everyone, with warning chip | Admin |

### Skill source layout

Skills enter the registry via one of three paths:

1. **Bundled at build time.** A `skill-bundle/` directory baked into the image. Versioned, signed with cosign, hash-tracked in `skills_registry.signature`.
2. **Uploaded via the admin UI.** A SKILL.md + scripts zip, parsed and stored in Postgres.
3. **Git-tracked.** Optional admin-configured Git remote that the dashboard polls; new SKILL.md files appear as `draft` rows.

```
skill-bundle/
├── manifest.yaml              # versions, checksums, signatures
├── mandatory/                 # auto-deployed to every user
│   ├── security-review/
│   ├── pr-template/
│   └── compliance-scan/
└── recommended/               # in the catalog, opt-in per user
```

### Distribution

Each user's machine reconciles its `~/.claude/skills/` directory against `/api/skills/manifest?account_uuid=...` (or `enduser_id=...`):

- **Mandatory skills** are reconciled automatically — added if missing, updated if version drift.
- **Recommended skills** appear in a per-user "skill catalog" tab in the dashboard; users opt in.
- **Removals** propagate: a deprecated skill is removed from user machines after a configurable grace period (default 7 days).

**The reconciler is load-bearing for governance.** Without it, the registry is advisory-only and the approve/deprecate workflow has no enforcement on user machines. v1 therefore ships a thin reconciler as part of M5, not as a separate later milestone (see §13). Two delivery shapes:

1. **`cc-agent` daemon** (default) — long-running, polls every 5 minutes, handles add/update/remove + grace-period deprecation. Cross-platform packaging is M6's work.
2. **One-shot reconcile script** — single Python file the org can run via existing config-mgmt (Ansible, Chef, Puppet, MDM script-run). Functionally equivalent for orgs that don't want a long-running daemon.

The thin M5 reconciler is the one-shot script shape (no long-running daemon, no auto-update logic, no Mac/Windows packaging). M6 promotes it to the daemon with signed cross-platform builds.

---

## 8. Branding

Single-brand. No per-team or per-workspace branding. Configurable via env vars at deploy time, with optional override via the admin UI (stored in `brand` table).

```env
ORG_NAME="Acme Corp"
ORG_LOGO_URL="/brand/acme-logo.svg"
ORG_FAVICON_URL="/brand/favicon.ico"
ORG_PRIMARY="#1e40af"
ORG_ACCENT="#f97316"
ORG_DOMAIN="claude.acme.com"
ORG_LOGIN_TAGLINE="Engineering observability for our Anthropic deployment."
```

Compose mounts `./brand/` into the web container. The SPA fetches `/api/brand` on app load and applies CSS variables before first paint. No flash-of-unbranded-content.

---

## 9. Privacy & security

### What we store, and what we don't, by default

The content-redaction levers are **different on each surface**, because Cowork is configured server-side from Anthropic's console (REFERENCES §4) and has no `OTEL_LOG_*` toggles available to the org admin.

#### Claude Code surface (managed-settings reachable)

| Class | Storage default | How to enable | Notes |
|---|---|---|---|
| Event metadata (timestamps, durations, token counts, error categories) | Always stored | n/a | Baseline observability data. |
| User identity (`account_uuid` / `enduser_id`, sometimes `email`) | Stored on every event | n/a — comes from Anthropic / `OTEL_RESOURCE_ATTRIBUTES` | Strip in OTel Collector with a processor if org policy excludes it. |
| Prompt text | **Not stored** | `OTEL_LOG_USER_PROMPTS=1` in managed-settings | Off by default. Admin UI flips the toggle, regenerates managed-settings.json. |
| Tool input args (Bash commands, file paths) | **Not stored** | `OTEL_LOG_TOOL_DETAILS=1` in managed-settings | Off by default. |
| Tool input/output content | **Not stored** | `OTEL_LOG_TOOL_CONTENT=1` + traces beta enabled | Off by default. Requires traces beta also enabled. |
| Raw Messages-API bodies (full conversation history) | **Not stored** | **Compile-time-gated.** Not a runtime toggle. Build with `--with-raw-bodies` to enable the ingest path, then admin still must opt in via managed-settings. | The Anthropic doc itself warns this "implies consent to everything the other flags would reveal." Two-key launch on purpose. |

#### Cowork surface (no user-side toggles available)

The Cowork admin console exposes only endpoint / protocol / headers / resource-attributes. There is **no admin-controllable equivalent** of `OTEL_LOG_USER_PROMPTS` etc. Whatever Anthropic chooses to send server-side is what we receive. Org-policy redaction therefore happens on **our side** in the OTel Collector ingest pipeline:

| Lever | Mechanism | When to use |
|---|---|---|
| Drop attribute(s) entirely | `attributes` processor in the collector config (`actions: [{action: delete, key: "prompt"}]`) | Org policy requires the field never persists. |
| Hash or pseudonymize | `transform` processor with hashing | Org wants per-user analytics but not raw values. |
| Regex redact (e.g., strip emails, ticket IDs) | `redaction` processor | PII compliance regimes (GDPR / HIPAA). |
| Sample / drop entire events | `tail_sampling` or `filter` processor | High-volume events that aren't audit-critical. |

The dashboard's admin UI exposes these as a config-builder: pick the surface (Cowork), pick the level (Drop / Hash / Redact / Sample), preview the generated collector config snippet, apply it on stack reload. The collector config under management is version-controlled in `audit_log`.

The defaults are aligned with Anthropic's stated defaults across both surfaces.

### Retention

| Store | Retention | Why |
|---|---|---|
| Prometheus metrics | 90 days | Standard SRE retention; supports MoM trends |
| ClickHouse events | 90 days hot, 1 year cold (optional S3 tier) | SOC2 / GDPR-friendly defaults; longer terms available |
| Tempo traces | 30 days | Traces are diagnostic, not audit |
| Postgres OLTP | Forever (or until explicit delete) | Skills + users + audit are slow-moving |
| Postgres `audit_log` | Forever | Dashboard-action audit (admin approved skill X, etc.) is compliance-critical |

### TLS

Caddy handles everything. Auto-ACME for public endpoints, custom-CA support for on-prem deployments. mTLS to the OTel Collector if the org wants it (Anthropic documents the env vars for client-cert auth).

### Threat model (one-page)

- **Hostile insider with dashboard access** — bounded by role (member sees own data only). Admin can see everything; audit_log records every admin action.
- **Compromised ingest token** — attacker can spoof telemetry. Per-environment tokens, easily rotated. Real impact is dashboard noise; no privilege escalation.
- **Compromised user machine** — attacker controls one user's view of their managed-settings.json file. Cannot affect other users; their settings.json is on their machine. They can suppress telemetry locally (the managed file is enforced via path precedence but the OTel Collector is a network endpoint they could block at firewall — that's outside the dashboard's threat model).
- **Compromised dashboard host** — attacker reads telemetry data + Postgres OLTP + manages OIDC sessions. Standard host security applies. Postgres + ClickHouse at-rest encryption via OS-level disk encryption.
- **Anthropic-side compromise** — out of scope for our threat model.

---

## 10. Filter-by-ID query model

Following from [§5 Identity & auth](#5-identity--auth), every dashboard endpoint accepts a uniform filter contract. **All identity filters resolve to the immutable telemetry-join key (`account_uuid` or `enduser_id`), not to email.** Email is accepted as a convenience and resolved to a join-key via the `users` table.

```
?user=alice@acme.com                         # resolved via users.email_normalized → account_uuid/enduser_id
?user=acc_01H2X3Y4Z…                         # raw account_uuid passed through
?users=alice@acme.com,bob@acme.com           # comma-list; each resolved independently
?team=engineering                            # resolved per §4 "two paths" — event attr (Claude Code) or join (Cowork)
?app_entrypoint=cli|claude-vscode            # uses Anthropic-defined attribute value
?source=claude_code|claude_desktop_cowork    # convenience filter on workspace.host_paths presence
?range=today|7d|30d|90d
```

No filter → catch-all aggregate across the org (admin default).

The web layer translates these into:

- PromQL label-selector predicates (`{account_uuid="acc_01H2X3Y4Z…"}` / `{enduser_id="alice@acme.com"}`)
- ClickHouse `WHERE account_uuid = ? OR enduser_id = ?` clauses
- Tempo trace-search filter parameters

The authz layer (§5) injects `account_uuid = ctx.account_uuid` (or `enduser_id = ctx.enduser_id`) as the **first** clause for non-admin requests, then explicit filters are AND'd. Non-admins cannot widen their scope. Email never appears in the executed query.

---

## 11. API surface (high-level)

Inherits the panel-driven API surface of the personal `command-centre` (see its `ARCHITECTURE.md` if you have repo access; otherwise the panel list in DESIGN.md §3.4). The enterprise version adds:

| Endpoint family | Purpose |
|---|---|
| `/api/users/...` | List users, set roles, manage cc-agent tokens |
| `/api/skills/registry/...` | CRUD on skills, lifecycle transitions, manifest export |
| `/api/skills/deployment/...` | Per-user deployment state, reconciliation triggers |
| `/api/mcp/allowlist/...` | MCP server allow/deny CRUD |
| `/api/admin/managed-settings` | Generate JSON for each OS; "copy to clipboard" strings |
| `/api/admin/cowork-config` | Generate OTLP config strings to paste into Anthropic admin console |
| `/api/admin/redaction` | Manage OTel Collector redaction rules (drop/hash/redact/sample). Surfaces the only content-gating lever available on the Cowork surface — see §9. |
| `/api/admin/brand` | Edit org brand (when not env-var locked) |
| `/api/audit-log` | Query dashboard-action audit log |

OTLP receivers are owned by the OTel Collector container, not the web container. The web container is read-only against the telemetry stores.

---

## 12. Deployment

### Quickstart shape

```bash
git clone git@github.com:org/claude-fleet-observability.git
cd claude-fleet-observability
cp .env.example .env
$EDITOR .env                        # set ORG_*, OIDC_*, retention, etc.
./install.sh                        # validates config, builds, brings up stack
open https://claude.acme.com        # first-run admin bootstrap
```

`install.sh` is the one-command installer that:

1. Validates `.env` (required keys present, OIDC discoverable, brand assets exist).
2. Pulls/builds containers.
3. Generates compose overrides for the chosen profile (`minimal`, `with-grafana`, `with-tempo`).
4. Brings the stack up.
5. Bootstraps the first admin user via a one-time code printed to stdout.
6. Prints the OTLP endpoint, the managed-settings.json blob, and the Cowork-console config — ready to paste.

### Environments

- **Single-host (default)** — one Docker host, all 6–9 containers, Caddy on :80/:443. Targets ≤50 users.
- **Split** — Postgres + ClickHouse + Tempo on managed services (RDS, Aurora, ClickHouse Cloud, Grafana Cloud Tempo); rest on the dashboard host. Targets ≤500 users.
- **HA** — out of scope for v1. Stateless services (web, OTel Collector) scale horizontally; stateful services need their own HA stories.

### Backup

- Postgres: nightly `pg_dump` to S3/equivalent; configurable.
- ClickHouse: `BACKUP TABLE` to S3-compatible storage; configurable.
- Prometheus: snapshot endpoint + S3.
- Brand assets: in `./brand/`, included in git or rsync'd separately.

---

## 13. Milestone plan

Each milestone is a shippable slice. Order matters; later milestones depend on earlier ones.

| # | Milestone | Definition of done |
|---|---|---|
| **M1** | **Ingest skeleton** | Compose stack runs. OTel Collector accepts OTLP. Prometheus + ClickHouse + Postgres + Caddy up. Demo: send a test event, see it in ClickHouse. **Also confirms** Cowork server-side retry behaviour on collector outage (real test against the Anthropic admin console). |
| **M2** | **OIDC auth + user model** | Caddy ForwardAuth wired to a configurable OIDC provider. Login → dashboard. Role bootstrap. Users created on first login with `account_uuid` / `enduser_id` resolved per §5. |
| **M3** | **Multi-user dashboard** | Panels from personal CC ported to the enterprise data sources. Filter-by-user/team/range using the immutable join key. Admin sees all, member sees self. |
| **M4** | **Config generators** | Admin UI generates `managed-settings.json` per OS; Cowork OTLP config strings exposed for copy-paste; collector-redaction config-builder (the Cowork content-gating lever from §9). |
| **M5** | **Skills governance + thin reconciler** | Registry CRUD, lifecycle states (`draft→review→approved→deprecated`), bundle-at-build for the `mandatory/` + `recommended/` paths, admin approval UI, and a **one-shot reconcile script** (single Python file an admin can ship via Ansible/MDM script-run). Enforcement works end-to-end on day one of M5, not deferred. **Drops:** cosign signing and git-poll source moved to a later slice. |
| **M6** | **`cc-agent` daemon (full)** | Cross-platform (Mac/Linux/Windows) long-running daemon. Promotes M5's one-shot reconciler to a polled daemon, adds auto-update, signs binaries via cosign, distributes via GitHub releases. Also handles the optional JSONL backfill path. |
| **M7** | **Branding** | Env-driven theme, optional admin-UI override, login-page branding, favicon, logo. |
| **M8** | **Audit log + admin actions UI** | Every admin action logged to Postgres; queryable; CSV/JSON export. |
| **M9** | **Polish: Playwright tests, docs, install.sh, doctor.py** | E2E test suite passing; user-facing docs (admin guide + user guide); zero-friction install. |
| **M10** | **Tempo + traces (optional)** | Wire Tempo, surface "what's slow?" view. Gate behind feature flag. |

### Critical path

M1 → M2 → M3 → M4 → M5 → M6 in order. M7/M8/M9/M10 can interleave once M5 ships. The key change from earlier drafts: **M5 itself ships enforcement** via the one-shot reconciler; M6 upgrades the enforcement to a daemon. This eliminates the gap where the registry exists but does nothing.

---

## 14. What's NOT in v1

| Out | Why |
|---|---|
| Multi-tenant / multi-org | Single-org design, explicitly. |
| SAML / LDAP / Kerberos | OIDC covers ≥99% of modern enterprises. |
| Mobile apps | Responsive web is sufficient. |
| Real-time per-event streaming to users (SSE per session live tail) | Available via Grafana for power users; the React UI shows poll-based live views. Live-tail to users is a v2. |
| Skill marketplace / cross-org sharing | Org-local catalog only. |
| Cost budgets + hard cutoffs | Observability only. Anthropic owns the budget enforcement surface. |
| SIEM streaming (native Splunk HEC / Datadog Logs) | Org runs an OTel Collector locally if they want SIEM forwarding; we don't bundle their connectors. |
| Plugin proxying with centralized credentials | MCP allowlist is policy-only, not a proxy. |
| Per-prompt PII regex redaction wired by default | The Collector `redaction` processor is available (§9) but no default regex rules ship. Orgs that need them configure them via the admin UI. |
| Runtime `OTEL_LOG_RAW_API_BODIES` toggle | Compile-time-gated behind a build flag (§9). Default builds cannot enable raw-bodies storage at all. |
| Active-directory user provisioning (SCIM) | Manual user mgmt + OIDC group claim → role mapping. SCIM is a v2. |

---

## 15. Open decisions

These are listed in priority order. The reviewer should flag any of these where they think the current design is wrong or under-specified.

1. **Scale target.** Locked at ≤500 users for v1. If the org expects >500 users, the design needs partitioning + read replicas on Postgres, distributed ClickHouse, and HA Tempo — substantial rework, not a knob.
2. **Identity provider.** Which OIDC provider does the customer's org use? Determines testing matrix; doesn't change design.
3. **Teams.** Tag-based, single-valued. Source-of-truth depends on surface: event resource-attribute for Claude Code (per-machine-group flexibility), Postgres `users.team` join for Cowork (Anthropic console pins one org-wide string). Multi-valued teams and team hierarchies are v2.
4. ~~**Compliance regime.**~~ **Decided 2026-06-01: SOC2-friendly defaults, GDPR-compatible.** No content logging by default (`OTEL_LOG_USER_PROMPTS`, `OTEL_LOG_TOOL_DETAILS`, `OTEL_LOG_TOOL_CONTENT` all off). 90-day event retention. At-rest encryption mandatory (mount Postgres + ClickHouse data volumes on LUKS / equivalent; documented in DEPLOYMENT.md when written). `OTEL_LOG_RAW_API_BODIES` is **compile-time-gated**, not a runtime toggle — default builds cannot store raw API bodies. Orgs with HIPAA / specific-regulatory needs configure additional Collector-side redaction (§9). The doc warns enabling raw bodies "implies consent to everything the other flags would reveal" — we treat that warning as binding.
5. **Skill distribution mechanism.** Default: HTTP-pull from `cc-agent`. Optional: Git-tracked source (M6+). Bundled-in-image is always available. M5 ships the thin one-shot script path so enforcement works without the daemon.
6. **Prompt/output retention policy.** See decision #4. Org admin can selectively enable `OTEL_LOG_USER_PROMPTS` / `OTEL_LOG_TOOL_DETAILS` per-managed-settings group with audit. `OTEL_LOG_RAW_API_BODIES` requires a custom build.
7. **Tempo / traces in v1?** Default: included but disabled in compose. Org enables via `.env` switch.
8. **`cc-agent` distribution.** GitHub releases (signed binaries) + Homebrew + apt/yum repos. v1 ships GitHub releases only.
9. **Grafana included by default?** Recommendation: yes, included but read-only and behind the same OIDC auth. Power users get raw queries without us owning their dashboard quality.
10. **Brand asset mounting.** Compose mounts `./brand/`; assets live in the repo or are rsync'd separately. No upload-via-admin-UI in v1; the admin UI displays the configured brand and points at filesystem paths.

---

## 16. Risks

| Risk | Mitigation |
|---|---|
| **Anthropic changes the OTEL schema.** The whole design hangs on the metric/event names being stable. | Schema is stable enough that Anthropic publishes it as a public doc. The OTel Collector config absorbs renames (relabeling). The web layer queries by metric name; changes are localized to two files. |
| **Cowork OTEL turns out to differ from Claude Code OTEL in undocumented ways.** | The screenshot we have shows the same config fields. Any divergence is an integration discovery during M3 (multi-user dashboard) when real Cowork events flow in. Mitigation: build M3 against synthetic events for both surfaces first. |
| **Collector outage = ingest gap = audit-trail hole.** Design advertises a "complete queryable audit trail" (§1). If the collector is down, where do events go? | Open question for **M1 confirmation**: does Anthropic retry Cowork server-side deliveries when our endpoint is unreachable? Claude Code client-side OTLP buffer is bounded (SDK default). Mitigation paths: (a) run two collector replicas behind a load balancer with shared storage; (b) Collector-side disk-spool exporter as fallback. Pick after M1 measurement. |
| **Caddy is a SPOF for both TLS and OIDC.** Caddy down = nobody authenticates, nobody hits the dashboard. | Single-instance acceptable for v1 ≤500-user scale. Document a `caddy` warm-spare pattern (second host with rsync'd config + on-call DNS flip) for orgs that need it. |
| **Postgres is a SPOF for auth, skills, and audit_log.** Postgres down = no logins, no governance writes, no audit record of admin actions. | Single-instance acceptable for v1. The OLTP working set is small enough that nightly `pg_dump` + warm-standby on a second host is sufficient; document the restore drill. ClickHouse + Prometheus telemetry continues to flow even with Postgres down (read-only browse possible if Caddy can cache OIDC sessions). |
| **Prometheus cardinality explosion** from `session.id` label (default `OTEL_METRICS_INCLUDE_SESSION_ID=true`). 500 users × dozens of sessions/day = millions of stale time series. The toggle exists for Claude Code managed-settings but **does not exist on the Cowork surface** (§6). | Drop `session.id` from metrics — but not events — via Collector `attributes` processor `metric_statements`. Events retain the label for join-back to traces; metrics shed it. Document this as a recommended default in the M1 collector config. |
| **`cc-agent` cross-platform packaging is a quagmire.** | Bundle as a single signed Python script per OS via `pyoxidizer` or `shiv`, distributed via GitHub releases. Defer Homebrew/apt/yum to v1.1. M5 ships a one-shot script that bypasses packaging entirely until M6. |
| **OIDC integration testing.** Each provider's behavior diverges. | Standardize on OIDC Discovery + ForwardAuth. Test matrix: Authentik, Keycloak, mock-oidc-server. Customer-specific behavior surfaces during their pilot, not ours. |
| **Skill governance UX is a UX cliff.** Approval workflows that take >2 clicks die in production. | Single-click approve, inline reject-with-reason, batched approval queue. Pattern after GitHub PR review, not Jira workflow. |
| **OTEL ingest throughput.** Real shape: 500 users × ~10 events/min ≈ 83 events/s. ClickHouse handles 10⁶/s — four orders of magnitude headroom. Throughput is **not** the risk; cardinality is (above). | n/a — non-issue, retained for the record. |
| **Anthropic ships their own dashboard, obsoleting this.** | Probability low — their reference repo is explicitly a starter kit, not a product. Mitigation: this design wraps the reference, not competes with it. If Anthropic ships a polished dashboard, ours becomes "this plus skills governance + branding + custom panels." |

---

## 17. Provenance & traceability

This design is grounded in three sources, all cited in [`REFERENCES.md`](./REFERENCES.md):

1. Anthropic's official Claude Code monitoring documentation (`code.claude.com/docs/en/monitoring-usage`).
2. Anthropic's settings documentation (`code.claude.com/docs/en/settings`).
3. Anthropic's reference monitoring repo (`github.com/anthropics/claude-code-monitoring-guide`).
4. A real Cowork admin-console screenshot from the operating org (a Scinote-branded console), 2026-06-01.

Every architectural claim in this document traces to one of those four sources, our prior single-user `command-centre` build, or an explicitly-marked open decision.

This document has been through one round of independent agent review (the 12 findings filed as GitHub issues #1–#12, all addressed in the commit that produced this revision).
