"""GH #85 / CFO-01 + CFO-02 — refuse-to-boot on default secrets.

A deployment that inherits the .env.example placeholders for the session
secret or the agent bearer token exposes a complete authentication
bypass (session-cookie forgery) + a default-bearer telemetry-ingest
bypass. The boot guard mirrors the operator-runbook discipline already
applied to the bootstrap admin password.

Tests reload the cfo_web.app module under controlled env to exercise
the guard at module-import time.
"""

from __future__ import annotations

from importlib import reload

import pytest


def _reload_app(monkeypatch, **env: str | None):
    """Reload cfo_web.app under the given env. Returns the module."""
    # Minimal env for module import.
    monkeypatch.setenv("CFO_OIDC_ISSUER_URL", "http://issuer.test")
    monkeypatch.setenv("CFO_OIDC_CLIENT_ID", "test")
    monkeypatch.setenv("CFO_OIDC_CLIENT_SECRET", "test")
    monkeypatch.setenv("CFO_OIDC_REDIRECT_URI", "http://test/cb")
    monkeypatch.delenv("CFO_DB_DSN", raising=False)
    for k, v in env.items():
        if v is None:
            monkeypatch.delenv(k, raising=False)
        else:
            monkeypatch.setenv(k, v)
    import cfo_web.app as appmod

    return reload(appmod)


def test_boot_refuses_default_session_secret(monkeypatch):
    """The dev-default session secret IS the public exploit vector;
    refuse to boot on it."""
    with pytest.raises(RuntimeError, match=r"CFO_SESSION_SECRET"):
        _reload_app(
            monkeypatch,
            CFO_SESSION_SECRET="dev-secret-change-me",
            CFO_AGENT_TOKEN="any-non-default-token",
            CFO_ALLOW_DEFAULT_SECRETS=None,
        )


def test_boot_refuses_default_agent_token(monkeypatch):
    """Default agent token lets anyone post fabricated metrics/logs and
    read the skills API; refuse to boot on it."""
    with pytest.raises(RuntimeError, match=r"CFO_AGENT_TOKEN"):
        _reload_app(
            monkeypatch,
            CFO_SESSION_SECRET="strong-session-secret",
            CFO_AGENT_TOKEN="dev-agent-token-change-me",
            CFO_ALLOW_DEFAULT_SECRETS=None,
        )


def test_boot_refuses_lists_all_offenders(monkeypatch):
    """Both defaults present → single error mentions both so operator
    fixes them in one pass instead of bouncing between two reboots."""
    with pytest.raises(RuntimeError) as excinfo:
        _reload_app(
            monkeypatch,
            CFO_SESSION_SECRET="dev-secret-change-me",
            CFO_AGENT_TOKEN="dev-agent-token-change-me",
            CFO_ALLOW_DEFAULT_SECRETS=None,
        )
    msg = str(excinfo.value)
    assert "CFO_SESSION_SECRET" in msg
    assert "CFO_AGENT_TOKEN" in msg


def test_boot_succeeds_with_strong_secrets(monkeypatch):
    """Non-default values bypass the guard."""
    appmod = _reload_app(
        monkeypatch,
        CFO_SESSION_SECRET="a" * 64,
        CFO_AGENT_TOKEN="b" * 64,
        CFO_ALLOW_DEFAULT_SECRETS=None,
    )
    assert appmod.app is not None


def test_dev_override_bypasses_guard(monkeypatch):
    """CFO_ALLOW_DEFAULT_SECRETS=1 lets dev `docker compose up` boot on
    the .env.example values — explicitly opt-in, never the default."""
    appmod = _reload_app(
        monkeypatch,
        CFO_SESSION_SECRET="dev-secret-change-me",
        CFO_AGENT_TOKEN="dev-agent-token-change-me",
        CFO_ALLOW_DEFAULT_SECRETS="1",
    )
    assert appmod.app is not None


def test_boot_succeeds_when_agent_token_unset(monkeypatch):
    """An unset agent token is allowed — the deployment may not run any
    OTLP collectors and disable bearer auth entirely. The guard only
    fires when the env var is set TO THE PUBLIC DEFAULT."""
    appmod = _reload_app(
        monkeypatch,
        CFO_SESSION_SECRET="c" * 64,
        CFO_AGENT_TOKEN=None,
        CFO_ALLOW_DEFAULT_SECRETS=None,
    )
    assert appmod.app is not None
