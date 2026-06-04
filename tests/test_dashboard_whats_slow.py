"""M10 step 7 — `/dashboard/whats-slow` HTML view + traces router wired
into the full cfo_web.app FastAPI application.

The view is server-rendered HTML (login-page pattern; SPA build is broken
per M9 followup). 404 when CFO_TRACES_ENABLED is unset; 200 + an HTML
<table> with one <tr> per Tempo trace when enabled.
"""

from __future__ import annotations

from importlib import reload

import httpx
import pytest
import respx
from fastapi.testclient import TestClient


def _reload_app(monkeypatch, *, traces_enabled: bool):
    """Reload cfo_web.app fresh so the @router-decorator surface re-evaluates
    against the per-test env. Required because app.py registers routes at
    import time. PR for GH #29 made the traces routes conditional on
    `CFO_TRACES_ENABLED`, so the flag MUST be set/unset before the reload —
    flipping it post-reload no longer takes effect."""
    monkeypatch.setenv("CFO_SESSION_SECRET", "test-secret")
    monkeypatch.delenv("CFO_DB_DSN", raising=False)
    monkeypatch.setenv("CFO_OIDC_ISSUER_URL", "http://issuer.test")
    monkeypatch.setenv("CFO_OIDC_CLIENT_ID", "test")
    monkeypatch.setenv("CFO_OIDC_CLIENT_SECRET", "test")
    monkeypatch.setenv("CFO_OIDC_REDIRECT_URI", "http://test/cb")
    if traces_enabled:
        monkeypatch.setenv("CFO_TRACES_ENABLED", "true")
    else:
        monkeypatch.delenv("CFO_TRACES_ENABLED", raising=False)
    import cfo_web.traces_api

    reload(cfo_web.traces_api)
    import cfo_web.app as appmod

    reload(appmod)
    return appmod


@pytest.fixture
def app_module(monkeypatch):
    """Default app module fixture — traces DISABLED. Tests that need the
    routes registered should use `_reload_app(monkeypatch, traces_enabled=True)`
    directly instead of this fixture."""
    return _reload_app(monkeypatch, traces_enabled=False)


def test_api_traces_slow_routed_via_full_app(monkeypatch) -> None:
    app_module = _reload_app(monkeypatch, traces_enabled=True)
    monkeypatch.setenv("CFO_TEMPO_URL", "http://tempo.test:3200")
    with respx.mock:
        respx.get("http://tempo.test:3200/api/search").mock(
            return_value=httpx.Response(
                200,
                json={
                    "traces": [
                        {
                            "traceID": "live123",
                            "rootServiceName": "claude-code",
                            "rootTraceName": "claude_code.interaction",
                            "durationMs": 1234,
                        }
                    ]
                },
            )
        )
        client = TestClient(app_module.app)
        r = client.get("/api/traces/slow")
    assert r.status_code == 200, r.text
    assert r.json()["rows"][0]["trace_id"] == "live123"


def test_api_traces_slow_404_when_disabled(app_module, monkeypatch) -> None:
    monkeypatch.delenv("CFO_TRACES_ENABLED", raising=False)
    client = TestClient(app_module.app)
    assert client.get("/api/traces/slow").status_code == 404


def test_dashboard_whats_slow_404_when_disabled(app_module, monkeypatch) -> None:
    monkeypatch.delenv("CFO_TRACES_ENABLED", raising=False)
    client = TestClient(app_module.app)
    r = client.get("/dashboard/whats-slow")
    assert r.status_code == 404, r.text


def test_openapi_omits_traces_paths_when_disabled(monkeypatch) -> None:
    """GH #29: /openapi.json must NOT advertise /api/traces/slow or
    /dashboard/whats-slow when CFO_TRACES_ENABLED is unset. Earlier these
    appeared in the schema even though every direct call 404'd, which
    confused API consumers who saw a documented endpoint that never
    worked."""
    app_module = _reload_app(monkeypatch, traces_enabled=False)
    client = TestClient(app_module.app)
    paths = client.get("/openapi.json").json()["paths"]
    assert "/api/traces/slow" not in paths
    assert "/dashboard/whats-slow" not in paths


def test_openapi_includes_traces_paths_when_enabled(monkeypatch) -> None:
    """Symmetric: when traces are enabled, the routes DO appear in the
    schema so the docs match the live API."""
    app_module = _reload_app(monkeypatch, traces_enabled=True)
    client = TestClient(app_module.app)
    paths = client.get("/openapi.json").json()["paths"]
    assert "/api/traces/slow" in paths
    assert "/dashboard/whats-slow" in paths


def test_dashboard_whats_slow_renders_table_when_enabled(monkeypatch) -> None:
    app_module = _reload_app(monkeypatch, traces_enabled=True)
    monkeypatch.setenv("CFO_TEMPO_URL", "http://tempo.test:3200")
    with respx.mock:
        respx.get("http://tempo.test:3200/api/search").mock(
            return_value=httpx.Response(
                200,
                json={
                    "traces": [
                        {
                            "traceID": "row-a",
                            "rootServiceName": "claude-code",
                            "rootTraceName": "claude_code.interaction",
                            "durationMs": 1500,
                        },
                        {
                            "traceID": "row-b",
                            "rootServiceName": "claude-code",
                            "rootTraceName": "claude_code.interaction",
                            "durationMs": 250,
                        },
                    ]
                },
            )
        )
        client = TestClient(app_module.app)
        r = client.get("/dashboard/whats-slow")
    assert r.status_code == 200, r.text
    assert "text/html" in r.headers.get("content-type", "")
    body = r.text
    # Each Tempo row renders as a <tr>. Header row + 2 data rows -> >=2 <tr>.
    assert body.count("<tr") >= 2, f"missing per-trace rows; body={body[:400]!r}"
    # Sorted desc — fastest trace_id appears AFTER the slowest in HTML.
    assert body.index("row-a") < body.index("row-b"), (
        "rows must render sorted by duration desc; body order wrong"
    )


def test_dashboard_whats_slow_html_escapes_tempo_strings(monkeypatch) -> None:
    """Tempo string fields flow into HTML — must be escaped. Use a span name
    with HTML-sensitive characters and assert the literal `<script>` does
    not appear in the response body."""
    app_module = _reload_app(monkeypatch, traces_enabled=True)
    monkeypatch.setenv("CFO_TEMPO_URL", "http://tempo.test:3200")
    with respx.mock:
        respx.get("http://tempo.test:3200/api/search").mock(
            return_value=httpx.Response(
                200,
                json={
                    "traces": [
                        {
                            "traceID": "<script>alert(1)</script>",
                            "rootServiceName": "claude-code",
                            "rootTraceName": "claude_code.interaction",
                            "durationMs": 1,
                        }
                    ]
                },
            )
        )
        client = TestClient(app_module.app)
        r = client.get("/dashboard/whats-slow")
    assert r.status_code == 200
    assert "<script>alert(1)</script>" not in r.text, (
        "untrusted Tempo strings must be HTML-escaped in the rendered table"
    )
