"""M9 step 6 — `install.sh print-strings`.

Mocks `/api/admin/managed-settings/download?os={linux,macos,windows}` and
`/api/admin/cowork-config`; runs the subcommand against the mock; asserts
that stdout includes five delimited blocks (OTLP endpoint + three managed
settings + Cowork config), each clearly headed for paste-readiness.
"""

from __future__ import annotations

import json
import os
import socket
import subprocess
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

import pytest


REPO_ROOT = Path(__file__).resolve().parent.parent
INSTALL = REPO_ROOT / "install.sh"


def _free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


_MANAGED_SAMPLE = {
    "env": {
        "OTEL_EXPORTER_OTLP_ENDPOINT": "http://example.com:4318",
        "OTEL_EXPORTER_OTLP_PROTOCOL": "http/json",
        "OTEL_LOG_USER_PROMPTS": "0",
        "OTEL_LOG_TOOL_DETAILS": "0",
        "OTEL_LOG_TOOL_CONTENT": "0",
    }
}

_COWORK_SAMPLE = {
    "endpoint": "http://example.com:4318",
    "protocol": "http/json",
    "headers": "x-cfo-org=acme",
    "resource_attributes": "deployment.environment=prod",
}


class _AdminHandler(BaseHTTPRequestHandler):
    def log_message(self, *_a, **_kw) -> None:
        pass

    def do_GET(self) -> None:  # noqa: N802
        parts = urlparse(self.path)
        if parts.path == "/api/admin/managed-settings/download":
            q = parse_qs(parts.query)
            os_param = (q.get("os") or [""])[0]
            blob = dict(_MANAGED_SAMPLE)
            blob["_os"] = os_param  # so the test can tell them apart
            body = json.dumps(blob, indent=2).encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
            return
        if parts.path == "/api/admin/cowork-config":
            body = json.dumps(_COWORK_SAMPLE, indent=2).encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
            return
        self.send_response(404)
        self.end_headers()


@pytest.fixture
def admin_server():
    port = _free_port()
    server = HTTPServer(("127.0.0.1", port), _AdminHandler)
    t = threading.Thread(target=server.serve_forever, daemon=True)
    t.start()
    try:
        yield f"http://127.0.0.1:{port}"
    finally:
        server.shutdown()
        server.server_close()


def test_print_strings_emits_all_five_blocks(tmp_path, admin_server) -> None:
    env = {**os.environ, "CFO_API_BASE": admin_server}
    result = subprocess.run(
        ["bash", str(INSTALL), "print-strings"],
        capture_output=True,
        text=True,
        env=env,
        cwd=tmp_path,
        timeout=15,
    )
    assert (
        result.returncode == 0
    ), f"print-strings failed; stdout={result.stdout!r} stderr={result.stderr!r}"
    out = result.stdout
    # Block headers
    assert "--- OTLP endpoint ---" in out
    assert "--- managed-settings (linux) ---" in out
    assert "--- managed-settings (macos) ---" in out
    assert "--- managed-settings (windows) ---" in out
    assert "--- Cowork config ---" in out
    # OTLP endpoint URL present
    assert "http://example.com:4318" in out
    # Cowork config keys present
    assert "deployment.environment=prod" in out
