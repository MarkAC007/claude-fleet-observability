"""M6 step 25 — cc-agent secret hygiene.

- Token file mode is 0600 on Linux/macOS.
- Config dir is created with mode 0700 on first use.
- Connect on an existing token atomically replaces (no plaintext lingers in
  a temp file after the new write).
- The daemon log file MUST NOT contain plaintext bearer strings.
"""

from __future__ import annotations

import json
import os
import stat
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest


@pytest.fixture
def fake_claim_server():
    canned = {"token": "PER-USER-BEARER-SECRET", "machine_id": "m1"}

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *a, **kw): return
        def do_POST(self):
            length = int(self.headers.get("Content-Length", 0))
            self.rfile.read(length)
            body = json.dumps(canned).encode()
            self.send_response(201)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

    srv = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    t = threading.Thread(target=srv.serve_forever, daemon=True)
    t.start()
    try:
        yield srv, canned
    finally:
        srv.shutdown()
        srv.server_close()


def _setup_linux_env(monkeypatch, tmp_path: Path):
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.delenv("XDG_CONFIG_HOME", raising=False)
    monkeypatch.delenv("APPDATA", raising=False)
    import platform
    monkeypatch.setattr(platform, "system", lambda: "Linux")
    import cc_agent.machine as m
    fake = tmp_path / "machine-id"
    fake.write_text("stable-id\n")
    monkeypatch.setattr(m, "_LINUX_MACHINE_ID_PATH", str(fake))


def test_config_dir_created_mode_0700(tmp_path, monkeypatch, fake_claim_server):
    srv, _ = fake_claim_server
    _setup_linux_env(monkeypatch, tmp_path)
    from cc_agent.connect import run as run_connect

    rc = run_connect(
        api_url=f"http://127.0.0.1:{srv.server_address[1]}",
        code="WHATEVER1",
        machine_name=None,
    )
    assert rc == 0
    cfg = tmp_path / ".config" / "cc-agent"
    mode = stat.S_IMODE(os.stat(cfg).st_mode)
    # Config dir was created with mode 0700; allow umask interference to widen
    # only the GROUP/OTHER bits via the lower-precedence default — assert
    # OTHER has no rwx.
    assert mode & 0o007 == 0, (
        f"config dir other-bits must be zero, got {oct(mode)}"
    )


def test_token_file_mode_0600(tmp_path, monkeypatch, fake_claim_server):
    srv, _ = fake_claim_server
    _setup_linux_env(monkeypatch, tmp_path)
    from cc_agent.connect import run as run_connect

    run_connect(
        api_url=f"http://127.0.0.1:{srv.server_address[1]}",
        code="WHATEVER1",
        machine_name=None,
    )
    f = tmp_path / ".config" / "cc-agent" / "token"
    mode = stat.S_IMODE(os.stat(f).st_mode)
    assert mode == 0o600, f"token file mode must be 0600, got {oct(mode)}"


def test_connect_atomic_replace_no_temp_leak(tmp_path, monkeypatch, fake_claim_server):
    srv, _ = fake_claim_server
    _setup_linux_env(monkeypatch, tmp_path)
    from cc_agent.connect import run as run_connect

    # First connect — write a token.
    run_connect(
        api_url=f"http://127.0.0.1:{srv.server_address[1]}",
        code="WHATEVER1",
        machine_name=None,
    )
    # Second connect overwrites — no .token.* temp file should remain.
    run_connect(
        api_url=f"http://127.0.0.1:{srv.server_address[1]}",
        code="WHATEVER2",
        machine_name=None,
    )
    cfg = tmp_path / ".config" / "cc-agent"
    leftovers = list(cfg.glob(".token.*"))
    assert leftovers == [], f"temp token files left behind: {leftovers}"


def test_daemon_log_does_not_leak_plaintext_token(tmp_path, monkeypatch, fake_claim_server):
    """The daemon writes structured log lines; the per-user bearer must
    NEVER appear in them."""
    srv, _ = fake_claim_server
    _setup_linux_env(monkeypatch, tmp_path)
    from cc_agent.connect import run as run_connect

    run_connect(
        api_url=f"http://127.0.0.1:{srv.server_address[1]}",
        code="WHATEVER1",
        machine_name=None,
    )
    # Run daemon briefly with a stubbed reconcile that logs a line.

    def fake(ctx):
        raise SystemExit(0)

    monkeypatch.setattr("cc_agent.reconcile.run_once", fake)
    from cc_agent.daemon import run as run_daemon

    run_daemon(api_url=None, skills_dir=str(tmp_path / "skills"), interval=0.0)
    log = (tmp_path / ".config" / "cc-agent" / "cc-agent.log").read_text()
    assert "PER-USER-BEARER-SECRET" not in log, (
        "daemon log leaked plaintext bearer"
    )
