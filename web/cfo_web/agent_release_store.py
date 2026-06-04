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

from dataclasses import dataclass, replace
from datetime import datetime, timezone
from typing import Any, Optional, Protocol


_MUTABLE = (
    "channel",
    "current_version",
    "min_compatible_version",
    "release_url_template",
)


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
    def update(
        self, *, actor_user_id: Optional[int], **fields: Optional[str]
    ) -> ReleaseConfig: ...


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

    def update(
        self, *, actor_user_id: Optional[int], **fields: Optional[str]
    ) -> ReleaseConfig:
        unknown = set(fields) - set(_MUTABLE)
        if unknown:
            raise TypeError(f"unknown release-config field(s): {sorted(unknown)!r}")
        cur = self.get()
        self._row = replace(cur, updated_at=_now(), **fields)
        return self._row


class PgAgentReleaseStore:
    """Singleton-row release config in `agent_release_config`. `id = 1` is the
    only legal row (DDL CHECK). First read seeds it so the API never 404s."""

    def __init__(self, connect_factory) -> None:
        self._connect = connect_factory

    @staticmethod
    def _row(t: tuple) -> ReleaseConfig:
        return ReleaseConfig(
            channel=t[0],
            current_version=t[1],
            min_compatible_version=t[2],
            release_url_template=t[3],
            updated_at=t[4],
        )

    def get(self) -> ReleaseConfig:
        with self._connect() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    "SELECT channel, current_version, min_compatible_version, "
                    "release_url_template, updated_at "
                    "FROM agent_release_config WHERE id = 1"
                )
                hit = cur.fetchone()
                if hit is None:
                    cur.execute(
                        "INSERT INTO agent_release_config "
                        "(id, channel) VALUES (1, 'stable') "
                        "ON CONFLICT (id) DO NOTHING"
                    )
                    cur.execute(
                        "SELECT channel, current_version, min_compatible_version, "
                        "release_url_template, updated_at "
                        "FROM agent_release_config WHERE id = 1"
                    )
                    hit = cur.fetchone()
                    conn.commit()
        return self._row(hit)

    def update(
        self,
        *,
        actor_user_id: Optional[int],
        **fields: Optional[str],
    ) -> ReleaseConfig:
        unknown = set(fields) - set(_MUTABLE)
        if unknown:
            raise TypeError(f"unknown release-config field(s): {sorted(unknown)!r}")
        # Single-row upsert. ON CONFLICT (id) DO UPDATE applies only the
        # supplied columns; absent columns are preserved (COALESCE on the
        # incoming NULL would lose intentional clears, so the SET list is
        # narrowed to exactly the supplied keys via per-call SQL building
        # against a closed allow-list).
        cols = ["channel"]
        values: list[Any] = [fields.get("channel") or "stable"]
        for key in (
            "current_version",
            "min_compatible_version",
            "release_url_template",
        ):
            if key in fields:
                cols.append(key)
                values.append(fields[key])

        placeholders = ", ".join(["%s"] * len(cols))
        col_list = ", ".join(cols)
        set_clause = ", ".join(f"{c} = EXCLUDED.{c}" for c in cols if c != "id")
        sql = (
            "INSERT INTO agent_release_config (id, " + col_list + ", updated_at) "
            "VALUES (1, " + placeholders + ", now()) "
            "ON CONFLICT (id) DO UPDATE SET " + set_clause + ", updated_at = now()"
        )
        with self._connect() as conn:
            with conn.cursor() as cur:
                cur.execute(sql, tuple(values))
                cur.execute(
                    "SELECT channel, current_version, min_compatible_version, "
                    "release_url_template, updated_at "
                    "FROM agent_release_config WHERE id = 1"
                )
                hit = cur.fetchone()
            conn.commit()
        return self._row(hit)


_store: AgentReleaseStore = InMemoryAgentReleaseStore()


def get_agent_release_store() -> AgentReleaseStore:
    return _store


def set_agent_release_store(store: AgentReleaseStore) -> None:
    global _store
    _store = store
