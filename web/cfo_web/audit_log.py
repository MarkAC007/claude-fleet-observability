"""M4 audit_log writer — single in-process Protocol + InMemory impl.

`audit_log` is a slow-moving compliance table (DESIGN §9 retention: forever)
and every mutating admin endpoint appends a row with the action name, the
actor user id (from `X-Auth-User-Id` injected by Caddy ForwardAuth), and the
before/after JSON of the affected row.

M8 extends the Protocol with `query()` + `count()` for the /api/audit-log
endpoint and adds `PgAuditLogStore` (psycopg-backed) alongside the InMemory
impl. The PG impl swaps in via `set_audit_log_store()` at lifespan startup
when CFO_DB_DSN is set; otherwise the InMemory store keeps unit tests
in-process. Same shape as M7's BrandStore (memory:pattern).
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
    def query(
        self,
        *,
        actor_user_id: int | None = None,
        action: str | None = None,
        action_prefix: str | None = None,
        target_type: str | None = None,
        target_id: str | None = None,
        since: datetime | None = None,
        until: datetime | None = None,
        limit: int = 100,
        offset: int = 0,
    ) -> list[AuditLogRow]: ...
    def count(
        self,
        *,
        actor_user_id: int | None = None,
        action: str | None = None,
        action_prefix: str | None = None,
        target_type: str | None = None,
        target_id: str | None = None,
        since: datetime | None = None,
        until: datetime | None = None,
    ) -> int: ...


def _matches(
    row: AuditLogRow,
    *,
    actor_user_id: int | None,
    action: str | None,
    action_prefix: str | None,
    target_type: str | None,
    target_id: str | None,
    since: datetime | None,
    until: datetime | None,
) -> bool:
    if actor_user_id is not None and row.actor_user_id != actor_user_id:
        return False
    if action is not None and row.action != action:
        return False
    if action_prefix is not None and not row.action.startswith(action_prefix):
        return False
    if target_type is not None and row.target_type != target_type:
        return False
    if target_id is not None and row.target_id != target_id:
        return False
    if since is not None and row.at < since:
        return False
    if until is not None and row.at > until:
        return False
    return True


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

    def query(
        self,
        *,
        actor_user_id: int | None = None,
        action: str | None = None,
        action_prefix: str | None = None,
        target_type: str | None = None,
        target_id: str | None = None,
        since: datetime | None = None,
        until: datetime | None = None,
        limit: int = 100,
        offset: int = 0,
    ) -> list[AuditLogRow]:
        if limit < 0:
            raise ValueError("limit must be >= 0")
        if offset < 0:
            raise ValueError("offset must be >= 0")
        if limit == 0:
            return []
        filtered = [
            r for r in self._rows
            if _matches(
                r,
                actor_user_id=actor_user_id,
                action=action,
                action_prefix=action_prefix,
                target_type=target_type,
                target_id=target_id,
                since=since,
                until=until,
            )
        ]
        filtered.sort(key=lambda r: (r.at, r.id), reverse=True)
        return filtered[offset : offset + limit]

    def count(
        self,
        *,
        actor_user_id: int | None = None,
        action: str | None = None,
        action_prefix: str | None = None,
        target_type: str | None = None,
        target_id: str | None = None,
        since: datetime | None = None,
        until: datetime | None = None,
    ) -> int:
        return sum(
            1 for r in self._rows
            if _matches(
                r,
                actor_user_id=actor_user_id,
                action=action,
                action_prefix=action_prefix,
                target_type=target_type,
                target_id=target_id,
                since=since,
                until=until,
            )
        )


_STORE: AuditLogStore | None = None


def get_audit_log_store() -> AuditLogStore:
    global _STORE
    if _STORE is None:
        _STORE = InMemoryAuditLogStore()
    return _STORE


def set_audit_log_store(store: AuditLogStore) -> None:
    global _STORE
    _STORE = store
