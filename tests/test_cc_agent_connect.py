"""M6 step 13 — cc-agent connect subcommand.

Connect to the dashboard, exchange an OTC for a per-user bearer, write the
token file to disk with mode 0600 (Linux/macOS).

Anti: token file mode broader than 0600 on Linux/macOS.
Anti: server-returned 410 → exit 2 (gone), no token file written.
Anti: network failure → exit 3, no token file written.
"""

from __future__ import annotations

import json
import os
import stat
from pathlib import Path

import pytest


@pytest.fixture
def fake_claim_server(monkeypatch):
    """In-process HTTP server that serves /api/agent/claim with canned responses."""
    import http.server
    import threading

    canned_response: dict[str, object] = {
        "code": 200,
        "body": {"token": "t-abc", "machine_id": "m1"},
    }

    class Handler(http.server.BaseHTTPRequestHandler):
        def log_message(self, *a, **kw):
            return

        def do_POST(self):
            length = int(self.headers.get("Content-Length", 0))
            self.rfile.read(length)
            code = int(canned_response["code"])
            body = canned_response.get("body") or {}
            payload = json.dumps(body).encode("utf-8")
            self.send_response(code)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(payload)))
            self.end_headers()
            self.wfile.write(payload)

    srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    t = threading.Thread(target=srv.serve_forever, daemon=True)
    t.start()
    try:
        yield srv, canned_response
    finally:
        srv.shutdown()
        srv.server_close()


def _set_linux_machine_id(monkeypatch, value: str, tmp_path: Path):
    """Make /etc/machine-id read return `value` via the cc_agent.machine module."""

    # The resolver reads from a configurable path; tests override the path.
    import cc_agent.machine as machine_mod

    fake = tmp_path / "machine-id"
    fake.write_text(value + "\n")
    monkeypatch.setattr(machine_mod, "_LINUX_MACHINE_ID_PATH", str(fake))


def test_connect_writes_token_with_mode_0600(monkeypatch, tmp_path, fake_claim_server):
    srv, canned = fake_claim_server
    _set_linux_machine_id(monkeypatch, "stable-linux-id", tmp_path)
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.delenv("XDG_CONFIG_HOME", raising=False)
    monkeypatch.delenv("APPDATA", raising=False)
    import platform

    monkeypatch.setattr(platform, "system", lambda: "Linux")

    from cc_agent.connect import run as run_connect

    rc = run_connect(
        api_url=f"http://127.0.0.1:{srv.server_address[1]}",
        code="WHATEVER1",
        machine_name="alice's mbp",
    )
    assert rc == 0
    token_file = tmp_path / ".config" / "cc-agent" / "token"
    assert token_file.exists()
    mode = stat.S_IMODE(os.stat(token_file).st_mode)
    assert mode == 0o600, f"token file mode must be 0600, got {oct(mode)}"
    data = json.loads(token_file.read_text())
    assert data["token"] == "t-abc"
    assert data["machine_id"] == "stable-linux-id"


def test_connect_410_returns_exit_2(monkeypatch, tmp_path, fake_claim_server):
    srv, canned = fake_claim_server
    canned["code"] = 410
    canned["body"] = {"detail": "gone"}
    _set_linux_machine_id(monkeypatch, "x", tmp_path)
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.delenv("XDG_CONFIG_HOME", raising=False)
    import platform

    monkeypatch.setattr(platform, "system", lambda: "Linux")

    from cc_agent.connect import run as run_connect

    rc = run_connect(
        api_url=f"http://127.0.0.1:{srv.server_address[1]}",
        code="EXPIRED1",
        machine_name=None,
    )
    assert rc == 2
    assert not (tmp_path / ".config" / "cc-agent" / "token").exists()


def test_connect_network_error_returns_exit_3(monkeypatch, tmp_path):
    _set_linux_machine_id(monkeypatch, "x", tmp_path)
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.delenv("XDG_CONFIG_HOME", raising=False)
    import platform

    monkeypatch.setattr(platform, "system", lambda: "Linux")

    from cc_agent.connect import run as run_connect

    # Point at a closed port.
    rc = run_connect(
        api_url="http://127.0.0.1:1",
        code="WHATEVER1",
        machine_name=None,
    )
    assert rc == 3
    assert not (tmp_path / ".config" / "cc-agent" / "token").exists()


def test_machine_id_resolution_per_os(monkeypatch, tmp_path):
    """Machine-id resolution must be stable per OS and never return empty."""

    import cc_agent.machine as machine_mod

    # Linux: /etc/machine-id.
    fake = tmp_path / "machine-id"
    fake.write_text("linux-stable\n")
    monkeypatch.setattr(machine_mod, "_LINUX_MACHINE_ID_PATH", str(fake))
    assert machine_mod.resolve_machine_id(system="Linux") == "linux-stable"

    # macOS: stubbed ioreg.
    monkeypatch.setattr(
        machine_mod,
        "_macos_machine_id",
        lambda: "AABBCCDD-1122-3344-5566-AABBCCDDEEFF",
    )
    assert (
        machine_mod.resolve_machine_id(system="Darwin")
        == "AABBCCDD-1122-3344-5566-AABBCCDDEEFF"
    )

    # Windows: stubbed registry read.
    monkeypatch.setattr(machine_mod, "_windows_machine_guid", lambda: "win-guid")
    assert machine_mod.resolve_machine_id(system="Windows") == "win-guid"

    # Fallback to uuid.getnode() when stubs raise.
    monkeypatch.setattr(machine_mod, "_LINUX_MACHINE_ID_PATH", "/no/such/path")
    out = machine_mod.resolve_machine_id(system="Linux")
    assert isinstance(out, str) and out
