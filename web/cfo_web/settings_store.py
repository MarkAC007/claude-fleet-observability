"""M4 settings stores — Protocols + InMemory impls.

Two stores back the admin UI's source-of-truth tables:

- `TelemetrySettingsStore` — single-row `telemetry_settings`. `get()` always
  returns a row (defaults are baked into the dataclass); `update()` replaces it.
- `RedactionRulesStore` — multi-row `redaction_rules`. `create()` enforces the
  closed-set `surface` and `action` enums so user input never reaches the
  rendered YAML.

Psycopg-backed impls swap in via `set_*_store()` once the M2 pattern is
extended (DSN already present at `CFO_DB_DSN`). Unit tests stay in-process.
"""

from __future__ import annotations

from dataclasses import dataclass, replace
from typing import Protocol

ALLOWED_SURFACES: frozenset[str] = frozenset({"cowork", "claude_code", "both"})
ALLOWED_ACTIONS: frozenset[str] = frozenset({"drop", "hash", "redact", "sample"})

DEFAULT_OTLP_ENDPOINT = "https://collector.example.com"
DEFAULT_OTLP_PROTOCOL = "http/json"


@dataclass(frozen=True)
class TelemetrySettings:
    log_user_prompts: bool = False
    log_tool_details: bool = False
    log_tool_content: bool = False
    otlp_endpoint: str = DEFAULT_OTLP_ENDPOINT
    otlp_protocol: str = DEFAULT_OTLP_PROTOCOL
    otlp_headers: str = ""


@dataclass(frozen=True)
class RedactionRule:
    id: int
    surface: str
    action: str
    target_attr: str
    pattern: str | None
    active: bool
    created_by_user_id: int | None


class TelemetrySettingsStore(Protocol):
    def get(self) -> TelemetrySettings: ...
    def update(self, new: TelemetrySettings, actor_user_id: int | None) -> TelemetrySettings: ...


class RedactionRulesStore(Protocol):
    def create(
        self,
        *,
        surface: str,
        action: str,
        target_attr: str,
        pattern: str | None,
        created_by_user_id: int | None,
    ) -> RedactionRule: ...
    def list_active(self) -> list[RedactionRule]: ...
    def list_all(self) -> list[RedactionRule]: ...
    def get(self, rule_id: int) -> RedactionRule | None: ...
    def deactivate(self, rule_id: int, actor_user_id: int | None) -> RedactionRule: ...


class InMemoryTelemetrySettingsStore:
    def __init__(self, initial: TelemetrySettings | None = None) -> None:
        self._row = initial or TelemetrySettings()

    def get(self) -> TelemetrySettings:
        return self._row

    def update(self, new: TelemetrySettings, actor_user_id: int | None) -> TelemetrySettings:
        # actor_user_id is recorded by callers via audit_log; the store itself
        # only needs to swap the row.
        self._row = new
        return self._row


class InMemoryRedactionRulesStore:
    def __init__(self) -> None:
        self._rows: dict[int, RedactionRule] = {}
        self._next_id = 1

    def create(
        self,
        *,
        surface: str,
        action: str,
        target_attr: str,
        pattern: str | None,
        created_by_user_id: int | None,
    ) -> RedactionRule:
        if surface not in ALLOWED_SURFACES:
            raise ValueError(f"unknown surface: {surface!r} (allowed: {sorted(ALLOWED_SURFACES)})")
        if action not in ALLOWED_ACTIONS:
            raise ValueError(f"unknown action: {action!r} (allowed: {sorted(ALLOWED_ACTIONS)})")
        rule = RedactionRule(
            id=self._next_id,
            surface=surface,
            action=action,
            target_attr=target_attr,
            pattern=pattern,
            active=True,
            created_by_user_id=created_by_user_id,
        )
        self._rows[self._next_id] = rule
        self._next_id += 1
        return rule

    def list_active(self) -> list[RedactionRule]:
        return [r for r in self._rows.values() if r.active]

    def list_all(self) -> list[RedactionRule]:
        return list(self._rows.values())

    def get(self, rule_id: int) -> RedactionRule | None:
        return self._rows.get(rule_id)

    def deactivate(self, rule_id: int, actor_user_id: int | None) -> RedactionRule:
        row = self._rows.get(rule_id)
        if row is None:
            raise KeyError(f"redaction_rule id={rule_id} not found")
        updated = replace(row, active=False)
        self._rows[rule_id] = updated
        return updated


_TELEMETRY_STORE: TelemetrySettingsStore | None = None
_REDACTION_STORE: RedactionRulesStore | None = None


def get_telemetry_settings_store() -> TelemetrySettingsStore:
    global _TELEMETRY_STORE
    if _TELEMETRY_STORE is None:
        _TELEMETRY_STORE = InMemoryTelemetrySettingsStore()
    return _TELEMETRY_STORE


def set_telemetry_settings_store(store: TelemetrySettingsStore) -> None:
    global _TELEMETRY_STORE
    _TELEMETRY_STORE = store


def get_redaction_rules_store() -> RedactionRulesStore:
    global _REDACTION_STORE
    if _REDACTION_STORE is None:
        _REDACTION_STORE = InMemoryRedactionRulesStore()
    return _REDACTION_STORE


def set_redaction_rules_store(store: RedactionRulesStore) -> None:
    global _REDACTION_STORE
    _REDACTION_STORE = store
