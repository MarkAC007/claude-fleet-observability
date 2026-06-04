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

import os
from dataclasses import dataclass, field, replace
from typing import Protocol

ALLOWED_SURFACES: frozenset[str] = frozenset({"cowork", "claude_code", "both"})
ALLOWED_ACTIONS: frozenset[str] = frozenset({"drop", "hash", "redact", "sample"})


def _default_otlp_endpoint() -> str:
    """Derive the OTLP endpoint default from CFO_PUBLIC_BASE_URL so a fresh
    install lands a sensible value. The legacy `https://collector.example.com`
    literal was a placeholder operators were pasting into managed-settings
    blobs by accident (GH #34). Falling back to the explicit override or to
    the public base URL keeps `install.sh print-strings` always paste-ready.
    """
    explicit = os.environ.get("CFO_OTLP_ENDPOINT")
    if explicit:
        return explicit.rstrip("/")
    base = os.environ.get("CFO_PUBLIC_BASE_URL")
    if base:
        return base.rstrip("/")
    return ""


# Re-export-friendly alias kept for callers that imported the constant. Now
# resolved at import time from env (#34) — see _default_otlp_endpoint above.
DEFAULT_OTLP_ENDPOINT = _default_otlp_endpoint()
DEFAULT_OTLP_PROTOCOL = "http/json"


@dataclass(frozen=True)
class TelemetrySettings:
    log_user_prompts: bool = False
    log_tool_details: bool = False
    log_tool_content: bool = False
    # Use field(default_factory=...) so the default is read at instance time
    # — env mutations during tests + lifespan reseeds see the current value.
    otlp_endpoint: str = field(default_factory=_default_otlp_endpoint)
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
    def update(
        self, new: TelemetrySettings, actor_user_id: int | None
    ) -> TelemetrySettings: ...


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

    def update(
        self, new: TelemetrySettings, actor_user_id: int | None
    ) -> TelemetrySettings:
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
            raise ValueError(
                f"unknown surface: {surface!r} (allowed: {sorted(ALLOWED_SURFACES)})"
            )
        if action not in ALLOWED_ACTIONS:
            raise ValueError(
                f"unknown action: {action!r} (allowed: {sorted(ALLOWED_ACTIONS)})"
            )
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


class PgTelemetrySettingsStore:
    """Single-row telemetry_settings store (id = 1 CHECK constraint)."""

    def __init__(self, connect_factory) -> None:
        self._connect = connect_factory

    @staticmethod
    def _row(t: tuple) -> TelemetrySettings:
        return TelemetrySettings(
            log_user_prompts=bool(t[0]),
            log_tool_details=bool(t[1]),
            log_tool_content=bool(t[2]),
            otlp_endpoint=t[3],
            otlp_protocol=t[4],
            otlp_headers=t[5] or "",
        )

    def get(self) -> TelemetrySettings:
        with self._connect() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    "SELECT log_user_prompts, log_tool_details, log_tool_content, "
                    "otlp_endpoint, otlp_protocol, otlp_headers "
                    "FROM telemetry_settings WHERE id = 1"
                )
                hit = cur.fetchone()
                if hit is None:
                    cur.execute(
                        "INSERT INTO telemetry_settings (id) VALUES (1) "
                        "ON CONFLICT (id) DO NOTHING"
                    )
                    conn.commit()
                    cur.execute(
                        "SELECT log_user_prompts, log_tool_details, log_tool_content, "
                        "otlp_endpoint, otlp_protocol, otlp_headers "
                        "FROM telemetry_settings WHERE id = 1"
                    )
                    hit = cur.fetchone()
        return self._row(hit)

    def update(
        self,
        new: TelemetrySettings,
        actor_user_id: int | None,
    ) -> TelemetrySettings:
        with self._connect() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    "INSERT INTO telemetry_settings "
                    "(id, log_user_prompts, log_tool_details, log_tool_content, "
                    " otlp_endpoint, otlp_protocol, otlp_headers, "
                    " updated_at, updated_by_user_id) "
                    "VALUES (1, %s, %s, %s, %s, %s, %s, now(), %s) "
                    "ON CONFLICT (id) DO UPDATE SET "
                    "  log_user_prompts = EXCLUDED.log_user_prompts, "
                    "  log_tool_details = EXCLUDED.log_tool_details, "
                    "  log_tool_content = EXCLUDED.log_tool_content, "
                    "  otlp_endpoint = EXCLUDED.otlp_endpoint, "
                    "  otlp_protocol = EXCLUDED.otlp_protocol, "
                    "  otlp_headers = EXCLUDED.otlp_headers, "
                    "  updated_at = now(), "
                    "  updated_by_user_id = EXCLUDED.updated_by_user_id "
                    "RETURNING log_user_prompts, log_tool_details, log_tool_content, "
                    "otlp_endpoint, otlp_protocol, otlp_headers",
                    (
                        new.log_user_prompts,
                        new.log_tool_details,
                        new.log_tool_content,
                        new.otlp_endpoint,
                        new.otlp_protocol,
                        new.otlp_headers,
                        actor_user_id,
                    ),
                )
                hit = cur.fetchone()
            conn.commit()
        return self._row(hit)


class PgRedactionRulesStore:
    """Multi-row redaction_rules store. Closed-set surface/action enums
    validated client-side before any SQL fires (memory:pattern: enum-dispatch
    keeps user input out of SQL identifiers)."""

    def __init__(self, connect_factory) -> None:
        self._connect = connect_factory

    @staticmethod
    def _row(t: tuple) -> RedactionRule:
        return RedactionRule(
            id=t[0],
            surface=t[1],
            action=t[2],
            target_attr=t[3],
            pattern=t[4],
            active=bool(t[5]),
            created_by_user_id=t[6],
        )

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
            raise ValueError(
                f"unknown surface: {surface!r} (allowed: {sorted(ALLOWED_SURFACES)})"
            )
        if action not in ALLOWED_ACTIONS:
            raise ValueError(
                f"unknown action: {action!r} (allowed: {sorted(ALLOWED_ACTIONS)})"
            )
        with self._connect() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    "INSERT INTO redaction_rules "
                    "(surface, action, target_attr, pattern, active, created_by_user_id) "
                    "VALUES (%s, %s, %s, %s, TRUE, %s) "
                    "RETURNING id",
                    (surface, action, target_attr, pattern, created_by_user_id),
                )
                hit = cur.fetchone()
            conn.commit()
        return RedactionRule(
            id=hit[0],
            surface=surface,
            action=action,
            target_attr=target_attr,
            pattern=pattern,
            active=True,
            created_by_user_id=created_by_user_id,
        )

    def list_active(self) -> list[RedactionRule]:
        with self._connect() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    "SELECT id, surface, action, target_attr, pattern, "
                    "active, created_by_user_id "
                    "FROM redaction_rules WHERE active = TRUE ORDER BY id"
                )
                hits = cur.fetchall()
        return [self._row(h) for h in hits]

    def list_all(self) -> list[RedactionRule]:
        with self._connect() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    "SELECT id, surface, action, target_attr, pattern, "
                    "active, created_by_user_id "
                    "FROM redaction_rules ORDER BY id"
                )
                hits = cur.fetchall()
        return [self._row(h) for h in hits]

    def get(self, rule_id: int) -> RedactionRule | None:
        with self._connect() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    "SELECT id, surface, action, target_attr, pattern, "
                    "active, created_by_user_id "
                    "FROM redaction_rules WHERE id = %s",
                    (rule_id,),
                )
                hit = cur.fetchone()
        return self._row(hit) if hit else None

    def deactivate(
        self,
        rule_id: int,
        actor_user_id: int | None,
    ) -> RedactionRule:
        with self._connect() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    "UPDATE redaction_rules SET active = FALSE WHERE id = %s "
                    "RETURNING id, surface, action, target_attr, pattern, "
                    "active, created_by_user_id",
                    (rule_id,),
                )
                hit = cur.fetchone()
                if hit is None:
                    raise KeyError(f"redaction_rule id={rule_id} not found")
            conn.commit()
        return self._row(hit)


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
