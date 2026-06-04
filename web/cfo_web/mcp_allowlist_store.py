"""M5 MCP allowlist store — Protocol + InMemory.

DESIGN §7 / §11 / §13 — policy-only (not a proxy). One row per
`server_name`; admins toggle `allowed` and add free-form `notes`. Every
mutation flows through the API handler which appends an `audit_log` row
(the store itself is mutation-only — auditing is a layer above).
"""

from __future__ import annotations

from dataclasses import dataclass, field, replace
from datetime import datetime, timezone
from typing import Protocol


@dataclass(frozen=True)
class McpAllowlistEntry:
    id: int
    server_name: str
    allowed: bool
    added_at: datetime
    added_by_user_id: int | None
    notes: str


class McpAllowlistStore(Protocol):
    def create(
        self,
        *,
        server_name: str,
        allowed: bool,
        notes: str,
        added_by_user_id: int | None,
    ) -> McpAllowlistEntry: ...
    def get(self, entry_id: int) -> McpAllowlistEntry | None: ...
    def list(self) -> list[McpAllowlistEntry]: ...
    def set_allowed(
        self,
        entry_id: int,
        *,
        allowed: bool,
        actor_user_id: int | None,
    ) -> McpAllowlistEntry: ...
    def delete(self, entry_id: int) -> None: ...


def _now() -> datetime:
    return datetime.now(timezone.utc)


@dataclass
class InMemoryMcpAllowlistStore:
    _rows: dict[int, McpAllowlistEntry] = field(default_factory=dict)
    _next_id: int = 1

    def create(
        self,
        *,
        server_name: str,
        allowed: bool,
        notes: str,
        added_by_user_id: int | None,
    ) -> McpAllowlistEntry:
        for existing in self._rows.values():
            if existing.server_name == server_name:
                raise ValueError(f"server_name {server_name!r} already in allowlist")
        entry_id = self._next_id
        self._next_id += 1
        e = McpAllowlistEntry(
            id=entry_id,
            server_name=server_name,
            allowed=allowed,
            added_at=_now(),
            added_by_user_id=added_by_user_id,
            notes=notes,
        )
        self._rows[entry_id] = e
        return e

    def get(self, entry_id: int) -> McpAllowlistEntry | None:
        return self._rows.get(entry_id)

    def list(self) -> list[McpAllowlistEntry]:
        return sorted(self._rows.values(), key=lambda e: e.server_name)

    def set_allowed(
        self,
        entry_id: int,
        *,
        allowed: bool,
        actor_user_id: int | None,
    ) -> McpAllowlistEntry:
        cur = self._rows[entry_id]
        new = replace(cur, allowed=allowed)
        self._rows[entry_id] = new
        return new

    def delete(self, entry_id: int) -> None:
        self._rows.pop(entry_id, None)


class PgMcpAllowlistStore:
    """psycopg-backed mcp_allowlist store. Mirrors the InMemory surface;
    server_name is UNIQUE in init.sql so create() naturally fails on dup."""

    _COLS = "id, server_name, allowed, added_at, added_by_user_id, notes"

    def __init__(self, connect_factory) -> None:
        self._connect = connect_factory

    @staticmethod
    def _row(t: tuple) -> McpAllowlistEntry:
        return McpAllowlistEntry(
            id=t[0],
            server_name=t[1],
            allowed=t[2],
            added_at=t[3],
            added_by_user_id=t[4],
            notes=t[5] or "",
        )

    def create(
        self,
        *,
        server_name: str,
        allowed: bool,
        notes: str,
        added_by_user_id: int | None,
    ) -> McpAllowlistEntry:
        with self._connect() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    "INSERT INTO mcp_allowlist "
                    "(server_name, allowed, added_by_user_id, notes) "
                    "VALUES (%s, %s, %s, %s) "
                    "RETURNING id, added_at",
                    (server_name, allowed, added_by_user_id, notes),
                )
                hit = cur.fetchone()
            conn.commit()
        return McpAllowlistEntry(
            id=hit[0],
            server_name=server_name,
            allowed=allowed,
            added_at=hit[1],
            added_by_user_id=added_by_user_id,
            notes=notes,
        )

    def get(self, entry_id: int) -> McpAllowlistEntry | None:
        with self._connect() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    "SELECT id, server_name, allowed, added_at, "
                    "added_by_user_id, notes FROM mcp_allowlist WHERE id = %s",
                    (entry_id,),
                )
                hit = cur.fetchone()
        return self._row(hit) if hit else None

    def list(self) -> list[McpAllowlistEntry]:
        with self._connect() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    "SELECT id, server_name, allowed, added_at, "
                    "added_by_user_id, notes FROM mcp_allowlist "
                    "ORDER BY server_name"
                )
                hits = cur.fetchall()
        return [self._row(h) for h in hits]

    def set_allowed(
        self,
        entry_id: int,
        *,
        allowed: bool,
        actor_user_id: int | None,
    ) -> McpAllowlistEntry:
        with self._connect() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    "UPDATE mcp_allowlist SET allowed = %s WHERE id = %s "
                    "RETURNING id, server_name, allowed, added_at, "
                    "added_by_user_id, notes",
                    (allowed, entry_id),
                )
                hit = cur.fetchone()
            conn.commit()
        return self._row(hit)

    def delete(self, entry_id: int) -> None:
        with self._connect() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    "DELETE FROM mcp_allowlist WHERE id = %s",
                    (entry_id,),
                )
            conn.commit()


_store: McpAllowlistStore = InMemoryMcpAllowlistStore()


def get_mcp_allowlist_store() -> McpAllowlistStore:
    return _store


def set_mcp_allowlist_store(store: McpAllowlistStore) -> None:
    global _store
    _store = store
