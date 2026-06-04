"""M9 step 7 — `install.sh` (main entrypoint).

End-to-end orchestrator: validate → docker compose build/up → bootstrap-admin
→ print-strings. The docker step is stubbed via CFO_DOCKER_COMPOSE_CMD so
the unit test never touches the daemon; the auth-and-admin endpoints are
mocked the same way as steps 2/5/6.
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
from urllib.parse import urlparse, parse_qs

import pytest


REPO_ROOT = Path(__file__).resolve().parent.parent
INSTALL = REPO_ROOT / "install.sh"


def _free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


class _StackHandler(BaseHTTPRequestHandler):
    """Plays /api/admin/bootstrap, /api/admin/managed-settings/download,
    /api/admin/cowork-config, plus a /.well-known/openid-configuration so
    `validate` can pass its discovery probe."""

    def log_message(self, *_a, **_kw) -> None:
        pass

    def do_GET(self) -> None:  # noqa: N802
        parts = urlparse(self.path)
        if parts.path == "/.well-known/openid-configuration":
            body = b'{"issuer":"http://127.0.0.1","authorization_endpoint":"x"}'
            self._reply(200, body)
            return
        if parts.path == "/api/admin/managed-settings/download":
            q = parse_qs(parts.query)
            os_param = (q.get("os") or [""])[0]
            blob = {
                "_os": os_param,
                "env": {"OTEL_EXPORTER_OTLP_ENDPOINT": "http://test:4318"},
            }
            self._reply(200, json.dumps(blob).encode("utf-8"))
            return
        if parts.path == "/api/admin/cowork-config":
            self._reply(
                200,
                json.dumps({"endpoint": "http://test:4318", "headers": ""}).encode(
                    "utf-8"
                ),
            )
            return
        self._reply(404, b"")

    def do_POST(self) -> None:  # noqa: N802
        parts = urlparse(self.path)
        length = int(self.headers.get("Content-Length", "0"))
        raw = self.rfile.read(length).decode("utf-8") if length else ""
        if parts.path == "/api/admin/bootstrap/init":
            self._reply(
                200,
                json.dumps({"one_time_code": "ABCDEFGH23456ABC"}).encode("utf-8"),
            )
            return
        if parts.path == "/api/admin/bootstrap":
            self.server.bootstrap_received.append(json.loads(raw))  # type: ignore[attr-defined]
            self._reply(
                200,
                json.dumps(
                    {"email": json.loads(raw).get("email"), "role": "admin"}
                ).encode("utf-8"),
            )
            return
        self._reply(404, b"")

    def _reply(self, code: int, body: bytes) -> None:
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)


@pytest.fixture
def stack_server():
    port = _free_port()
    server = HTTPServer(("127.0.0.1", port), _StackHandler)
    server.bootstrap_received = []  # type: ignore[attr-defined]
    t = threading.Thread(target=server.serve_forever, daemon=True)
    t.start()
    try:
        yield server, f"http://127.0.0.1:{port}"
    finally:
        server.shutdown()
        server.server_close()


def _write_env(path: Path, issuer: str) -> None:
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
    path.write_text("\n".join(f"{k}={v}" for k, v in pairs.items()) + "\n")


def test_main_runs_full_flow_with_stubbed_docker(tmp_path, stack_server) -> None:
    server, base = stack_server
    env_path = tmp_path / ".env"
    _write_env(env_path, base)
    # We log docker compose invocations to a file so we can assert order.
    log = tmp_path / "docker-calls.log"
    docker_stub = tmp_path / "docker-stub.sh"
    docker_stub.write_text(
        f"#!/usr/bin/env bash\nprintf '%s\\n' \"$*\" >> {log}\nexit 0\n"
    )
    docker_stub.chmod(0o755)

    env = {
        **os.environ,
        "CFO_ENV_FILE": str(env_path),
        "CFO_API_BASE": base,
        "CFO_BOOTSTRAP_URL": f"{base}/api/admin/bootstrap",
        "CFO_BOOTSTRAP_INIT_URL": f"{base}/api/admin/bootstrap/init",
        "CFO_DOCKER_COMPOSE_CMD": str(docker_stub),
    }
    result = subprocess.run(
        [
            "bash",
            str(INSTALL),
            "--profile",
            "minimal",
            "--admin-email",
            "admin@example.com",
        ],
        capture_output=True,
        text=True,
        env=env,
        cwd=tmp_path,
        timeout=20,
    )
    assert result.returncode == 0, (
        f"main flow failed; stdout={result.stdout!r} stderr={result.stderr!r}"
    )
    # validate ran
    assert ".env validates" in result.stdout
    # bootstrap-admin produced a code
    assert re.search(r"^ONE_TIME_CODE=[A-Z2-7]{16}$", result.stdout, re.MULTILINE)
    # print-strings emitted all five block headers
    for hdr in (
        "--- OTLP endpoint ---",
        "--- managed-settings (linux) ---",
        "--- managed-settings (macos) ---",
        "--- managed-settings (windows) ---",
        "--- Cowork config ---",
    ):
        assert hdr in result.stdout, f"missing block: {hdr}"
    # docker stub was invoked at least twice (build + up).
    calls = log.read_text() if log.exists() else ""
    assert "build" in calls, f"docker compose build not called; log={calls!r}"
    assert "up" in calls, f"docker compose up not called; log={calls!r}"
    # The bootstrap endpoint received the POST.
    assert server.bootstrap_received, "bootstrap endpoint never received POST"
    assert server.bootstrap_received[0]["email"] == "admin@example.com"


def test_main_with_grafana_profile_calls_overrides_first(
    tmp_path, stack_server
) -> None:
    server, base = stack_server
    env_path = tmp_path / ".env"
    _write_env(env_path, base)
    docker_stub = tmp_path / "docker-stub.sh"
    docker_stub.write_text("#!/usr/bin/env bash\nexit 0\n")
    docker_stub.chmod(0o755)

    env = {
        **os.environ,
        "CFO_ENV_FILE": str(env_path),
        "CFO_API_BASE": base,
        "CFO_BOOTSTRAP_URL": f"{base}/api/admin/bootstrap",
        "CFO_BOOTSTRAP_INIT_URL": f"{base}/api/admin/bootstrap/init",
        "CFO_DOCKER_COMPOSE_CMD": str(docker_stub),
        "CFO_OUTPUT_DIR": str(tmp_path),
    }
    result = subprocess.run(
        [
            "bash",
            str(INSTALL),
            "--profile",
            "with-grafana",
            "--admin-email",
            "admin@example.com",
        ],
        capture_output=True,
        text=True,
        env=env,
        cwd=tmp_path,
        timeout=20,
    )
    assert result.returncode == 0, result.stderr
    # The grafana overlay must exist now.
    assert (tmp_path / "compose.with-grafana.yaml").exists()


def test_main_writes_first_run_flag(tmp_path, stack_server) -> None:
    """cmd_main must add CFO_FIRST_RUN=1 to .env before docker compose up so
    the web container starts with the bootstrap surface open. Idempotent if
    the flag is already present (no duplicate lines)."""
    server, base = stack_server
    env_path = tmp_path / ".env"
    _write_env(env_path, base)
    docker_stub = tmp_path / "docker-stub.sh"
    docker_stub.write_text("#!/usr/bin/env bash\nexit 0\n")
    docker_stub.chmod(0o755)
    env = {
        **os.environ,
        "CFO_ENV_FILE": str(env_path),
        "CFO_API_BASE": base,
        "CFO_BOOTSTRAP_URL": f"{base}/api/admin/bootstrap",
        "CFO_BOOTSTRAP_INIT_URL": f"{base}/api/admin/bootstrap/init",
        "CFO_DOCKER_COMPOSE_CMD": str(docker_stub),
    }
    result = subprocess.run(
        [
            "bash",
            str(INSTALL),
            "--profile",
            "minimal",
            "--admin-email",
            "admin@example.com",
        ],
        capture_output=True,
        text=True,
        env=env,
        cwd=tmp_path,
        timeout=20,
    )
    assert result.returncode == 0, result.stderr
    contents = env_path.read_text()
    assert "CFO_FIRST_RUN=1" in contents, (
        f"CFO_FIRST_RUN=1 not added to .env after main run:\n{contents}"
    )
    assert contents.count("CFO_FIRST_RUN=") == 1, (
        f"CFO_FIRST_RUN should appear exactly once:\n{contents}"
    )

    # Second run: still exactly one CFO_FIRST_RUN= line (idempotent).
    result2 = subprocess.run(
        [
            "bash",
            str(INSTALL),
            "--profile",
            "minimal",
            "--admin-email",
            "admin@example.com",
        ],
        capture_output=True,
        text=True,
        env=env,
        cwd=tmp_path,
        timeout=20,
    )
    assert result2.returncode == 0, result2.stderr
    contents2 = env_path.read_text()
    assert contents2.count("CFO_FIRST_RUN=") == 1, (
        f"CFO_FIRST_RUN duplicated on second run:\n{contents2}"
    )


def test_main_force_recreates_only_web_service(tmp_path, stack_server) -> None:
    """The compose up MUST pass `--force-recreate web` (not bare
    `--force-recreate`) so the env-var flip picks up without recreating
    Postgres/ClickHouse/Caddy/mock-oidc."""
    server, base = stack_server
    env_path = tmp_path / ".env"
    _write_env(env_path, base)
    log = tmp_path / "docker-calls.log"
    docker_stub = tmp_path / "docker-stub.sh"
    docker_stub.write_text(
        f"#!/usr/bin/env bash\nprintf '%s\\n' \"$*\" >> {log}\nexit 0\n"
    )
    docker_stub.chmod(0o755)
    env = {
        **os.environ,
        "CFO_ENV_FILE": str(env_path),
        "CFO_API_BASE": base,
        "CFO_BOOTSTRAP_URL": f"{base}/api/admin/bootstrap",
        "CFO_BOOTSTRAP_INIT_URL": f"{base}/api/admin/bootstrap/init",
        "CFO_DOCKER_COMPOSE_CMD": str(docker_stub),
    }
    result = subprocess.run(
        [
            "bash",
            str(INSTALL),
            "--profile",
            "minimal",
            "--admin-email",
            "admin@example.com",
        ],
        capture_output=True,
        text=True,
        env=env,
        cwd=tmp_path,
        timeout=20,
    )
    assert result.returncode == 0, result.stderr
    calls = log.read_text() if log.exists() else ""
    up_lines = [line for line in calls.splitlines() if " up " in (" " + line + " ")]
    assert up_lines, f"no `up` command logged; full log:\n{calls}"
    final_up = up_lines[-1]
    assert "--force-recreate web" in final_up, (
        f"final up must scope --force-recreate to the `web` service only; "
        f"got: {final_up!r}"
    )
    # Must NOT be a bare --force-recreate (no service argument) — that would
    # recreate the entire stack.
    assert "--force-recreate web" in final_up
    # Guard the negative shape explicitly: --force-recreate followed by
    # something that is not `web` (or a flag) would fail this Anti.
    import re as _re

    bare = _re.search(r"--force-recreate(?!\s+web\b)", final_up)
    assert not bare, f"--force-recreate must be followed by `web`; got: {final_up!r}"


def test_main_requires_admin_email(tmp_path, stack_server) -> None:
    server, base = stack_server
    env_path = tmp_path / ".env"
    _write_env(env_path, base)
    docker_stub = tmp_path / "docker-stub.sh"
    docker_stub.write_text("#!/usr/bin/env bash\nexit 0\n")
    docker_stub.chmod(0o755)
    env = {
        **os.environ,
        "CFO_ENV_FILE": str(env_path),
        "CFO_DOCKER_COMPOSE_CMD": str(docker_stub),
    }
    result = subprocess.run(
        ["bash", str(INSTALL), "--profile", "minimal"],
        capture_output=True,
        text=True,
        env=env,
        cwd=tmp_path,
        timeout=20,
    )
    assert result.returncode != 0
    assert "admin-email" in (result.stdout + result.stderr).lower()
