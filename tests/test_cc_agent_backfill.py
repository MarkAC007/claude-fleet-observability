"""M6 step 17 — cc-agent backfill (Claude Code JSONL → OTLP).

Reads ~/.claude/projects/*/*.jsonl, translates each line to an OTLP log
record, batches and POSTs to /v1/logs with --otlp-token.

Anti: records without account_uuid AND without enduser_id are dropped.
Anti: state file tracks file inode+offset so subsequent runs ingest only
new bytes (no double-ingest).
Anti: backfill does NOT read the per-user bearer token file.
"""

from __future__ import annotations

import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest


@pytest.fixture
def otlp_server():
    captured: list[dict] = []

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *a, **kw):
            return

        def do_POST(self):
            length = int(self.headers.get("Content-Length", 0))
            body = self.rfile.read(length)
            captured.append(
                {
                    "path": self.path,
                    "headers": dict(self.headers),
                    "body": json.loads(body),
                }
            )
            self.send_response(202)
            self.send_header("Content-Length", "0")
            self.end_headers()

    srv = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    t = threading.Thread(target=srv.serve_forever, daemon=True)
    t.start()
    try:
        yield srv, captured
    finally:
        srv.shutdown()
        srv.server_close()


def _write_jsonl(path: Path, lines: list[dict]):
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w") as f:
        for ln in lines:
            f.write(json.dumps(ln) + "\n")


def _claude_root(tmp_path: Path) -> Path:
    """Returns ~/.claude/projects/ — under a tmp HOME."""
    return tmp_path / ".claude" / "projects"


def test_backfill_ships_identified_records_only(tmp_path, monkeypatch, otlp_server):
    srv, captured = otlp_server
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.delenv("XDG_CONFIG_HOME", raising=False)
    import platform

    monkeypatch.setattr(platform, "system", lambda: "Linux")

    # Two records: one with account_uuid, one with nothing.
    proj = _claude_root(tmp_path) / "proj1"
    _write_jsonl(
        proj / "session.jsonl",
        [
            {
                "event_name": "user_prompt",
                "account_uuid": "acc-1",
                "ts": "2026-06-01T00:00:00Z",
                "prompt": "redacted",
            },
            {"event_name": "user_prompt", "ts": "2026-06-01T00:01:00Z"},  # no identity
        ],
    )

    from cc_agent.backfill import run

    rc = run(
        otlp_url=f"http://127.0.0.1:{srv.server_address[1]}/v1/logs",
        otlp_token="org-otlp-token",
    )
    assert rc == 0
    assert len(captured) >= 1
    # Each shipped LogRecord has either account_uuid or enduser_id.
    for r in captured:
        body = r["body"]
        for resource_log in body.get("resourceLogs", []):
            for scope_log in resource_log.get("scopeLogs", []):
                for record in scope_log.get("logRecords", []):
                    attrs = {a["key"]: a["value"] for a in record.get("attributes", [])}
                    assert ("account_uuid" in attrs) or ("enduser_id" in attrs)


def test_backfill_state_file_resumes_from_offset(tmp_path, monkeypatch, otlp_server):
    srv, captured = otlp_server
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.delenv("XDG_CONFIG_HOME", raising=False)
    import platform

    monkeypatch.setattr(platform, "system", lambda: "Linux")

    log = _claude_root(tmp_path) / "p" / "session.jsonl"
    _write_jsonl(
        log,
        [
            {"event_name": "user_prompt", "account_uuid": "acc-1", "ts": "T1"},
        ],
    )

    from cc_agent.backfill import run

    base = f"http://127.0.0.1:{srv.server_address[1]}/v1/logs"
    rc = run(otlp_url=base, otlp_token="x")
    assert rc == 0
    captured.clear()
    # Second run on unchanged file → no records shipped.
    rc = run(otlp_url=base, otlp_token="x")
    assert rc == 0
    assert captured == []

    # Append a new line; only the new line should ship.
    with log.open("a") as f:
        f.write(
            json.dumps(
                {"event_name": "user_prompt", "account_uuid": "acc-1", "ts": "T2"}
            )
            + "\n"
        )
    rc = run(otlp_url=base, otlp_token="x")
    assert rc == 0
    new_count = sum(
        len(rec.get("logRecords", []))
        for r in captured
        for resource_log in r["body"].get("resourceLogs", [])
        for rec in resource_log.get("scopeLogs", [])
    )
    assert new_count == 1


def test_backfill_sends_otlp_token_not_per_user_bearer(
    tmp_path, monkeypatch, otlp_server
):
    """Anti: per-user bearer must never appear on the OTLP path."""

    srv, captured = otlp_server
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.delenv("XDG_CONFIG_HOME", raising=False)
    import platform

    monkeypatch.setattr(platform, "system", lambda: "Linux")

    # Plant a per-user token on disk — backfill MUST NOT read it.
    token_dir = tmp_path / ".config" / "cc-agent"
    token_dir.mkdir(parents=True)
    (token_dir / "token").write_text(
        json.dumps(
            {
                "token": "PER-USER-BEARER-SECRET",
                "machine_id": "mach",
                "api_url": "http://x",
                "issued_at": "T",
                "machine_name": None,
            }
        )
    )

    log = _claude_root(tmp_path) / "p" / "session.jsonl"
    _write_jsonl(
        log, [{"event_name": "user_prompt", "account_uuid": "acc-1", "ts": "T1"}]
    )

    from cc_agent.backfill import run

    rc = run(
        otlp_url=f"http://127.0.0.1:{srv.server_address[1]}/v1/logs",
        otlp_token="org-otlp-token",
    )
    assert rc == 0
    for r in captured:
        h = r["headers"]
        assert h.get("Authorization") == "Bearer org-otlp-token"
        assert "PER-USER-BEARER-SECRET" not in (h.get("Authorization") or "")
