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


class FakeUserStore:
    def __init__(self, rows: list[FakeUserRow]) -> None:
        self._by_email = {r.email_normalized: r for r in rows if r.email_normalized}
        self._all = list(rows)

    def find_by_email_normalized(self, norm: str) -> FakeUserRow | None:
        return self._by_email.get(norm)

    def all(self) -> list[FakeUserRow]:  # noqa: D401
        return list(self._all)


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


def test_team_app_entrypoint_source_passthrough(store):
    spec = parse_query(
        {"team": "platform", "app_entrypoint": "cli", "source": "claude_code"},
        store=store,
    )
    assert spec.team == "platform"
    assert spec.app_entrypoint == "cli"
    assert spec.source == "claude_code"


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
