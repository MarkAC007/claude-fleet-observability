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
            r
            for r in self._rows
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
            1
            for r in self._rows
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


def _build_where(
    *,
    actor_user_id: int | None,
    action: str | None,
    action_prefix: str | None,
    target_type: str | None,
    target_id: str | None,
    since: datetime | None,
    until: datetime | None,
) -> tuple[str, list[Any]]:
    """Return ('' or 'WHERE ...', [params]) for shared query/count filters.

    Param style is positional `%s` (psycopg default) so the SQL string is
    fixed at build-time — filter VALUES never become SQL identifiers, and
    no user-supplied key reaches the SQL builder."""
    clauses: list[str] = []
    params: list[Any] = []
    if actor_user_id is not None:
        clauses.append("actor_user_id = %s")
        params.append(actor_user_id)
    if action is not None:
        clauses.append("action = %s")
        params.append(action)
    if action_prefix is not None:
        clauses.append("action LIKE %s")
        params.append(action_prefix + "%")
    if target_type is not None:
        clauses.append("target_type = %s")
        params.append(target_type)
    if target_id is not None:
        clauses.append("target_id = %s")
        params.append(target_id)
    if since is not None:
        clauses.append("at >= %s")
        params.append(since)
    if until is not None:
        clauses.append("at <= %s")
        params.append(until)
    if not clauses:
        return "", params
    return "WHERE " + " AND ".join(clauses), params


class PgAuditLogStore:
    """psycopg-backed audit_log store. `connect_factory` returns a context
    manager yielding a psycopg connection (same shape as M7 BrandStore)."""

    def __init__(self, connect_factory: Any) -> None:
        self._connect = connect_factory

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
        import json as _json

        before = _json.dumps(before_json) if before_json is not None else None
        after = _json.dumps(after_json) if after_json is not None else None

        with self._connect() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    "INSERT INTO audit_log "
                    "(actor_user_id, action, target_type, target_id, before_json, after_json) "
                    "VALUES (%s, %s, %s, %s, %s, %s) "
                    "RETURNING id, at",
                    (actor_user_id, action, target_type, target_id, before, after),
                )
                hit = cur.fetchone()
            conn.commit()
        row_id, at = hit
        return AuditLogRow(
            id=row_id,
            actor_user_id=actor_user_id,
            action=action,
            target_type=target_type,
            target_id=target_id,
            before_json=before_json,
            after_json=after_json,
            at=at,
        )

    def list_all(self) -> list[AuditLogRow]:
        return self.query(limit=10_000, offset=0)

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
        where, params = _build_where(
            actor_user_id=actor_user_id,
            action=action,
            action_prefix=action_prefix,
            target_type=target_type,
            target_id=target_id,
            since=since,
            until=until,
        )
        sql = (
            "SELECT id, actor_user_id, action, target_type, target_id, "
            "before_json, after_json, at FROM audit_log "
            f"{where} ORDER BY at DESC LIMIT %s OFFSET %s"
        )
        with self._connect() as conn:
            with conn.cursor() as cur:
                cur.execute(sql, tuple(params + [limit, offset]))
                hits = cur.fetchall()
        return [
            AuditLogRow(
                id=h[0],
                actor_user_id=h[1],
                action=h[2],
                target_type=h[3],
                target_id=h[4],
                before_json=h[5],
                after_json=h[6],
                at=h[7],
            )
            for h in hits
        ]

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
        where, params = _build_where(
            actor_user_id=actor_user_id,
            action=action,
            action_prefix=action_prefix,
            target_type=target_type,
            target_id=target_id,
            since=since,
            until=until,
        )
        sql = f"SELECT COUNT(*) FROM audit_log {where}".rstrip()
        with self._connect() as conn:
            with conn.cursor() as cur:
                cur.execute(sql, tuple(params))
                hit = cur.fetchone()
        return int(hit[0]) if hit else 0


_STORE: AuditLogStore | None = None


def get_audit_log_store() -> AuditLogStore:
    global _STORE
    if _STORE is None:
        _STORE = InMemoryAuditLogStore()
    return _STORE


def set_audit_log_store(store: AuditLogStore) -> None:
    global _STORE
    _STORE = store
