"""Synthetic collector-outage simulation — the M1 stand-in for a real Cowork retry test.

We can't drive the real Anthropic admin console here, so we synthesize the OTLP
client side. The retro will record the gap: what we measured vs what only a real
Cowork sender would tell us about server-side retry semantics.
"""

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


def _otlp_log(user_id: str, idx: int) -> dict:
    ts_ns = int(time.time() * 1e9)
    return {
        "resourceLogs": [
            {
                "resource": {
                    "attributes": [
                        {"key": "service.name", "value": {"stringValue": "claude-code"}}
                    ]
                },
                "scopeLogs": [
                    {
                        "scope": {"name": "com.anthropic.claude_code"},
                        "logRecords": [
                            {
                                "timeUnixNano": str(ts_ns),
                                "severityNumber": 9,
                                "body": {"stringValue": f"outage-replay-{idx}"},
                                "attributes": [
                                    {
                                        "key": "event.name",
                                        "value": {"stringValue": "user_prompt"},
                                    },
                                    {
                                        "key": "user.id",
                                        "value": {"stringValue": user_id},
                                    },
                                    {
                                        "key": "session.id",
                                        "value": {"stringValue": f"sess-{user_id}"},
                                    },
                                    {
                                        "key": "outage_idx",
                                        "value": {"intValue": str(idx)},
                                    },
                                ],
                            }
                        ],
                    }
                ],
            }
        ]
    }


def _send(payload: dict, timeout: float = 5.0):
    import os as _os

    token = _os.environ.get("CFO_AGENT_TOKEN", "dev-agent-token-change-me")
    req = urllib.request.Request(
        "http://localhost:7780/v1/logs",
        data=json.dumps(payload).encode("utf-8"),
        method="POST",
        headers={
            "Content-Type": "application/json",
            # GH #51: OTLP receivers require a bearer token.
            "Authorization": f"Bearer {token}",
        },
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return resp.status, None
    except urllib.error.HTTPError as e:
        return e.code, str(e)
    except urllib.error.URLError as e:
        return None, str(e)


def _ch_query(sql: str) -> str:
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


def test_synthetic_client_buffers_on_collector_down():
    _bring_up()
    user_id = "uid-" + uuid.uuid4().hex[:12]
    N = 5

    # 1) collector down → all sends should fail with a 5xx / connection error.
    subprocess.run(
        ["docker", "compose", "stop", "otel-collector"], cwd=REPO, check=True
    )
    time.sleep(2)

    buffered: list[dict] = []
    while len(buffered) < N:
        idx = len(buffered) + 1
        payload = _otlp_log(user_id, idx)
        status, _ = _send(payload, timeout=3.0)
        # Caddy returns 502 with collector down; treat any non-2xx as buffer-it.
        assert status is None or status >= 500, (
            f"with collector down, expected 5xx/error; got {status} for idx={idx}"
        )
        buffered.append(payload)

    # 2) bring collector back, replay buffer.
    subprocess.run(
        ["docker", "compose", "start", "otel-collector"], cwd=REPO, check=True
    )
    _wait_healthz("http://localhost:7780/healthz", timeout=30)
    # Collector needs a beat to bind OTLP receivers.
    time.sleep(5)

    delivered = 0
    for payload in buffered:
        # Retry up to 6 times with linear backoff until accepted.
        for _ in range(6):
            status, _ = _send(payload, timeout=5.0)
            if status in (200, 202):
                delivered += 1
                break
            time.sleep(2)
    assert delivered == N, f"replay delivered {delivered}/{N} events"

    # 3) Flush time, then count rows by attribute.
    time.sleep(15)
    rows = _ch_query(
        f"SELECT count() FROM claude_events WHERE attributes['user.id'] = '{user_id}'"
    )
    assert int(rows) == N, f"expected {N} events for {user_id}; got count={rows}"
