# Reporting

If you find a defect that could expose data or compromise an installation,
please report it privately to `security@example.com` (placeholder — replace
with the real address before publishing). Include reproduction steps and the
commit SHA you tested against. You will receive an acknowledgement within
five business days.

Please do not file public issues for defects with disclosure implications;
use the contact above instead.

## Supported versions

| Version | Status |
| --- | --- |
| `main` | Active development; defects fixed in the next release. |
| latest tagged release | Patched. |
| older tags | Not patched — please upgrade. |

## Disclosure summary

claude-fleet-observability is single-org, single-tenant. The design trust
boundary is the OIDC identity provider for dashboard users.

The shipped Caddy config serves the dashboard on plain HTTP at
`CFO_HOST_HTTP_PORT` (default `7780`) — production deployments must front
Caddy with a TLS-terminating proxy or enable TLS in the Caddyfile.

The OTLP ingest path (`/v1/*`) is currently **unauthenticated** in the
default deployment — it is documented as bearer-token gated in DESIGN
but no auth extension is wired into the collector receiver yet. Until
that gap is closed, operators must restrict the host port to a trusted
network (corporate VPN, internal-only firewall rule) and treat the OTLP
endpoint as private. See `docs/SECURITY.md` for the operational threat
model and tracking issues.
