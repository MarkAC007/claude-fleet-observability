"""M8 step 3 — lifespan wires PgAuditLogStore when CFO_DB_DSN is set."""

from __future__ import annotations

import asyncio
import importlib
from unittest.mock import patch

import pytest

from cfo_web import audit_log as audit_mod


@pytest.fixture(autouse=True)
def reset_audit_store():
    original = audit_mod.get_audit_log_store()
    try:
        audit_mod.set_audit_log_store(audit_mod.InMemoryAuditLogStore())
        yield
    finally:
        audit_mod.set_audit_log_store(original)


def _run_lifespan(monkeypatch):
    # Import lazily — `app.py` reads env at lifespan call time.
    from cfo_web import app as app_mod

    async def go():
        async with app_mod.lifespan(app_mod.app):
            pass

    return asyncio.run(go())


def test_lifespan_wires_pg_store_when_dsn_set(monkeypatch):
    monkeypatch.setenv("CFO_DB_DSN", "postgresql://u@h/db")
    # Stub psycopg.connect so we never touch a real DB.
    fake_psycopg = type("M", (), {})()
    fake_psycopg.connect = lambda *a, **kw: object()
    monkeypatch.setitem(__import__("sys").modules, "psycopg", fake_psycopg)
    # Stub seed_bootstrap_admin and seed_bundle so lifespan side-effects
    # don't trip on missing DB or skill-bundle.
    with patch("cfo_web.app.seed_bootstrap_admin"), \
         patch("cfo_web.app.seed_bundle"):
        _run_lifespan(monkeypatch)
    assert isinstance(audit_mod.get_audit_log_store(), audit_mod.PgAuditLogStore)


def test_lifespan_leaves_inmemory_when_dsn_unset(monkeypatch):
    monkeypatch.delenv("CFO_DB_DSN", raising=False)
    with patch("cfo_web.app.seed_bootstrap_admin"), \
         patch("cfo_web.app.seed_bundle"):
        _run_lifespan(monkeypatch)
    # InMemoryAuditLogStore remains the default; the lifespan didn't
    # overwrite it because no DSN was set.
    assert isinstance(audit_mod.get_audit_log_store(), audit_mod.InMemoryAuditLogStore)
