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
    MS[managed-settings.json<br/>pushed via MDM/GPO]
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

  AC -->|server-side push| COL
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

Anthropic-defined metric names land verbatim. Cardinality control via env vars on the user side (`OTEL_METRICS_INCLUDE_SESSION_ID=false` etc.) — we accept whatever cardinality the org configures.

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

| Event type | Source |
|---|---|
| `user_prompt` | Each user-typed prompt |
| `tool_result` | Every tool execution |
| `tool_decision` | Every accept/reject of a tool call |
| `api_request` | Every Messages-API call |
| `api_error` | API failures |
| `hook_execution_complete` | Each hook fire (with timings) |
| `mcp_server_connection` | MCP connect / disconnect / failure |
| `permission_mode_changed` | Permission-mode escalations |
| `auth` | Login / logout / auth failures |
| `plugin_installed` | Plugin lifecycle |
| `compaction` | Conversation compaction events |

#### Tempo — traces (optional)

Distributed spans from `CLAUDE_CODE_ENHANCED_TELEMETRY_BETA=1`. Span hierarchy: `claude_code.interaction` → `claude_code.llm_request` / `claude_code.tool` / `claude_code.hook`. Used by the "what's slow?" view; disabled by default.

### OLTP store (Postgres)

| Table | Purpose | Sample columns |
|---|---|---|
| `users` | One row per known user. Bound to OIDC subject. | `id, oidc_subject, email, display_name, team, role (admin/member/viewer), created_at, last_seen_at` |
| `skills_registry` | Org-wide skill catalog with governance state. | `id, name, version, status (draft/review/approved/deprecated), source (bundled/uploaded/git), owner_user_id, description, manifest_json, signature, created_at, approved_at, approved_by_user_id` |
| `skill_deployments` | Which skill versions are pushed to which users. | `id, skill_id, user_id, deployed_at, deployed_version, status` |
| `mcp_allowlist` | Approved MCP servers for the org. | `id, server_name, allowed (bool), added_at, added_by_user_id, notes` |
| `audit_log` | Dashboard action audit (separate from OTEL audit of Claude Code activity). | `id, actor_user_id, action, target_type, target_id, before_json, after_json, at` |
| `brand` | Single-row org branding config (or env-var driven; this table is fallback). | `org_name, logo_url, favicon_url, primary_hex, accent_hex, custom_css` |
| `cc_agent_tokens` | Tokens issued to per-user `cc-agent` daemons. | `id, user_id, token_hash, issued_at, last_seen_at, revoked_at` |

No `tenant_id` anywhere. The schema explicitly assumes one org per deployment.

---

## 5. Identity & auth

### Two distinct identity surfaces

1. **Telemetry ingest identity** — who emitted this event? Comes from OTEL attributes (`user.email`, `user.account_uuid`, `enduser.id`). The collector accepts events on a bearer-token-authenticated endpoint per environment. **The bearer token is shared at the org level**; per-user attribution is by the OTEL attributes on the events themselves, not by which token uploaded them.
2. **Dashboard identity** — who is looking at this dashboard? Comes from OIDC against the org's IdP, terminating at Caddy via ForwardAuth.

These two surfaces are **decoupled.** A user can be emitting telemetry without ever logging in to the dashboard. The dashboard can show data for users who never log in.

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

Authz is implemented as a single SQL where-clause injector. **No row-level-security, no view layer.**

```python
def scope_to_user(query, ctx):
    if ctx.role == "admin":
        return query  # admins see everything; explicit filters narrow
    return query.where(user_email=ctx.email)
```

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

The dashboard's admin UI displays the exact strings to paste, with a "Copy to clipboard" button per field. The strings include a generated `OTEL_RESOURCE_ATTRIBUTES` value that tags every event with `deployment.environment=prod` and `team=<configurable>` for cleaner filtering.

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

Each user's machine reconciles its `~/.claude/skills/` directory against `/api/skills/manifest?user_id=...`:

- **Mandatory skills** are reconciled automatically — added if missing, updated if version drift.
- **Recommended skills** appear in a per-user "skill catalog" tab in the dashboard; users opt in.
- **Removals** propagate: a deprecated skill is removed from user machines after a configurable grace period (default 7 days).

The reconciler is `cc-agent`. For organizations not running `cc-agent`, an admin can ship the same logic as a one-off script via the existing config-mgmt channel.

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

| Class | Storage default | How to enable | How to suppress |
|---|---|---|---|
| Event metadata (timestamps, durations, token counts, error categories) | Always stored | n/a | n/a |
| User identity (email, account UUID) | Stored on every event when OAuth'd | n/a — comes from Anthropic | Strip in OTel Collector with a processor |
| Prompt text | **Not stored** | User-side `OTEL_LOG_USER_PROMPTS=1` | Default off |
| Tool input args (Bash commands, file paths) | **Not stored** | User-side `OTEL_LOG_TOOL_DETAILS=1` | Default off |
| Tool input/output content | **Not stored** | User-side `OTEL_LOG_TOOL_CONTENT=1` + traces beta | Default off |
| Raw Messages-API bodies (full conversation history) | **Not stored** | User-side `OTEL_LOG_RAW_API_BODIES=1` | Default off |

The defaults are aligned with Anthropic's stated defaults. The dashboard exposes per-feature toggles in the admin UI; toggling them updates the managed-settings.json blob.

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

Following from [§5 Identity & auth](#5-identity--auth), every dashboard endpoint accepts a uniform filter contract:

```
?user_id=alice@acme.com
?user_ids=alice@acme.com,bob@acme.com
?team=engineering
?app_entrypoint=cli|claude-vscode
?range=today|7d|30d|90d
```

No filter → catch-all aggregate across the org (admin default).

The web layer translates these into:

- PromQL label-selector predicates (`{user_email="alice@acme.com"}`)
- ClickHouse `WHERE user_email = 'alice@acme.com'` clauses
- Tempo trace-search filter parameters

The authz layer (§5) injects `user_email = ctx.email` for non-admin requests as the **first** clause, then explicit filters are AND'd. Non-admins cannot widen their scope.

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
| `/api/admin/brand` | Edit org brand (when not env-var locked) |
| `/api/audit-log` | Query dashboard-action audit log |

OTLP receivers are owned by the OTel Collector container, not the web container. The web container is read-only against the telemetry stores.

---

## 12. Deployment

### Quickstart shape

```bash
git clone git@github.com:org/claude-cowork-observability.git
cd claude-cowork-observability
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

| # | Milestone | Definition of done | Effort |
|---|---|---|---|
| **M1** | **Ingest skeleton** | Compose stack runs. OTel Collector accepts OTLP. Prometheus + ClickHouse + Postgres + Caddy up. Demo: send a test event, see it in ClickHouse. | 3 days |
| **M2** | **OIDC auth + user model** | Caddy ForwardAuth wired to a configurable OIDC provider. Login → dashboard. Role bootstrap. Users created on first login. | 2 days |
| **M3** | **Multi-user dashboard** | Panels from personal CC ported to the enterprise data sources. Filter-by-user/team/range. Admin sees all, member sees self. | 5 days |
| **M4** | **Managed-settings generator** | Admin UI generates `managed-settings.json` per OS; Cowork OTLP config strings exposed for copy-paste. | 2 days |
| **M5** | **Skills governance** | Skill registry CRUD, lifecycle states, bundle-at-build pipeline, admin approval workflow. **No reconciler yet.** | 4 days |
| **M6** | **`cc-agent` daemon** | Cross-platform (Mac/Linux/Windows) daemon that ships JSONL backlog + reconciles `~/.claude/skills/` against the org manifest. Distributable as a signed binary. | 5 days |
| **M7** | **Branding** | Env-driven theme, optional admin-UI override, login-page branding, favicon, logo. | 1 day |
| **M8** | **Audit log + admin actions UI** | Every admin action logged to Postgres; queryable; CSV/JSON export. | 2 days |
| **M9** | **Polish: Playwright tests, docs, install.sh, doctor.py** | E2E test suite passing; user-facing docs (admin guide + user guide); zero-friction install. | 3 days |
| **M10** | **Tempo + traces (optional)** | Wire Tempo, surface "what's slow?" view. Gate behind feature flag. | 2 days |

**Total estimated effort: ~29 working days.** Real elapsed time depends on review cycles, integration testing with real OIDC + real OTEL traffic, and the inevitable "we forgot one thing" tail.

### Critical path

M1 → M2 → M3 → M4 → M5 → M6 in order. M7/M8/M9/M10 can interleave once M5 ships.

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
| Per-prompt PII redaction (e.g., regex-stripping email addresses before storage) | Deferred to a v2; defaults already exclude prompts/tool args. |
| Active-directory user provisioning (SCIM) | Manual user mgmt + OIDC group claim → role mapping. SCIM is a v2. |

---

## 15. Open decisions

These are listed in priority order. The reviewer should flag any of these where they think the current design is wrong or under-specified.

1. **Scale target.** Locked at ≤500 users for v1. If the org expects >500 users, the design needs partitioning + read replicas on Postgres, distributed ClickHouse, and HA Tempo — substantial rework, not a knob.
2. **Identity provider.** Which OIDC provider does the customer's org use? Determines testing matrix; doesn't change design.
3. **Teams.** Tag-based (one `team` column on `users`, one `team` resource attribute on events). Single-valued. Multi-valued teams and team hierarchies are v2.
4. **Compliance regime.** None / SOC2 / HIPAA / GDPR. Drives retention defaults, prompt/tool-detail policy defaults, and whether at-rest encryption is required.
5. **Skill distribution mechanism.** Default: HTTP-pull from `cc-agent`. Optional: Git-tracked source. Bundled-in-image is always available.
6. **Prompt/output retention policy.** Default off. Org admin can enable per-tier (`OTEL_LOG_USER_PROMPTS` / `OTEL_LOG_TOOL_DETAILS`). Whether to additionally enable `OTEL_LOG_RAW_API_BODIES` is an explicit, audited admin action.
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
| **`cc-agent` cross-platform packaging is a quagmire.** | Bundle as a single signed Python script per OS via `pyoxidizer` or `shiv`, distributed via GitHub releases. Defer Homebrew/apt/yum to v1.1. |
| **OIDC integration testing.** Each provider's behavior diverges. | Standardize on OIDC Discovery + ForwardAuth. Test matrix: Authentik, Keycloak, mock-oidc-server. Customer-specific behavior surfaces during their pilot, not ours. |
| **Skill governance UX is a UX cliff.** Approval workflows that take >2 clicks die in production. | Single-click approve, inline reject-with-reason, batched approval queue. Pattern after GitHub PR review, not Jira workflow. |
| **OTEL volume at 500 users overwhelms Postgres or ClickHouse.** | Defaults assume ~10 events/user/min. ClickHouse handles 10⁶/s on commodity hardware. Postgres only stores OLTP (slow). Bottleneck is the OTel Collector itself; bump to multiple collector instances behind a load balancer if needed. |
| **Anthropic ships their own dashboard, obsoleting this.** | Probability low — their reference repo is explicitly a starter kit, not a product. Mitigation: this design wraps the reference, not competes with it. If Anthropic ships a polished dashboard, ours becomes "this plus skills governance + branding + custom panels." |

---

## 17. Provenance & traceability

This design is grounded in three sources, all cited in [`REFERENCES.md`](./REFERENCES.md):

1. Anthropic's official Claude Code monitoring documentation (`code.claude.com/docs/en/monitoring-usage`).
2. Anthropic's settings documentation (`code.claude.com/docs/en/settings`).
3. Anthropic's reference monitoring repo (`github.com/anthropics/claude-code-monitoring-guide`).
4. A real Cowork admin-console screenshot from the operating org (a Scinote-branded console), 2026-06-01.

Every architectural claim in this document traces to one of those four sources, our prior single-user `command-centre` build, or an explicitly-marked open decision.

The reviewer (see [`REVIEW_BRIEF.md`](./REVIEW_BRIEF.md)) is expected to check that the architecture is consistent with the cited sources, and to flag anywhere this document outpaces its evidence.
