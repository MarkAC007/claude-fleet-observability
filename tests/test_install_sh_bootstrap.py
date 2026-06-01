"""install.sh bootstrap-admin — server-side mint flow.

PR #21 finding #2 follow-up: install.sh no longer generates the code
locally. It first POSTs `/api/admin/bootstrap/init` to mint the code
server-side, parses the JSON response with `sed` (no `jq` dep), prints it
to stdout, then POSTs `/api/admin/bootstrap` with the email + minted code.

This test stubs both endpoints in-process and asserts:
  * /init is hit exactly once before /bootstrap;
  * the code on stdout matches what /init returned;
  * the code posted to /bootstrap matches the same code;
  * exit 0 on 200; exit non-zero on 4xx;
  * the code never lands in any file under cwd.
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
CODE_RE = re.compile(r"^ONE_TIME_CODE=([A-Z2-7]{16})$", re.MULTILINE)
# Use a deterministic code so the test can assert byte-for-byte equality
# between what /init returned and what /bootstrap received.
SERVER_MINTED_CODE = "ABCDEFGH23456ABC"


def _free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


class _RecordingHandler(BaseHTTPRequestHandler):
    """POSTs land in server.received as (path, json_body).

    /api/admin/bootstrap/init       → 200 {"one_time_code": SERVER_MINTED_CODE}
    /api/admin/bootstrap            → bootstrap_response_code (default 200)
    """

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

        if self.path.endswith("/api/admin/bootstrap/init"):
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.end_headers()
            self.wfile.write(
                json.dumps({"one_time_code": SERVER_MINTED_CODE}).encode("utf-8")
            )
            return

        # /api/admin/bootstrap
        code = getattr(self.server, "bootstrap_response_code", 200)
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
    server.bootstrap_response_code = 200  # type: ignore[attr-defined]
    t = threading.Thread(target=server.serve_forever, daemon=True)
    t.start()
    try:
        yield server, f"http://127.0.0.1:{port}"
    finally:
        server.shutdown()
        server.server_close()


def _env_for(base: str) -> dict:
    return {
        **os.environ,
        "CFO_BOOTSTRAP_INIT_URL": f"{base}/api/admin/bootstrap/init",
        "CFO_BOOTSTRAP_URL": f"{base}/api/admin/bootstrap",
    }


def test_bootstrap_admin_calls_init_first_then_bootstrap(
    tmp_path, bootstrap_server
) -> None:
    server, base = bootstrap_server
    result = subprocess.run(
        ["bash", str(INSTALL), "bootstrap-admin", "admin@example.com"],
        capture_output=True,
        text=True,
        env=_env_for(base),
        cwd=tmp_path,
        timeout=10,
    )
    assert result.returncode == 0, (
        f"bootstrap-admin failed; stdout={result.stdout!r} stderr={result.stderr!r}"
    )

    # /init is the first POST; /bootstrap is the second.
    assert len(server.received) == 2, server.received
    paths = [p for p, _ in server.received]
    assert paths[0].endswith("/api/admin/bootstrap/init"), paths
    assert paths[1].endswith("/api/admin/bootstrap"), paths

    # Server-minted code shows up on stdout AND in the /bootstrap POST body.
    match = CODE_RE.search(result.stdout)
    assert match, f"no ONE_TIME_CODE line in stdout: {result.stdout!r}"
    code = match.group(1)
    assert code == SERVER_MINTED_CODE, (
        f"stdout code {code!r} does not match server-minted {SERVER_MINTED_CODE!r}"
    )

    _path, body = server.received[1]
    assert body.get("email") == "admin@example.com"
    assert body.get("one_time_code") == SERVER_MINTED_CODE

    # The code never lands on disk under cwd.
    for p in tmp_path.rglob("*"):
        if p.is_file():
            assert SERVER_MINTED_CODE not in p.read_text(errors="ignore"), (
                f"one-time code leaked into {p}"
            )


def test_bootstrap_admin_propagates_init_403_as_nonzero_exit(
    tmp_path, bootstrap_server
) -> None:
    server, base = bootstrap_server

    # Replace the recording handler in this server with one that 403s /init.
    class _Init403Handler(BaseHTTPRequestHandler):
        def log_message(self, *_a, **_kw) -> None:
            pass

        def do_POST(self) -> None:  # noqa: N802
            self.send_response(403)
            self.send_header("Content-Type", "application/json")
            self.end_headers()
            self.wfile.write(
                json.dumps({"detail": "first-run bootstrap disabled"}).encode()
            )

    # We can't swap the handler class on a running server cleanly; instead
    # stand up a second server bound to a fresh port for this case.
    port = _free_port()
    bad_server = HTTPServer(("127.0.0.1", port), _Init403Handler)
    t = threading.Thread(target=bad_server.serve_forever, daemon=True)
    t.start()
    try:
        bad_base = f"http://127.0.0.1:{port}"
        result = subprocess.run(
            ["bash", str(INSTALL), "bootstrap-admin", "admin@example.com"],
            capture_output=True,
            text=True,
            env=_env_for(bad_base),
            cwd=tmp_path,
            timeout=10,
        )
        assert result.returncode != 0
        combined = result.stdout + result.stderr
        assert "403" in combined or "disabled" in combined.lower(), combined
    finally:
        bad_server.shutdown()
        bad_server.server_close()


def test_bootstrap_admin_propagates_bootstrap_403_as_nonzero_exit(
    tmp_path, bootstrap_server
) -> None:
    server, base = bootstrap_server
    server.bootstrap_response_code = 403  # type: ignore[attr-defined]
    result = subprocess.run(
        ["bash", str(INSTALL), "bootstrap-admin", "admin@example.com"],
        capture_output=True,
        text=True,
        env=_env_for(base),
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
