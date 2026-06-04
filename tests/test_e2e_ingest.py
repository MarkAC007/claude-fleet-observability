"""End-to-end: send an OTLP log via Caddy and confirm it lands in ClickHouse."""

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
        except Exception as e:  # network / connection refused / etc.
            last_err = e
        time.sleep(1)
    raise RuntimeError(f"{url} did not become healthy within {timeout}s: {last_err}")


def _bring_up():
    subprocess.run(["bash", str(START_SCRIPT)], check=True, cwd=REPO)
    _wait_healthz("http://localhost:7780/healthz", timeout=60)


def _clickhouse_query(sql: str) -> str:
    """Run a one-shot ClickHouse query inside the container."""
    out = subprocess.run(
        [
            "docker",
            "compose",
            "exec",
            "-T",
            "clickhouse",
            "clickhouse-client",
            "--user",
            "cfo",
            "--password",
            "cfo",
            "--database",
            "cfo",
            "--query",
            sql,
        ],
        cwd=REPO,
        check=True,
        capture_output=True,
        text=True,
    )
    return out.stdout.strip()


def _otlp_logs_payload(
    user_id: str, event_name: str = "claude_code.user_prompt"
) -> dict:
    """Minimal OTLP logs JSON payload, one record."""
    ts_ns = int(time.time() * 1e9)
    return {
        "resourceLogs": [
            {
                "resource": {
                    "attributes": [
                        {
                            "key": "service.name",
                            "value": {"stringValue": "claude-code"},
                        },
                    ]
                },
                "scopeLogs": [
                    {
                        "scope": {"name": "com.anthropic.claude_code"},
                        "logRecords": [
                            {
                                "timeUnixNano": str(ts_ns),
                                "severityNumber": 9,
                                "severityText": "INFO",
                                "body": {"stringValue": "hello from rig m1"},
                                "attributes": [
                                    {
                                        "key": "event.name",
                                        "value": {
                                            "stringValue": event_name.removeprefix(
                                                "claude_code."
                                            )
                                        },
                                    },
                                    {
                                        "key": "user.id",
                                        "value": {"stringValue": user_id},
                                    },
                                    {
                                        "key": "session.id",
                                        "value": {"stringValue": "sess-" + user_id},
                                    },
                                ],
                            }
                        ],
                    }
                ],
            }
        ]
    }


def _post_otlp(payload: dict, path: str = "/v1/logs"):
    import os as _os

    token = _os.environ.get("CFO_AGENT_TOKEN", "dev-agent-token-change-me")
    body = json.dumps(payload).encode("utf-8")
    req = urllib.request.Request(
        f"http://localhost:7780{path}",
        data=body,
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


def test_otlp_event_lands_in_clickhouse():
    _bring_up()
    user_id = "uid-" + uuid.uuid4().hex[:12]

    status, _ = _post_otlp(_otlp_logs_payload(user_id))
    assert status in (200, 202), f"OTLP POST returned {status}"

    # Collector batches with 5s timeout; give it time + a small margin.
    time.sleep(10)

    rows = _clickhouse_query(
        f"SELECT count() FROM claude_events WHERE user_id = '{user_id}'"
    )
    assert int(rows) >= 1, f"expected at least 1 event for {user_id}; got count={rows}"
