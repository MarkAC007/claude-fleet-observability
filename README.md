# claude-fleet-observability

[![tests](https://github.com/MarkAC007/claude-fleet-observability/actions/workflows/tests.yml/badge.svg)](https://github.com/MarkAC007/claude-fleet-observability/actions/workflows/tests.yml)
[![lint](https://github.com/MarkAC007/claude-fleet-observability/actions/workflows/lint.yml/badge.svg)](https://github.com/MarkAC007/claude-fleet-observability/actions/workflows/lint.yml)
[![build-web](https://github.com/MarkAC007/claude-fleet-observability/actions/workflows/build-web.yml/badge.svg)](https://github.com/MarkAC007/claude-fleet-observability/actions/workflows/build-web.yml)
[![security](https://github.com/MarkAC007/claude-fleet-observability/actions/workflows/security.yml/badge.svg)](https://github.com/MarkAC007/claude-fleet-observability/actions/workflows/security.yml)
[![secret-scan](https://github.com/MarkAC007/claude-fleet-observability/actions/workflows/secret-scan.yml/badge.svg)](https://github.com/MarkAC007/claude-fleet-observability/actions/workflows/secret-scan.yml)
[![codeql](https://github.com/MarkAC007/claude-fleet-observability/actions/workflows/codeql.yml/badge.svg)](https://github.com/MarkAC007/claude-fleet-observability/actions/workflows/codeql.yml)
[![license: MIT](https://img.shields.io/badge/license-MIT-blue.svg)](./LICENSE)

**An enterprise observability + governance plane for Anthropic Claude
products across an organization's developer fleet.** One Docker Compose
stack, one OTLP endpoint, one dashboard, one skill-governance pipeline —
covering Claude Code (CLI / VS Code / SDK) and Claude Desktop Cowork for
every member of an organization's Claude usage.

![Dashboard](./docs/screenshots/dashboard.png)

## What it does

* **Observes** all of an org's Claude Code and Cowork usage from the
  OTLP telemetry Anthropic's official pipeline already emits — sessions,
  tokens, tool calls, latencies, edit acceptance, hook activity, errors.
* **Identity** ties every event to a real user via OIDC login on the
  dashboard. No multi-tenancy: one stack, one org, every event tagged
  with `user` / `team`.
* **Skill governance** — a registry where admins approve, deprecate, and
  publish skills; a thin reconciler (`cc-agent`) keeps approved skills
  in sync on every developer machine.
* **Cost visibility** for the prompt-cached + tool-call era of Claude
  API usage, with breakdowns by user, team, and time window.
* **Operational dashboards** — SLO-style health view, plus a
  "what's slow" trace explorer when optional Tempo is enabled.

## Status

Implemented and merged on `main`: milestones M1–M10 plus the M9.1
Postgres persistence rollup and the install.sh bootstrap fix. The stack
runs unattended via `docker compose up -d` and survives container
restarts. This repo is currently **private** and being prepared for
open-source release — see [`CONTRIBUTING`](./docs/CONTRIBUTING.md) for
the contribution shape we will accept once public.

## Quickstart

```bash
git clone git@github.com:MarkAC007/claude-fleet-observability.git
cd claude-fleet-observability
cp .env.example .env
$EDITOR .env                # set ORG_*, OIDC_*, CFO_PUBLIC_BASE_URL, bootstrap admin
./install.sh --profile minimal --admin-email admin@local
```

`install.sh` will:

1. Validate `.env` (required keys present, OIDC discovery reachable,
   brand assets exist, bootstrap password changed from the default).
2. Build and bring the stack up.
3. Mint a one-time bootstrap code, POST it to
   `/api/admin/bootstrap`, and print integration strings for the OTLP
   endpoint, the per-OS `managed-settings.json`, and the Cowork config
   blob.

Open `http://<your-host>:7780/` and log in.

![Login page](./docs/screenshots/login.png)

### Default credentials (DEV ONLY)

The default `.env.example` ships with two local-development identities
that you **must** change before any production-ish use:

| Path | Credentials | Notes |
| --- | --- | --- |
| Local form login | `admin@local` / `cfo-admin-dev` | DEV-ONLY. `install.sh validate` refuses to start with the literal default. Change `CFO_BOOTSTRAP_ADMIN_PASSWORD` first. |
| SSO via mock-oidc | `alice@example.com` (passwordless) | Swap by setting `CFO_OIDC_ISSUER_URL` to a real provider. |

For the SOC2 / GDPR hardening checklist, see
[`docs/SECURITY.md`](./docs/SECURITY.md).

## Architecture

```mermaid
flowchart LR
    subgraph clients[Claude Code clients]
        cli[CLI / VS Code / SDK]
        cowork[Claude Desktop Cowork]
        agent[cc-agent]
    end

    subgraph host[Docker Compose host]
        caddy[Caddy<br/>ingress]
        web[FastAPI web]
        oidc[mock-oidc<br/>swappable]
        collector[OTel Collector]
        ch[(ClickHouse<br/>events)]
        prom[(Prometheus<br/>metrics)]
        pg[(Postgres<br/>users + governance)]
        tempo[(Tempo<br/>traces — optional)]
    end

    browser[Browser]

    cli & cowork & agent -->|HTTPS| caddy
    browser -->|HTTPS| caddy

    caddy -->|/v1/*| collector
    caddy -->|/, /api| web
    caddy -->|/oidc| oidc

    collector --> ch
    collector --> prom
    collector -. traces .-> tempo

    web --> pg
    web --> ch
    web --> prom
    web -. traces .-> tempo
    web --> oidc
```

Deeper operational architecture lives in
[`docs/ARCHITECTURE.md`](./docs/ARCHITECTURE.md); the original design
rationale (why ClickHouse vs. Postgres for events, identity model,
governance shape) lives in [`DESIGN.md`](./DESIGN.md) and the verbatim
upstream-source citations live in [`REFERENCES.md`](./REFERENCES.md).

## Capabilities

| Capability | What you get |
| --- | --- |
| OTLP ingest | HTTP+JSON or gRPC, Anthropic's reference receiver pipeline, idempotent. |
| User / team dashboards | Sessions, tokens, tool calls, latency, edit acceptance, hook activity. Filter by range / team / user. |
| OIDC login | Caddy ForwardAuth → OIDC discovery → session cookie. Swap mock-oidc for any compliant provider via `CFO_OIDC_ISSUER_URL`. |
| Admin console | User management, role grants, brand override, telemetry settings, audit log with CSV / JSON export. |
| Skill governance | Draft → review → approved → deprecated lifecycle. Admins curate; `cc-agent` reconciles. |
| Cost visibility | Dollar cost surfaced per session / user / team / window from `claude_code_cost_usage_USD_total`. |
| Distributed tracing | Optional via `--profile with-tempo` plus client-side `CLAUDE_CODE_ENHANCED_TELEMETRY_BETA=1`. |
| Per-org branding | Env-driven theme with optional admin-UI override, login-page branding. |
| Audit log | Every admin action persisted to Postgres `audit_log`. No DELETE endpoint. CSV / JSON export with formula-injection guard. |
| Backup / restore | `pg_dump` Postgres + ClickHouse snapshot; restore is documented in `docs/ADMIN.md`. |

## Configuration

`.env.example` is the canonical reference for every configurable knob.
The values you almost always change:

| Variable | Purpose |
| --- | --- |
| `CFO_HOST_HTTP_PORT` | Host port Caddy listens on (default `7780`). |
| `CFO_PUBLIC_BASE_URL` | Browser-and-server-reachable origin of the dashboard. |
| `CFO_OIDC_ISSUER_URL` | OIDC discovery base. Default derives from `CFO_PUBLIC_BASE_URL` and uses `mock-oidc`. |
| `CFO_BOOTSTRAP_ADMIN_EMAIL` / `CFO_BOOTSTRAP_ADMIN_PASSWORD` | Local-form fallback while OIDC is being set up. DEV ONLY — `install.sh validate` refuses the literal default. |
| `ORG_NAME`, `ORG_LOGO_URL`, `ORG_PRIMARY`, etc. | Per-org branding. |
| `CFO_TRACES_ENABLED` | Toggles the optional Tempo stack (`--profile with-tempo`). |

The full list with semantics is in `.env.example`. The admin guide
([`docs/ADMIN.md`](./docs/ADMIN.md)) explains the at-rest encryption
(LUKS) recipe, retention windows, redaction, backup and the `doctor.py`
self-check.

## Production deploy

The mock-oidc service is suitable only for local development. For a
real deployment:

1. **Identity.** Set `CFO_OIDC_ISSUER_URL` to your provider's discovery
   base (Authentik, Keycloak, Okta, Azure AD / Entra ID, Google
   Workspace, or any compliant provider). Configure `CFO_OIDC_CLIENT_ID`
   and `CFO_OIDC_CLIENT_SECRET`.
2. **Distributed tracing (optional).** Set `CFO_TRACES_ENABLED=true` and
   run `./install.sh --profile with-tempo --admin-email …`. Spans only
   flow when Claude Code clients run with
   `CLAUDE_CODE_ENHANCED_TELEMETRY_BETA=1` (see `REFERENCES.md` §1). The
   slowest spans are exposed at `/dashboard/whats-slow` once Tempo has
   seen at least one span.
3. **Production hardening checklist** (see
   [`docs/SECURITY.md`](./docs/SECURITY.md) for the full list):
    * Change `CFO_SESSION_SECRET` in `.env` to a 32-byte random value
      (`openssl rand -hex 32`).
    * Change `CFO_AGENT_TOKEN` in `.env` away from any pre-shared
      default.
    * Change `CFO_BOOTSTRAP_ADMIN_PASSWORD` — `install.sh validate`
      enforces this.
    * Rotate `POSTGRES_PASSWORD` and `CLICKHOUSE_PASSWORD` away from
      `cfo`.
    * The shipped Caddyfile has `auto_https off` and serves plain HTTP.
      Either edit the Caddyfile to enable TLS (delete `auto_https off`
      and add a TLS-bound site block) or front Caddy with a separate
      TLS-terminating reverse proxy.
    * Restrict the host port to your internal network — the OTLP ingest
      path (`/v1/*`) does NOT currently enforce `CFO_AGENT_TOKEN`, so
      treat it as a private endpoint until the collector auth extension
      lands.

## Contributing

Contributions go through the PDCA workflow described in
[`docs/CONTRIBUTING.md`](./docs/CONTRIBUTING.md). The structural anti
tests under `tests/test_*_antis.py` and `tests/test_workflows_valid.py`
gate every PR.

If you find a defect with disclosure implications, follow
[`SECURITY.md`](./SECURITY.md) — please do not file a public issue.

## License

[MIT](./LICENSE) — Copyright (c) 2026 Mark Almeida-Cardy.

## Reference material

* [`DESIGN.md`](./DESIGN.md) — full design, architecture rationale,
  schema, identity model, skills, branding, deployment, milestones.
* [`docs/ARCHITECTURE.md`](./docs/ARCHITECTURE.md) — operational view.
* [`docs/ADMIN.md`](./docs/ADMIN.md) — install, run, harden, back up,
  troubleshoot.
* [`docs/USER.md`](./docs/USER.md) — end-developer guide.
* [`docs/CONTRIBUTING.md`](./docs/CONTRIBUTING.md) — how to contribute.
* [`docs/SECURITY.md`](./docs/SECURITY.md) — operational threat model.
* [`REFERENCES.md`](./REFERENCES.md) — verbatim upstream-doc citations.
