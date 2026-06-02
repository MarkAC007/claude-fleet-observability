"""Structural anti for #51 — OTLP receivers require a bearer token.

This test inspects the collector config (no live container required) and
asserts:

  * the `bearertokenauth` extension is declared,
  * both the gRPC and HTTP OTLP receivers wire that extension as their
    authenticator,
  * the service block loads the extension,
  * compose.yaml threads `CFO_AGENT_TOKEN` into the collector environment.

An end-to-end verification of "unauthenticated /v1/logs returns 401" is
out of scope for unit tests — the e2e suite asserts the rejected path.
"""

from __future__ import annotations

from pathlib import Path

import yaml


REPO = Path(__file__).resolve().parent.parent
COLLECTOR = REPO / "otel-collector" / "config.yaml"
COMPOSE = REPO / "compose.yaml"


def _load(p: Path) -> dict:
    return yaml.safe_load(p.read_text(encoding="utf-8"))


def test_bearertokenauth_extension_declared():
    cfg = _load(COLLECTOR)
    extensions = cfg.get("extensions") or {}
    assert "bearertokenauth" in extensions, (
        "otel-collector/config.yaml must declare a 'bearertokenauth' extension "
        "(GH #51)"
    )
    bta = extensions["bearertokenauth"]
    assert bta.get("scheme", "Bearer") == "Bearer"
    token = str(bta.get("token", ""))
    assert "CFO_AGENT_TOKEN" in token, (
        "bearertokenauth.token must resolve from ${env:CFO_AGENT_TOKEN}; "
        f"got {token!r}"
    )


def test_grpc_and_http_receivers_wire_authenticator():
    cfg = _load(COLLECTOR)
    receivers = cfg.get("receivers") or {}
    otlp = receivers.get("otlp") or {}
    protocols = otlp.get("protocols") or {}
    for proto in ("grpc", "http"):
        block = protocols.get(proto) or {}
        auth = block.get("auth") or {}
        assert auth.get("authenticator") == "bearertokenauth", (
            f"otlp.{proto}.auth.authenticator must be 'bearertokenauth' "
            f"(GH #51); got {auth!r}"
        )


def test_service_loads_bearertokenauth_extension():
    cfg = _load(COLLECTOR)
    svc = cfg.get("service") or {}
    extensions = svc.get("extensions") or []
    assert "bearertokenauth" in extensions, (
        "service.extensions must include 'bearertokenauth' (GH #51); "
        f"got {extensions!r}"
    )


def test_compose_passes_agent_token_to_otel_collector():
    compose = _load(COMPOSE)
    services = compose.get("services") or {}
    otelc = services.get("otel-collector") or {}
    env = otelc.get("environment") or {}
    # compose.yaml environment is a mapping {KEY: VALUE} in this repo.
    assert "CFO_AGENT_TOKEN" in env, (
        "compose.yaml otel-collector.environment must include CFO_AGENT_TOKEN "
        "(GH #51)"
    )
    val = str(env["CFO_AGENT_TOKEN"])
    assert "${CFO_AGENT_TOKEN" in val, (
        f"otel-collector CFO_AGENT_TOKEN must come from host env; got {val!r}"
    )
