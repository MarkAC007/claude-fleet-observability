"""M9 step 5 — `install.sh bootstrap-admin <email>`.

Spawns a thread-local HTTP server playing the role of `/api/admin/bootstrap`,
runs the subcommand pointed at it, and asserts:

  * stdout has a line matching `^ONE_TIME_CODE=[A-Z2-7]{16}$`;
  * the server received a POST whose body has `{"email", "one_time_code"}`;
  * the script exits 0 on 200, non-zero on 4xx;
  * the script never writes the code to a file under the cwd.
"""

from __future__ import annotations

import json
import os
import re
import socket
import subprocess
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

import pytest


REPO_ROOT = Path(__file__).resolve().parent.parent
INSTALL = REPO_ROOT / "install.sh"
CODE_RE = re.compile(r"^ONE_TIME_CODE=[A-Z2-7]{16}$", re.MULTILINE)


def _free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


class _RecordingHandler(BaseHTTPRequestHandler):
    """POSTs land in server.received as (path, json_body); responds 200 by default."""

    response_code = 200

    def log_message(self, *_a, **_kw) -> None:
        pass

    def do_POST(self) -> None:  # noqa: N802
        length = int(self.headers.get("Content-Length", "0"))
        raw = self.rfile.read(length).decode("utf-8") if length else ""
        try:
            body = json.loads(raw) if raw else {}
        except json.JSONDecodeError:
            body = {"_raw": raw}
        self.server.received.append((self.path, body))  # type: ignore[attr-defined]
        code = getattr(self.server, "response_code", 200)
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.end_headers()
        if code == 200:
            payload = {"email": body.get("email"), "role": "admin"}
            self.wfile.write(json.dumps(payload).encode("utf-8"))


@pytest.fixture
def bootstrap_server():
    port = _free_port()
    server = HTTPServer(("127.0.0.1", port), _RecordingHandler)
    server.received = []  # type: ignore[attr-defined]
    server.response_code = 200  # type: ignore[attr-defined]
    t = threading.Thread(target=server.serve_forever, daemon=True)
    t.start()
    try:
        yield server, f"http://127.0.0.1:{port}"
    finally:
        server.shutdown()
        server.server_close()


def test_bootstrap_admin_prints_code_and_posts(tmp_path, bootstrap_server) -> None:
    server, base = bootstrap_server
    env = {**os.environ, "CFO_BOOTSTRAP_URL": f"{base}/api/admin/bootstrap"}
    result = subprocess.run(
        ["bash", str(INSTALL), "bootstrap-admin", "admin@example.com"],
        capture_output=True,
        text=True,
        env=env,
        cwd=tmp_path,
        timeout=10,
    )
    assert result.returncode == 0, (
        f"bootstrap-admin failed; stdout={result.stdout!r} stderr={result.stderr!r}"
    )
    match = CODE_RE.search(result.stdout)
    assert match, (
        f"no ONE_TIME_CODE=<16-base32> line in stdout: {result.stdout!r}"
    )
    code = match.group(0).split("=", 1)[1]

    # Endpoint saw exactly one POST with email + same code.
    assert server.received, "endpoint never received the bootstrap POST"
    path, body = server.received[0]
    assert path.endswith("/api/admin/bootstrap")
    assert body.get("email") == "admin@example.com"
    assert body.get("one_time_code") == code

    # The code never lands on disk in tmp_path — only stdout has it.
    for p in tmp_path.rglob("*"):
        if p.is_file():
            assert code not in p.read_text(errors="ignore"), (
                f"one-time code leaked into {p}"
            )


def test_bootstrap_admin_propagates_403_as_nonzero_exit(
    tmp_path, bootstrap_server
) -> None:
    server, base = bootstrap_server
    server.response_code = 403  # type: ignore[attr-defined]
    env = {**os.environ, "CFO_BOOTSTRAP_URL": f"{base}/api/admin/bootstrap"}
    result = subprocess.run(
        ["bash", str(INSTALL), "bootstrap-admin", "admin@example.com"],
        capture_output=True,
        text=True,
        env=env,
        cwd=tmp_path,
        timeout=10,
    )
    assert result.returncode != 0
    combined = result.stdout + result.stderr
    assert "403" in combined or "failed" in combined.lower()


def test_bootstrap_admin_requires_email_arg(tmp_path) -> None:
    result = subprocess.run(
        ["bash", str(INSTALL), "bootstrap-admin"],
        capture_output=True,
        text=True,
        cwd=tmp_path,
        timeout=10,
    )
    assert result.returncode != 0
    assert "email" in (result.stdout + result.stderr).lower()
