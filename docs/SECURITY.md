# Operational threat model

This is the deployment-side companion to the repo-root
[`SECURITY.md`](../SECURITY.md). The root file tells you how to report a
defect privately; this file tells operators which surfaces matter and how
the stack expects to be configured.

## Trust boundaries

claude-fleet-observability is **single-org, single-tenant**. The trust
boundaries are:

| Surface | Trust mechanism | Status |
| --- | --- | --- |
| Dashboard browser session | OIDC identity provider (Authentik, Keycloak, Okta, Azure AD, Google Workspace, or any compliant provider). Cookies are HTTPOnly + SameSite=Lax. | Implemented. |
| OTLP ingest (`/v1/logs`, `/v1/metrics`, `/v1/traces`) | Designed to be gated by a static bearer token (`CFO_AGENT_TOKEN`). **Not yet enforced** by the OTel collector receiver — operators must restrict the host port to a trusted network until the auth extension lands. | Design only; gap tracked separately. |
| Admin-only routes (`/admin/*`, `/api/admin/*`) | OIDC session + admin role bit on the user row. | Implemented. |
| cc-agent control plane | Per-machine token issued from the admin UI, scoped to the machine's ID. | Implemented. |
| Internal Docker network | All inter-service traffic (Postgres, ClickHouse, Tempo, mock-oidc, web, Caddy) is trusted plaintext. The network is not exposed off-host. | Implemented. |

The single exposed host port (`CFO_HOST_HTTP_PORT`, default `7780`) is
served **plain HTTP** by the shipped Caddyfile (`auto_https off`). For
any production-ish use, front Caddy with a TLS-terminating proxy OR
edit the Caddyfile to enable `auto_https`, provision a managed-TLS site
block, and remove `auto_https off`.

## Configuration hardening checklist

Before any production-ish use:

- [ ] Change `CFO_SESSION_SECRET` from any pre-shared default to a
      32-byte random string (`openssl rand -hex 32`).
- [ ] Change `CFO_AGENT_TOKEN` from any pre-shared default. Rotate
      whenever an agent is decommissioned.
- [ ] Change `CFO_BOOTSTRAP_ADMIN_PASSWORD` away from
      `cfo-admin-dev` — `install.sh validate` refuses to start with the
      literal default in env.
- [ ] Rotate `POSTGRES_PASSWORD` and `CLICKHOUSE_PASSWORD` away from
      `cfo` and update the matching values in `.env`.
- [ ] Replace the mock-oidc service with a real OIDC provider by setting
      `CFO_OIDC_ISSUER_URL` to the provider's discovery base.
- [ ] Front the Caddy listener with a real TLS certificate. The shipped
      Caddyfile has `auto_https off`; either delete that directive and
      add a TLS-bound site block (Caddy then provisions Let's Encrypt
      when the host is publicly reachable), or terminate TLS at a
      separate reverse proxy in front of Caddy.
- [ ] Restrict the host port to your internal network / corporate VPN.
      Treat this as load-bearing for now: the OTLP ingest path
      `/v1/*` is **not yet enforcing the bearer token** documented in
      DESIGN — any reachable client can post telemetry into ClickHouse.

## Data classification

Stored data, by store:

| Store | Contents | Retention |
| --- | --- | --- |
| ClickHouse | Telemetry events (sessions, tool calls, tokens, errors). Includes user identifiers (email, account UUID, team). Does NOT include code content unless `OTEL_LOG_TOOL_CONTENT=1` is opted into client-side. | Configurable, default 90 days. |
| Prometheus | Aggregated metrics (counts, sums, histograms). Keyed by user/team labels. No raw content. | 15 days. |
| Postgres | Users, brand, agent tokens, audit log, approved-skills registry. The system of record for identity and governance state. | Indefinite. |
| Tempo (optional, M10) | Distributed traces of interactions. Includes span attributes. May include tool-content under the same beta flag. | 30 days. |

## Disclosure summary

If you find a defect that could expose any of the above data outside the
trust boundary, follow the private-reporting flow in
[`SECURITY.md`](../SECURITY.md). Please do not file public issues for
disclosure-sensitive findings.
