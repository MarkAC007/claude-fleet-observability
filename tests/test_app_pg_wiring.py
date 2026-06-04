"""M9.1 step 11 — lifespan wires every Pg store when CFO_DB_DSN is set.

With CFO_DB_DSN unset, every store stays InMemory (the unit-test path is
byte-identical to pre-M9.1). With CFO_DB_DSN set, lifespan swaps each store
to its psycopg-backed sibling. We monkey-patch `psycopg.connect` to a stub
so the test doesn't need a real Postgres.
"""

from __future__ import annotations

import pytest

from cfo_web import (
    agent_release_store as agent_release_mod,
    agent_tokens as tokens_mod,
    audit_log as audit_mod,
    brand_store as brand_mod,
    local_auth as local_mod,
    mcp_allowlist_store as mcp_mod,
    settings_store as settings_mod,
    skills_store as skills_mod,
    users as users_mod,
)
from cfo_web.agent_release_store import InMemoryAgentReleaseStore, PgAgentReleaseStore
from cfo_web.agent_tokens import InMemoryAgentTokenStore, PgAgentTokenStore
from cfo_web.audit_log import InMemoryAuditLogStore, PgAuditLogStore
from cfo_web.brand_store import InMemoryBrandStore, PostgresBrandStore
from cfo_web.local_auth import InMemoryLocalStore, PgLocalStore
from cfo_web.mcp_allowlist_store import InMemoryMcpAllowlistStore, PgMcpAllowlistStore
from cfo_web.settings_store import (
    InMemoryRedactionRulesStore,
    InMemoryTelemetrySettingsStore,
    PgRedactionRulesStore,
    PgTelemetrySettingsStore,
)
from cfo_web.skills_store import (
    InMemorySkillsRegistryStore,
    InMemorySkillOptinsStore,
    PgSkillsRegistryStore,
    PgSkillOptinsStore,
)
from cfo_web.users import InMemoryUserStore, PgUserStore


@pytest.fixture(autouse=True)
def _reset_stores():
    """Force every store back to a fresh InMemory before+after each test."""
    fresh = [
        (users_mod, "_STORE", InMemoryUserStore()),
        (audit_mod, "_STORE", InMemoryAuditLogStore()),
        (skills_mod, "_skills_store", InMemorySkillsRegistryStore()),
        (skills_mod, "_optins_store", InMemorySkillOptinsStore()),
        (mcp_mod, "_store", InMemoryMcpAllowlistStore()),
        (tokens_mod, "_store", InMemoryAgentTokenStore()),
        (agent_release_mod, "_store", InMemoryAgentReleaseStore()),
        (local_mod, "_STORE", InMemoryLocalStore()),
        (settings_mod, "_TELEMETRY_STORE", InMemoryTelemetrySettingsStore()),
        (settings_mod, "_REDACTION_STORE", InMemoryRedactionRulesStore()),
        (brand_mod, "_brand_store", InMemoryBrandStore()),
    ]
    for mod, name, val in fresh:
        setattr(mod, name, val)
    yield
    for mod, name, val in fresh:
        setattr(mod, name, type(val)())


async def _run_lifespan():
    from cfo_web.app import app, lifespan

    async with lifespan(app):
        pass


@pytest.mark.asyncio
async def test_no_dsn_keeps_inmemory(monkeypatch):
    """With CFO_DB_DSN unset, every store stays InMemory after lifespan."""
    monkeypatch.delenv("CFO_DB_DSN", raising=False)
    await _run_lifespan()

    from cfo_web.audit_log import get_audit_log_store
    from cfo_web.brand_store import get_brand_store
    from cfo_web.users import get_user_store
    from cfo_web.skills_store import get_skills_store, get_optins_store
    from cfo_web.mcp_allowlist_store import get_mcp_allowlist_store
    from cfo_web.agent_tokens import get_agent_token_store
    from cfo_web.agent_release_store import get_agent_release_store
    from cfo_web.local_auth import get_local_store
    from cfo_web.settings_store import (
        get_telemetry_settings_store,
        get_redaction_rules_store,
    )

    assert isinstance(get_audit_log_store(), InMemoryAuditLogStore)
    assert isinstance(get_user_store(), InMemoryUserStore)
    assert isinstance(get_skills_store(), InMemorySkillsRegistryStore)
    assert isinstance(get_optins_store(), InMemorySkillOptinsStore)
    assert isinstance(get_mcp_allowlist_store(), InMemoryMcpAllowlistStore)
    assert isinstance(get_agent_token_store(), InMemoryAgentTokenStore)
    assert isinstance(get_agent_release_store(), InMemoryAgentReleaseStore)
    assert isinstance(get_local_store(), InMemoryLocalStore)
    assert isinstance(get_telemetry_settings_store(), InMemoryTelemetrySettingsStore)
    assert isinstance(get_redaction_rules_store(), InMemoryRedactionRulesStore)
    assert isinstance(get_brand_store(), InMemoryBrandStore)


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


def _stub_connect(_dsn, *_a, **_kw):
    return _StubConn()


@pytest.mark.asyncio
async def test_dsn_set_swaps_every_store_to_pg(monkeypatch):
    """With CFO_DB_DSN set, every *Store is swapped to its Pg* sibling."""
    monkeypatch.setenv("CFO_DB_DSN", "postgresql://fake/cfo")
    # Stub psycopg so the lifespan smoke calls (e.g. PgAgentReleaseStore.get()
    # in seed_bootstrap_admin path) don't need a real Postgres.
    import psycopg

    monkeypatch.setattr(psycopg, "connect", _stub_connect)

    await _run_lifespan()

    from cfo_web.audit_log import get_audit_log_store
    from cfo_web.brand_store import get_brand_store
    from cfo_web.users import get_user_store
    from cfo_web.skills_store import get_skills_store, get_optins_store
    from cfo_web.mcp_allowlist_store import get_mcp_allowlist_store
    from cfo_web.agent_tokens import get_agent_token_store
    from cfo_web.agent_release_store import get_agent_release_store
    from cfo_web.local_auth import get_local_store
    from cfo_web.settings_store import (
        get_telemetry_settings_store,
        get_redaction_rules_store,
    )

    assert isinstance(get_audit_log_store(), PgAuditLogStore)
    assert isinstance(get_user_store(), PgUserStore)
    assert isinstance(get_skills_store(), PgSkillsRegistryStore)
    assert isinstance(get_optins_store(), PgSkillOptinsStore)
    assert isinstance(get_mcp_allowlist_store(), PgMcpAllowlistStore)
    assert isinstance(get_agent_token_store(), PgAgentTokenStore)
    assert isinstance(get_agent_release_store(), PgAgentReleaseStore)
    assert isinstance(get_local_store(), PgLocalStore)
    assert isinstance(get_telemetry_settings_store(), PgTelemetrySettingsStore)
    assert isinstance(get_redaction_rules_store(), PgRedactionRulesStore)
    # PostgresBrandStore: latent M7 wiring landed alongside M9.1.
    assert isinstance(get_brand_store(), PostgresBrandStore)
