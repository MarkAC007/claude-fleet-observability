"""M9 step 2 — `install.sh validate`.

Spawns a thread-local HTTP server to play the role of the OIDC issuer,
generates a small .env, runs `bash install.sh validate` in the repo with
that .env, and asserts:

  * exit 0 on a fully valid .env;
  * non-zero + 'missing required key' stderr when a required key is absent;
  * non-zero + 'OIDC discovery unreachable' stderr when the discovery URL
    refuses connections.

install.sh runs in a `cwd=tmp_path` checkout-shape directory: the real
install.sh + brand/ are symlinked in so the script can find its sibling
heredocs, but .env is the test's tmp file.
"""

from __future__ import annotations

import os
import socket
import subprocess
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

import pytest


REPO_ROOT = Path(__file__).resolve().parent.parent
INSTALL = REPO_ROOT / "install.sh"


REQUIRED_KEYS = (
    "CFO_HOST_HTTP_PORT",
    "POSTGRES_USER",
    "POSTGRES_PASSWORD",
    "POSTGRES_DB",
    "CLICKHOUSE_USER",
    "CLICKHOUSE_PASSWORD",
    "CLICKHOUSE_DB",
    "ORG_NAME",
    "CFO_OIDC_ISSUER_URL",
    "CFO_OIDC_CLIENT_ID",
    "CFO_OIDC_CLIENT_SECRET",
)


def _free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


class _DiscoveryHandler(BaseHTTPRequestHandler):
    def log_message(self, *_a, **_kw) -> None:  # noqa: D401 — silence test noise
        pass

    def do_GET(self) -> None:  # noqa: N802
        if self.path == "/.well-known/openid-configuration":
            body = (
                b'{"issuer":"http://127.0.0.1","authorization_endpoint":"x"}'
            )
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
            return
        self.send_response(404)
        self.end_headers()


@pytest.fixture
def discovery_server():
    port = _free_port()
    server = HTTPServer(("127.0.0.1", port), _DiscoveryHandler)
    t = threading.Thread(target=server.serve_forever, daemon=True)
    t.start()
    try:
        yield f"http://127.0.0.1:{port}"
    finally:
        server.shutdown()
        server.server_close()


def _write_env(path: Path, issuer: str, *, omit: str | None = None) -> None:
    pairs = {
        "CFO_HOST_HTTP_PORT": "7780",
        "POSTGRES_USER": "cfo",
        "POSTGRES_PASSWORD": "cfo",
        "POSTGRES_DB": "cfo",
        "CLICKHOUSE_USER": "cfo",
        "CLICKHOUSE_PASSWORD": "cfo",
        "CLICKHOUSE_DB": "cfo",
        "ORG_NAME": "Test Co",
        "CFO_OIDC_ISSUER_URL": issuer,
        "CFO_OIDC_CLIENT_ID": "cfo",
        "CFO_OIDC_CLIENT_SECRET": "secret",
    }
    if omit:
        pairs.pop(omit)
    path.write_text("\n".join(f"{k}={v}" for k, v in pairs.items()) + "\n")


def _run_validate(env_path: Path) -> subprocess.CompletedProcess[str]:
    # install.sh resolves .env via CFO_ENV_FILE; the script must respect it.
    env = {**os.environ, "CFO_ENV_FILE": str(env_path)}
    return subprocess.run(
        ["bash", str(INSTALL), "validate"],
        capture_output=True,
        text=True,
        env=env,
        cwd=REPO_ROOT,
        timeout=20,
    )


def test_validate_accepts_a_complete_env(tmp_path, discovery_server) -> None:
    env_path = tmp_path / ".env"
    _write_env(env_path, discovery_server)
    result = _run_validate(env_path)
    assert result.returncode == 0, (
        f"validate failed on a complete .env; "
        f"stdout={result.stdout!r} stderr={result.stderr!r}"
    )


@pytest.mark.parametrize("missing_key", REQUIRED_KEYS)
def test_validate_rejects_missing_key(
    tmp_path, discovery_server, missing_key
) -> None:
    env_path = tmp_path / ".env"
    _write_env(env_path, discovery_server, omit=missing_key)
    result = _run_validate(env_path)
    assert result.returncode != 0
    combined = result.stdout + result.stderr
    assert "missing required key" in combined.lower()
    assert missing_key in combined


def test_validate_rejects_unreachable_oidc_discovery(tmp_path) -> None:
    # Point OIDC_ISSUER_URL at a guaranteed-closed port.
    bad_port = _free_port()
    env_path = tmp_path / ".env"
    _write_env(env_path, f"http://127.0.0.1:{bad_port}")
    result = _run_validate(env_path)
    assert result.returncode != 0
    combined = result.stdout + result.stderr
    assert "oidc discovery unreachable" in combined.lower(), combined
