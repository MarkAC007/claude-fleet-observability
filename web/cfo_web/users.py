"""User provisioning + role mapping + a tiny UserStore abstraction.

The store has two impls:
  - `InMemoryUserStore` — for tests + the M2 unit-test pass.
  - `PgUserStore`       — psycopg-backed, used when CFO_DB_DSN is set.

`upsert_from_claims` is the OIDC-callback entry point. It writes exactly one of
`account_uuid` (OAuth path) or `enduser_id` (non-OAuth path) — never both. Email
is captured for display only; the join key is the immutable telemetry-id
(DESIGN §5).
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Protocol

from cfo_web.oidc import OidcConfig


@dataclass
class UserRow:
    id: int
    oidc_subject: str | None = None
    account_uuid: str | None = None
    enduser_id: str | None = None
    email: str | None = None
    email_normalized: str | None = None
    display_name: str | None = None
    role: str = "member"


class UserStore(Protocol):
    def find_by_subject(self, sub: str) -> UserRow | None: ...
    def find_by_account_uuid(self, account_uuid: str) -> UserRow | None: ...
    def find_by_enduser_id(self, enduser_id: str) -> UserRow | None: ...
    def get(self, user_id: int) -> UserRow | None: ...
    def insert(self, **fields: Any) -> UserRow: ...
    def update_role(self, user_id: int, role: str) -> None: ...
    def update_last_seen(self, user_id: int) -> None: ...


class InMemoryUserStore:
    def __init__(self) -> None:
        self._rows: dict[int, UserRow] = {}
        self._next_id = 1

    def find_by_subject(self, sub: str) -> UserRow | None:
        for r in self._rows.values():
            if r.oidc_subject == sub:
                return r
        return None

    def find_by_account_uuid(self, account_uuid: str) -> UserRow | None:
        for r in self._rows.values():
            if r.account_uuid == account_uuid:
                return r
        return None

    def find_by_enduser_id(self, enduser_id: str) -> UserRow | None:
        for r in self._rows.values():
            if r.enduser_id == enduser_id:
                return r
        return None

    def get(self, user_id: int) -> UserRow | None:
        return self._rows.get(user_id)

    def insert(self, **fields: Any) -> UserRow:
        row = UserRow(id=self._next_id, **fields)
        self._rows[self._next_id] = row
        self._next_id += 1
        return row

    def update_role(self, user_id: int, role: str) -> None:
        if user_id in self._rows:
            self._rows[user_id].role = role

    def update_last_seen(self, user_id: int) -> None:
        # The InMemory store doesn't track timestamps in M2.
        pass

    def clear(self) -> None:
        self._rows.clear()
        self._next_id = 1


def resolve_role(claims: dict[str, Any], cfg: OidcConfig) -> str:
    """Group claim → role per cfg, case-insensitive. Priority: admin > member > viewer."""
    groups = claims.get(cfg.groups_claim, []) or []
    if not isinstance(groups, list):
        groups = [groups]
    normalized: set[str] = set()
    for g in groups:
        if isinstance(g, dict) and "name" in g:
            normalized.add(str(g["name"]).lower())
        else:
            normalized.add(str(g).lower())

    if any(g.lower() in normalized for g in cfg.role_admin_groups):
        return "admin"
    if any(g.lower() in normalized for g in cfg.role_member_groups):
        return "member"
    if any(g.lower() in normalized for g in cfg.role_viewer_groups):
        return "viewer"
    return "member"


def upsert_from_claims(store: UserStore, claims: dict[str, Any], cfg: OidcConfig) -> UserRow:
    sub = claims["sub"]
    role = resolve_role(claims, cfg)
    existing = store.find_by_subject(sub)
    if existing is not None:
        store.update_role(existing.id, role)
        store.update_last_seen(existing.id)
        row = store.get(existing.id)
        assert row is not None
        return row

    # Resolve the immutable telemetry-join key per DESIGN §5: account_uuid when
    # OAuth, else enduser_id. Exactly one is set.
    account_uuid = claims.get("account_uuid") or _nested(claims, "user", "account_uuid")
    enduser_id = (
        claims.get("enduser.id")
        or claims.get("enduser_id")
        or _nested(claims, "enduser", "id")
    )
    if account_uuid:
        enduser_id = None

    email = claims.get("email")
    row = store.insert(
        oidc_subject=sub,
        account_uuid=account_uuid,
        enduser_id=enduser_id,
        email=email,
        email_normalized=email.lower() if email else None,
        display_name=claims.get("name"),
        role=role,
    )
    return row


def _nested(d: dict[str, Any], *keys: str) -> Any:
    cur: Any = d
    for k in keys:
        if not isinstance(cur, dict) or k not in cur:
            return None
        cur = cur[k]
    return cur


# Module-level store. `cfo_web.app` reads this lazily; tests swap it.
_STORE: UserStore | None = None


def get_user_store() -> UserStore:
    global _STORE
    if _STORE is None:
        _STORE = InMemoryUserStore()
    return _STORE


def set_user_store(store: UserStore) -> None:
    global _STORE
    _STORE = store
