"""M5 MCP allowlist store — Protocol + InMemory.

DESIGN §7 / §11 / §13 — policy-only (not a proxy). One row per
`server_name`; admins toggle `allowed` and add free-form `notes`. Every
mutation flows through the API handler which appends an `audit_log` row
(the store itself is mutation-only — auditing is a layer above).
"""

from __future__ import annotations

from dataclasses import dataclass, field, replace
from datetime import datetime, timezone
from typing import Any, Protocol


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


_store: McpAllowlistStore = InMemoryMcpAllowlistStore()


def get_mcp_allowlist_store() -> McpAllowlistStore:
    return _store


def set_mcp_allowlist_store(store: McpAllowlistStore) -> None:
    global _store
    _store = store
