"""FilterSpec + parse_query — DESIGN §10 filter contract.

Accepts the six §10 params:
  ?user= / ?users=  → resolved via users.email_normalized OR raw UUID passthrough
  ?team=            → carried; backend translates per the §4 two-paths rule
  ?app_entrypoint=  → Anthropic-defined attribute value
  ?source=          → claude_code | claude_desktop_cowork
  ?range=           → today | 7d | 30d | 90d → (start, end, step_seconds)

Email MUST be resolved here and NEVER threaded past this boundary.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta, timezone

import pytest

from cfo_web.filters import FilterSpec, parse_query, parse_range


@dataclass
class FakeUserRow:
    id: int
    email_normalized: str | None
    account_uuid: str | None = None
    enduser_id: str | None = None
    team: str | None = None


class FakeUserStore:
    def __init__(self, rows: list[FakeUserRow]) -> None:
        self._by_email = {r.email_normalized: r for r in rows if r.email_normalized}
        self._by_id = {r.id: r for r in rows}
        self._all = list(rows)
        self._next_id = max((r.id for r in rows), default=0) + 1

    def find_by_email_normalized(self, norm: str) -> FakeUserRow | None:
        return self._by_email.get(norm)

    def all(self) -> list[FakeUserRow]:  # noqa: D401
        return list(self._all)

    def update_team(self, user_id: int, team: str | None) -> None:
        row = self._by_id.get(user_id)
        if row is not None:
            row.team = team if team else None

    def list_by_team(self, team: str) -> list[FakeUserRow]:
        return [r for r in self._all if r.team == team]

    def list_teams(self) -> list[str]:
        return sorted({r.team for r in self._all if r.team})

    def insert(self, **fields) -> FakeUserRow:
        # Trim to the Fake row's known fields; ignore the rest. The real
        # UserStore.insert accepts oidc_subject / display_name / role too,
        # but our fake doesn't need them.
        row = FakeUserRow(
            id=self._next_id,
            email_normalized=fields.get("email_normalized"),
            account_uuid=fields.get("account_uuid"),
            enduser_id=fields.get("enduser_id"),
            team=fields.get("team"),
        )
        self._by_id[row.id] = row
        if row.email_normalized:
            self._by_email[row.email_normalized] = row
        self._all.append(row)
        self._next_id += 1
        return row


@pytest.fixture
def store() -> FakeUserStore:
    return FakeUserStore(
        [
            FakeUserRow(id=1, email_normalized="alice@acme.com", account_uuid="acc_A"),
            FakeUserRow(id=2, email_normalized="bob@acme.com", account_uuid="acc_B"),
            FakeUserRow(
                id=3, email_normalized="carol@acme.com", enduser_id="carol@acme.com"
            ),
        ]
    )


def test_filter_spec_defaults_are_empty():
    spec = FilterSpec()
    assert spec.account_uuids == []
    assert spec.enduser_ids == []
    assert spec.team is None
    assert spec.app_entrypoint is None
    assert spec.source is None
    assert spec.deny_all is False


def test_email_resolves_to_account_uuid(store):
    spec = parse_query({"user": "alice@acme.com"}, store=store)
    assert spec.account_uuids == ["acc_A"]
    assert spec.enduser_ids == []


def test_email_resolves_to_enduser_id(store):
    spec = parse_query({"user": "carol@acme.com"}, store=store)
    assert spec.enduser_ids == ["carol@acme.com"]
    assert spec.account_uuids == []


def test_raw_account_uuid_passes_through(store):
    spec = parse_query({"user": "acc_01H2X3Y4Z"}, store=store)
    assert spec.account_uuids == ["acc_01H2X3Y4Z"]


def test_unknown_email_is_silently_omitted(store):
    # Best-effort admin filter; unknown email yields an empty spec, not an error.
    spec = parse_query({"user": "nobody@acme.com"}, store=store)
    assert spec.account_uuids == []
    assert spec.enduser_ids == []


def test_users_comma_list_resolves_each(store):
    spec = parse_query({"users": "alice@acme.com,bob@acme.com"}, store=store)
    assert sorted(spec.account_uuids) == ["acc_A", "acc_B"]


def test_users_comma_list_mixes_emails_and_uuids(store):
    spec = parse_query({"users": "alice@acme.com,acc_X"}, store=store)
    assert sorted(spec.account_uuids) == ["acc_A", "acc_X"]


def test_team_resolves_through_user_store(store):
    """PR #3: `?team=platform` now resolves through admin-managed
    users.team to a set of account_uuids/enduser_ids, instead of being
    passed through as an OTLP resource-attr filter that only fires if
    the client opted into setting `OTEL_RESOURCE_ATTRIBUTES=team=...`.

    Setup: tag the existing `alice@acme.com` (account_uuid=acc_A) with
    team `platform`. Filtering by `?team=platform` should populate
    spec.account_uuids with `acc_A` and leave spec.team None (the
    resource-attr clause is redundant once we've narrowed to identities)."""
    alice = store.find_by_email_normalized("alice@acme.com")
    store.update_team(alice.id, "platform")
    spec = parse_query(
        {"team": "platform", "app_entrypoint": "cli", "source": "claude_code"},
        store=store,
    )
    assert "acc_A" in spec.account_uuids
    assert spec.team is None
    assert spec.app_entrypoint == "cli"
    assert spec.source == "claude_code"
    assert spec.deny_all is False


def test_team_with_no_members_denies_all(store):
    """An admin can ask for a team that's not yet populated. We should
    return zero data, not silently fall back to the full fleet — that
    would surprise the operator who typed `team=` specifically to scope
    down."""
    spec = parse_query({"team": "no-such-team"}, store=store)
    assert spec.deny_all is True


def test_team_resolves_multiple_members(store):
    """Multiple users tagged with the same team all flow into the
    scope predicate as IN-list members."""
    alice = store.find_by_email_normalized("alice@acme.com")
    store.update_team(alice.id, "engineering")
    bob = store.insert(
        oidc_subject="sub-bob",
        email="bob@acme.com",
        email_normalized="bob@acme.com",
        account_uuid="acc_B",
        role="member",
        team="engineering",
    )
    spec = parse_query({"team": "engineering"}, store=store)
    assert sorted(spec.account_uuids) == ["acc_A", "acc_B"]
    assert spec.deny_all is False
    assert spec.team_filter == "engineering"


def test_team_resolves_mixed_oauth_and_enduser_users(store):
    """Codex review HIGH#2: a team can contain OAuth users (account_uuid)
    AND non-OAuth users (enduser_id). Both must flow through to the spec —
    earlier the if/elif in ch_query would silently drop the enduser side."""
    alice = store.find_by_email_normalized("alice@acme.com")  # account_uuid path
    carol = store.find_by_email_normalized("carol@acme.com")  # enduser_id path
    store.update_team(alice.id, "mixed-team")
    store.update_team(carol.id, "mixed-team")
    spec = parse_query({"team": "mixed-team"}, store=store)
    assert "acc_A" in spec.account_uuids
    assert "carol@acme.com" in spec.enduser_ids
    assert spec.deny_all is False


def test_user_and_team_intersect_to_and_semantics(store):
    """Codex review HIGH#1(a): when both ?user= and ?team= are given the
    operator means 'show me bob, scoped to engineering' — not 'bob OR
    anyone in engineering'. Intersect the identity sets."""
    alice = store.find_by_email_normalized("alice@acme.com")
    bob = store.insert(
        oidc_subject="sub-bob",
        email="bob@acme.com",
        email_normalized="bob@acme.com",
        account_uuid="acc_B",
        role="member",
        team="engineering",
    )
    store.update_team(alice.id, "engineering")
    # bob ∈ engineering — intersection = {bob}
    spec = parse_query({"user": "bob@acme.com", "team": "engineering"}, store=store)
    assert spec.account_uuids == ["acc_B"]
    assert spec.deny_all is False


def test_user_not_in_team_deny_all(store):
    """Codex review HIGH#1(a) edge: explicit user that isn't in the team
    must deny_all (empty intersection) rather than silently expanding to
    the team's data."""
    alice = store.find_by_email_normalized("alice@acme.com")
    store.update_team(alice.id, "engineering")
    # Carol is in no team. Asking carol+engineering = empty intersection.
    spec = parse_query(
        {"user": "carol@acme.com", "team": "engineering"}, store=store,
    )
    assert spec.deny_all is True


def test_team_filter_tracked_on_spec(store):
    """spec.team_filter carries the team name even after identities are
    resolved — needed by scope_to_filter to detect 'team-scoping was
    intentional' for the non-admin safety check."""
    alice = store.find_by_email_normalized("alice@acme.com")
    store.update_team(alice.id, "platform")
    spec = parse_query({"team": "platform"}, store=store)
    assert spec.team_filter == "platform"
    # Legacy spec.team (OTLP resource-attr) must remain unset.
    assert spec.team is None


def test_unknown_param_is_ignored(store):
    # Unknown params should not populate any identity / team / surface fields.
    # The default 30d range applies regardless — every panel needs a window.
    spec = parse_query({"hello": "world"}, store=store)
    assert spec.account_uuids == []
    assert spec.enduser_ids == []
    assert spec.team is None
    assert spec.app_entrypoint is None
    assert spec.source is None
    assert spec.range_step == 21600  # 30d default


def test_parse_range_today():
    now = datetime(2026, 6, 1, 12, 0, tzinfo=timezone.utc)
    start, end, step = parse_range("today", now=now)
    assert (end - start) == timedelta(days=1)
    assert step == 300  # 5-minute step for a 1-day range


def test_parse_range_7d():
    now = datetime(2026, 6, 1, tzinfo=timezone.utc)
    start, end, step = parse_range("7d", now=now)
    assert (end - start) == timedelta(days=7)
    assert step == 3600  # 1-hour step for 7d


def test_parse_range_30d_is_default():
    now = datetime(2026, 6, 1, tzinfo=timezone.utc)
    start, end, step = parse_range(None, now=now)
    assert (end - start) == timedelta(days=30)
    assert step == 21600  # 6-hour step


def test_parse_range_90d():
    now = datetime(2026, 6, 1, tzinfo=timezone.utc)
    start, end, step = parse_range("90d", now=now)
    assert (end - start) == timedelta(days=90)
    assert step == 86400  # 1-day step


def test_parse_range_unknown_falls_back_to_30d():
    now = datetime(2026, 6, 1, tzinfo=timezone.utc)
    start, end, step = parse_range("garbage", now=now)
    assert (end - start) == timedelta(days=30)
    assert step == 21600


def test_range_flows_through_parse_query(store):
    now = datetime(2026, 6, 1, tzinfo=timezone.utc)
    spec = parse_query({"range": "7d"}, store=store, now=now)
    assert spec.range_start is not None and spec.range_end is not None
    assert (spec.range_end - spec.range_start) == timedelta(days=7)
    assert spec.range_step == 3600
