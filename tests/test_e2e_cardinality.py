"""End-to-end: confirm the §16 collector mitigation keeps session.id out of Prometheus labels."""

import json
import subprocess
import time
import urllib.error
import urllib.request
import uuid
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parent.parent
START_SCRIPT = REPO / "scripts" / "start-cfo-server.sh"

pytestmark = pytest.mark.integration


def _wait_healthz(url: str, timeout: float = 60.0):
    deadline = time.time() + timeout
    last_err = None
    while time.time() < deadline:
        try:
            with urllib.request.urlopen(url, timeout=2) as resp:
                if resp.status == 200:
                    return
        except Exception as e:
            last_err = e
        time.sleep(1)
    raise RuntimeError(f"{url} did not become healthy within {timeout}s: {last_err}")


def _bring_up():
    subprocess.run(["bash", str(START_SCRIPT)], check=True, cwd=REPO)
    _wait_healthz("http://localhost:7780/healthz", timeout=60)


def _otlp_metric_payload(
    session_id: str, metric_name: str = "claude_code.session.count"
) -> dict:
    """Minimal OTLP metrics JSON: one sum metric carrying session.id as an attribute."""
    ts_ns = int(time.time() * 1e9)
    return {
        "resourceMetrics": [
            {
                "resource": {
                    "attributes": [
                        {
                            "key": "service.name",
                            "value": {"stringValue": "claude-code"},
                        },
                    ]
                },
                "scopeMetrics": [
                    {
                        "scope": {"name": "com.anthropic.claude_code"},
                        "metrics": [
                            {
                                "name": metric_name,
                                "sum": {
                                    "aggregationTemporality": 2,  # CUMULATIVE
                                    "isMonotonic": True,
                                    "dataPoints": [
                                        {
                                            "asInt": "1",
                                            "timeUnixNano": str(ts_ns),
                                            "startTimeUnixNano": str(ts_ns),
                                            "attributes": [
                                                {
                                                    "key": "session.id",
                                                    "value": {
                                                        "stringValue": session_id
                                                    },
                                                },
                                                {
                                                    "key": "user.email",
                                                    "value": {
                                                        "stringValue": "alice@example.com"
                                                    },
                                                },
                                                {
                                                    "key": "model",
                                                    "value": {"stringValue": "sonnet"},
                                                },
                                            ],
                                        }
                                    ],
                                },
                            }
                        ],
                    }
                ],
            }
        ]
    }


def _post_otlp_metrics(payload: dict):
    import os as _os

    token = _os.environ.get("CFO_AGENT_TOKEN", "dev-agent-token-change-me")
    req = urllib.request.Request(
        "http://localhost:7780/v1/metrics",
        data=json.dumps(payload).encode("utf-8"),
        method="POST",
        headers={
            "Content-Type": "application/json",
            # GH #51: OTLP receivers require a bearer token.
            "Authorization": f"Bearer {token}",
        },
    )
    try:
        with urllib.request.urlopen(req, timeout=10) as resp:
            return resp.status, resp.read()
    except urllib.error.HTTPError as e:
        return e.code, e.read()


def _scrape_collector_prom():
    """Read the collector's /metrics page via the prometheus container (has wget)."""
    out = subprocess.run(
        [
            "docker",
            "compose",
            "exec",
            "-T",
            "prometheus",
            "wget",
            "-q",
            "-O",
            "-",
            "http://otel-collector:8889/metrics",
        ],
        cwd=REPO,
        check=True,
        capture_output=True,
        text=True,
    )
    return out.stdout


def test_session_id_and_email_not_in_prometheus_labels():
    _bring_up()
    session_id = "ses-" + uuid.uuid4().hex[:12]
    status, _ = _post_otlp_metrics(_otlp_metric_payload(session_id))
    assert status in (200, 202), f"OTLP metrics POST returned {status}"

    # Give the collector batch + Prometheus scrape time to flush.
    time.sleep(10)

    scrape = _scrape_collector_prom()
    # The synthetic metric must appear …
    assert (
        "claude_code_session_count" in scrape or "claude_code.session.count" in scrape
    ), f"metric not seen in /metrics scrape; got first 500 chars: {scrape[:500]}"
    # … but the line carrying it must NOT include the session_id label or the
    # user_email label — §16 cardinality + §9 PII default.
    metric_lines = [
        line
        for line in scrape.splitlines()
        if line.startswith(("claude_code_session_count", "claude_code.session.count"))
        and not line.startswith("#")
    ]
    assert metric_lines, "no claude_code session-count series in scrape"
    for line in metric_lines:
        assert "session_id=" not in line, (
            f"session_id leaked into metric labels: {line}"
        )
        assert "user_email=" not in line, (
            f"user_email leaked into metric labels: {line}"
        )
