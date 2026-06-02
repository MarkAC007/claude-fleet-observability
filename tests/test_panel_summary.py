"""/api/summary panel — DESIGN §13 KPI quartet.

  sessions  ← Prometheus claude_code_session_count_total
  tokens    ← Prometheus claude_code_token_usage_tokens_total
  tools     ← ClickHouse claude_code.tool_result count
  errors    ← ClickHouse claude_code.api_error count

Admin sees fleet aggregate; member sees only own; unlinked member sees zeros.
"""

from __future__ import annotations

from cfo_web.ch_client import InMemoryChClient
from cfo_web.panels.summary import summary
from cfo_web.prom_client import InMemoryPromClient
from cfo_web.scope import AuthCtx
from cfo_web.users import InMemoryUserStore


def _store() -> InMemoryUserStore:
    s = InMemoryUserStore()
    s.insert(
        oidc_subject="sub-alice",
        email="alice@acme.com",
        email_normalized="alice@acme.com",
        account_uuid="acc_A",
        role="member",
    )
    return s


def _prom_with(values: dict[str, float]) -> InMemoryPromClient:
    """Return a fake prom client where the result for each metric is a single
    series with one bucket equal to the requested value."""
    responses = []
    for token, v in values.items():
        responses.append(
            (
                token,
                [{"metric": {}, "values": [["0", str(v)]]}],
            )
        )
    return InMemoryPromClient(responses=responses)


def _ch_with(tool_count: int, error_count: int) -> InMemoryChClient:
    responses = [
        ("tool_result", [{"n": tool_count}]),
        ("api_error", [{"n": error_count}]),
    ]
    return InMemoryChClient(responses=responses)


def test_admin_summary_returns_fleet_totals():
    out = summary(
        ctx=AuthCtx(role="admin"),
        params={},
        ch=_ch_with(tool_count=42, error_count=3),
        prom=_prom_with({"session_count_total": 17, "token_usage_tokens_total": 12345}),
        store=_store(),
    )
    assert out["sessions"] == 17
    assert out["tokens"] == 12345
    assert out["tools"] == 42
    assert out["errors"] == 3


def test_member_summary_returns_own_totals():
    out = summary(
        ctx=AuthCtx(role="member", account_uuid="acc_A"),
        params={},
        ch=_ch_with(tool_count=5, error_count=1),
        prom=_prom_with({"session_count_total": 2, "token_usage_tokens_total": 200}),
        store=_store(),
    )
    assert out["sessions"] == 2
    assert out["tokens"] == 200
    assert out["tools"] == 5
    assert out["errors"] == 1


def test_unlinked_member_summary_returns_zeros():
    """Member without account_uuid/enduser_id → spec.deny_all → all zero."""
    out = summary(
        ctx=AuthCtx(role="member"),
        params={},
        ch=InMemoryChClient(seed=[{"n": 999}]),  # would return 999 if not denied
        prom=InMemoryPromClient(seed=[{"metric": {}, "values": [["0", "999"]]}]),
        store=_store(),
    )
    assert out == {"sessions": 0, "tokens": 0, "tools": 0, "errors": 0, "scope": "denied"}


def test_summary_scope_predicate_first_for_member():
    """The ClickHouse SQL emitted for a member must scope on account_uuid as
    its first WHERE clause."""
    ch = _ch_with(tool_count=1, error_count=0)
    summary(
        ctx=AuthCtx(role="member", account_uuid="acc_A"),
        params={},
        ch=ch,
        prom=_prom_with({"session_count_total": 0, "token_usage_tokens_total": 0}),
        store=_store(),
    )
    # ch.queries holds the executed SQL+params pairs.
    for sql, params in ch.queries:
        where_pos = sql.upper().index("WHERE")
        rest = sql[where_pos:]
        first_predicate = rest.split(" AND ")[0]
        assert "account_uuid" in first_predicate, (
            f"non-admin SQL must scope first: {sql}"
        )
        assert params["scope_account_uuid_0"] == "acc_A"
