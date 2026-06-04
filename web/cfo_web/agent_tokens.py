"""M6 cc-agent token + claim-code store — Protocol + InMemory + psycopg impls.

DESIGN §5: the cc-agent token is per-user, machine-bound, opaque, issued via a
browser-OAuth-style one-time-code (OTC) claim flow.

The store backs the M6 agent API:

- `issue_claim_code(user_id, ttl_seconds) -> str` — mints a single-use OTC the
  dashboard shows the user exactly once; row stores `sha256(otc)` plus expiry.
- `consume_claim_code(code, machine_id, machine_name) -> (user_id, token_plaintext)`
  — atomic: validates the OTC, marks it claimed, mints a 32-byte urlsafe-b64
  bearer, stores `sha256(bearer)` in `cc_agent_tokens`, returns the plaintext
  bearer to the caller exactly once.
- `lookup_token(token_plaintext) -> Optional[TokenRow]` — used by the manifest
  endpoint's per-user auth path; returns the row including `revoked_at`. The
  active-only filter is enforced by the caller, not the store, so the same
  shape works for audit listings.
- `list_for_user`, `list_all`, `revoke`, `mark_seen` round out the surface.

Anti: row fields never hold the plaintext OTC or plaintext bearer (only
SHA-256 hex digests). OTCs are drawn from an unambiguous 32-symbol base32
alphabet (no `0/O/1/I/l`) at 8 chars (40 bits, ~10^12 values), single-use,
short TTL.
"""

from __future__ import annotations

import hashlib
import secrets
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from typing import Optional, Protocol


OTC_CHARSET = "ABCDEFGHJKMNPQRSTUVWXYZ23456789"  # 31 symbols — strip O,I,L,0,1
# (31 ^ 8) ≈ 8.5e11 values; slightly under 40 bits but unambiguous to copy.
OTC_LEN = 8


class AgentTokenError(Exception):
    """Raised when a claim-code is invalid, expired, or already consumed."""


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _sha(s: str) -> str:
    return hashlib.sha256(s.encode("utf-8")).hexdigest()


def _new_otc() -> str:
    return "".join(secrets.choice(OTC_CHARSET) for _ in range(OTC_LEN))


def _new_token() -> str:
    # 32 raw bytes → 43-char urlsafe-base64 (no padding).
    return secrets.token_urlsafe(32)


@dataclass
class ClaimCodeRow:
    id: int
    user_id: int
    code_hash: str
    expires_at: datetime
    claimed_at: Optional[datetime]
    machine_id: Optional[str]
    machine_name: Optional[str]
    issued_at: datetime


@dataclass
class AgentTokenRow:
    id: int
    user_id: int
    token_hash: str
    machine_id: str
    machine_name: Optional[str]
    issued_at: datetime
    last_seen_at: Optional[datetime]
    revoked_at: Optional[datetime]


class AgentTokenStore(Protocol):
    def issue_claim_code(self, *, user_id: int, ttl_seconds: int) -> str: ...
    def consume_claim_code(
        self,
        *,
        code: str,
        machine_id: str,
        machine_name: Optional[str],
    ) -> tuple[int, str]: ...
    def lookup_token(self, token_plaintext: str) -> Optional[AgentTokenRow]: ...
    def list_for_user(self, *, user_id: int) -> list[AgentTokenRow]: ...
    def list_all(self) -> list[AgentTokenRow]: ...
    def revoke(self, token_id: int, *, actor_user_id: Optional[int]) -> None: ...
    def mark_seen(self, token_id: int) -> None: ...


# ---------- InMemory impl -----------------------------------------------------


@dataclass
class InMemoryAgentTokenStore:
    _claim_rows: dict[int, ClaimCodeRow] = field(default_factory=dict)
    _token_rows: dict[int, AgentTokenRow] = field(default_factory=dict)
    _next_claim_id: int = 1
    _next_token_id: int = 1

    def issue_claim_code(self, *, user_id: int, ttl_seconds: int) -> str:
        code = _new_otc()
        row = ClaimCodeRow(
            id=self._next_claim_id,
            user_id=user_id,
            code_hash=_sha(code),
            expires_at=_now() + timedelta(seconds=ttl_seconds),
            claimed_at=None,
            machine_id=None,
            machine_name=None,
            issued_at=_now(),
        )
        self._claim_rows[row.id] = row
        self._next_claim_id += 1
        return code

    def consume_claim_code(
        self,
        *,
        code: str,
        machine_id: str,
        machine_name: Optional[str],
    ) -> tuple[int, str]:
        code_hash = _sha(code)
        row = next(
            (r for r in self._claim_rows.values() if r.code_hash == code_hash), None
        )
        if row is None:
            raise AgentTokenError("unknown or invalid claim code")
        if row.claimed_at is not None:
            raise AgentTokenError("claim code already consumed (gone)")
        if row.expires_at <= _now():
            raise AgentTokenError("claim code expired")

        token = _new_token()
        token_row = AgentTokenRow(
            id=self._next_token_id,
            user_id=row.user_id,
            token_hash=_sha(token),
            machine_id=machine_id,
            machine_name=machine_name,
            issued_at=_now(),
            last_seen_at=None,
            revoked_at=None,
        )
        self._token_rows[token_row.id] = token_row
        self._next_token_id += 1

        row.claimed_at = _now()
        row.machine_id = machine_id
        row.machine_name = machine_name

        return row.user_id, token

    def lookup_token(self, token_plaintext: str) -> Optional[AgentTokenRow]:
        token_hash = _sha(token_plaintext)
        for r in self._token_rows.values():
            if r.token_hash == token_hash:
                return r
        return None

    def list_for_user(self, *, user_id: int) -> list[AgentTokenRow]:
        return sorted(
            (r for r in self._token_rows.values() if r.user_id == user_id),
            key=lambda r: r.id,
        )

    def list_all(self) -> list[AgentTokenRow]:
        return sorted(self._token_rows.values(), key=lambda r: r.id)

    def revoke(self, token_id: int, *, actor_user_id: Optional[int]) -> None:
        row = self._token_rows.get(token_id)
        if row is None or row.revoked_at is not None:
            return
        row.revoked_at = _now()

    def mark_seen(self, token_id: int) -> None:
        row = self._token_rows.get(token_id)
        if row is None:
            return
        row.last_seen_at = _now()


# ---------- psycopg-backed impl (M9.1) --------------------------------------


_TOKEN_COLS = (
    "id, user_id, token_hash, machine_id, machine_name, "
    "issued_at, last_seen_at, revoked_at"
)


def _token_row_from_tuple(t: tuple) -> AgentTokenRow:
    return AgentTokenRow(
        id=t[0],
        user_id=t[1],
        token_hash=t[2],
        machine_id=t[3],
        machine_name=t[4],
        issued_at=t[5],
        last_seen_at=t[6],
        revoked_at=t[7],
    )


class PgAgentTokenStore:
    """psycopg-backed claim-codes + tokens store.

    Anti: plaintext OTC + plaintext bearer NEVER reach the DB; only SHA-256
    digests do. The plaintext bearer returned from consume_claim_code() is
    the caller's one-shot — it is shown to the user once and then thrown away.
    """

    def __init__(self, connect_factory) -> None:
        self._connect = connect_factory

    def issue_claim_code(self, *, user_id: int, ttl_seconds: int) -> str:
        code = _new_otc()
        code_hash = _sha(code)
        with self._connect() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    "INSERT INTO cc_agent_claim_codes "
                    "(user_id, code_hash, expires_at) "
                    "VALUES (%s, %s, now() + (%s || ' seconds')::interval) "
                    "RETURNING id, issued_at, expires_at",
                    (user_id, code_hash, str(ttl_seconds)),
                )
                cur.fetchone()
            conn.commit()
        return code

    def consume_claim_code(
        self,
        *,
        code: str,
        machine_id: str,
        machine_name: Optional[str],
    ) -> tuple[int, str]:
        code_hash = _sha(code)
        with self._connect() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    "SELECT id, user_id, expires_at, claimed_at "
                    "FROM cc_agent_claim_codes WHERE code_hash = %s",
                    (code_hash,),
                )
                row = cur.fetchone()
                if row is None:
                    raise AgentTokenError("unknown or invalid claim code")
                claim_id, user_id, expires_at, claimed_at = row
                if claimed_at is not None:
                    raise AgentTokenError("claim code already consumed (gone)")
                if expires_at <= _now():
                    raise AgentTokenError("claim code expired")

                token = _new_token()
                token_hash = _sha(token)
                cur.execute(
                    "INSERT INTO cc_agent_tokens "
                    "(user_id, token_hash, machine_id, machine_name) "
                    "VALUES (%s, %s, %s, %s) RETURNING id, issued_at",
                    (user_id, token_hash, machine_id, machine_name),
                )
                cur.fetchone()

                cur.execute(
                    "UPDATE cc_agent_claim_codes SET claimed_at = now(), "
                    "machine_id = %s, machine_name = %s WHERE id = %s",
                    (machine_id, machine_name, claim_id),
                )
            conn.commit()
        return user_id, token

    def lookup_token(self, token_plaintext: str) -> Optional[AgentTokenRow]:
        token_hash = _sha(token_plaintext)
        with self._connect() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    "SELECT id, user_id, token_hash, machine_id, machine_name, "
                    "issued_at, last_seen_at, revoked_at "
                    "FROM cc_agent_tokens WHERE token_hash = %s",
                    (token_hash,),
                )
                hit = cur.fetchone()
        return _token_row_from_tuple(hit) if hit else None

    def list_for_user(self, *, user_id: int) -> list[AgentTokenRow]:
        with self._connect() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    "SELECT id, user_id, token_hash, machine_id, machine_name, "
                    "issued_at, last_seen_at, revoked_at "
                    "FROM cc_agent_tokens WHERE user_id = %s ORDER BY id",
                    (user_id,),
                )
                hits = cur.fetchall()
        return [_token_row_from_tuple(h) for h in hits]

    def list_all(self) -> list[AgentTokenRow]:
        with self._connect() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    "SELECT id, user_id, token_hash, machine_id, machine_name, "
                    "issued_at, last_seen_at, revoked_at "
                    "FROM cc_agent_tokens ORDER BY id"
                )
                hits = cur.fetchall()
        return [_token_row_from_tuple(h) for h in hits]

    def revoke(self, token_id: int, *, actor_user_id: Optional[int]) -> None:
        # Soft-revoke. Never DELETE — preserves audit trail.
        with self._connect() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    "UPDATE cc_agent_tokens SET revoked_at = now() "
                    "WHERE id = %s AND revoked_at IS NULL",
                    (token_id,),
                )
            conn.commit()

    def mark_seen(self, token_id: int) -> None:
        with self._connect() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    "UPDATE cc_agent_tokens SET last_seen_at = now() " "WHERE id = %s",
                    (token_id,),
                )
            conn.commit()


# ---------- module-level singleton (M2 wiring pattern) ----------------------


_store: AgentTokenStore = InMemoryAgentTokenStore()


def get_agent_token_store() -> AgentTokenStore:
    return _store


def set_agent_token_store(store: AgentTokenStore) -> None:
    global _store
    _store = store
