"""M10 step 5 — `cfo_web/traces.py` Tempo client.

`query_slow_interactions(tempo_url, limit=20)` calls Tempo's
GET /api/search filtered to root span name `claude_code.interaction`,
returns a list of {trace_id, root_service_name, root_span_name, duration_ms}
sorted by duration descending.

Connect-error (Tempo down) gracefully returns [] so the "Enable tracing"
README path doesn't 500 the dashboard. Non-2xx HTTP raises so misconfig is
loud at request time.
"""

from __future__ import annotations

import httpx
import pytest
import respx

from cfo_web.traces import query_slow_interactions


TEMPO_URL = "http://tempo.test:3200"


def _search_payload(rows: list[dict]) -> dict:
    """Tempo /api/search response shape: {"traces": [...]}."""
    return {"traces": rows}


@respx.mock
def test_query_returns_parsed_list_sorted_by_duration_desc() -> None:
    rows = [
        {
            "traceID": "abc123",
            "rootServiceName": "claude-code",
            "rootTraceName": "claude_code.interaction",
            "durationMs": 500,
        },
        {
            "traceID": "def456",
            "rootServiceName": "claude-code",
            "rootTraceName": "claude_code.interaction",
            "durationMs": 1500,
        },
    ]
    route = respx.get(f"{TEMPO_URL}/api/search").mock(
        return_value=httpx.Response(200, json=_search_payload(rows))
    )

    result = query_slow_interactions(TEMPO_URL, limit=20)

    assert route.called, "client must hit GET /api/search"
    call = route.calls[-1]
    # Filter on root span name == claude_code.interaction
    qs = call.request.url.params
    # Tempo's tag syntax: tags=name=claude_code.interaction
    assert "claude_code.interaction" in qs.get("tags", ""), (
        f"client must filter on root span name; got tags={qs.get('tags')!r}"
    )
    assert qs.get("limit") == "20"
    # Result sorted desc by duration_ms
    assert [r["duration_ms"] for r in result] == [1500, 500]
    # Shape
    fastest = result[-1]
    assert fastest["trace_id"] == "abc123"
    assert fastest["root_service_name"] == "claude-code"
    assert fastest["root_span_name"] == "claude_code.interaction"


@respx.mock
def test_query_empty_traces_returns_empty_list() -> None:
    respx.get(f"{TEMPO_URL}/api/search").mock(
        return_value=httpx.Response(200, json={"traces": []})
    )
    assert query_slow_interactions(TEMPO_URL) == []


@respx.mock
def test_query_missing_traces_key_returns_empty_list() -> None:
    """Tempo returns no `traces` key when zero matches; client tolerates it."""
    respx.get(f"{TEMPO_URL}/api/search").mock(
        return_value=httpx.Response(200, json={})
    )
    assert query_slow_interactions(TEMPO_URL) == []


@respx.mock
def test_query_connect_error_returns_empty_list() -> None:
    """Tempo down (with-tempo profile not up) -> view renders empty, not 500."""
    respx.get(f"{TEMPO_URL}/api/search").mock(
        side_effect=httpx.ConnectError("connection refused")
    )
    assert query_slow_interactions(TEMPO_URL) == []


@respx.mock
def test_query_non_2xx_raises() -> None:
    """Misconfigured Tempo (4xx/5xx) should be loud at request time so the
    operator notices instead of seeing a silently empty panel."""
    respx.get(f"{TEMPO_URL}/api/search").mock(
        return_value=httpx.Response(500, text="internal error")
    )
    with pytest.raises(httpx.HTTPStatusError):
        query_slow_interactions(TEMPO_URL)


@respx.mock
def test_query_propagates_limit_parameter() -> None:
    route = respx.get(f"{TEMPO_URL}/api/search").mock(
        return_value=httpx.Response(200, json={"traces": []})
    )
    query_slow_interactions(TEMPO_URL, limit=5)
    qs = route.calls[-1].request.url.params
    assert qs.get("limit") == "5"
