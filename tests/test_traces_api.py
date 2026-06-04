"""M10 step 6 — `/api/traces/slow` router.

Returns 404 when CFO_TRACES_ENABLED is unset or != "true" (endpoint is
invisible, not 401/403 — so an unenabled cluster looks identical to a
deploy without the route). Returns 200 + parsed Tempo result otherwise.
Reads CFO_TEMPO_URL (default `http://tempo:3200`). Propagates ?limit=.
"""

from __future__ import annotations

from importlib import reload

import httpx
import pytest
import respx
from fastapi import FastAPI
from fastapi.testclient import TestClient


@pytest.fixture
def app_with_traces(monkeypatch) -> FastAPI:
    """Fresh FastAPI app with only the traces router mounted. Avoids the full
    cfo_web.app import (which boots OIDC + bunch of unrelated routers)."""
    monkeypatch.setenv("CFO_TRACES_ENABLED", "true")
    monkeypatch.setenv("CFO_TEMPO_URL", "http://tempo.test:3200")
    # Reload the module so the @router-decorator evaluators re-read the env if
    # any module-level capture happens.
    import cfo_web.traces_api as ta

    reload(ta)
    app = FastAPI()
    app.include_router(ta.router)
    return app


def _traces_payload(durations: list[int]) -> dict:
    return {
        "traces": [
            {
                "traceID": f"t{i}",
                "rootServiceName": "claude-code",
                "rootTraceName": "claude_code.interaction",
                "durationMs": d,
            }
            for i, d in enumerate(durations)
        ]
    }


def test_returns_404_when_flag_unset(monkeypatch) -> None:
    monkeypatch.delenv("CFO_TRACES_ENABLED", raising=False)
    import cfo_web.traces_api as ta

    reload(ta)
    app = FastAPI()
    app.include_router(ta.router)
    client = TestClient(app)
    r = client.get("/api/traces/slow")
    assert r.status_code == 404, (
        f"endpoint must be invisible (404 not 401/403) when the flag is unset; "
        f"got {r.status_code} body={r.text!r}"
    )


def test_returns_404_when_flag_is_false(monkeypatch) -> None:
    monkeypatch.setenv("CFO_TRACES_ENABLED", "false")
    import cfo_web.traces_api as ta

    reload(ta)
    app = FastAPI()
    app.include_router(ta.router)
    client = TestClient(app)
    assert client.get("/api/traces/slow").status_code == 404


@respx.mock
def test_returns_200_with_parsed_traces_when_enabled(app_with_traces) -> None:
    respx.get("http://tempo.test:3200/api/search").mock(
        return_value=httpx.Response(200, json=_traces_payload([100, 900, 300]))
    )
    client = TestClient(app_with_traces)
    r = client.get("/api/traces/slow")
    assert r.status_code == 200, r.text
    body = r.json()
    assert isinstance(body, dict)
    assert "rows" in body
    # Sorted desc by duration_ms
    assert [row["duration_ms"] for row in body["rows"]] == [900, 300, 100]


@respx.mock
def test_propagates_limit_param(app_with_traces) -> None:
    route = respx.get("http://tempo.test:3200/api/search").mock(
        return_value=httpx.Response(200, json={"traces": []})
    )
    TestClient(app_with_traces).get("/api/traces/slow?limit=5")
    assert route.calls[-1].request.url.params.get("limit") == "5"
