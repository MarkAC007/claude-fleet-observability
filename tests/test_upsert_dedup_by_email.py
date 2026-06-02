"""Regression for #32 — upsert_from_claims rebinds an existing row by
email_normalized when the OIDC subject differs.

The previous implementation always INSERTed when find_by_subject(sub)
returned None, so an identity provider that re-issued the `sub` claim
for the same human created two users rows sharing the same
email_normalized value. Compliance, the audit log, and the dashboard
filter dropdown all see the duplicate then.

This test exercises both arms:

* New subject + new email → INSERT a fresh row.
* New subject + existing email → REBIND existing row's oidc_subject,
  bump role + last_seen, and do NOT insert.
"""

from __future__ import annotations

from cfo_web.oidc import OidcConfig
from cfo_web.users import InMemoryUserStore, upsert_from_claims


def _cfg() -> OidcConfig:
    return OidcConfig(
        issuer="https://idp.example",
        client_id="cfo-web",
        client_secret="x",
        redirect_uri="https://cfo.example/auth/callback",
        groups_claim="groups",
        role_admin_groups=("admins",),
        role_member_groups=("members",),
        role_viewer_groups=("viewers",),
    )


def test_new_subject_new_email_inserts():
    store = InMemoryUserStore()
    cfg = _cfg()
    row = upsert_from_claims(
        store,
        {"sub": "sub-A", "email": "Alice@Example.com", "name": "Alice", "groups": ["members"]},
        cfg,
    )
    assert row.oidc_subject == "sub-A"
    assert row.email_normalized == "alice@example.com"
    assert row.role == "member"
    assert store.list_users() == [row]


def test_repeat_same_subject_is_idempotent():
    store = InMemoryUserStore()
    cfg = _cfg()
    a = upsert_from_claims(
        store,
        {"sub": "sub-A", "email": "alice@example.com", "name": "Alice", "groups": ["members"]},
        cfg,
    )
    b = upsert_from_claims(
        store,
        {"sub": "sub-A", "email": "alice@example.com", "name": "Alice (updated)", "groups": ["admins"]},
        cfg,
    )
    assert a.id == b.id
    assert b.role == "admin"
    assert len(store.list_users()) == 1


def test_new_subject_existing_email_rebinds_not_inserts():
    """The core #32 anti: same human, different sub claim, single row."""
    store = InMemoryUserStore()
    cfg = _cfg()
    first = upsert_from_claims(
        store,
        {"sub": "sub-A", "email": "alice@example.com", "name": "Alice", "groups": ["members"]},
        cfg,
    )

    # Identity provider rotates the `sub` claim for the same human.
    rebound = upsert_from_claims(
        store,
        {"sub": "sub-A-prime", "email": "Alice@Example.com", "name": "Alice", "groups": ["admins"]},
        cfg,
    )

    assert rebound.id == first.id, (
        "upsert_from_claims must REBIND the existing row when an OIDC sub "
        "changes but the normalized email still matches — see GH #32"
    )
    assert rebound.oidc_subject == "sub-A-prime"
    assert rebound.role == "admin"
    assert len(store.list_users()) == 1, "no duplicate row may be created"


def test_new_subject_existing_email_case_insensitive_match():
    """Email-normalized match is case-insensitive so Alice@Example vs
    alice@example don't fork into two rows either."""
    store = InMemoryUserStore()
    cfg = _cfg()
    upsert_from_claims(
        store,
        {"sub": "sub-A", "email": "alice@example.com", "groups": ["members"]},
        cfg,
    )
    upsert_from_claims(
        store,
        {"sub": "sub-A-prime", "email": "ALICE@EXAMPLE.COM", "groups": ["members"]},
        cfg,
    )
    assert len(store.list_users()) == 1


def test_missing_email_falls_through_to_insert():
    """If the IdP omits email entirely, dedup-by-email isn't possible —
    fall through to the INSERT path."""
    store = InMemoryUserStore()
    cfg = _cfg()
    a = upsert_from_claims(
        store,
        {"sub": "sub-A", "account_uuid": "acc_1", "groups": ["members"]},
        cfg,
    )
    b = upsert_from_claims(
        store,
        {"sub": "sub-B", "account_uuid": "acc_2", "groups": ["members"]},
        cfg,
    )
    assert a.id != b.id
    assert len(store.list_users()) == 2
