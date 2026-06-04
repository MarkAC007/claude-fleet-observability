"""Regression for #32 — upsert_from_claims rebinds an existing row when
the OIDC provider rotates the `sub` claim for the same human, but only
under safe constraints. v1 of this fix was unsafe: codex review found
that rebinding by email alone allowed account takeover via colliding
email and collapsed legitimately separate accounts sharing an email.

The redesigned rebind requires ALL of:

  1. The claims supply a matching account_uuid OR enduser_id.
  2. The candidate row's email_normalized matches the claims' email.
  3. The candidate row's oidc_subject is non-None (rules out bootstrap /
     local-admin rows).
  4. If claims supply email_verified, it must be true.

When any guard fails, fall through to INSERT.
"""

from __future__ import annotations

from cfo_web.audit_log import (
    InMemoryAuditLogStore,
    get_audit_log_store,
    set_audit_log_store,
)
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


def _audit():
    audit = InMemoryAuditLogStore()
    set_audit_log_store(audit)
    return audit


# --- baseline: fresh INSERT / idempotency on same sub ---


def test_new_subject_new_email_inserts():
    _audit()
    store = InMemoryUserStore()
    row = upsert_from_claims(
        store,
        {
            "sub": "sub-A",
            "email": "Alice@Example.com",
            "account_uuid": "acc_1",
            "name": "Alice",
            "groups": ["members"],
        },
        _cfg(),
    )
    assert row.oidc_subject == "sub-A"
    assert row.email_normalized == "alice@example.com"
    assert row.role == "member"
    assert store.list_users() == [row]


def test_repeat_same_subject_is_idempotent():
    _audit()
    store = InMemoryUserStore()
    cfg = _cfg()
    a = upsert_from_claims(
        store,
        {
            "sub": "sub-A",
            "email": "alice@example.com",
            "account_uuid": "acc_1",
            "groups": ["members"],
        },
        cfg,
    )
    b = upsert_from_claims(
        store,
        {
            "sub": "sub-A",
            "email": "alice@example.com",
            "account_uuid": "acc_1",
            "groups": ["admins"],
        },
        cfg,
    )
    assert a.id == b.id
    assert b.role == "admin"
    assert len(store.list_users()) == 1


# --- safe rebind: all four guards satisfied ---


def test_rebind_when_account_uuid_and_email_match_and_existing_has_sub():
    _audit()
    store = InMemoryUserStore()
    cfg = _cfg()

    first = upsert_from_claims(
        store,
        {
            "sub": "sub-A",
            "email": "alice@example.com",
            "account_uuid": "acc_1",
            "groups": ["members"],
        },
        cfg,
    )

    # Same human, new sub. account_uuid + email both match; the existing
    # row has a non-None oidc_subject. All guards green.
    rebound = upsert_from_claims(
        store,
        {
            "sub": "sub-A-prime",
            "email": "Alice@Example.com",
            "account_uuid": "acc_1",
            "email_verified": True,
            "groups": ["admins"],
        },
        cfg,
    )

    assert rebound.id == first.id
    assert rebound.oidc_subject == "sub-A-prime"
    assert rebound.role == "admin"
    assert len(store.list_users()) == 1

    # Audit row written.
    rows = get_audit_log_store().query(action="users.oidc_subject_rebind", limit=10)
    assert rows, "rebind must write an audit row"
    last = rows[-1]
    assert last.actor_user_id == first.id
    assert last.before_json == {"oidc_subject": "sub-A", "role": "member"}
    assert last.after_json == {
        "oidc_subject": "sub-A-prime",
        "role": "admin",
        "account_uuid": "acc_1",
        "enduser_id": None,
    }


def test_rebind_via_enduser_id_path():
    _audit()
    store = InMemoryUserStore()
    cfg = _cfg()
    first = upsert_from_claims(
        store,
        {
            "sub": "sub-A",
            "email": "bob@example.com",
            "enduser.id": "bob@example.com",
            "groups": ["members"],
        },
        cfg,
    )
    rebound = upsert_from_claims(
        store,
        {
            "sub": "sub-B",
            "email": "bob@example.com",
            "enduser.id": "bob@example.com",
            "email_verified": True,
            "groups": ["members"],
        },
        cfg,
    )
    assert rebound.id == first.id
    assert rebound.oidc_subject == "sub-B"
    assert len(store.list_users()) == 1


# --- guard failures: must NOT rebind ---


def test_no_rebind_when_account_uuid_missing_from_claims():
    """Codex HIGH: rebind by email alone allowed account collapse.
    Without an immutable telemetry-join key, INSERT a new row."""
    _audit()
    store = InMemoryUserStore()
    cfg = _cfg()
    first = upsert_from_claims(
        store,
        {
            "sub": "sub-A",
            "email": "alice@example.com",
            "account_uuid": "acc_1",
            "groups": ["members"],
        },
        cfg,
    )
    # Same email, NO account_uuid + NO enduser_id — this is a different
    # claim shape. Must INSERT a separate row.
    second = upsert_from_claims(
        store,
        {"sub": "sub-different", "email": "alice@example.com", "groups": ["members"]},
        cfg,
    )
    assert second.id != first.id
    assert len(store.list_users()) == 2


def test_no_rebind_when_account_uuid_differs():
    """Two distinct accounts sharing an email must stay distinct."""
    _audit()
    store = InMemoryUserStore()
    cfg = _cfg()
    a = upsert_from_claims(
        store,
        {
            "sub": "sub-A",
            "email": "shared@example.com",
            "account_uuid": "acc_1",
            "groups": ["members"],
        },
        cfg,
    )
    b = upsert_from_claims(
        store,
        {
            "sub": "sub-B",
            "email": "shared@example.com",
            "account_uuid": "acc_2",
            "email_verified": True,
            "groups": ["members"],
        },
        cfg,
    )
    assert a.id != b.id
    assert len(store.list_users()) == 2


def test_no_rebind_of_bootstrap_admin_row():
    """Codex HIGH: a row with oidc_subject=None is the bootstrap/local
    admin seed. An IdP-asserted email match must NOT take it over."""
    _audit()
    store = InMemoryUserStore()
    cfg = _cfg()

    # Simulate the bootstrap-seed row directly (oidc_subject is None).
    seeded = store.insert(
        oidc_subject=None,
        account_uuid="acc_admin",
        enduser_id=None,
        email="admin@local",
        email_normalized="admin@local",
        display_name=None,
        role="admin",
    )

    intruder = upsert_from_claims(
        store,
        {
            "sub": "sub-intruder",
            "email": "admin@local",
            "account_uuid": "acc_admin",
            "email_verified": True,
            "groups": ["admins"],
        },
        cfg,
    )

    assert intruder.id != seeded.id, (
        "the intruder claim must NOT take over the bootstrap row — see codex "
        "HIGH on PR #32 v1"
    )
    # The bootstrap row stays put with its original (None) subject.
    refreshed = store.get(seeded.id)
    assert refreshed is not None
    assert refreshed.oidc_subject is None
    assert refreshed.role == "admin"


def test_no_rebind_when_email_does_not_match():
    """An account_uuid match alone isn't enough; both must agree."""
    _audit()
    store = InMemoryUserStore()
    cfg = _cfg()
    first = upsert_from_claims(
        store,
        {
            "sub": "sub-A",
            "email": "alice@example.com",
            "account_uuid": "acc_1",
            "groups": ["members"],
        },
        cfg,
    )
    # Same account_uuid but DIFFERENT email — data inconsistency, not
    # rotation. Fall through to INSERT to surface it.
    second = upsert_from_claims(
        store,
        {
            "sub": "sub-B",
            "email": "someoneelse@example.com",
            "account_uuid": "acc_1",
            "email_verified": True,
            "groups": ["members"],
        },
        cfg,
    )
    assert second.id != first.id


def test_no_rebind_when_email_verified_is_false():
    """If the IdP explicitly says the email is unverified, don't trust it
    for rebind purposes."""
    _audit()
    store = InMemoryUserStore()
    cfg = _cfg()
    first = upsert_from_claims(
        store,
        {
            "sub": "sub-A",
            "email": "alice@example.com",
            "account_uuid": "acc_1",
            "groups": ["members"],
        },
        cfg,
    )
    second = upsert_from_claims(
        store,
        {
            "sub": "sub-A-prime",
            "email": "alice@example.com",
            "account_uuid": "acc_1",
            "email_verified": False,
            "groups": ["members"],
        },
        cfg,
    )
    assert second.id != first.id


def test_missing_email_falls_through_to_insert():
    """If the IdP omits email entirely, dedup-by-email isn't possible —
    fall through to the INSERT path."""
    _audit()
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
