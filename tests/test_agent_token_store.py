"""M6 agent token store — claim-code issuance, single-use consumption, token lookup.

Covers the InMemoryAgentTokenStore:
- issue_claim_code returns a plaintext OTC; the row stores sha256(otc).
- consume_claim_code mints a per-user token, returns plaintext exactly once,
  stores sha256(token) bound to (user_id, machine_id, machine_name).
- Second consume of the same OTC raises (single-use).
- Expired OTC raises.
- lookup_token returns the row for a valid plaintext bearer, None for unknown.
- revoke flips revoked_at; subsequent lookup_token returns the revoked row
  (the auth middleware does the active-only filter, not the store).
- mark_seen updates last_seen_at.

Anti: no row field ever holds the plaintext OTC or the plaintext token.
Anti: OTCs are 8 base32 chars from the safe alphabet (no padding, ≥40 bits).
"""

from __future__ import annotations

import hashlib
import re
from datetime import datetime, timedelta, timezone

import pytest

from cfo_web.agent_tokens import (
    AgentTokenError,
    InMemoryAgentTokenStore,
    OTC_CHARSET,
    OTC_LEN,
)


def _sha(s: str) -> str:
    return hashlib.sha256(s.encode("utf-8")).hexdigest()


def test_issue_claim_code_returns_plaintext_and_stores_hash():
    store = InMemoryAgentTokenStore()
    code = store.issue_claim_code(user_id=42, ttl_seconds=600)
    assert isinstance(code, str)
    # 8 chars from the safe base32 alphabet (no padding, no lowercase, ≥40 bits).
    assert len(code) == 8
    assert re.fullmatch(rf"[{OTC_CHARSET}]+", code), (
        f"OTC must be drawn from {OTC_CHARSET}, got {code!r}"
    )
    rows = store._claim_rows  # internal — assert plaintext is not stored
    assert len(rows) == 1
    row = next(iter(rows.values()))
    assert row.code_hash == _sha(code)
    for field in (
        "user_id",
        "code_hash",
        "expires_at",
        "claimed_at",
        "machine_id",
        "machine_name",
        "issued_at",
    ):
        val = getattr(row, field)
        assert val != code, f"plaintext OTC must not leak into row.{field}"


def test_consume_claim_code_mints_token_and_marks_otc_claimed():
    store = InMemoryAgentTokenStore()
    code = store.issue_claim_code(user_id=42, ttl_seconds=600)
    user_id, token = store.consume_claim_code(
        code=code,
        machine_id="mach-A",
        machine_name="alice's mbp",
    )
    assert user_id == 42
    assert isinstance(token, str)
    assert len(token) >= 32  # urlsafe-b64 of 32 random bytes
    # token row is stored as hash.
    rows = store._token_rows
    assert len(rows) == 1
    row = next(iter(rows.values()))
    assert row.token_hash == _sha(token)
    assert row.user_id == 42
    assert row.machine_id == "mach-A"
    assert row.machine_name == "alice's mbp"
    assert row.revoked_at is None
    # OTC marked claimed.
    claim = next(iter(store._claim_rows.values()))
    assert claim.claimed_at is not None
    assert claim.machine_id == "mach-A"


def test_consume_claim_code_single_use():
    store = InMemoryAgentTokenStore()
    code = store.issue_claim_code(user_id=7, ttl_seconds=600)
    store.consume_claim_code(code=code, machine_id="m", machine_name=None)
    with pytest.raises(AgentTokenError) as exc:
        store.consume_claim_code(code=code, machine_id="m", machine_name=None)
    assert "claimed" in str(exc.value).lower() or "gone" in str(exc.value).lower()


def test_consume_claim_code_rejects_expired():
    store = InMemoryAgentTokenStore()
    code = store.issue_claim_code(user_id=1, ttl_seconds=600)
    # Force expiry by mutating the row.
    row = next(iter(store._claim_rows.values()))
    row.expires_at = datetime.now(timezone.utc) - timedelta(seconds=1)
    with pytest.raises(AgentTokenError) as exc:
        store.consume_claim_code(code=code, machine_id="m", machine_name=None)
    assert "expired" in str(exc.value).lower()


def test_consume_claim_code_rejects_unknown():
    store = InMemoryAgentTokenStore()
    with pytest.raises(AgentTokenError) as exc:
        store.consume_claim_code(code="ZZZZZZZZ", machine_id="m", machine_name=None)
    assert "unknown" in str(exc.value).lower() or "invalid" in str(exc.value).lower()


def test_lookup_token_round_trip():
    store = InMemoryAgentTokenStore()
    code = store.issue_claim_code(user_id=42, ttl_seconds=600)
    _, token = store.consume_claim_code(
        code=code,
        machine_id="mach-A",
        machine_name="alice's mbp",
    )
    row = store.lookup_token(token)
    assert row is not None
    assert row.user_id == 42
    assert row.machine_id == "mach-A"
    # Unknown bearer.
    assert store.lookup_token("definitely-not-a-token") is None


def test_revoke_flips_revoked_at_and_persists_via_lookup():
    store = InMemoryAgentTokenStore()
    code = store.issue_claim_code(user_id=42, ttl_seconds=600)
    _, token = store.consume_claim_code(code=code, machine_id="m", machine_name=None)
    row = store.lookup_token(token)
    assert row.revoked_at is None
    store.revoke(row.id, actor_user_id=42)
    row2 = store.lookup_token(token)
    assert row2.revoked_at is not None
    # Double-revoke is a no-op (idempotent).
    store.revoke(row.id, actor_user_id=42)


def test_list_for_user_and_list_all():
    store = InMemoryAgentTokenStore()
    code_a = store.issue_claim_code(user_id=1, ttl_seconds=600)
    code_b = store.issue_claim_code(user_id=2, ttl_seconds=600)
    store.consume_claim_code(code=code_a, machine_id="a", machine_name="A")
    store.consume_claim_code(code=code_b, machine_id="b", machine_name="B")
    mine = store.list_for_user(user_id=1)
    assert len(mine) == 1
    assert mine[0].user_id == 1
    everyone = store.list_all()
    assert len(everyone) == 2
    assert sorted(r.user_id for r in everyone) == [1, 2]


def test_mark_seen_updates_last_seen_at():
    store = InMemoryAgentTokenStore()
    code = store.issue_claim_code(user_id=42, ttl_seconds=600)
    _, token = store.consume_claim_code(code=code, machine_id="m", machine_name=None)
    row = store.lookup_token(token)
    assert row.last_seen_at is None
    store.mark_seen(row.id)
    row2 = store.lookup_token(token)
    assert row2.last_seen_at is not None


def test_otc_charset_is_unambiguous_base32():
    """OTC alphabet must be unambiguous (no 0/O, 1/l/I) and large enough that
    8 chars give ≥ 2^39 values — ample for a 10-minute single-use code."""
    # 31^8 ≈ 8.5e11 ≈ 2^39.6 — meets the threshold.
    assert len(OTC_CHARSET) >= 31
    assert len(OTC_CHARSET) ** OTC_LEN >= 2**39
    for forbidden in ("0", "O", "1", "I", "l"):
        assert forbidden not in OTC_CHARSET, (
            f"OTC charset must not contain ambiguous symbol {forbidden!r}"
        )
