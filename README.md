# claude-fleet-observability

**Status: Design stage. No code yet. This repo holds the design for review before any build begins.**

An enterprise observability + governance plane for Anthropic Claude products across an org's developer fleet — Claude Code (CLI / VS Code / SDK) and Claude Desktop (Cowork). One Docker Compose stack, one OTLP endpoint, one dashboard, one skill-governance pipeline — covering every member of an organization's Claude usage.

## What's in this repo

| Document | Purpose |
|---|---|
| [`DESIGN.md`](./DESIGN.md) | The comprehensive design. **Start here.** Architecture, data flow, schema, identity, skills, branding, deployment, milestones. |
| [`REFERENCES.md`](./REFERENCES.md) | Verbatim quotes + links to the source-of-truth Anthropic documentation that grounds every claim in DESIGN.md. |

## TL;DR for skimmers

- **Observes:** Claude Code (CLI / VSCode / SDK / Cowork — they all emit the same OTEL schema)
- **How data arrives:** OTLP (HTTP+JSON or gRPC) from Anthropic's official telemetry pipeline. No proprietary agent on the data path.
- **Identity model:** No multi-tenancy. Single org, every event tagged with user/team via OTEL resource attributes. Filter at query time.
- **Skill governance:** draft → review → approved lifecycle; approved skills bundled into the deployment image and reconciled onto user machines.
- **Auth:** OIDC for the dashboard. OTLP bearer token for ingest. No new auth surface to maintain.
- **Foundation:** Anthropic's reference compose ([`anthropics/claude-code-monitoring-guide`](https://github.com/anthropics/claude-code-monitoring-guide)) provides OTLP receiver + Prometheus + Grafana. We add ClickHouse for events, Tempo for traces, our FastAPI backend, OIDC, branding, governance.
- **Scope target:** v1 supports ≤500 users in one org; multi-org / SaaS deployment is explicitly out of scope.

## Lineage

This design is the enterprise evolution of `command-centre` (private repo) — a single-user version that ships today. The personal version validated the panel UX, ingest patterns, and gate model. This repo's design promotes those to multi-user with the platform constraints Anthropic actually documents.

## What this repo is NOT

- It is not code. There are no scripts, no Dockerfiles, no implementations. Only design.
- It is not a multi-tenant SaaS product. Single-org deployment per stack.
- It is not a fork of `anthropics/claude-code-monitoring-guide`. That repo's compose is referenced and extended, not vendored.
- It is not a replacement for Anthropic's own admin console — it consumes data Anthropic exposes, it does not duplicate Anthropic's billing or org-management surfaces.

## Enable distributed tracing (optional, M10)

Tracing is disabled by default — the base stack omits the Tempo container and the collector ships no traces pipeline. To turn it on:

1. In `.env`, set `CFO_TRACES_ENABLED=true`. (Optional override: `CFO_TEMPO_URL=http://tempo:3200`.)
2. Re-run the installer with the Tempo profile: `./install.sh --profile with-tempo --admin-email you@example.com`. The generator layers `compose.with-tempo.yaml` (Tempo container + collector traces overlay) onto the base compose, and mounts `tempo/tempo.yaml` (30d retention per DESIGN §4).
3. Browse `/dashboard/whats-slow` — a server-rendered HTML view of the slowest `claude_code.interaction` spans Tempo has seen.

Spans only flow when Claude Code clients are running with `CLAUDE_CODE_ENHANCED_TELEMETRY_BETA=1` (REFERENCES §1). Without that env var on the client, the panel is permanently empty — that's expected, not a bug. `OTEL_LOG_TOOL_CONTENT=1` is also gated by the same beta flag.
