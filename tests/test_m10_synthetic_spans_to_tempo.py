"""M10 step 10 — synthetic-spans → collector → Tempo → /api/traces/slow.

Marker-gated (`@pytest.mark.integration`) — skipped under default
`-m 'not integration'`. Runs only when the stack is up with
--profile with-tempo AND CFO_TRACES_ENABLED=true. The body POSTs the
synthetic-spans fixture as OTLP/HTTP traces to the collector, waits for
Tempo to ingest, then asserts /api/traces/slow returns at least one row
whose root_span_name == "claude_code.interaction".

The unit-level shape (fixture validity, sort ordering, env gating) is
exhaustively covered by:
  * tests/test_synthetic_spans_fixture.py
  * tests/test_traces_client.py
  * tests/test_traces_api.py
  * tests/test_dashboard_whats_slow.py

This test is the live-stack stitch confirming all of those wire together
end-to-end. Run with:
    pytest -m integration tests/test_m10_synthetic_spans_to_tempo.py
after `./install.sh --profile with-tempo --admin-email you@example.com`.
"""

from __future__ import annotations

import json
import time
import urllib.error
import urllib.request
from pathlib import Path

import pytest


REPO_ROOT = Path(__file__).resolve().parent.parent
FIXTURE = REPO_ROOT / "tests" / "fixtures" / "synthetic_spans.json"

pytestmark = pytest.mark.integration


def _fixture_to_otlp_traces(payload: dict) -> dict:
    """Convert the §4 fixture (json file) into an OTLP/HTTP traces export body
    that the collector's OTLP receiver accepts."""
    trace_id = payload["trace_id"]
    otlp_spans = []
    for s in payload["spans"]:
        otlp_spans.append(
            {
                "traceId": trace_id,
                "spanId": s["span_id"],
                "parentSpanId": s.get("parent_span_id") or "",
                "name": s["name"],
                "kind": 1,  # INTERNAL — collector tolerates int or string here
                "startTimeUnixNano": str(s["start_unix_nano"]),
                "endTimeUnixNano": str(s["end_unix_nano"]),
                "attributes": [
                    {"key": k, "value": {"stringValue": str(v)}}
                    for k, v in s["attributes"].items()
                ],
            }
        )
    return {
        "resourceSpans": [
            {
                "resource": {
                    "attributes": [
                        {"key": "service.name", "value": {"stringValue": "claude-code"}}
                    ]
                },
                "scopeSpans": [{"spans": otlp_spans}],
            }
        ]
    }


def _post_otlp(url: str, body: dict) -> None:
    import os as _os

    token = _os.environ.get("CFO_AGENT_TOKEN", "dev-agent-token-change-me")
    req = urllib.request.Request(
        url,
        data=json.dumps(body).encode("utf-8"),
        headers={
            "Content-Type": "application/json",
            # GH #51: OTLP receivers require a bearer token.
            "Authorization": f"Bearer {token}",
        },
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=10) as resp:
        assert resp.status in (200, 202), f"OTLP POST returned {resp.status}"


def _get_json(url: str) -> dict:
    with urllib.request.urlopen(url, timeout=10) as resp:
        return json.loads(resp.read().decode("utf-8"))


def test_synthetic_spans_reach_tempo_and_surface_in_view() -> None:
    """OTLP/HTTP into the collector — wait for ingest — assert the slow view
    returns the synthetic claude_code.interaction trace."""
    payload = json.loads(FIXTURE.read_text())
    otlp_body = _fixture_to_otlp_traces(payload)

    # Collector OTLP/HTTP receiver fronted by Caddy at /v1/traces.
    _post_otlp("http://localhost:7780/v1/traces", otlp_body)

    # Tempo ingester flushes on trace_idle_period (10s); poll up to 30s.
    deadline = time.time() + 30.0
    last_err = None
    while time.time() < deadline:
        try:
            result = _get_json("http://localhost:7780/api/traces/slow")
            rows = result.get("rows") or []
            if any(r.get("root_span_name") == "claude_code.interaction" for r in rows):
                return
            last_err = f"rows={rows}"
        except urllib.error.HTTPError as e:
            last_err = f"HTTP {e.code}: {e.reason}"
        time.sleep(2)
    raise AssertionError(
        f"synthetic claude_code.interaction trace did not surface in "
        f"/api/traces/slow within 30s; last={last_err}"
    )
