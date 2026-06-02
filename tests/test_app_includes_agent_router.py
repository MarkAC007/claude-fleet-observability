"""M6 step 11 — app wiring assertion.

The M6 agent router is included in cfo_web.app and registers all the
expected M6 routes. This is the catch-all that fires when someone forgets
to wire a route or accidentally drops one during a refactor.
"""

from __future__ import annotations

import os


_EXPECTED = {
    ("POST", "/api/agent/connect-code"),
    ("POST", "/api/agent/claim"),
    ("GET", "/api/agent/tokens"),
    ("DELETE", "/api/agent/tokens/{token_id}"),
    ("GET", "/api/agent/release"),
    ("PUT", "/api/agent/release"),
}


def test_agent_router_registered():
    os.environ.setdefault("CFO_SESSION_SECRET", "test")
    os.environ.setdefault("CFO_OIDC_ISSUER_URL", "http://mock-oidc.example/")
    os.environ.setdefault("CFO_OIDC_CLIENT_ID", "cfo-test")
    os.environ.setdefault("CFO_OIDC_CLIENT_SECRET", "x")
    os.environ.setdefault("CFO_OIDC_REDIRECT_URI", "http://localhost/auth/callback")
    os.environ.setdefault("CFO_SKILL_BUNDLE_ROOT", "/tmp/cfo-no-such-bundle-dir")
    from cfo_web.app import app

    present: set[tuple[str, str]] = set()
    for r in app.routes:
        path = getattr(r, "path", None)
        methods = getattr(r, "methods", None) or set()
        if path is None:
            continue
        for m in methods:
            present.add((m, path))

    missing = _EXPECTED - present
    assert not missing, f"M6 agent routes missing from app: {missing}"


def test_release_config_seeded_on_startup():
    """The singleton release config row is materialised on first read; this
    is the lifespan idempotence guarantee."""

    from cfo_web.agent_release_store import (
        InMemoryAgentReleaseStore,
        set_agent_release_store,
        get_agent_release_store,
    )

    set_agent_release_store(InMemoryAgentReleaseStore())
    cfg1 = get_agent_release_store().get()
    cfg2 = get_agent_release_store().get()
    assert cfg1.channel == "stable"
    assert cfg2 is cfg1, "second get() must return the same materialised row"
