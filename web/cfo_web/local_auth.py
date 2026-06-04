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


class PgLocalStore:
    """psycopg-backed local-accounts store. Matches InMemoryLocalStore's
    surface; the bcrypt hash is stored verbatim — `insert` never re-hashes."""

    def __init__(self, connect_factory) -> None:
        self._connect = connect_factory

    def find_by_email_normalized(self, email_norm: str) -> LocalAccount | None:
        with self._connect() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    "SELECT id, email, email_normalized, password_hash, user_id "
                    "FROM local_accounts WHERE email_normalized = %s",
                    (email_norm,),
                )
                hit = cur.fetchone()
        if hit is None:
            return None
        return LocalAccount(
            id=hit[0],
            email=hit[1],
            email_normalized=hit[2],
            password_hash=hit[3],
            user_id=hit[4],
        )

    def insert(self, **fields: Any) -> LocalAccount:
        email = fields["email"]
        email_normalized = fields["email_normalized"]
        password_hash = fields["password_hash"]
        user_id = fields["user_id"]
        with self._connect() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    "INSERT INTO local_accounts "
                    "(email, email_normalized, password_hash, user_id) "
                    "VALUES (%s, %s, %s, %s) RETURNING id",
                    (email, email_normalized, password_hash, user_id),
                )
                hit = cur.fetchone()
            conn.commit()
        return LocalAccount(
            id=hit[0],
            email=email,
            email_normalized=email_normalized,
            password_hash=password_hash,
            user_id=user_id,
        )

    def count(self) -> int:
        with self._connect() as conn:
            with conn.cursor() as cur:
                cur.execute("SELECT COUNT(*) FROM local_accounts")
                hit = cur.fetchone()
        return int(hit[0]) if hit else 0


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
    """Hash a password with bcrypt(rounds=12).

    bcrypt 5+ raises ValueError for inputs > 72 bytes (4.x silently
    truncated). We truncate explicitly so the same input produces the same
    hash across both versions and the bootstrap seed path never crashes
    on a long CFO_BOOTSTRAP_ADMIN_PASSWORD. The 72-byte ceiling is a
    property of the bcrypt algorithm itself, not a project decision.
    """
    payload = plain.encode("utf-8")[:72]
    return bcrypt.hashpw(payload, bcrypt.gensalt(rounds=12)).decode("ascii")


def verify_password(plain: str, hashed: str) -> bool:
    try:
        # Mirror the truncation hash_password applies, otherwise a > 72-byte
        # password could fail verification on bcrypt 5+ even when it
        # originally hashed successfully (via the same truncation).
        return bcrypt.checkpw(plain.encode("utf-8")[:72], hashed.encode("ascii"))
    except (ValueError, TypeError):
        return False


def seed_bootstrap_admin(users: UserStore, locals_: LocalStore) -> None:
    """Idempotent: if locals_ already has a row, do nothing.

    GH #38: the previous version exited silently on every skip condition,
    so an operator who'd set the env vars but had a partly-initialized DB
    (or a misconfigured locals_ store) saw `Application startup complete`
    with no diagnostic and `POST /auth/local` 401'ing forever. Emit a
    single-line audit on every code path so the failure mode is visible
    in `docker compose logs web | grep bootstrap-admin`.
    """
    import sys

    def _log(msg: str) -> None:
        # stdlib logging isn't configured at lifespan time; uvicorn buffers
        # its own logger differently. Print to stderr — guaranteed to land
        # in `docker compose logs web`.
        print(f"bootstrap-admin: {msg}", file=sys.stderr, flush=True)

    email = os.environ.get("CFO_BOOTSTRAP_ADMIN_EMAIL", "").strip()
    password = os.environ.get("CFO_BOOTSTRAP_ADMIN_PASSWORD", "")
    if not email or not password:
        _log(
            "skipped — CFO_BOOTSTRAP_ADMIN_EMAIL or "
            "CFO_BOOTSTRAP_ADMIN_PASSWORD missing"
        )
        return
    if locals_.count() > 0:
        _log(
            f"skipped — local_accounts already has {locals_.count()} row(s); "
            "delete them if you want to re-seed"
        )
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
    _log(
        f"seeded user_id={user_row.id} email={email} role=admin; "
        "password zeroed from env"
    )
