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

The OTLP ingest path (`/v1/*`) is gated by the `CFO_AGENT_TOKEN` shared
bearer via the collector's `bearertokenauth` extension. Clients send
`Authorization: Bearer ${CFO_AGENT_TOKEN}` on every POST; the receiver
rejects requests with a missing or mismatched token. Operators should
still restrict the host port to a trusted network as defense in depth.
See `docs/SECURITY.md` for the operational threat model.
