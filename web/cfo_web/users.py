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
    # Admin-managed team tag. Filter `?team=foo` resolves through this
    # column to the matching users' account_uuid / enduser_id set, so a
    # team is whatever-the-admin-decides — not an OTLP resource attr the
    # client has to opt into. (See cfo_web.filters.parse_query.)
    team: str | None = None


class UserStore(Protocol):
    def find_by_subject(self, sub: str) -> UserRow | None: ...
    def find_by_account_uuid(self, account_uuid: str) -> UserRow | None: ...
    def find_by_enduser_id(self, enduser_id: str) -> UserRow | None: ...
    # The §10 user filter accepts an email; filters.parse_query calls this
    # to resolve the email into (account_uuid | enduser_id). Stores returning
    # None mean "no match" — callers MUST treat that as a no-op filter, not a
    # hard error (GH #30).
    def find_by_email_normalized(self, email_normalized: str) -> UserRow | None: ...
    def get(self, user_id: int) -> UserRow | None: ...
    def insert(self, **fields: Any) -> UserRow: ...
    def update_role(self, user_id: int, role: str) -> None: ...
    # Admin sets a user's team tag. Empty / None clears it.
    def update_team(self, user_id: int, team: str | None) -> None: ...
    # Resolve a team tag to the set of users in that team. Used by
    # filters.parse_query to translate `?team=foo` into the set of
    # account_uuids / enduser_ids that should flow into the scope predicate.
    def list_by_team(self, team: str) -> list[UserRow]: ...
    # Distinct team tags currently in use. Backs the FilterBar dropdown
    # without relying on list_users() (which caps at 500 rows and would
    # silently lose teams that only exist on later rows).
    def list_teams(self) -> list[str]: ...
    # Re-bind an existing user row to a new oidc_subject. Used by
    # upsert_from_claims when the OIDC provider issues a new subject for an
    # already-known email — avoids a duplicate users row keyed by the same
    # normalized email (GH #32).
    def update_oidc_subject(self, user_id: int, oidc_subject: str) -> None: ...
    def update_last_seen(self, user_id: int) -> None: ...
    def list_users(self) -> list[UserRow]: ...
    # GH #52: atomic rebind for upsert_from_claims. Three updates
    # (oidc_subject, role, last_seen) in one DB transaction so two
    # concurrent same-email logins can't interleave and leave the row in
    # a mixed state (A's subject + B's role + A's last_seen). Stores
    # without real transactions (the in-memory test store) implement
    # this as the three sequential writes — the property under test is
    # "callers no longer issue three separate commits", not transactional
    # semantics in the fake.
    def rebind_oidc_subject(
        self,
        *,
        user_id: int,
        oidc_subject: str,
        role: str,
    ) -> None: ...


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

    def find_by_email_normalized(self, email_normalized: str) -> UserRow | None:
        for r in self._rows.values():
            if r.email_normalized == email_normalized:
                return r
        return None

    def update_oidc_subject(self, user_id: int, oidc_subject: str) -> None:
        row = self._rows.get(user_id)
        if row is not None:
            row.oidc_subject = oidc_subject

    def rebind_oidc_subject(
        self,
        *,
        user_id: int,
        oidc_subject: str,
        role: str,
    ) -> None:
        # The fake doesn't actually need transaction semantics; the value
        # is in callers using the single method instead of three separate
        # writes (which would commit independently against PgUserStore).
        row = self._rows.get(user_id)
        if row is not None:
            row.oidc_subject = oidc_subject
            row.role = role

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

    def update_team(self, user_id: int, team: str | None) -> None:
        if user_id in self._rows:
            # Treat empty string as clear, mirroring the PG path.
            self._rows[user_id].team = team if team else None

    def list_by_team(self, team: str) -> list[UserRow]:
        return [r for r in self._rows.values() if r.team == team]

    def list_teams(self) -> list[str]:
        return sorted({r.team for r in self._rows.values() if r.team})

    def update_last_seen(self, user_id: int) -> None:
        # The InMemory store doesn't track timestamps in M2.
        pass

    def list_users(self) -> list[UserRow]:
        return sorted(self._rows.values(), key=lambda r: r.id)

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


def upsert_from_claims(
    store: UserStore, claims: dict[str, Any], cfg: OidcConfig
) -> UserRow:
    sub = claims["sub"]
    role = resolve_role(claims, cfg)
    existing = store.find_by_subject(sub)
    if existing is not None:
        store.update_role(existing.id, role)
        store.update_last_seen(existing.id)
        row = store.get(existing.id)
        assert row is not None
        return row

    email = claims.get("email")
    email_normalized = email.lower() if email else None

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

    # GH #32: same human, new sub. The previous flow always INSERTed and
    # produced a duplicate users row sharing email_normalized.
    #
    # Codex security review against the v1 of this fix surfaced two HIGH
    # findings (account takeover via colliding email, account-collapse for
    # legitimately distinct accounts sharing an email). The redesigned
    # rebind is fenced by four constraints, ALL of which must hold:
    #
    # 1. The claims have a matching immutable telemetry-join key
    #    (account_uuid or enduser_id) — bare email is never sufficient.
    # 2. The existing row already has a non-None oidc_subject. Rows seeded
    #    by the bootstrap/local admin path have oidc_subject=None; the IdP
    #    must NOT be able to claim a seeded admin row.
    # 3. The existing row's email_normalized matches the claims' email.
    # 4. If the claims supply email_verified, it must be true.
    #
    # When any guard fails, fall through to the INSERT path (and the
    # operator gets the duplicate row to clean up explicitly).
    email_verified = claims.get("email_verified")
    rebind_candidate = None
    if (
        email_normalized
        and (email_verified is None or bool(email_verified))
        and (account_uuid or enduser_id)
    ):
        if account_uuid:
            rebind_candidate = store.find_by_account_uuid(account_uuid)
        else:
            rebind_candidate = store.find_by_enduser_id(enduser_id)
        if rebind_candidate is not None:
            if rebind_candidate.email_normalized != email_normalized:
                rebind_candidate = None
            elif rebind_candidate.oidc_subject is None:
                # Never silently bind a bootstrap/local row to an IdP claim.
                rebind_candidate = None
    if rebind_candidate is not None:
        old_subject = rebind_candidate.oidc_subject
        old_role = rebind_candidate.role
        # GH #52: one transactional write — previously this was three
        # separate `with self._connect() as conn: ... conn.commit()`
        # blocks (update_oidc_subject + update_role + update_last_seen),
        # so two concurrent same-email logins could interleave and leave
        # the row in a mixed state (A's subject + B's role + A's
        # last_seen). The atomic method closes that window.
        store.rebind_oidc_subject(
            user_id=rebind_candidate.id,
            oidc_subject=sub,
            role=role,
        )
        _audit_oidc_rebind(
            user_id=rebind_candidate.id,
            old_subject=old_subject,
            new_subject=sub,
            old_role=old_role,
            new_role=role,
            account_uuid=account_uuid,
            enduser_id=enduser_id,
        )
        row = store.get(rebind_candidate.id)
        assert row is not None
        return row

    row = store.insert(
        oidc_subject=sub,
        account_uuid=account_uuid,
        enduser_id=enduser_id,
        email=email,
        email_normalized=email_normalized,
        display_name=claims.get("name"),
        role=role,
    )
    return row


def _audit_oidc_rebind(
    *,
    user_id: int,
    old_subject: str | None,
    new_subject: str,
    old_role: str,
    new_role: str,
    account_uuid: str | None,
    enduser_id: str | None,
) -> None:
    """Best-effort audit of an OIDC subject rebind. Imported lazily so
    upsert_from_claims has no hard dependency on the audit-log module
    (helpful for unit tests that don't bootstrap the audit store)."""
    try:
        from cfo_web.audit_log import get_audit_log_store
    except Exception:  # noqa: BLE001 — audit best-effort, never break login
        return
    try:
        get_audit_log_store().append(
            actor_user_id=user_id,
            action="users.oidc_subject_rebind",
            target_type="user",
            target_id=str(user_id),
            before_json={"oidc_subject": old_subject, "role": old_role},
            after_json={
                "oidc_subject": new_subject,
                "role": new_role,
                "account_uuid": account_uuid,
                "enduser_id": enduser_id,
            },
        )
    except Exception:  # noqa: BLE001 — audit best-effort, never break login
        return


def _nested(d: dict[str, Any], *keys: str) -> Any:
    cur: Any = d
    for k in keys:
        if not isinstance(cur, dict) or k not in cur:
            return None
        cur = cur[k]
    return cur


class PgUserStore:
    """psycopg-backed UserStore. `connect_factory` returns a context manager
    yielding a psycopg connection (same shape as M7 BrandStore / M8 audit)."""

    def __init__(self, connect_factory: Any) -> None:
        self._connect = connect_factory

    def _row_from_tuple(self, t: tuple) -> UserRow:
        return UserRow(
            id=t[0],
            oidc_subject=t[1],
            account_uuid=t[2],
            enduser_id=t[3],
            email=t[4],
            email_normalized=t[5],
            display_name=t[6],
            role=t[7],
            team=t[8],
        )

    def find_by_subject(self, sub: str) -> UserRow | None:
        with self._connect() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    "SELECT id, oidc_subject, account_uuid, enduser_id, email, "
                    "email_normalized, display_name, role, team FROM users "
                    "WHERE oidc_subject = %s",
                    (sub,),
                )
                hit = cur.fetchone()
        return self._row_from_tuple(hit) if hit else None

    def find_by_account_uuid(self, account_uuid: str) -> UserRow | None:
        with self._connect() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    "SELECT id, oidc_subject, account_uuid, enduser_id, email, "
                    "email_normalized, display_name, role, team FROM users "
                    "WHERE account_uuid = %s",
                    (account_uuid,),
                )
                hit = cur.fetchone()
        return self._row_from_tuple(hit) if hit else None

    def find_by_enduser_id(self, enduser_id: str) -> UserRow | None:
        with self._connect() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    "SELECT id, oidc_subject, account_uuid, enduser_id, email, "
                    "email_normalized, display_name, role, team FROM users "
                    "WHERE enduser_id = %s",
                    (enduser_id,),
                )
                hit = cur.fetchone()
        return self._row_from_tuple(hit) if hit else None

    def find_by_email_normalized(self, email_normalized: str) -> UserRow | None:
        with self._connect() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    "SELECT id, oidc_subject, account_uuid, enduser_id, email, "
                    "email_normalized, display_name, role, team FROM users "
                    "WHERE email_normalized = %s",
                    (email_normalized,),
                )
                hit = cur.fetchone()
        return self._row_from_tuple(hit) if hit else None

    def update_oidc_subject(self, user_id: int, oidc_subject: str) -> None:
        with self._connect() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    "UPDATE users SET oidc_subject = %s WHERE id = %s",
                    (oidc_subject, user_id),
                )
            conn.commit()

    def get(self, user_id: int) -> UserRow | None:
        with self._connect() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    "SELECT id, oidc_subject, account_uuid, enduser_id, email, "
                    "email_normalized, display_name, role, team FROM users "
                    "WHERE id = %s",
                    (user_id,),
                )
                hit = cur.fetchone()
        return self._row_from_tuple(hit) if hit else None

    def insert(self, **fields: Any) -> UserRow:
        oidc_subject = fields.get("oidc_subject")
        account_uuid = fields.get("account_uuid")
        enduser_id = fields.get("enduser_id")
        email = fields.get("email")
        email_normalized = fields.get("email_normalized")
        display_name = fields.get("display_name")
        role = fields.get("role", "member")
        team = fields.get("team")

        with self._connect() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    "INSERT INTO users "
                    "(oidc_subject, account_uuid, enduser_id, email, "
                    " email_normalized, display_name, role, team) "
                    "VALUES (%s, %s, %s, %s, %s, %s, %s, %s) "
                    "RETURNING id",
                    (
                        oidc_subject,
                        account_uuid,
                        enduser_id,
                        email,
                        email_normalized,
                        display_name,
                        role,
                        team,
                    ),
                )
                hit = cur.fetchone()
            conn.commit()
        return UserRow(
            id=hit[0],
            oidc_subject=oidc_subject,
            account_uuid=account_uuid,
            enduser_id=enduser_id,
            email=email,
            email_normalized=email_normalized,
            display_name=display_name,
            role=role,
            team=team,
        )

    def update_role(self, user_id: int, role: str) -> None:
        with self._connect() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    "UPDATE users SET role = %s WHERE id = %s",
                    (role, user_id),
                )
            conn.commit()

    def update_team(self, user_id: int, team: str | None) -> None:
        # Empty string is normalized to NULL so list_by_team("") never
        # returns the silent "unassigned" set.
        normalized = team if team else None
        with self._connect() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    "UPDATE users SET team = %s WHERE id = %s",
                    (normalized, user_id),
                )
            conn.commit()

    def list_by_team(self, team: str) -> list[UserRow]:
        with self._connect() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    "SELECT id, oidc_subject, account_uuid, enduser_id, email, "
                    "email_normalized, display_name, role, team FROM users "
                    "WHERE team = %s ORDER BY id ASC",
                    (team,),
                )
                hits = cur.fetchall()
        return [self._row_from_tuple(h) for h in hits]

    def list_teams(self) -> list[str]:
        with self._connect() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    "SELECT DISTINCT team FROM users "
                    "WHERE team IS NOT NULL ORDER BY team"
                )
                rows = cur.fetchall()
        return [r[0] for r in rows]

    def update_last_seen(self, user_id: int) -> None:
        with self._connect() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    "UPDATE users SET last_seen_at = now() WHERE id = %s",
                    (user_id,),
                )
            conn.commit()

    def rebind_oidc_subject(
        self,
        *,
        user_id: int,
        oidc_subject: str,
        role: str,
    ) -> None:
        # GH #52: one connection, one commit. The old upsert_from_claims
        # flow split this into three separate connection/commit pairs
        # (update_oidc_subject + update_role + update_last_seen), so two
        # concurrent same-email logins could interleave their writes
        # and leave the row in a mixed state. A single UPDATE under
        # one commit closes that window.
        with self._connect() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    "UPDATE users "
                    "SET oidc_subject = %s, role = %s, last_seen_at = now() "
                    "WHERE id = %s",
                    (oidc_subject, role, user_id),
                )
            conn.commit()

    def list_users(self) -> list[UserRow]:
        with self._connect() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    "SELECT id, oidc_subject, account_uuid, enduser_id, email, "
                    "email_normalized, display_name, role, team FROM users "
                    "ORDER BY id ASC LIMIT 500"
                )
                hits = cur.fetchall()
        return [self._row_from_tuple(h) for h in hits]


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
