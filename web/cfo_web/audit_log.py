"""M4 audit_log writer — single in-process Protocol + InMemory impl.

`audit_log` is a slow-moving compliance table (DESIGN §9 retention: forever)
and every mutating admin endpoint appends a row with the action name, the
actor user id (from `X-Auth-User-Id` injected by Caddy ForwardAuth), and the
before/after JSON of the affected row.

Stub stub. Psycopg impl swaps in when CFO_DB_DSN is set, same pattern as the
M2 UserStore.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any, Protocol


@dataclass(frozen=True)
class AuditLogRow:
    id: int
    actor_user_id: int | None
    action: str
    target_type: str | None
    target_id: str | None
    before_json: Any
    after_json: Any
    at: datetime


class AuditLogStore(Protocol):
    def append(
        self,
        *,
        actor_user_id: int | None,
        action: str,
        target_type: str | None = None,
        target_id: str | None = None,
        before_json: Any = None,
        after_json: Any = None,
    ) -> AuditLogRow: ...
    def list_all(self) -> list[AuditLogRow]: ...


class InMemoryAuditLogStore:
    def __init__(self) -> None:
        self._rows: list[AuditLogRow] = []
        self._next_id = 1

    def append(
        self,
        *,
        actor_user_id: int | None,
        action: str,
        target_type: str | None = None,
        target_id: str | None = None,
        before_json: Any = None,
        after_json: Any = None,
    ) -> AuditLogRow:
        row = AuditLogRow(
            id=self._next_id,
            actor_user_id=actor_user_id,
            action=action,
            target_type=target_type,
            target_id=target_id,
            before_json=before_json,
            after_json=after_json,
            at=datetime.now(timezone.utc),
        )
        self._rows.append(row)
        self._next_id += 1
        return row

    def list_all(self) -> list[AuditLogRow]:
        return list(self._rows)


_STORE: AuditLogStore | None = None


def get_audit_log_store() -> AuditLogStore:
    global _STORE
    if _STORE is None:
        _STORE = InMemoryAuditLogStore()
    return _STORE


def set_audit_log_store(store: AuditLogStore) -> None:
    global _STORE
    _STORE = store
