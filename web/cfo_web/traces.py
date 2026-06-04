"""Tempo client — M10 read-path for the /dashboard/whats-slow view.

`query_slow_interactions(tempo_url, limit=20)` hits Tempo's GET /api/search
filtered to root span name `claude_code.interaction` (DESIGN §4), returns a
list of normalised rows sorted by duration descending.

Connection errors (Tempo container not up) return `[]` so a flipped-on
CFO_TRACES_ENABLED with no with-tempo profile degrades to an empty panel
instead of a 500. Non-2xx HTTP raises — that's a misconfiguration worth
surfacing.
"""

from __future__ import annotations

import httpx


def query_slow_interactions(tempo_url: str, limit: int = 20) -> list[dict]:
    params = {
        # Tempo's tag-search syntax: tags=<key>=<value>. Filter to the §4 root
        # span name so the "what's slow?" view only ever shows interactions
        # (not raw llm_request / tool / hook child spans).
        "tags": "name=claude_code.interaction",
        "limit": str(limit),
    }
    try:
        resp = httpx.get(
            f"{tempo_url.rstrip('/')}/api/search", params=params, timeout=5.0
        )
    except httpx.ConnectError:
        return []
    resp.raise_for_status()
    body = resp.json()
    traces = body.get("traces") or []
    rows = [
        {
            "trace_id": t.get("traceID", ""),
            "root_service_name": t.get("rootServiceName", ""),
            "root_span_name": t.get("rootTraceName", ""),
            "duration_ms": int(t.get("durationMs", 0)),
        }
        for t in traces
    ]
    rows.sort(key=lambda r: r["duration_ms"], reverse=True)
    return rows
