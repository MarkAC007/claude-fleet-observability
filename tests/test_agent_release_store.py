"""M6 agent release config store — singleton row covering the daemon's
release pointer (channel, current_version, min_compatible_version,
release_url_template).

The store seeds defaults on first read and supports admin mutation of any
subset of fields via `update`. Subsequent reads see the updated values.

Anti: get() never returns None — the singleton row is materialised lazily on
first access if absent.
"""

from __future__ import annotations

from cfo_web.agent_release_store import (
    InMemoryAgentReleaseStore,
    ReleaseConfig,
)


def test_first_read_seeds_defaults():
    store = InMemoryAgentReleaseStore()
    cfg = store.get()
    assert isinstance(cfg, ReleaseConfig)
    assert cfg.channel == "stable"
    assert cfg.current_version is None
    assert cfg.min_compatible_version is None
    assert cfg.release_url_template is None


def test_update_writes_partial_fields():
    store = InMemoryAgentReleaseStore()
    cfg = store.update(
        actor_user_id=1,
        current_version="0.1.0",
        min_compatible_version="0.1.0",
    )
    assert cfg.current_version == "0.1.0"
    assert cfg.min_compatible_version == "0.1.0"
    assert cfg.channel == "stable"  # untouched, default preserved


def test_update_preserves_unchanged_fields():
    store = InMemoryAgentReleaseStore()
    store.update(actor_user_id=1, current_version="0.1.0")
    cfg = store.update(actor_user_id=1, min_compatible_version="0.1.0")
    assert cfg.current_version == "0.1.0"
    assert cfg.min_compatible_version == "0.1.0"


def test_update_records_actor_and_timestamp():
    store = InMemoryAgentReleaseStore()
    before = store.get()
    after = store.update(actor_user_id=42, current_version="0.2.0")
    assert after.updated_at >= before.updated_at


def test_update_rejects_unknown_field():
    store = InMemoryAgentReleaseStore()
    try:
        store.update(actor_user_id=1, banana="0.1.0")  # type: ignore[arg-type]
    except TypeError:
        return  # accepted
    raise AssertionError("update must reject unknown field names")


def test_update_release_url_template_round_trip():
    store = InMemoryAgentReleaseStore()
    cfg = store.update(
        actor_user_id=1,
        release_url_template="https://example.com/cc-agent/{version}/{platform}.pyz",
    )
    assert "{version}" in cfg.release_url_template
    again = store.get()
    assert again.release_url_template == cfg.release_url_template
