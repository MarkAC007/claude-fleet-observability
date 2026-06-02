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

claude-fleet-observability is single-org, single-tenant. The trust boundary
is the OIDC identity provider for dashboard users and the bearer token for
OTLP ingest. Anything inside the Docker Compose stack is trusted; the
public surface is the dashboard's Caddy ingress (HTTPS) and the OTLP
receiver (HTTPS + bearer token). See `docs/SECURITY.md` for the operational
threat model.
