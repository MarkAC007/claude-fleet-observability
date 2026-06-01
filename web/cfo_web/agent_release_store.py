"""M6 agent release config store — singleton row backing GET/PUT /api/agent/release.

The cc-agent daemon polls /api/agent/release to discover what version it should
be running on each platform. The dashboard's `/admin/agents/release` page lets
an admin pin the current version, the min-compatible version, and an optional
release URL template (the v1.1 hook for self-hosted mirrors per DESIGN §15.8).

Singleton-row semantics: get() always materialises a row on first read; first
read yields channel='stable' and the rest NULL. Update accepts any subset of
the four mutable fields.
"""

from __future__ import annotations

from dataclasses import dataclass, field, replace
from datetime import datetime, timezone
from typing import Optional, Protocol


_MUTABLE = ("channel", "current_version", "min_compatible_version", "release_url_template")


def _now() -> datetime:
    return datetime.now(timezone.utc)


@dataclass(frozen=True)
class ReleaseConfig:
    channel: str
    current_version: Optional[str]
    min_compatible_version: Optional[str]
    release_url_template: Optional[str]
    updated_at: datetime


class AgentReleaseStore(Protocol):
    def get(self) -> ReleaseConfig: ...
    def update(self, *, actor_user_id: Optional[int], **fields: Optional[str]) -> ReleaseConfig: ...


@dataclass
class InMemoryAgentReleaseStore:
    _row: Optional[ReleaseConfig] = None

    def _seed(self) -> ReleaseConfig:
        return ReleaseConfig(
            channel="stable",
            current_version=None,
            min_compatible_version=None,
            release_url_template=None,
            updated_at=_now(),
        )

    def get(self) -> ReleaseConfig:
        if self._row is None:
            self._row = self._seed()
        return self._row

    def update(self, *, actor_user_id: Optional[int], **fields: Optional[str]) -> ReleaseConfig:
        unknown = set(fields) - set(_MUTABLE)
        if unknown:
            raise TypeError(f"unknown release-config field(s): {sorted(unknown)!r}")
        cur = self.get()
        self._row = replace(cur, updated_at=_now(), **fields)
        return self._row


_store: AgentReleaseStore = InMemoryAgentReleaseStore()


def get_agent_release_store() -> AgentReleaseStore:
    return _store


def set_agent_release_store(store: AgentReleaseStore) -> None:
    global _store
    _store = store
