"""Synthetic events + metrics for M3 development + runs_end_to_end gate.

Two users, two surfaces:
  - CC_USER       (Claude Code surface) — has `account_uuid`. Event
                  resource-attrs include `team`.
  - COWORK_USER   (Cowork surface)      — has `enduser_id`. Event
                  resource-attrs do NOT include `team`; the web layer joins
                  `users.team` for team attribution (DESIGN §4 two paths).

This module is pure data; the harness `runs_end_to_end` gate invokes
`seed_clickhouse()` and `seed_prometheus()` against the live stack.
"""

from __future__ import annotations

import json
import random
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

CC_USER = {
    "account_uuid": "acc_synthetic_cc",
    "team": "platform",
    "email": "synthetic-cc@example.com",
}
COWORK_USER = {
    "enduser_id": "synthetic-cw@example.com",
    "team": "research",
    "email": "synthetic-cw@example.com",
}

_EVENT_NAMES = [
    "user_prompt",
    "tool_result",
    "tool_decision",
    "api_request",
    "api_error",
    "hook_execution_start",
    "hook_execution_complete",
]

_TOOL_NAMES = ["Bash", "Read", "Edit", "Write", "Grep", "Glob"]


def _prefixed(name: str) -> str:
    return name if name.startswith("claude_code.") else f"claude_code.{name}"


def generate_events(*, seed: int, count: int = 200) -> list[dict]:
    rng = random.Random(seed)
    now = datetime.now(timezone.utc)
    out: list[dict] = []
    for i in range(count):
        ts = now - timedelta(minutes=rng.randint(0, 60 * 24 * 14))
        as_cc = rng.random() < 0.6
        evt = rng.choice(_EVENT_NAMES)
        attributes: dict[str, Any] = {
            "event.name": evt,
            "session.id": f"sess-{rng.randint(1, 50)}",
            "tool_name": rng.choice(_TOOL_NAMES) if evt in {"tool_result", "tool_decision"} else "",
            "duration_ms": str(rng.randint(20, 1500)) if evt == "tool_result" else "",
            "decision": rng.choice(["accept", "reject"]) if evt == "tool_decision" else "",
        }
        resources: dict[str, str] = {
            "service.name": "claude-code",
        }
        if as_cc:
            resources["team"] = CC_USER["team"]
            resources["app.entrypoint"] = "cli"
        else:
            # Cowork surface: workspace.host_paths set; no team resource-attr.
            resources["workspace.host_paths"] = "/Users/alice"
        out.append(
            {
                "ts": ts.isoformat(),
                "event_name": _prefixed(evt),
                "event_name_short": evt,
                "session_id": attributes["session.id"],
                "account_uuid": CC_USER["account_uuid"] if as_cc else "",
                "enduser_id": "" if as_cc else COWORK_USER["enduser_id"],
                "attributes": attributes,
                "resources": resources,
            }
        )
    return out


def generate_metrics(*, seed: int) -> list[dict]:
    """Produce a list of (metric, labels, value) records for both users.

    Returned shape is panel-test-friendly; `seed_prometheus()` translates this
    into Prometheus textfile-exporter output (per-line `# TYPE` + samples).
    """
    rng = random.Random(seed)
    names = [
        "claude_code_session_count_total",
        "claude_code_token_usage_tokens_total",
        "claude_code_commit_count_total",
        "claude_code_pull_request_count_total",
        "claude_code_lines_of_code_count_total",
    ]
    out: list[dict] = []
    for name in names:
        out.append(
            {
                "name": name,
                "labels": {
                    "user_account_uuid": CC_USER["account_uuid"],
                    "team": CC_USER["team"],
                    "app_entrypoint": "cli",
                },
                "value": float(rng.randint(1, 100)),
            }
        )
        out.append(
            {
                "name": name,
                "labels": {
                    "enduser_id": COWORK_USER["enduser_id"],
                },
                "value": float(rng.randint(1, 100)),
            }
        )
    return out


# ----------------------------------------------------------------- live emitters


def seed_clickhouse(events: list[dict], *, url: str | None = None) -> int:
    """Write events directly to the cfo.claude_events table via the HTTP API."""
    import os

    import httpx

    url = url or os.environ.get(
        "CFO_CH_URL", "http://localhost:8123/?database=cfo"
    )
    auth = (
        os.environ.get("CFO_CH_USER", "cfo"),
        os.environ.get("CFO_CH_PASSWORD", "cfo"),
    )
    lines = []
    for e in events:
        # The LogAttributes / ResourceAttributes columns are the physical
        # storage; the snake_case columns are MATERIALIZED from these.
        body = {
            "Timestamp": e["ts"].replace("+00:00", "Z"),
            "TraceId": "",
            "SpanId": "",
            "TraceFlags": 0,
            "SeverityText": "INFO",
            "SeverityNumber": 9,
            "ServiceName": "claude-code",
            "Body": json.dumps({"event": e["event_name"]}),
            "ResourceSchemaUrl": "",
            "ResourceAttributes": e["resources"],
            "ScopeSchemaUrl": "",
            "ScopeName": "com.anthropic.claude_code",
            "ScopeVersion": "synthetic",
            "ScopeAttributes": {},
            "LogAttributes": {
                **{k: str(v) for k, v in e["attributes"].items()},
                "user.account_uuid": e["account_uuid"],
                "enduser.id": e["enduser_id"],
            },
        }
        lines.append(json.dumps(body))
    payload = (
        "INSERT INTO cfo.claude_events FORMAT JSONEachRow\n" + "\n".join(lines)
    )
    with httpx.Client(timeout=30.0) as client:
        r = client.post(url, content=payload, auth=auth)
        r.raise_for_status()
    return len(lines)


def seed_prometheus(metrics: list[dict], *, textfile_dir: Path | None = None) -> Path:
    """Emit a Prometheus textfile-collector file the prometheus container can scrape."""
    textfile_dir = textfile_dir or Path("/var/lib/cfo/prom-textfile")
    textfile_dir.mkdir(parents=True, exist_ok=True)
    out = textfile_dir / "synthetic.prom"
    lines: list[str] = []
    seen_types: set[str] = set()
    for m in metrics:
        name = m["name"]
        if name not in seen_types:
            lines.append(f"# TYPE {name} counter")
            seen_types.add(name)
        label_str = ",".join(
            f'{k}="{v}"' for k, v in m["labels"].items()
        )
        lines.append(f"{name}{{{label_str}}} {m['value']}")
    out.write_text("\n".join(lines) + "\n")
    return out


if __name__ == "__main__":
    events = generate_events(seed=42, count=200)
    metrics = generate_metrics(seed=42)
    rows = seed_clickhouse(events)
    path = seed_prometheus(metrics)
    print(f"seeded {rows} events; prom textfile written to {path}")
