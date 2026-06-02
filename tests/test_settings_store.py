"""M4 settings_store: TelemetrySettings + RedactionRule round-trips.

InMemory impls only — psycopg variants land later (M2 pattern). The store
keeps Postgres testcontainers off the unit-test critical path.
"""

from __future__ import annotations

from cfo_web.settings_store import (
    InMemoryRedactionRulesStore,
    InMemoryTelemetrySettingsStore,
    RedactionRule,
    TelemetrySettings,
)


def test_telemetry_settings_defaults(monkeypatch):
    # Fresh install with no env-derived base URL: empty endpoint signals
    # "operator has not configured this yet". The legacy
    # https://collector.example.com placeholder (GH #34) is no longer
    # the default — operators were pasting it into managed-settings blobs
    # by accident.
    monkeypatch.delenv("CFO_OTLP_ENDPOINT", raising=False)
    monkeypatch.delenv("CFO_PUBLIC_BASE_URL", raising=False)
    store = InMemoryTelemetrySettingsStore()
    row = store.get()
    # All OTEL_LOG_* flags default OFF (DESIGN §9 "off by default").
    assert row.log_user_prompts is False
    assert row.log_tool_details is False
    assert row.log_tool_content is False
    assert row.otlp_endpoint == ""
    assert row.otlp_protocol == "http/json"
    assert row.otlp_headers == ""


def test_telemetry_settings_default_derives_from_public_base_url(monkeypatch):
    monkeypatch.delenv("CFO_OTLP_ENDPOINT", raising=False)
    monkeypatch.setenv("CFO_PUBLIC_BASE_URL", "https://cfo.acme.com:7780/")
    store = InMemoryTelemetrySettingsStore()
    row = store.get()
    # Trailing slash stripped so paths concatenate cleanly.
    assert row.otlp_endpoint == "https://cfo.acme.com:7780"


def test_telemetry_settings_default_respects_explicit_override(monkeypatch):
    monkeypatch.setenv("CFO_OTLP_ENDPOINT", "https://otel.acme.com/v1/")
    monkeypatch.setenv("CFO_PUBLIC_BASE_URL", "https://different.example/")
    store = InMemoryTelemetrySettingsStore()
    row = store.get()
    assert row.otlp_endpoint == "https://otel.acme.com/v1"


def test_telemetry_settings_update_roundtrip():
    store = InMemoryTelemetrySettingsStore()
    new = TelemetrySettings(
        log_user_prompts=True,
        log_tool_details=True,
        log_tool_content=False,
        otlp_endpoint="https://otel.acme.com",
        otlp_protocol="grpc",
        otlp_headers="Authorization=Bearer token-abc",
    )
    store.update(new, actor_user_id=42)
    got = store.get()
    assert got.log_user_prompts is True
    assert got.log_tool_details is True
    assert got.otlp_endpoint == "https://otel.acme.com"
    assert got.otlp_protocol == "grpc"
    assert got.otlp_headers == "Authorization=Bearer token-abc"


def test_redaction_rules_crud():
    store = InMemoryRedactionRulesStore()
    assert store.list_active() == []

    rule = store.create(
        surface="cowork",
        action="drop",
        target_attr="prompt",
        pattern=None,
        created_by_user_id=1,
    )
    assert rule.id > 0
    assert rule.surface == "cowork"
    assert rule.action == "drop"
    assert rule.active is True

    rule2 = store.create(
        surface="claude_code",
        action="hash",
        target_attr="user.email",
        pattern=None,
        created_by_user_id=1,
    )
    active = store.list_active()
    assert len(active) == 2
    assert {r.id for r in active} == {rule.id, rule2.id}

    deactivated = store.deactivate(rule.id, actor_user_id=2)
    assert deactivated.active is False
    assert [r.id for r in store.list_active()] == [rule2.id]


def test_redaction_rule_rejects_invalid_action():
    store = InMemoryRedactionRulesStore()
    try:
        store.create(
            surface="cowork",
            action="exfiltrate",  # not in the allowlist
            target_attr="prompt",
            pattern=None,
            created_by_user_id=1,
        )
    except ValueError as exc:
        assert "action" in str(exc).lower()
    else:
        raise AssertionError("ValueError expected for unknown action")


def test_redaction_rule_rejects_invalid_surface():
    store = InMemoryRedactionRulesStore()
    try:
        store.create(
            surface="azure",  # not in the allowlist
            action="drop",
            target_attr="prompt",
            pattern=None,
            created_by_user_id=1,
        )
    except ValueError as exc:
        assert "surface" in str(exc).lower()
    else:
        raise AssertionError("ValueError expected for unknown surface")


def test_redaction_rule_dataclass_shape():
    rule = RedactionRule(
        id=7,
        surface="cowork",
        action="redact",
        target_attr="message.content",
        pattern=r"\b\d{3}-\d{2}-\d{4}\b",
        active=True,
        created_by_user_id=5,
    )
    assert rule.surface == "cowork"
    assert rule.pattern == r"\b\d{3}-\d{2}-\d{4}\b"
