"""Local-account fallback: bootstrap admin login for tiny deployments and the
first-boot escape hatch (DESIGN §5).

Local accounts are intentionally minimal — no signup, no password reset, no
self-serve email change. They exist to bootstrap a real admin who can then
configure OIDC. The linked `users` row has role=admin and account_uuid /
enduser_id NULL (per DESIGN §5: bootstrap admins have no telemetry-join key
because they did not arrive via OIDC).
"""

from __future__ import annotations

import os
from dataclasses import dataclass
from typing import Any, Protocol

import bcrypt

from cfo_web.users import UserStore


@dataclass
class LocalAccount:
    id: int
    email: str
    email_normalized: str
    password_hash: str
    user_id: int


class LocalStore(Protocol):
    def find_by_email_normalized(self, email_norm: str) -> LocalAccount | None: ...
    def insert(self, **fields: Any) -> LocalAccount: ...
    def count(self) -> int: ...


class InMemoryLocalStore:
    def __init__(self) -> None:
        self._rows: dict[int, LocalAccount] = {}
        self._next_id = 1

    def find_by_email_normalized(self, email_norm: str) -> LocalAccount | None:
        for r in self._rows.values():
            if r.email_normalized == email_norm:
                return r
        return None

    def insert(self, **fields: Any) -> LocalAccount:
        row = LocalAccount(id=self._next_id, **fields)
        self._rows[self._next_id] = row
        self._next_id += 1
        return row

    def count(self) -> int:
        return len(self._rows)

    def clear(self) -> None:
        self._rows.clear()
        self._next_id = 1


_STORE: LocalStore | None = None


def get_local_store() -> LocalStore:
    global _STORE
    if _STORE is None:
        _STORE = InMemoryLocalStore()
    return _STORE


def set_local_store(store: LocalStore) -> None:
    global _STORE
    _STORE = store


def hash_password(plain: str) -> str:
    return bcrypt.hashpw(plain.encode("utf-8"), bcrypt.gensalt(rounds=12)).decode("ascii")


def verify_password(plain: str, hashed: str) -> bool:
    try:
        return bcrypt.checkpw(plain.encode("utf-8"), hashed.encode("ascii"))
    except (ValueError, TypeError):
        return False


def seed_bootstrap_admin(users: UserStore, locals_: LocalStore) -> None:
    """Idempotent: if locals_ already has a row, do nothing."""
    email = os.environ.get("CFO_BOOTSTRAP_ADMIN_EMAIL", "").strip()
    password = os.environ.get("CFO_BOOTSTRAP_ADMIN_PASSWORD", "")
    if not email or not password:
        return
    if locals_.count() > 0:
        return
    norm = email.lower()
    user_row = users.insert(
        oidc_subject=None,
        account_uuid=None,
        enduser_id=None,
        email=email,
        email_normalized=norm,
        display_name=None,
        role="admin",
    )
    locals_.insert(
        email=email,
        email_normalized=norm,
        password_hash=hash_password(password),
        user_id=user_row.id,
    )
    # Zero out the password from process env post-seed so it doesn't sit in /proc.
    os.environ["CFO_BOOTSTRAP_ADMIN_PASSWORD"] = ""
