"""M8 step 3 — lifespan wires PgAuditLogStore when CFO_DB_DSN is set."""

from __future__ import annotations

import asyncio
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


class _StubConn:
    def cursor(self):
        return _StubCur()

    def commit(self):
        pass

    def close(self):
        pass

    def __enter__(self):
        return self

    def __exit__(self, *_a):
        return False


class _StubCur:
    def execute(self, *_a, **_kw):
        pass

    def fetchone(self):
        return None

    def fetchall(self):
        return []

    def __enter__(self):
        return self

    def __exit__(self, *_a):
        return False


def test_lifespan_wires_pg_store_when_dsn_set(monkeypatch):
    monkeypatch.setenv("CFO_DB_DSN", "postgresql://u@h/db")
    # M9.1: the lifespan now invokes _apply_schema_idempotent which needs
    # the stub connection to support the context-manager protocol. Use a
    # proper stub conn instead of bare object().
    import psycopg as real_psycopg

    monkeypatch.setattr(real_psycopg, "connect", lambda *a, **kw: _StubConn())
    # Stub seed_bootstrap_admin and seed_bundle so lifespan side-effects
    # don't trip on missing DB or skill-bundle.
    with patch("cfo_web.app.seed_bootstrap_admin"), patch("cfo_web.app.seed_bundle"):
        _run_lifespan(monkeypatch)
    assert isinstance(audit_mod.get_audit_log_store(), audit_mod.PgAuditLogStore)


def test_lifespan_leaves_inmemory_when_dsn_unset(monkeypatch):
    monkeypatch.delenv("CFO_DB_DSN", raising=False)
    with patch("cfo_web.app.seed_bootstrap_admin"), patch("cfo_web.app.seed_bundle"):
        _run_lifespan(monkeypatch)
    # InMemoryAuditLogStore remains the default; the lifespan didn't
    # overwrite it because no DSN was set.
    assert isinstance(audit_mod.get_audit_log_store(), audit_mod.InMemoryAuditLogStore)
