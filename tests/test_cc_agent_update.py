"""M6 step 16 — cc-agent update subcommand.

Verifies the cosign-keyless update path:
- Happy path: server release pointer + signed bundle → atomic replace +
  --check-self exec returns 0.
- cosign binary missing → exit 5 (refuse without verification).
- cosign verify fails → exit 6, no file change.
- New-binary --check-self fails → backup restored.

Anti: silent skip of cosign — both missing-cosign and failed-cosign produce
a non-zero exit with the original binary preserved.
"""

from __future__ import annotations

import json

import pytest


@pytest.fixture
def update_env(tmp_path, monkeypatch):
    """Set up token file + a stub `current binary` file the agent will replace."""

    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.delenv("XDG_CONFIG_HOME", raising=False)
    import platform

    monkeypatch.setattr(platform, "system", lambda: "Linux")

    token_dir = tmp_path / ".config" / "cc-agent"
    token_dir.mkdir(parents=True)
    (token_dir / "token").write_text(
        json.dumps(
            {
                "token": "t-abc",
                "machine_id": "mach-A",
                "machine_name": "alice",
                "api_url": "http://localhost",
                "issued_at": "2026-01-01T00:00:00+00:00",
            }
        )
    )

    current = tmp_path / "cc-agent.pyz"
    current.write_bytes(b"old-binary-bytes")
    return tmp_path, current


def _fake_release_response(server_url: str = "http://example.com"):
    return {
        "channel": "stable",
        "current_version": "0.2.0",
        "min_compatible_version": "0.1.0",
        "release_url_template": None,
        "updated_at": "2026-06-01T00:00:00+00:00",
        "platforms": {
            "linux_x86_64": {
                "url": f"{server_url}/dl/cc-agent-linux_x86_64.pyz",
                "signature_url": f"{server_url}/dl/cc-agent-linux_x86_64.pyz.sig.bundle",
            },
        },
        "cosign_identity_regex": r"^https://github\.com/MarkAC007/claude-fleet-observability/",
        "cosign_oidc_issuer": "https://token.actions.githubusercontent.com",
    }


def _patch_httpx(monkeypatch, release: dict, binary_bytes: bytes, bundle_bytes: bytes):
    import httpx

    class StubClient:
        def __init__(self, *a, **kw):
            pass

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

        def get(self, url, **kw):
            if "release" in url:
                req = httpx.Request("GET", url)
                return httpx.Response(200, json=release, request=req)
            if url.endswith(".sig.bundle"):
                req = httpx.Request("GET", url)
                return httpx.Response(200, content=bundle_bytes, request=req)
            if url.endswith(".pyz"):
                req = httpx.Request("GET", url)
                return httpx.Response(200, content=binary_bytes, request=req)
            req = httpx.Request("GET", url)
            return httpx.Response(404, request=req)

    monkeypatch.setattr(httpx, "Client", StubClient)


def test_update_happy_path(update_env, monkeypatch):
    tmp_path, current = update_env
    release = _fake_release_response()
    new_bytes = b"new-binary-bytes"
    _patch_httpx(monkeypatch, release, new_bytes, b"bundle-data")

    # cosign verify returns success; self-check returns success.
    calls: list[list[str]] = []

    def fake_run(cmd, **kw):
        calls.append(cmd)
        import subprocess

        return subprocess.CompletedProcess(cmd, 0, stdout="", stderr="")

    monkeypatch.setattr("cc_agent.update._run", fake_run)
    monkeypatch.setattr("cc_agent.update._cosign_present", lambda: True)
    # Point the agent at our stub current binary.
    monkeypatch.setattr("cc_agent.update._current_binary_path", lambda: current)

    from cc_agent.update import run

    rc = run(api_url="http://example.com", dry_run=False)
    assert rc == 0
    # Binary replaced.
    assert current.read_bytes() == new_bytes
    # cosign was called with verify-blob.
    assert any("verify-blob" in c for c in calls)
    # Backup exists (rollback path).
    assert (current.with_suffix(".bak.pyz")).exists()


def test_update_cosign_missing_returns_5(update_env, monkeypatch):
    tmp_path, current = update_env
    release = _fake_release_response()
    _patch_httpx(monkeypatch, release, b"new-bytes", b"bundle")
    monkeypatch.setattr("cc_agent.update._cosign_present", lambda: False)
    monkeypatch.setattr("cc_agent.update._current_binary_path", lambda: current)

    from cc_agent.update import run

    rc = run(api_url="http://example.com", dry_run=False)
    assert rc == 5
    assert current.read_bytes() == b"old-binary-bytes"


def test_update_cosign_fail_returns_6_no_change(update_env, monkeypatch):
    tmp_path, current = update_env
    release = _fake_release_response()
    _patch_httpx(monkeypatch, release, b"new-bytes", b"bundle")
    monkeypatch.setattr("cc_agent.update._cosign_present", lambda: True)
    monkeypatch.setattr("cc_agent.update._current_binary_path", lambda: current)

    def fake_run(cmd, **kw):
        import subprocess

        if "verify-blob" in cmd:
            return subprocess.CompletedProcess(cmd, 1, stdout="", stderr="bad sig")
        return subprocess.CompletedProcess(cmd, 0, stdout="", stderr="")

    monkeypatch.setattr("cc_agent.update._run", fake_run)

    from cc_agent.update import run

    rc = run(api_url="http://example.com", dry_run=False)
    assert rc == 6
    assert current.read_bytes() == b"old-binary-bytes"


def test_update_self_check_fail_restores_backup(update_env, monkeypatch):
    tmp_path, current = update_env
    release = _fake_release_response()
    _patch_httpx(monkeypatch, release, b"corrupt-binary", b"bundle")
    monkeypatch.setattr("cc_agent.update._cosign_present", lambda: True)
    monkeypatch.setattr("cc_agent.update._current_binary_path", lambda: current)

    def fake_run(cmd, **kw):
        import subprocess

        if "verify-blob" in cmd:
            return subprocess.CompletedProcess(cmd, 0, stdout="", stderr="")
        if "--check-self" in cmd:
            return subprocess.CompletedProcess(cmd, 1, stdout="", stderr="boot failed")
        return subprocess.CompletedProcess(cmd, 0, stdout="", stderr="")

    monkeypatch.setattr("cc_agent.update._run", fake_run)

    from cc_agent.update import run

    rc = run(api_url="http://example.com", dry_run=False)
    assert rc == 7
    # Old binary restored from backup.
    assert current.read_bytes() == b"old-binary-bytes"
