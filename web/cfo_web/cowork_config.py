"""M4 Cowork OTLP copy-paste strings.

Renders the four strings the Anthropic admin pastes into the Cowork →
Monitoring section of the Anthropic admin console (REFERENCES §4):

  - endpoint        : OTLP destination URL (from telemetry_settings)
  - protocol        : grpc / http/json / http/protobuf
  - headers         : `Authorization=Bearer …`
  - resource_attributes: `deployment.environment=prod`

DESIGN §4 / §6 hard constraint: `team` is INTENTIONALLY OMITTED — the
Cowork events arrive without a per-user team attribute, and the team is
resolved from the Postgres users.team join at query time. Tacking `team=`
onto this string would lie about the surface and silently regress §4.
"""

from __future__ import annotations

from cfo_web.settings_store import TelemetrySettings

# v1: single fixed attribute. Future versions may add more (e.g. service.name)
# but `team` must never appear here.
_BASE_RESOURCE_ATTRS = "deployment.environment=prod"


def render(settings: TelemetrySettings) -> dict[str, str]:
    return {
        "endpoint": settings.otlp_endpoint,
        "protocol": settings.otlp_protocol,
        "headers": settings.otlp_headers,
        "resource_attributes": _BASE_RESOURCE_ATTRS,
    }
